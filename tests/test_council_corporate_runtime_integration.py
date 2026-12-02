"""Real saved Council plan and retained receipt, with synthetic SEC transport."""
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_sec_candidate import prepare_candidate_preview
from nexus_exchange.atlas_sec_provider import review_fetched_sec_evidence
from nexus_exchange.atlas_workspace import CORRELATION_FORMAT, review_selected_correlation
from nexus_exchange.cf_search import CfQuery, _notice
from nexus_exchange.checklist_store import context_for
from nexus_exchange.context_packet import build_packet
from nexus_exchange.ocds_adapter import map_active_tender
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.organization_memory import retain_compiled_claims
from nexus_exchange.owner_profile import ProfileStore
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.scenario_council import ScenarioCouncil
from nexus_exchange.scenario_evidence import ScenarioEvidenceStore

from test_atlas_sec_evidence import fixture
from test_cash_feasibility import scenario
from test_cf_compiled_scope import NOW, RELEASE, PUBLISHER, URL, KEY, manifest
from test_owner_profile import profile
from test_schedule_feasibility import plan
import test_ocds_parties as ocds


class CorporateRuntimeIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name).resolve()
        self.archive_path = self.directory / 'archive.sqlite3'
        self.lead_path = self.directory / 'scout-leads.sqlite3'
        self.profile_path = self.directory / 'owner-profile.sqlite3'
        self.compiled = self.directory / 'compiled.json'
        self.declarations = self.directory / 'declarations.json'
        release = dict(RELEASE, buyer={'id': 'b'},
            parties=[ocds.party('s', 'supplier'), ocds.party('b', 'buyer')])
        release['parties'][0]['identifier'] = dict(scheme='NEXUS-SEC-CIK', id='123')
        raw = manifest([release])
        self.compiled.write_bytes(raw)
        item = map_active_tender(PUBLISHER, release, URL, NOW.isoformat())
        with OpportunityArchive(self.archive_path) as archive:
            archive.record([item])
            self.receipt = retain_compiled_claims(raw, opportunity_key=item.opportunity.key,
                archive=archive, now=NOW, approved=True, halted=False)
        query = CfQuery(NOW-timedelta(hours=2), NOW, '30')
        event = dict(RELEASE, tag=['tender'], initiationType='tender')
        event['tender'] = dict(RELEASE['tender'],
                               classification=dict(scheme='CPV', id='30200000'))
        report = dict(format='nexus-cf-research-v1', leads=[_notice(event, query, NOW)],
                      returned=1, page_sha256=['e'*64], truncated=False)
        owner = profile(sources=['uk_contracts'], cpv=['30'])
        with ProfileStore(self.profile_path) as profiles:
            profiles.save(owner, halted=False)
        with ScenarioEvidenceStore(self.lead_path) as store:
            store.record(report, now=NOW, halted=False)
            lead = store.browse(now=NOW, source='uk_contracts', lead_key=KEY,
                                profile=owner, halted=False)['leads'][0]
            self.context = context_for(lead)
            self.plan_id = store.save(self.context, scenario(),
                plan(preparation_days=0, preparation_hours=0,
                     delivery_start='2026-01-04T00:00:00Z',
                     delivery_deadline='2026-01-12T00:00:00Z'),
                profile=owner, now=NOW, halted=False)
        helper = ocds.ArchivedOrganizationProjectionTests()
        declaration = dict(format=CORRELATION_FORMAT, opportunity_key=self.receipt.opportunity_key,
            compiled_manifest_sha256=self.receipt.manifest_sha256,
            archive_observation_sha256=self.receipt.observation_sha256,
            buyer=helper.declaration('b', 'buyer'),
            suppliers=[helper.declaration('123', 'supplier', scheme='NEXUS-SEC-CIK', capacity='1')],
            classifications=[dict(scheme='CPV', code='30200000')], region='US')
        self.declarations.write_bytes(json.dumps(declaration).encode())
        self.supplier = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
        qualification, digest = review_selected_correlation(self.compiled, self.declarations,
            compiled_archive_path=self.archive_path, halt_check=lambda:False, clock=lambda:NOW)
        with patch('nexus_exchange.sec_company._request', return_value=(200, fixture())) as request:
            corporate = review_fetched_sec_evidence(compiled_archive_path=self.archive_path,
                selected_receipt=self.receipt, organization_key=self.supplier, declared_cik='123',
                approved=True, requester_organization='Synthetic Review LLC',
                requester_email='review@example.test', halt_check=lambda:False, clock=lambda:NOW)
            request.assert_called_once()
        self.preview = prepare_candidate_preview(self.receipt, corporate, '123', qualification, digest)

    def bytes(self):
        return tuple(path.read_bytes() for path in
                     (self.archive_path, self.lead_path, self.profile_path))

    def review(self, guard, **overrides):
        args = dict(preview=self.preview, supplier_key=self.supplier,
                    compiled_path=self.compiled, declaration_path=self.declarations,
                    confirmed=True)
        return guard.council_corporate_context(self.plan_id, **dict(args, **overrides))

    def test_saved_plan_and_receipt_roundtrip_without_writes_or_acquisition(self):
        council = ScenarioCouncil(self.directory, halt_check=lambda:False, clock=lambda:NOW)
        expected = build_packet(council.inspect_read_only(self.plan_id), 'evidence', halted=False)
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.sec_company._request',
                       side_effect=AssertionError('no provider request permitted')) as request:
                result = self.review(guard)
                request.assert_not_called()
            self.assertEqual(self.bytes(), before)
            self.assertEqual(result['council'], expected)
            self.assertEqual(result['corporate']['scout_sha256'], self.context['observation_sha256'])
            self.assertEqual(result['corporate']['compiled_sha256'], self.receipt.observation_sha256)
            self.assertNotEqual(result['corporate']['scout_key'], result['corporate']['compiled_key'])
            self.assertEqual(result['corporate']['response_sha256'], self.preview.report.response_sha256)
            for flag in ('external_authority', 'execution_eligible', 'history_used_for_scoring',
                         'independently_verified', 'dispatch_enabled'):
                self.assertIs(result[flag], False)
            self.assertFalse(guard._council_active)
            self.assertFalse((self.directory / 'council.sqlite3').exists())

    def test_noncanonical_selection_rejected_before_inspection(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.runtime_guard.ScenarioCouncil.inspect_read_only') as inspect:
                for overrides in (dict(preview=replace(self.preview, supplier_keys=())),
                                  dict(supplier_key='0'*64)):
                    with self.subTest(overrides=tuple(overrides)), self.assertRaises(ValueError):
                        self.review(guard, **overrides)
                inspect.assert_not_called()
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_changed_declaration_fails_without_writes(self):
        self.declarations.write_bytes(self.declarations.read_bytes() + b' ')
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with self.assertRaisesRegex(ValueError, 'ATLAS_CANDIDATE_DECLARATION_CHANGED'):
                self.review(guard)
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_scoped_plan_discovery_preserves_stores(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.sec_company._request',
                       side_effect=AssertionError('no provider request permitted')) as request:
                result = guard.council_corporate_plans(preview=self.preview,
                    compiled_path=self.compiled, confirmed=True)
                request.assert_not_called()
            self.assertEqual(result, (self.plan_id,))
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)
            self.assertFalse((self.directory / 'council.sqlite3').exists())

    def test_scoped_plan_discovery_denies_missing_consent_and_changed_manifest(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with self.assertRaises(PermissionError):
                guard.council_corporate_plans(preview=self.preview, compiled_path=self.compiled)
            self.compiled.write_bytes(self.compiled.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'corporate manifest changed'):
                guard.council_corporate_plans(preview=self.preview,
                    compiled_path=self.compiled, confirmed=True)
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_scoped_plan_discovery_excludes_previous_profile_revision(self):
        with ProfileStore(self.profile_path) as profiles:
            profiles.save(profile(sources=['uk_contracts'], cpv=['31']), halted=False)
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            result = guard.council_corporate_plans(preview=self.preview,
                compiled_path=self.compiled, confirmed=True)
            self.assertEqual(result, ())
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_scoped_plan_summaries_use_saved_assumptions_without_writes(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.sec_company._request',
                       side_effect=AssertionError('no provider request permitted')) as request:
                rows = guard.council_corporate_plan_summaries(preview=self.preview,
                    compiled_path=self.compiled, confirmed=True)
                request.assert_not_called()
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row.plan_id, self.plan_id)
            self.assertEqual(row.created_at, NOW.isoformat(timespec='microseconds'))
            self.assertEqual(row.compensation, '200.00')
            self.assertEqual(row.delivery_days, 7)
            self.assertEqual(row.assumed_cost_total, '0.00')
            self.assertEqual(row.unknown_financial_inputs, 0)
            self.assertEqual(row.reference_coverage, (0, 17))
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_discovery_counts_recorded_references_without_reopening_file(self):
        selected = self.directory / 'synthetic-evidence.txt'
        selected.write_bytes(b'synthetic assumption reference')
        with ScenarioEvidenceStore(self.lead_path) as store:
            store.attach(self.plan_id, 'compensation', selected,
                         profile=profile(sources=['uk_contracts'], cpv=['30']),
                         now=NOW, halted=False)
        selected.unlink()
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.scenario_evidence.fingerprint',
                       side_effect=AssertionError('no evidence file read permitted')) as read:
                rows = guard.council_corporate_plan_summaries(preview=self.preview,
                    compiled_path=self.compiled, confirmed=True)
                read.assert_not_called()
            self.assertEqual(rows[0].reference_coverage, (1, 17))
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_older_archive_without_reference_schema_reports_unavailable(self):
        with ScenarioEvidenceStore(self.lead_path) as store:
            store.db.execute('DROP TABLE scout_assumption_evidence_v1')
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            rows = guard.council_corporate_plan_summaries(preview=self.preview,
                compiled_path=self.compiled, confirmed=True)
            self.assertIsNone(rows[0].reference_coverage)
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)

    def test_corporate_inquiry_is_recipient_free_and_read_only(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes()
            with patch('nexus_exchange.sec_company._request',
                       side_effect=AssertionError('no provider request permitted')) as request:
                result = guard.council_corporate_inquiry(self.plan_id, preview=self.preview,
                    supplier_key=self.supplier, compiled_path=self.compiled,
                    declaration_path=self.declarations, confirmed=True)
                request.assert_not_called()
            self.assertEqual(result['plan_id'], self.plan_id)
            self.assertEqual(result['supplier_key'], self.supplier)
            self.assertIsNone(result['recipient'])
            self.assertIs(result['send_enabled'], False)
            self.assertIs(result['external_authority'], False)
            self.assertEqual({row['topic'] for row in result['review']},
                             {'pricing', 'delivery', 'payment', 'capacity'})
            self.assertTrue(all(row['state'] == 'MISSING_REFERENCE' for row in result['review']))
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)
            self.assertFalse((self.directory / 'council.sqlite3').exists())

    def test_corporate_inquiry_requires_consent_and_fresh_declaration(self):
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            args = dict(preview=self.preview, supplier_key=self.supplier,
                        compiled_path=self.compiled, declaration_path=self.declarations)
            with self.assertRaises(PermissionError):
                guard.council_corporate_inquiry(self.plan_id, confirmed=True, **args)
            guard.resume()
            before = self.bytes()
            with patch.object(guard, 'council_corporate_context') as context:
                with self.assertRaises(PermissionError):
                    guard.council_corporate_inquiry(self.plan_id, **args)
                context.assert_not_called()
            self.declarations.write_bytes(self.declarations.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'ATLAS_CANDIDATE_DECLARATION_CHANGED'):
                guard.council_corporate_inquiry(self.plan_id, confirmed=True, **args)
            self.assertEqual(self.bytes(), before)
            self.assertFalse(guard._council_active)


    def test_corporate_correspondence_links_exact_saved_history_without_writes(self):
        from nexus_exchange.atlas import normalize_party
        from nexus_exchange.correspondence_thread import ThreadStore
        from nexus_exchange.operator_drafts import DraftStore, prepare_rfq
        from nexus_exchange.operator_recipients import RecipientStore, prepare_recipient
        from nexus_exchange.operator_scenarios import supplier_digest
        raw = json.loads(self.declarations.read_text())["suppliers"][0]
        party = normalize_party(raw)
        rfq = prepare_rfq(dict(plan_id=self.plan_id,
            observation_sha256=self.context["observation_sha256"],
            profile_revision=self.context["profile_revision"],
            supplier=dict(scheme=party.scheme, identifier=party.identifier),
            supplier_profile_sha256=supplier_digest(party), region="US", currency="USD",
            items=[dict(description="Synthetic requirement", quantity="1", unit="item",
                        classification=dict(scheme="CPV", code="30200000"))]), halted=False)
        recipient = prepare_recipient(rfq, dict(scheme=party.scheme,
            identifier=party.identifier, organization_name=party.name,
            email="quotes@example.test", source_url="https://example.test/contact",
            observed_at=NOW.isoformat()), organization_name=party.name,
            evidence_reference="sha256:"+"a"*64+";bytes:12", now=NOW, halted=False)
        paths = [self.directory / name for name in ("operator.sqlite3",
                 "operator-recipients.sqlite3", "operator-threads.sqlite3")]
        with DraftStore(paths[0]) as store:
            store.save(rfq, now=NOW, halted=False)
        with RecipientStore(paths[1]) as store:
            store.save(rfq, recipient, confirmed=True, now=NOW, halted=False)
        with ThreadStore(paths[2]) as store:
            thread = store.open(rfq, recipient, confirmed=True, now=NOW, halted=False)
            thread = store.append(rfq, recipient, kind='SIMULATED_REPLY',
                evidence_reference='sha256:'+'b'*64+';bytes:24', now=NOW,
                expected_head=thread['head_sha256'], confirmed=True, halted=False)
        with RuntimeGuard(self.directory, clock=lambda:NOW) as guard:
            guard.resume()
            before = self.bytes(), tuple(path.read_bytes() for path in paths)
            args = dict(preview=self.preview, supplier_key=self.supplier,
                        compiled_path=self.compiled, declaration_path=self.declarations,
                        draft_id=rfq["draft_id"], recipient_id=recipient["recipient_id"],
                        confirmed=True)
            with patch("nexus_exchange.sec_company._request",
                       side_effect=AssertionError("no provider acquisition")):
                result = guard.council_corporate_correspondence(self.plan_id, **args)
            self.assertEqual(result["thread_id"], thread["thread_id"])
            self.assertEqual(result["thread_head_sha256"], thread["head_sha256"])
            self.assertEqual(result['events'], thread['events'])
            self.assertEqual(result['thread_created_at'], thread['created_at'])
            self.assertEqual(result["supplier_profile_sha256"], supplier_digest(party))
            self.assertIs(result["recipient_verified"], False)
            self.assertIs(result["inquiry_saved_as_rfq"], False)
            self.assertIs(result["send_enabled"], False)
            self.assertNotIn("quotes@example.test", json.dumps(result))
            discovery_args = {k: v for k, v in args.items()
                              if k not in ("draft_id", "recipient_id")}
            with patch("nexus_exchange.sec_company._request",
                       side_effect=AssertionError("no provider acquisition")):
                candidates = guard.council_corporate_correspondence_candidates(
                    self.plan_id, **discovery_args)
            self.assertEqual(candidates, (result,))
            from nexus_exchange.corporate_history_display import same_history_selection
            self.assertTrue(same_history_selection(candidates[0], result,
                plan_id=self.plan_id, supplier_key=self.supplier))
            with self.assertRaises(PermissionError):
                guard.council_corporate_correspondence_candidates(
                    self.plan_id, **dict(discovery_args, confirmed=False))
            with patch("nexus_exchange.corporate_history_discovery.discover_history",
                       side_effect=[candidates, ()]):
                with self.assertRaisesRegex(ValueError, "correspondence scope changed"):
                    guard.council_corporate_correspondence_candidates(
                        self.plan_id, **discovery_args)
            self.assertFalse(guard._operator_active)
            with self.assertRaises(PermissionError):
                guard.council_corporate_correspondence(self.plan_id,
                                                       **dict(args, confirmed=False))
            with self.assertRaises(ValueError):
                guard.council_corporate_correspondence(self.plan_id,
                                                       **dict(args, recipient_id="0"*64))
            self.declarations.write_bytes(self.declarations.read_bytes()+b" ")
            with self.assertRaises(ValueError):
                guard.council_corporate_correspondence(self.plan_id, **args)
            self.assertEqual((self.bytes(), tuple(path.read_bytes() for path in paths)), before)
            self.assertFalse(guard._operator_active)
            self.assertFalse(guard._council_active)

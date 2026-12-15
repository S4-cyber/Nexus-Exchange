from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock

from nexus_exchange.cf_search import notice_url
from nexus_exchange.lead_store import LeadStore
from nexus_exchange.ocds_adapter import map_active_tender
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.scout import _opportunity_key
from nexus_exchange.cf_compiled_scope import link_cf_compiled_scope

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
RID = '12345678-1234-1234-1234-123456789abc-1'
OCID = 'ocds-b5fd17-12345678-1234-1234-1234-123456789abc'
PUBLISHER = 'contractsfinder.service.gov.uk'
URL = notice_url(RID)
RELEASE = dict(id=RID, ocid=OCID, date=(NOW-timedelta(hours=1)).isoformat(),
    tag=['compiled'], tender=dict(status='active', title='Synthetic tender',
        tenderPeriod=dict(endDate=(NOW+timedelta(days=1)).isoformat()),
        value=dict(currency='GBP', amount=1000)))
KEY = _opportunity_key('uk_contracts', RID)
SCOUT_DIGEST, COMPILED_DIGEST = 'a'*64, 'b'*64


def manifest(releases=None, **changes):
    return json.dumps(dict(dict(format='nexus-compiled-snapshots-v1', publisher=PUBLISHER,
        source_url=URL, retrieved_at=NOW.isoformat(),
        releases=[RELEASE] if releases is None else releases), **changes)).encode()


def lead(**changes):
    return dict(dict(format='nexus-cf-research-v1', source='uk_contracts', key=KEY,
        notice_id=RID, ocid=OCID, release_date=RELEASE['date'], title='Synthetic tender',
        source_url=URL, retrieved_at=NOW.isoformat(),
        deadline=RELEASE['tender']['tenderPeriod']['endDate'],
        observation_sha256=SCOUT_DIGEST, research_candidate=False,
        execution_eligible=False, external_authority=False, cash_exposure=None,
        blockers=['CASH_EXPOSURE_UNKNOWN','OWNER_APPROVAL_REQUIRED',
                  'HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED']), **changes)


class CompiledScopeTests(unittest.TestCase):
    def setUp(self):
        self.store = object.__new__(LeadStore)
        self.store.browse = Mock(side_effect=lambda **kw: {'leads':[lead()]})
        self.archive = object.__new__(OpportunityArchive)
        self.archive.match_latest_observation = Mock(return_value=COMPILED_DIGEST)
        self.item = map_active_tender(PUBLISHER, RELEASE, URL, NOW.isoformat())
        self.halt = Mock(return_value=False)

    def link(self, raw=None, **changes):
        raw = manifest() if raw is None else raw
        args = dict(raw=raw, manifest_sha256=sha256(raw).hexdigest(), scout_key=KEY,
            scout_sha256=SCOUT_DIGEST, compiled_key=self.item.opportunity.key,
            compiled_sha256=COMPILED_DIGEST, lead_store=self.store, archive=self.archive,
            now=NOW, confirmed=True, halt_check=self.halt)
        return link_cf_compiled_scope(**dict(args, **changes))

    def test_exact_release_keeps_distinct_keys_and_digests(self):
        result = self.link()
        self.assertEqual(result.scout_key, KEY)
        self.assertEqual(result.compiled_key, self.item.opportunity.key)
        self.assertNotEqual(result.scout_key, result.compiled_key)
        self.assertEqual(result.release_key, self.item.release_key)
        self.assertEqual(result.scout_sha256, SCOUT_DIGEST)
        self.assertEqual(result.compiled_sha256, COMPILED_DIGEST)
        self.assertIn('OWNER_APPROVAL_REQUIRED', result.holds)
        self.assertIn('COMPILED_CONTENT_NOT_INDEPENDENTLY_AUTHENTICATED', result.holds)
        self.assertIs(result.external_authority, False)
        self.assertIs(result.used_for_scoring, False)
        with self.assertRaises(FrozenInstanceError):
            result.scout_key = 'c'*64

    def test_manifest_and_scope_pins(self):
        for changes in (dict(manifest_sha256='c'*64), dict(scout_sha256='c'*64),
                        dict(compiled_sha256='c'*64), dict(compiled_key=KEY),
                        dict(scout_key='invalid')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.link(**changes)
        for raw in (manifest(publisher='other'), manifest(source_url='https://example.org'),
                    manifest([dict(RELEASE, id=RID[:-1]+'2')]),
                    manifest([dict(RELEASE, ocid='ocds-b5fd17-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')])):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.link(raw)

    def test_disagreeing_saved_fields_or_conflicts(self):
        for changes in (dict(title='Different'), dict(deadline=(NOW+timedelta(days=2)).isoformat()),
                        dict(release_date=NOW.isoformat()), dict(source_url='https://example.org'),
                        dict(research_candidate=True), dict(cash_exposure=0),
                        dict(blockers=lead()['blockers']+['LATER_UK_EVENT_IN_ARCHIVE'])):
            self.store.browse.return_value = None
            self.store.browse.side_effect = lambda **kw: {'leads':[lead(**changes)]}
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.link()

    def test_rechecks_both_stores_and_rejects_drift(self):
        self.store.browse.side_effect = [{'leads':[lead()]}, {'leads':[lead(title='Changed')]}]
        with self.assertRaises(ValueError):
            self.link()
        self.store.browse.side_effect = lambda **kw: {'leads':[lead()]}
        self.archive.match_latest_observation.side_effect = [COMPILED_DIGEST, 'c'*64]
        with self.assertRaises(ValueError):
            self.link()

    def test_permission_precedes_reads_and_final_halt(self):
        for confirmed in (False, 1, None):
            with self.assertRaises(PermissionError):
                self.link(confirmed=confirmed)
        self.store.browse.assert_not_called()
        self.halt.side_effect = [False, False, False, False, True]
        with self.assertRaises(PermissionError):
            self.link()

    def test_superseded_compiled_release_is_not_selected(self):
        newer = dict(RELEASE, id=RID[:-1]+'2', date=NOW.isoformat())
        with self.assertRaises(ValueError):
            self.link(manifest([RELEASE, newer]))

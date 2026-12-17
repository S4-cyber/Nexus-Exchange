"""Read-only comparison of selected local files with saved quotation evidence."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange import correspondence_workspace, evidence
from nexus_exchange.correspondence_workspace import CorrespondenceWorkspace
from nexus_exchange.genesis_diagnostic import run_diagnostic
from nexus_exchange.operator_drafts import DraftStore
from nexus_exchange.operator_recipients import RecipientStore, prepare_recipient, _FLAGS_EXTRA
from nexus_exchange.operator_scenarios import OperatorScenario
from nexus_exchange.operator_workspace import OperatorWorkspace
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_review_coordinator import AuthenticatedOwner
from nexus_exchange.owner_runtime_review import OWNER_AUTHORIZATION_DB
from nexus_exchange.runtime_guard import RuntimeGuard
from offline_tripwire import forbid_python_network
from test_operator_workspace import NOW, PLAN, draft, fields


class RecipientEvidenceChecks(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.guard = RuntimeGuard(root, clock=lambda: NOW)
        self.addCleanup(self.guard.close)
        self.guard.resume()
        self.workspace = OperatorWorkspace(PLAN, action=self.guard.operator_action,
                                           blocked_check=self.guard.is_set)
        self.draft = draft()
        self.controller = CorrespondenceWorkspace(self.workspace, self.draft, fields())
        self.file = root / 'private-filename.txt'
        self.file.write_bytes(b'fixture original')
        self.reference = evidence.fingerprint(self.file, halted=False)
        contact = self.controller.contact('quotes@example.org', 'https://example.org/contact',
                                          NOW.isoformat())
        candidate = prepare_recipient(self.draft, contact, organization_name='Synthetic supplier',
                                      evidence_reference=self.reference, now=NOW, halted=False)
        self.drafts = root / 'operator.sqlite3'
        self.recipients = root / 'operator-recipients.sqlite3'
        with DraftStore(self.drafts) as store:
            store.save(self.draft, now=NOW, halted=False)
        with RecipientStore(self.recipients) as store:
            self.record = store.save(self.draft, candidate, confirmed=True, now=NOW, halted=False)
        self.ids = dict(draft_id=self.draft['draft_id'], recipient_id=candidate['recipient_id'])

    def compare(self, **overrides):
        args = dict(self.ids, evidence_path=self.file, confirmed=True)
        return self.guard.operator_action('recipient_evidence', PLAN, **dict(args, **overrides))

    def test_recipient_evidence_matches_and_detects_same_size_replacement_without_writes(self):
        before = {p.name: p.read_bytes() for p in (self.drafts, self.recipients)}
        with forbid_python_network():
            for contents, matches in ((b'fixture original', True), (b'fixture modified', False)):
                self.file.write_bytes(contents)
                result = self.controller.compare_evidence(self.record, self.file)
                self.assertEqual(result['status'], 'BYTE_MATCH' if matches else 'BYTE_MISMATCH')
                self.assertIs(result['byte_match'], matches)
                self.assertIs(result['historical_only'], True)
                self.assertEqual(result['expected_reference'], self.reference)
                self.assertEqual(result['observed_reference'], evidence.fingerprint(self.file, halted=False))
                self.assertEqual(result['recipient_id'], self.ids['recipient_id'])
                for flag in (*_FLAGS_EXTRA, 'execution_eligible'):
                    self.assertIs(result[flag], False)
                self.assertNotIn(self.file.name, repr(result))
                self.assertNotIn(contents.decode(), repr(result))
                self.assertEqual(before, {p.name: p.read_bytes() for p in (self.drafts, self.recipients)})
                self.assertFalse((self.file.parent/'operator-threads.sqlite3').exists())

    def test_recipient_evidence_fresh_operator_form_opens_read_only_history_after_restart(self):
        self.guard.close()
        with RuntimeGuard(self.file.parent, clock=lambda: NOW) as reopened:
            reopened.resume()
            workspace = OperatorWorkspace(PLAN, action=reopened.operator_action,
                                          blocked_check=reopened.is_set)
            saved = workspace.history(self.ids['draft_id'])['draft']
            blank = dict.fromkeys(fields(), '')
            history = correspondence_workspace.correspondence_for_selection(workspace, saved, blank)
            self.assertTrue(history.history_only)
            record, = history.history()['rows']
            self.assertEqual(record, self.record)
            self.assertTrue(history.compare_evidence(record, self.file)['byte_match'])
            self.assertIsNone(history.thread(record))
            with self.assertRaises(PermissionError):
                history.thread(record, create=True, confirmed=True)
            self.assertFalse((self.file.parent/'operator-threads.sqlite3').exists())
            for method in ('save', 'save_event', 'export_followup', 'retain_followup'):
                self.assertFalse(hasattr(history, method))

    def test_recipient_evidence_partial_form_does_not_silently_change_mode(self):
        select = correspondence_workspace.correspondence_for_selection
        with self.assertRaises(ValueError):
            select(self.workspace, self.draft, dict(fields(), name=''))
        with self.assertRaises(ValueError):
            select(self.workspace, draft(pinned=False), dict.fromkeys(fields(), ''))
        self.assertFalse(select(self.workspace, self.draft, fields()).history_only)

    def test_recipient_evidence_rejects_wrong_scope_or_missing_selection_before_file_access(self):
        with patch.object(evidence, 'verify_reference') as read:
            for change in (dict(confirmed=1), dict(confirmed=False)):
                with self.assertRaises(PermissionError):
                    self.compare(**change)
            for change in (dict(recipient_id='f'*64), dict(draft_id='e'*64)):
                with self.assertRaises(ValueError):
                    self.compare(**change)
            with self.assertRaises(ValueError):
                self.controller.compare_evidence(dict(self.record, send_enabled=True), self.file)
            self.guard.set()
            with self.assertRaises(PermissionError):
                self.compare()
            read.assert_not_called()

    def test_recipient_evidence_withheld_if_saved_record_disappears_during_comparison(self):
        verify = evidence.verify_reference

        def remove_history(*args, **kwargs):
            result = verify(*args, **kwargs)
            self.recipients.unlink()
            return result

        with patch.object(evidence, 'verify_reference', side_effect=remove_history):
            with self.assertRaises((ValueError, OSError)):
                self.compare()
        self.assertFalse(self.recipients.exists())
        self.assertFalse(self.guard._operator_active)

    def test_recipient_evidence_late_halt_withholds_result_and_releases_operator(self):
        verify = evidence.verify_reference

        def halt(*args, **kwargs):
            result = verify(*args, **kwargs)
            self.guard.set()
            return result

        with patch.object(evidence, 'verify_reference', side_effect=halt):
            with self.assertRaises(PermissionError):
                self.compare()
        self.assertTrue(self.guard.is_set())
        self.assertFalse(self.guard._operator_active)

    def test_recipient_evidence_rejects_missing_file_without_disclosing_path(self):
        self.file.unlink()
        with self.assertRaises(evidence.EvidenceError) as caught:
            self.compare()
        self.assertNotIn(self.file.name, str(caught.exception))
        self.assertFalse(self.guard._operator_active)

    def test_recipient_evidence_comparison_cannot_keep_or_replace_owner_confirmation(self):
        epoch = OwnerAuthorizationEpoch(self.file.parent / OWNER_AUTHORIZATION_DB)
        subject = 'a' * 32
        epoch.initialize(subject)
        epoch.change(subject, expected=1, enabled=True)
        self.guard.start_owner_review(lambda: AuthenticatedOwner(subject, 'b'*32, 2))
        selection = dict(plan_id=PLAN, **self.ids)
        pending = self.guard._prepare_saved_rfq_review(**selection)
        result = self.controller.compare_evidence(self.record, self.file)
        self.assertTrue(result['byte_match'])
        self.assertNotIn('token', result)
        with self.assertRaises(PermissionError):
            self.guard._confirm_saved_rfq_review(pending['token'], **selection, confirmed=True)
        self.guard.start_owner_review(lambda: AuthenticatedOwner(subject, 'c'*32, 2))
        fresh = self.guard._prepare_saved_rfq_review(**selection)
        review = self.guard._confirm_saved_rfq_review(fresh['token'], **selection, confirmed=True)
        self.assertIs(review['review_matched'], True)
        self.assertIs(review['send_enabled'], False)

    def test_recipient_evidence_ui_rejects_inconsistent_results(self):
        valid = self.compare()
        other = 'sha256:' + 'e'*64 + ';bytes:16'
        for change in (dict(send_enabled=True), dict(execution_eligible=0),
                       dict(historical_only=1), dict(recipient_id='f'*64),
                       dict(expected_reference=other), dict(observed_reference=other),
                       dict(observed_reference='invalid'), dict(status='BYTE_MISMATCH'),
                       dict(byte_match=1), dict(path=str(self.file))):
            with self.subTest(change=change), patch.object(self.workspace, 'action',
                    return_value=dict(valid, **change)), self.assertRaises(ValueError):
                self.controller.compare_evidence(self.record, self.file)

    def test_recipient_evidence_picker_cancel_and_selection_change_do_not_read(self):
        with patch.object(self.controller, 'compare_evidence') as read:
            for states in ([False], [True, False]):
                with self.assertRaises(ValueError):
                    correspondence_workspace.request_evidence_comparison(
                        self.controller, self.record, choose=lambda: self.file,
                        still_current=Mock(side_effect=states))
            self.assertIsNone(correspondence_workspace.request_evidence_comparison(
                self.controller, self.record, choose=lambda: '', still_current=lambda: True))
            read.assert_not_called()

    def test_recipient_evidence_picker_withholds_result_after_selection_change(self):
        with self.assertRaises(ValueError):
            correspondence_workspace.request_evidence_comparison(
                self.controller, self.record, choose=lambda: self.file,
                still_current=Mock(side_effect=[True, True, False]))

    def test_recipient_evidence_display_identifies_selection_and_keeps_file_private(self):
        for same in (True, False):
            if not same:
                self.file.write_bytes(b'fixture modified')
            result = correspondence_workspace.request_evidence_comparison(
                self.controller, self.record, choose=lambda: self.file, still_current=lambda: True)
            headline, details = correspondence_workspace.evidence_comparison_text(self.record, result)
            self.assertIn('matches' if same else 'differs', headline)
            self.assertIn('quotes@example.org', details)
            self.assertIn(self.ids['recipient_id'], details)
            self.assertIn(self.reference.split(':')[1].split(';')[0], details)
            self.assertIn('16 bytes', details)
            self.assertNotIn(self.file.name, details)
            self.assertNotIn('fixture original', details)
            self.assertNotIn('fixture modified', details)


class RestoredRecipientEvidenceTests(TestCase):
    def test_recipient_evidence_restored_comparison_is_required_in_packaged_lifecycle(self):
        real = OperatorScenario.recipient_evidence
        observed = []

        def compare(adapter, *args, **kwargs):
            result = real(adapter, *args, **kwargs)
            observed.append((adapter.directory, result['byte_match']))
            return result

        with forbid_python_network(), patch.object(OperatorScenario, 'recipient_evidence', compare):
            report = run_diagnostic(confirmed=True)
        self.assertEqual([ok for _, ok in observed], [True, True, False])
        self.assertNotEqual(observed[0][0], observed[1][0])
        self.assertEqual(observed[1][0], observed[2][0])
        self.assertEqual(report['external_requests'], 0)
        self.assertIs(report['external_authority'], False)

    def test_recipient_evidence_diagnostic_fails_if_wrong_file_is_reported_as_match(self):
        real = OperatorScenario.recipient_evidence

        def always_matches(adapter, *args, **kwargs):
            result = real(adapter, *args, **kwargs)
            return dict(result, byte_match=True, status='BYTE_MATCH',
                        observed_reference=result['expected_reference'])

        with patch.object(OperatorScenario, 'recipient_evidence', always_matches):
            with self.assertRaisesRegex(RuntimeError, 'GENESIS_DIAGNOSTIC_.*EVIDENCE'):
                run_diagnostic(confirmed=True)

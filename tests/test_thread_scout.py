"""GRI-8: owned offline correspondence and source inspection."""
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.correspondence_thread import ThreadStore, _FLAGS
from nexus_exchange.correspondence_workspace import SavedRecipientHistory
from nexus_exchange.evidence import fingerprint
from nexus_exchange.genesis_diagnostic import run_diagnostic
from nexus_exchange.governor import Action
from nexus_exchange.operator_scenarios import OperatorScenario
from nexus_exchange.owner_profile import ProfileStore
from offline_tripwire import forbid_python_network
import test_operator_scenario_integration as fixture


class ThreadScoutTests(TestCase):
    def setUp(self):
        f = self.f = fixture.OperatorRuntimeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        draft, workspace = f.saved_workspace()
        self.view = SavedRecipientHistory(workspace, draft)
        self.file = f.directory / 'private-contact.txt'
        self.file.write_bytes(b'synthetic contact only')
        recipient = dict(scheme='REGISTRY', identifier='SYNTHETIC-1',
                         organization_name='Synthetic supplier', email='quotes@example.org',
                         source_url='https://example.org/contact', observed_at=f.now.isoformat())
        inputs = dict(draft_id=draft['draft_id'], recipient=recipient,
                      supplier=f.supplier(), evidence_path=self.file)
        candidate = f.guard.operator_action('recipient_preview', f.key, **inputs)
        self.record = f.guard.operator_action('recipient_save', f.key, **inputs,
            expected_recipient_id=candidate['recipient_id'], confirmed=True)
        self.scope = dict(draft_id=draft['draft_id'], recipient_id=candidate['recipient_id'])
        thread = f.guard.operator_action('thread_open', f.key, **self.scope,
                                         supplier=f.supplier(), confirmed=True)
        for kind in ('SIMULATED_REPLY', 'LOCAL_FOLLOWUP_DRAFT'):
            self.file.write_bytes(b'private contents ' + kind.encode())
            thread = f.guard.operator_action('thread_append', f.key, **self.scope, kind=kind,
                supplier=f.supplier(), confirmed=True, expected_head=thread['head_sha256'],
                evidence_path=self.file, expected_evidence=fingerprint(self.file, halted=False))
        self.thread = thread
        self.reply, self.followup = thread['events']
        self.file.unlink()

    def check_event(self, **changes):
        args = dict(self.scope, expected_head=self.thread['head_sha256'],
                    event_sha256=self.reply['event_sha256'])
        return self.f.guard.operator_action('thread_scout', self.f.key, **dict(args, **changes))

    def display(self, event):
        return self.view.event_scout_text(self.record, self.thread, event['event_sha256'])

    def test_event_and_contact_pins_match_council_no_file_or_ledger_required(self):
        def files():
            return {p.name: p.read_bytes() for p in self.f.directory.iterdir() if p.name != 'runtime.lock'}
        before = files()
        with forbid_python_network():
            report = self.check_event()
            for flag in (*_FLAGS, 'execution_eligible'):
                self.assertIs(report[flag], False)
            self.assertEqual(report['draft_review']['evidence'],
                             self.f.guard.council_action('scout_evidence', self.f.key))
            for event in (self.reply, self.followup):
                text = self.display(event)
                for pin in (*self.scope.values(), self.thread['thread_id'], self.thread['head_sha256'],
                            event['event_sha256'], event['kind'], event['evidence_reference'],
                            self.record['candidate']['evidence_reference'], self.f.key,
                            self.f.context['observation_sha256'], 'OWNER_APPROVAL_REQUIRED'):
                    self.assertIn(pin, text)
                for private in (self.file.name, 'quotes@example.org', 'private contents',
                                'Synthetic supplier', 'example.org/contact'):
                    self.assertNotIn(private, text + repr(report))
            self.assertNotIn(self.followup['evidence_reference'], self.display(self.reply))
        self.assertEqual(before, files())
        self.assertNotIn('council.sqlite3', files())

    def test_elapsed_holds_and_profile_drift_do_not_promote_history(self):
        self.f.now += timedelta(days=31)
        text = self.display(self.reply)
        for hold in ('OBSERVATION_STALE', 'REPORTED_DEADLINE_PASSED', 'SOURCE_REVIEW_REQUIRED'):
            self.assertIn(hold, text)
        with ProfileStore(self.f.directory/'owner-profile.sqlite3') as store:
            store.save(fixture.profile(hours_per_week=30), halted=False)
        with self.assertRaises(ValueError):
            self.display(self.reply)
        self.assertEqual(self.thread, self.view.thread(self.record))

    def test_invalid_or_stale_selection_denied_before_scout(self):
        with patch.object(OperatorScenario, 'scout_evidence') as read:
            for pair in (dict(expected_head=self.reply['event_sha256']), dict(event_sha256='0'*64),
                         dict(recipient_id='0'*64), dict(draft_id='0'*64), dict(evidence_path='unused')):
                with self.subTest(pair=pair), self.assertRaises(ValueError):
                    self.check_event(**pair)
            read.assert_not_called()

    def test_valid_append_during_inspection_invalidates_read(self):
        real = OperatorScenario.scout_evidence
        def change(adapter, *args, **kwargs):
            result = real(adapter, *args, **kwargs)
            with ThreadStore(self.f.directory/'operator-threads.sqlite3', existing_only=True) as store:
                store.append(self.view.draft, self.record['candidate'], kind='LOCAL_EVIDENCE_DECLARATION',
                             evidence_reference='sha256:'+'1'*64+';bytes:1',
                             expected_head=self.thread['head_sha256'], now=self.f.now, confirmed=True, halted=False)
            return result
        with patch.object(OperatorScenario, 'scout_evidence', change):
            with self.assertRaisesRegex(ValueError, 'changed during'):
                self.display(self.reply)
        self.assertEqual(3, len(self.view.thread(self.record)['events']))
        with self.assertRaises(ValueError):
            self.display(self.reply)

    def test_rejects_wrong_binding_or_authority_at_presentation(self):
        good = self.check_event()
        for delta in (dict(recipient_id='0'*64), dict(thread_id='0'*64), dict(head_sha256='0'*64),
                      dict(event_sha256=self.followup['event_sha256']),
                      dict(event_reference=self.followup['evidence_reference']),
                      dict(recipient_reference=self.reply['evidence_reference']),
                      dict(reply_authenticated=0), dict(send_enabled=True), dict(historical_only=False),
                      dict(unexpected=True), dict(draft_review=dict(good['draft_review'], draft_id='0'*64))):
            with patch.object(self.view.workspace, 'action', return_value=dict(good, **delta)):
                with self.subTest(delta=list(delta)), self.assertRaises(ValueError):
                    self.display(self.reply)

    def test_policies_rechecked_and_late_halt_withholds_result(self):
        for policy in (Action.DRAFT, Action.EVALUATE, Action.RESEARCH_LOCAL):
            seen = []
            def deny_second(action):
                seen.append(action)
                if seen.count(policy) == 2:
                    raise PermissionError('changed policy')
            with patch.object(self.f.guard, '_require_offline_policy', side_effect=deny_second):
                with self.assertRaises(PermissionError):
                    self.check_event()
            self.assertTrue(self.check_event()['historical_only'])
        real = OperatorScenario.scout_evidence
        def interrupt(adapter, *args, **kwargs):
            report = real(adapter, *args, **kwargs)
            self.f.guard.set()
            return report
        with patch.object(OperatorScenario, 'scout_evidence', interrupt):
            with self.assertRaises(PermissionError):
                self.display(self.reply)
        self.assertTrue(self.f.guard.is_set())


class RestoreTests(TestCase):
    def test_diagnostic_requires_correct_restored_event_reference(self):
        real = OperatorScenario.thread_scout
        def wrong(adapter, *args, **kwargs):
            result = real(adapter, *args, **kwargs)
            return dict(result, event_reference=result['recipient_reference'])
        with patch.object(OperatorScenario, 'thread_scout', wrong), forbid_python_network():
            with self.assertRaisesRegex(RuntimeError, 'RESTORED_EVENT_SCOUT'):
                run_diagnostic(confirmed=True)

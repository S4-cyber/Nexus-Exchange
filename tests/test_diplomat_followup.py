from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from nexus_exchange.diplomat_followup import retain_reviewed_followup, recall_reviewed_followup

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
FLAGS = ('external_authority', 'send_enabled', 'recipient_verified',
         'reviewer_authenticated', 'current_decision', 'independently_verified',
         'mailbox_control_verified', 'source_authenticity_verified', 'contact_permission_verified')


def preview_fixture():
    return dict(draft_id='a'*64, recipient_id='b'*64, thread_id='c'*64,
                head='d'*64, reply_event_sha256='e'*64,
                evidence_reference='sha256:'+'f'*64+';bytes:12',
                body='LOCAL FOLLOW-UP DRAFT — DO NOT SEND\nSynthetic local draft.',
                historical_only=True, **dict.fromkeys(FLAGS, False))


class FollowupRetentionTests(TestCase):
    def setUp(self):
        self.expected = preview_fixture()
        self.current = dict(self.expected)
        self.preview = Mock(side_effect=lambda: dict(self.current))
        self.permit = Mock()
        self.archive = Mock()
        self.archive.save.side_effect = self.save
        self.archive.recall.side_effect = self.recall
        self.stored = None

    def save(self, draft, recipient, body, **kw):
        self.assertIs(kw['approved'], True)
        self.assertIs(kw['now'], NOW)
        if kw['halt_check']() is not False:
            raise PermissionError('fixture guard denied')
        self.stored = SimpleNamespace(draft_id=draft, recipient_id=recipient, body=body,
                                      external_authority=False, delivery_verified=False)

    def recall(self, draft, recipient, **kw):
        if kw['halt_check']() is not False:
            raise PermissionError('fixture guard denied')
        return self.stored

    def run_retain(self, **changes):
        kw = dict(preview=self.preview, permit=self.permit, now=NOW, confirmed=True)
        kw.update(changes)
        return retain_reviewed_followup(self.archive, self.expected, **kw)

    def run_recall(self, **changes):
        kw = dict(preview=self.preview, permit=self.permit, now=NOW, confirmed=True)
        kw.update(changes)
        return recall_reviewed_followup(self.archive, self.expected, **kw)

    def test_exact_preview_retained_and_recalled_with_provenance(self):
        self.run_retain()
        result = self.run_recall()
        self.assertEqual((result.draft_id, result.recipient_id), ('a'*64, 'b'*64))
        self.assertTrue(result.body.startswith(self.expected['body']+'\n\n'))
        for key in ('draft_id','recipient_id','thread_id','head','reply_event_sha256','evidence_reference'):
            self.assertIn(key+': '+self.expected[key], result.body)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.delivery_verified)
        self.archive.save.assert_called_once()
        self.archive.recall.assert_called_once()

    def test_missing_consent_no_preview_or_archive(self):
        for call in (self.run_retain, self.run_recall):
            for consent in (None, False, 1):
                with self.assertRaises(PermissionError):
                    call(confirmed=consent)
        self.permit.assert_not_called()
        self.preview.assert_not_called()
        self.archive.save.assert_not_called()
        self.archive.recall.assert_not_called()

    def test_stale_body_head_and_recipient_reject_before_archive(self):
        for key, value in (('body','changed'), ('head','1'*64), ('recipient_id','2'*64)):
            self.current = dict(self.expected, **{key:value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_retain()
        self.archive.save.assert_not_called()

    def test_nonboolean_authority_flags_and_unknown_fields_reject(self):
        for changes in ({'send_enabled':True}, {'send_enabled':0}, {'historical_only':1}, {'extra':False}):
            self.expected = dict(preview_fixture(), **changes)
            self.current = dict(self.expected)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_retain()
        self.archive.save.assert_not_called()

    def test_halt_before_preview(self):
        self.permit.side_effect = PermissionError('halted')
        with self.assertRaises(PermissionError):
            self.run_retain()
        self.preview.assert_not_called()
        self.archive.save.assert_not_called()

    def test_change_after_preview_denies_commit_and_latches(self):
        def changed(draft, recipient, body, **kw):
            self.current['head']='0'*64
            self.assertIs(kw['halt_check'](), True)
            self.current=dict(self.expected)
            self.assertIs(kw['halt_check'](), True)
            raise PermissionError('fixture guard denied')
        self.archive.save.side_effect=changed
        with self.assertRaises(PermissionError):
            self.run_retain()
        self.assertIsNone(self.stored)

    def test_halt_or_preview_failure_at_commit_latches(self):
        for failure in (PermissionError('stopped'), RuntimeError('unavailable')):
            self.current=dict(self.expected)
            def denied(draft, recipient, body, **kw):
                self.preview.side_effect=failure
                self.assertIs(kw['halt_check'](), True)
                self.preview.side_effect=lambda:dict(self.current)
                self.assertIs(kw['halt_check'](), True)
                raise PermissionError('fixture guard denied')
            self.archive.save.side_effect=denied
            with self.assertRaises(PermissionError):
                self.run_retain()
        self.assertIsNone(self.stored)

    def test_recall_missing_and_mismatched_retained_text(self):
        self.assertIsNone(self.run_recall())
        self.run_retain()
        self.stored.body='different historical content'
        with self.assertRaises(ValueError):
            self.run_recall()

    def test_recall_late_halt_does_not_return_text(self):
        self.run_retain()
        def late(*args, **kw):
            result=self.recall(*args, **kw)
            self.permit.side_effect=PermissionError('halted')
            return result
        self.archive.recall.side_effect=late
        with self.assertRaises(PermissionError):
            self.run_recall()

    def test_mutating_original_expected_during_operation_cannot_change_saved_bytes(self):
        initial=dict(self.expected)
        def mutate(draft, recipient, body, **kw):
            self.expected['body']='new mutable selection'
            self.current['body']='new mutable selection'
            self.assertIs(kw['halt_check'](), True)
            self.assertIn(initial['body'],body)
            raise PermissionError('fixture guard denied')
        self.archive.save.side_effect=mutate
        with self.assertRaises(PermissionError):
            self.run_retain()
        self.assertIsNone(self.stored)

import unittest
from unittest.mock import Mock
from datetime import datetime, timezone
from nexus_exchange.operator_workspace import OperatorWorkspace
from nexus_exchange.correspondence_workspace import CorrespondenceWorkspace
from nexus_exchange.operator_recipients import prepare_recipient, _FLAGS_EXTRA
from nexus_exchange.correspondence_thread import open_thread, append_event
from nexus_exchange.evidence import fingerprint
from tempfile import TemporaryDirectory
from pathlib import Path
from test_operator_workspace import PLAN, fields, draft

NOW=datetime(2026,11,24,12,tzinfo=timezone.utc)
REFERENCE='sha256:'+'a'*64+';bytes:12'

class NativeCorrespondenceTests(unittest.TestCase):
    def setUp(self):
        self.action=Mock()
        self.blocked=False
        self.rfq=draft()
        self.workspace=OperatorWorkspace(PLAN,action=self.action,blocked_check=lambda:self.blocked)
        self.controller=CorrespondenceWorkspace(self.workspace,self.rfq,fields())
        self.contact=self.controller.contact('quotes@example.org','https://example.org/contact',NOW.isoformat())
        self.candidate=prepare_recipient(self.rfq,self.contact,organization_name='Synthetic supplier',
                                         evidence_reference=REFERENCE,now=NOW,halted=False)
        self.record=dict(version=1,candidate=self.candidate,recorded_at=self.candidate['recipient']['observed_at'],
                         state='DECLARED_RECIPIENT_DRAFT_ONLY',historical_only=True,**dict.fromkeys(_FLAGS_EXTRA,False))

    def test_preview_and_confirmed_save_exact_scope(self):
        self.action.return_value=self.candidate
        self.assertEqual(self.controller.preview(self.contact,'selected'),self.candidate)
        self.action.assert_called_once_with('recipient_preview',PLAN,draft_id=self.rfq['draft_id'],
            supplier=self.controller.supplier,recipient=self.contact,evidence_path='selected')
        self.action.reset_mock()
        with self.assertRaises(PermissionError):
            self.controller.save(self.contact,'selected',self.candidate,confirmed=1)
        self.action.assert_not_called()
        self.action.return_value=self.record
        self.assertEqual(self.controller.save(self.contact,'selected',self.candidate,confirmed=True),self.record)
        self.assertEqual(self.action.call_args.kwargs['expected_recipient_id'],self.candidate['recipient_id'])

    def test_history_rejects_duplicate_wrong_scope_and_authority(self):
        history=dict(scope=self.candidate['scope'],rows=[self.record],truncated=False,
                     historical_only=True,**dict.fromkeys(_FLAGS_EXTRA,False))
        self.action.return_value=history
        self.assertEqual(self.controller.history(),history)
        for changed in (dict(rows=[self.record,self.record]),dict(scope={}),dict(send_enabled=True),
                        dict(rows=[dict(self.record,mailbox_control_verified=0)])):
            self.action.return_value=dict(history,**changed)
            with self.assertRaises(ValueError):
                self.controller.history()

    def test_recipient_history_review_is_exact_scope_and_read_only(self):
        from datetime import timedelta
        def record_for(**changes):
            contact=dict(self.contact,**changes)
            candidate=prepare_recipient(self.rfq,contact,organization_name=contact['organization_name'],
                evidence_reference=REFERENCE,now=NOW+timedelta(minutes=1),halted=False)
            return dict(self.record,candidate=candidate,recorded_at=candidate['recipient']['observed_at'])
        later=record_for(observed_at=(NOW+timedelta(minutes=1)).isoformat())
        changes=[record_for(email='sales@example.org'),
                 record_for(source_url='https://example.org/new-contact'),
                 record_for(organization_name='Other declared supplier')]
        rows=[later,*changes]
        history=dict(scope=self.candidate['scope'],rows=rows,truncated=True,
                     historical_only=True,**dict.fromkeys(_FLAGS_EXTRA,False))
        self.action.return_value=history
        result=self.controller.review_recipient_history(self.candidate)
        self.assertEqual(result['candidate_id'],self.candidate['recipient_id'])
        self.assertEqual(result['history_ids'],tuple(row['candidate']['recipient_id'] for row in rows))
        self.assertEqual(result['conflicting_ids'],tuple(row['candidate']['recipient_id'] for row in changes))
        self.assertIs(result['truncated'],True)
        self.action.assert_called_once_with('recipient_history',PLAN,draft_id=self.rfq['draft_id'],limit=100)
        self.action.return_value=dict(history,rows=[],truncated=False)
        self.assertEqual(self.controller.review_recipient_history(self.candidate),
            dict(candidate_id=self.candidate['recipient_id'],history_ids=(),conflicting_ids=(),truncated=False))

    def test_recipient_history_review_rejects_forgery_and_halt(self):
        self.action.return_value=dict(scope=self.candidate['scope'],rows=[self.record],truncated=False,
                     historical_only=True,**dict.fromkeys(_FLAGS_EXTRA,False))
        with self.assertRaises(ValueError):
            self.controller.review_recipient_history(dict(self.candidate,send_enabled=True))
        self.action.assert_not_called()
        self.action.return_value=dict(self.action.return_value,scope={})
        with self.assertRaises(ValueError):
            self.controller.review_recipient_history(self.candidate)
        self.blocked=True
        with self.assertRaises(PermissionError):
            self.controller.review_recipient_history(self.candidate)

    def test_thread_none_creation_confirmation_and_forgery(self):
        self.action.return_value=None
        self.assertIsNone(self.controller.thread(self.record))
        self.action.reset_mock()
        with self.assertRaises(PermissionError):
            self.controller.thread(self.record,create=True,confirmed=False)
        self.action.assert_not_called()
        thread=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        self.action.return_value=thread
        self.assertEqual(self.controller.thread(self.record,create=True,confirmed=True),thread)
        self.assertEqual(self.action.call_args.args[0],'thread_open')
        self.action.return_value=dict(thread,reply_authenticated=True)
        with self.assertRaises(ValueError):
            self.controller.thread(self.record)

    def test_halt_and_legacy_fail_closed(self):
        self.blocked=True
        with self.assertRaises(PermissionError):
            self.controller.history()
        self.action.assert_not_called()
        self.blocked=False
        with self.assertRaises(ValueError):
            CorrespondenceWorkspace(self.workspace,draft(pinned=False),fields())
        def halted(*args,**kwargs):
            self.blocked=True
            return self.candidate
        self.action.side_effect=halted
        with self.assertRaises(PermissionError):
            self.controller.preview(self.contact,'selected')

    def test_event_preview_and_exact_append(self):
        thread=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        with TemporaryDirectory() as temp:
            path=Path(temp)/'reply.txt'
            path.write_bytes(b'owned simulated reply')
            self.action.return_value=thread
            expected=self.controller.preview_event(self.record,'SIMULATED_REPLY',path)
            self.assertEqual(expected,dict(thread_id=thread['thread_id'],head=thread['head_sha256'],
                kind='SIMULATED_REPLY',evidence=fingerprint(path,halted=False)))
            updated=append_event(self.rfq,self.candidate,thread,kind=expected['kind'],
                evidence_reference=expected['evidence'],expected_head=expected['head'],
                now=NOW,confirmed=True,halted=False)
            self.action.side_effect=[thread,updated]
            self.assertEqual(self.controller.save_event(self.record,path,expected,confirmed=True),updated)
            self.action.assert_called_with('thread_append',PLAN,draft_id=self.rfq['draft_id'],
                recipient_id=self.candidate['recipient_id'],supplier=self.controller.supplier,
                kind=expected['kind'],evidence_path=path,expected_head=expected['head'],
                expected_evidence=expected['evidence'],confirmed=True)

    def test_event_confirmation_stale_and_invalid_kind(self):
        thread=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        expected=dict(thread_id=thread['thread_id'],head=thread['head_sha256'],
                      kind='SIMULATED_REPLY',evidence=REFERENCE)
        with self.assertRaises(PermissionError):
            self.controller.save_event(self.record,'unused',expected,confirmed=1)
        with self.assertRaises(ValueError):
            self.controller.preview_event(self.record,'SENT', 'unused')
        self.action.assert_not_called()
        self.action.return_value=thread
        with self.assertRaises(ValueError):
            self.controller.save_event(self.record,'unused',dict(expected,head='f'*64),confirmed=True)
        self.assertEqual(self.action.call_args.args[0],'thread_history')

    def test_event_response_forgery_and_replay(self):
        thread=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        expected=dict(thread_id=thread['thread_id'],head=thread['head_sha256'],
                      kind='SIMULATED_REPLY',evidence=REFERENCE)
        wrong=append_event(self.rfq,self.candidate,thread,kind='LOCAL_FOLLOWUP_DRAFT',
            evidence_reference=REFERENCE,expected_head=expected['head'],now=NOW,confirmed=True,halted=False)
        self.action.side_effect=[thread,wrong]
        with self.assertRaises(ValueError):
            self.controller.save_event(self.record,'unused',expected,confirmed=True)
        self.action.side_effect=[wrong]
        with self.assertRaises(ValueError):
            self.controller.save_event(self.record,'unused',dict(expected,head=wrong['head_sha256']),confirmed=True)
        self.assertEqual(self.action.call_args.args[0],'thread_history')

    def _reply_thread(self):
        thread=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        return append_event(self.rfq,self.candidate,thread,kind='SIMULATED_REPLY',
            evidence_reference=REFERENCE,expected_head=thread['head_sha256'],
            now=NOW,confirmed=True,halted=False)

    def test_followup_is_read_only_exact_and_nonbinding(self):
        thread=self._reply_thread()
        self.action.return_value=thread
        preview=self.controller.preview_followup(self.record)
        self.assertEqual(preview,self.controller.preview_followup(self.record))
        self.assertEqual(preview['head'],thread['head_sha256'])
        self.assertEqual(preview['thread_id'],thread['thread_id'])
        self.assertEqual(preview['recipient_id'],self.candidate['recipient_id'])
        self.assertEqual(preview['reply_event_sha256'],thread['events'][-1]['event_sha256'])
        self.assertEqual(preview['evidence_reference'],REFERENCE)
        self.assertTrue(preview['historical_only'])
        self.assertTrue(all(preview[k] is False for k in _FLAGS_EXTRA))
        self.assertIn('DO NOT SEND',preview['body'])
        self.assertIn('its content was not read',preview['body'])
        self.assertIn(self.rfq['draft_id'],preview['body'])
        self.assertTrue(all(call.args[0]=='thread_history' for call in self.action.call_args_list))

    def test_followup_requires_simulated_reply(self):
        empty=open_thread(self.rfq,self.candidate,now=NOW,confirmed=True,halted=False)
        declaration=append_event(self.rfq,self.candidate,empty,kind='LOCAL_EVIDENCE_DECLARATION',
            evidence_reference=REFERENCE,expected_head=empty['head_sha256'],
            now=NOW,confirmed=True,halted=False)
        for thread in (None,empty,declaration):
            self.action.return_value=thread
            with self.assertRaises(ValueError):
                self.controller.preview_followup(self.record)

    def test_followup_uses_latest_reply_and_blocks_already_recorded(self):
        thread=self._reply_thread()
        completed=append_event(self.rfq,self.candidate,thread,kind='LOCAL_FOLLOWUP_DRAFT',
            evidence_reference='sha256:'+'b'*64+';bytes:12',expected_head=thread['head_sha256'],
            now=NOW,confirmed=True,halted=False)
        self.action.return_value=completed
        with self.assertRaises(ValueError):
            self.controller.preview_followup(self.record)
        latest=append_event(self.rfq,self.candidate,completed,kind='SIMULATED_REPLY',
            evidence_reference='sha256:'+'c'*64+';bytes:12',expected_head=completed['head_sha256'],
            now=NOW,confirmed=True,halted=False)
        self.action.return_value=latest
        preview=self.controller.preview_followup(self.record)
        self.assertEqual(preview['reply_event_sha256'],latest['events'][-1]['event_sha256'])
        self.assertEqual(preview['head'],latest['head_sha256'])

    def test_followup_halt_and_forged_history_fail_closed(self):
        self.blocked=True
        with self.assertRaises(PermissionError):
            self.controller.preview_followup(self.record)
        self.action.assert_not_called()
        self.blocked=False
        self.action.return_value=dict(self._reply_thread(),reply_authenticated=True)
        with self.assertRaises(ValueError):
            self.controller.preview_followup(self.record)
        def halt(*args,**kwargs):
            self.blocked=True
            return self._reply_thread()
        self.action.side_effect=halt
        with self.assertRaises(PermissionError):
            self.controller.preview_followup(self.record)

    def test_followup_protected_retention_exact_scope_and_no_thread_mutation(self):
        from unittest.mock import patch
        from nexus_exchange import account_vault
        from nexus_exchange.diplomat_archive import DraftArchive
        thread=self._reply_thread()
        self.action.return_value=thread
        preview=self.controller.preview_followup(self.record)

        def fixture_crypt(data, encrypt):
            return b'fixture:'+data[::-1] if encrypt else data[8:][::-1]

        with TemporaryDirectory() as temp, patch.object(account_vault,'_crypt',side_effect=fixture_crypt):
            archive=DraftArchive(temp)
            with self.assertRaises(PermissionError):
                self.controller.retain_followup(self.record,archive,preview,now=NOW,confirmed=1)
            self.assertFalse(archive.path.exists())
            self.controller.retain_followup(self.record,archive,preview,now=NOW,confirmed=True)
            original=archive.path.read_bytes()
            retained=self.controller.recall_followup(self.record,archive,preview,now=NOW,confirmed=True)
            self.assertEqual(retained.draft_id,preview['draft_id'])
            self.assertEqual(retained.recipient_id,preview['recipient_id'])
            self.assertIn(preview['body'],retained.body)
            self.assertIn(preview['head'],retained.body)
            self.assertIn(preview['reply_event_sha256'],retained.body)
            self.assertFalse(retained.external_authority)
            self.assertFalse(retained.delivery_verified)
            with self.assertRaises(ValueError):
                self.controller.retain_followup(self.record,archive,preview,now=NOW,confirmed=True)
            completed=append_event(self.rfq,self.candidate,thread,kind='LOCAL_FOLLOWUP_DRAFT',
                evidence_reference='sha256:'+'b'*64+';bytes:12',expected_head=thread['head_sha256'],
                now=NOW,confirmed=True,halted=False)
            latest=append_event(self.rfq,self.candidate,completed,kind='SIMULATED_REPLY',
                evidence_reference='sha256:'+'c'*64+';bytes:12',expected_head=completed['head_sha256'],
                now=NOW,confirmed=True,halted=False)
            self.action.return_value=latest
            with self.assertRaises(ValueError):
                self.controller.recall_followup(self.record,archive,preview,now=NOW,confirmed=True)
            new_preview=self.controller.preview_followup(self.record)
            with self.assertRaises(ValueError):
                self.controller.recall_followup(self.record,archive,new_preview,now=NOW,confirmed=True)
            self.assertEqual(archive.path.read_bytes(),original)
            self.assertTrue(all(call.args[0]=='thread_history' for call in self.action.call_args_list))

    def test_followup_export_is_exact_and_registration_separate(self):
        thread=self._reply_thread()
        self.action.return_value=thread
        preview=self.controller.preview_followup(self.record)
        with TemporaryDirectory() as temp:
            path=Path(temp).resolve()/'followup.txt'
            event=self.controller.export_followup(self.record,path,preview,confirmed=True)
            self.assertEqual(event['head'],preview['head'])
            self.assertEqual(event['kind'],'LOCAL_FOLLOWUP_DRAFT')
            self.assertEqual(event['evidence'],fingerprint(path,halted=False))
            self.assertIn(preview['reply_event_sha256'],path.read_text(encoding='utf-8'))
            self.assertTrue(all(call.args[0]=='thread_history' for call in self.action.call_args_list))
            with self.assertRaises(FileExistsError):
                self.controller.export_followup(self.record,path,preview,confirmed=True)

    def test_followup_export_requires_confirmation_and_current_preview(self):
        thread=self._reply_thread()
        self.action.return_value=thread
        preview=self.controller.preview_followup(self.record)
        with TemporaryDirectory() as temp:
            path=Path(temp).resolve()/'followup.txt'
            with self.assertRaises(PermissionError):
                self.controller.export_followup(self.record,path,preview,confirmed=1)
            with self.assertRaises(ValueError):
                self.controller.export_followup(self.record,path,dict(preview,body='altered'),confirmed=True)
            self.assertFalse(path.exists())
            self.blocked=True
            with self.assertRaises(PermissionError):
                self.controller.export_followup(self.record,path,preview,confirmed=True)
            self.assertFalse(path.exists())

import copy
import hashlib
import json
import unittest

from nexus_exchange.corporate_history_discovery import discover_history


def fixture():
    supplier = dict(scheme='REGISTRY', identifier='S-1')
    key = hashlib.sha256(json.dumps(['REGISTRY', 'S-1'], separators=(',', ':')).encode()).hexdigest()
    inquiry = dict(plan_id='a'*64, profile_revision='b'*64, supplier_key=key,
                   context_sha256='c'*64, preview_sha256='d'*64)
    draft = dict(draft_id='e'*64, request=dict(plan_id='a'*64, profile_revision='b'*64,
        observation_sha256='f'*64, supplier=supplier, supplier_profile_sha256='1'*64))
    recipient = dict(recipient_id='2'*64, scope=dict(plan_id='a'*64, draft_id='e'*64,
        supplier=supplier, supplier_profile_sha256='1'*64), recipient={'organization_name':'Synthetic supplier', 'email':'quotes@example.test'})
    thread = dict(thread_id='3'*64, head_sha256='3'*64, draft_id='e'*64, recipient_id='2'*64,
                  created_at='2026-12-02T00:00:00.000000+00:00', events=[])
    root = hashlib.sha256(json.dumps(dict(format='nexus-correspondence-thread-v1',
        draft_id=thread['draft_id'], recipient_id=thread['recipient_id'], created_at=thread['created_at']),
        sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
    thread.update(thread_id=root, head_sha256=root)
    return dict(inquiry=inquiry, observation_sha256='f'*64, supplier_profile_sha256='1'*64,
                supplier_name='Synthetic supplier', review_scope_sha256='5'*64), draft, recipient, thread


class FakeHistory:
    def __init__(self, draft, recipient, thread):
        self.drafts = [dict(draft=draft)]
        self.recipients = [dict(candidate=recipient)]
        self.thread = thread
        self.truncated = False
        self.calls = []

    def history_list(self, plan_id, *, limit):
        return dict(rows=self.drafts[:limit], truncated=self.truncated or len(self.drafts)>limit)

    def recipient_history(self, plan_id, draft_id, *, limit):
        self.calls.append(('recipient', draft_id))
        return dict(rows=self.recipients[:limit], truncated=len(self.recipients)>limit)

    def thread_history(self, plan_id, draft_id, recipient_id):
        self.calls.append(('thread', draft_id, recipient_id))
        return self.thread


class CorporateHistoryDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.args, self.draft, self.recipient, self.thread = fixture()
        self.adapter = FakeHistory(self.draft, self.recipient, self.thread)

    def test_exact_held_link_without_contact_data(self):
        result = discover_history(self.adapter, **self.args)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['thread_id'], self.thread['thread_id'])
        self.assertEqual(result[0]['review_scope_sha256'], '5'*64)
        self.assertIs(result[0]['send_enabled'], False)
        self.assertIs(result[0]['recipient_verified'], False)
        self.assertNotIn('quotes@example.test', json.dumps(result))
        self.assertEqual(result, discover_history(self.adapter, **self.args))

    def test_excludes_other_scope_and_legacy_without_recipient_reads(self):
        for field in ('profile_revision', 'observation_sha256', 'supplier_profile_sha256', 'supplier'):
            other = copy.deepcopy(self.draft)
            other['request'][field] = '9'*64 if field != 'supplier' else dict(scheme='REGISTRY',identifier='S-2')
            self.adapter.drafts = [dict(draft=other)]
            self.assertEqual(discover_history(self.adapter, **self.args), ())
        del self.draft['request']['supplier_profile_sha256']
        self.adapter.drafts = [dict(draft=self.draft)]
        self.assertEqual(discover_history(self.adapter, **self.args), ())
        self.assertEqual(self.adapter.calls, [])

    def test_missing_thread_and_empty_history(self):
        self.adapter.thread = None
        self.assertEqual(discover_history(self.adapter, **self.args), ())
        self.adapter.drafts = []
        self.assertEqual(discover_history(self.adapter, **self.args), ())

    def test_truncation_rejects_before_thread_reads(self):
        self.adapter.truncated = True
        with self.assertRaises(ValueError):
            discover_history(self.adapter, **self.args)
        self.adapter.truncated = False
        self.adapter.recipients *= 101
        with self.assertRaises(ValueError):
            discover_history(self.adapter, **self.args)
        self.assertFalse(any(call[0]=='thread' for call in self.adapter.calls))

    def test_duplicate_and_wrong_thread_rejected(self):
        self.adapter.recipients *= 2
        with self.assertRaises(ValueError):
            discover_history(self.adapter, **self.args)
        self.adapter.recipients = [dict(candidate=self.recipient)]
        self.thread['recipient_id'] = '9'*64
        with self.assertRaises(ValueError):
            discover_history(self.adapter, **self.args)

    def test_malformed_pins_reject_even_empty_history(self):
        self.adapter.drafts = []
        with self.assertRaises(ValueError):
            discover_history(self.adapter, **dict(self.args, observation_sha256='x'))

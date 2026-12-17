import copy
import hashlib
import json
import unittest

from nexus_exchange.corporate_correspondence_link import link_history


def fixture():
    supplier = {'scheme': 'REGISTRY', 'identifier': 'S-1'}
    key = hashlib.sha256(json.dumps(['REGISTRY', 'S-1'], separators=(',', ':')).encode()).hexdigest()
    inquiry = dict(plan_id='a'*64, profile_revision='b'*64, supplier_key=key,
                   context_sha256='c'*64, preview_sha256='d'*64)
    draft = dict(draft_id='e'*64, request=dict(plan_id='a'*64, profile_revision='b'*64,
        observation_sha256='f'*64, supplier=supplier, supplier_profile_sha256='1'*64))
    recipient = dict(recipient_id='2'*64, scope=dict(plan_id='a'*64, draft_id='e'*64,
        supplier=supplier, supplier_profile_sha256='1'*64), recipient={'organization_name':'Synthetic supplier'})
    thread = dict(thread_id='3'*64, head_sha256='3'*64, draft_id='e'*64, recipient_id='2'*64,
                  created_at='2026-12-02T00:00:00.000000+00:00', events=[])
    root = hashlib.sha256(json.dumps(dict(format='nexus-correspondence-thread-v1',
        draft_id=thread['draft_id'], recipient_id=thread['recipient_id'], created_at=thread['created_at']),
        sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
    thread.update(thread_id=root, head_sha256=root)
    return dict(inquiry=inquiry, observation_sha256='f'*64, supplier_profile_sha256='1'*64,
                supplier_name='Synthetic supplier', draft_id='e'*64, recipient_id='2'*64,
                review_scope_sha256='5'*64,
                snapshot=dict(draft=draft, recipient=recipient, thread=thread))


class CorrespondenceLinkTests(unittest.TestCase):
    def test_exact_link_is_deterministic_and_held(self):
        args = fixture()
        result = link_history(**args)
        self.assertEqual(result, link_history(**copy.deepcopy(args)))
        self.assertEqual(result['thread_head_sha256'], args['snapshot']['thread']['thread_id'])
        self.assertEqual(result['review_scope_sha256'], '5'*64)
        self.assertTrue(result['historical_only'])
        for flag in ('external_authority', 'send_enabled', 'recipient_verified',
                     'delivery_verified', 'reply_authenticated', 'inquiry_saved_as_rfq',
                     'independently_verified', 'execution_eligible', 'current_decision'):
            self.assertIs(result[flag], False)
        self.assertNotIn('Synthetic supplier', json.dumps(result))
        self.assertNotIn('recipient', result)

    def test_cross_scope_mismatch(self):
        for field in ('plan_id', 'profile_revision', 'observation_sha256', 'supplier_profile_sha256'):
            args = fixture()
            args['snapshot']['draft']['request'][field] = '9'*64
            with self.subTest(field=field), self.assertRaises(ValueError):
                link_history(**args)
        args = fixture()
        args['snapshot']['draft']['request']['supplier'] = {'scheme':'REGISTRY', 'identifier':'S-2'}
        with self.assertRaises(ValueError):
            link_history(**args)

    def test_recipient_and_thread_scope_mismatch(self):
        for row, field in (('recipient', 'recipient_id'), ('thread', 'draft_id'), ('thread', 'recipient_id')):
            args = fixture()
            args['snapshot'][row][field] = '9'*64
            with self.subTest(row=row, field=field), self.assertRaises(ValueError):
                link_history(**args)
        args = fixture()
        args['snapshot']['recipient']['recipient']['organization_name'] = 'Other'
        with self.assertRaises(ValueError):
            link_history(**args)
        args = fixture()
        args['snapshot']['recipient']['scope']['supplier_profile_sha256'] = '9'*64
        with self.assertRaises(ValueError):
            link_history(**args)

    def test_reject_rehashed_wrong_thread_root(self):
        args = fixture()
        args['snapshot']['thread'].update(thread_id='9'*64, head_sha256='9'*64)
        with self.assertRaises(ValueError):
            link_history(**args)

    def test_missing_thread_and_malformed_pin(self):
        for value in (None, {}, {'thread_id': 'x'}):
            args = fixture()
            args['snapshot']['thread'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                link_history(**args)
        args = fixture()
        args['recipient_id'] = True
        with self.assertRaises(ValueError):
            link_history(**args)

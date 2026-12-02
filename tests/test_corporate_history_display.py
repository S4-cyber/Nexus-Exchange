import hashlib
import json
import unittest

from nexus_exchange.corporate_history_display import history_choices, validate_history_link, same_history_selection

PLAN, SUPPLIER = 'a'*64, 'b'*64

def link(**changes):
    row = dict(format='nexus-corporate-correspondence-link-v1', plan_id=PLAN,
        supplier_key=SUPPLIER, profile_revision='c'*64, observation_sha256='d'*64,
        supplier_profile_sha256='e'*64, review_scope_sha256='7'*64, context_sha256='f'*64, preview_sha256='1'*64,
        draft_id='2'*64, recipient_id='3'*64, thread_id='4'*64, thread_head_sha256='5'*64,
        historical_only=True, draft_only=True, external_authority=False, send_enabled=False,
        recipient_verified=False, delivery_verified=False, reply_authenticated=False,
        inquiry_saved_as_rfq=False, independently_verified=False, execution_eligible=False,
        current_decision=False)
    row.update(changes)
    row['linkage_sha256'] = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=True,
        separators=(',', ':')).encode('ascii')).hexdigest()
    return row

class HistoryDisplayTests(unittest.TestCase):
    def test_empty_and_explicit_choices(self):
        self.assertEqual(history_choices((), plan_id=PLAN, supplier_key=SUPPLIER), ((), ()))
        rows, labels = history_choices((link(), link(recipient_id='6'*64, thread_id='7'*64)),
                                      plan_id=PLAN, supplier_key=SUPPLIER)
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(labels[0], labels[1])
        self.assertIn('unverified', labels[0])
        self.assertNotIn(PLAN, labels[0])

    def test_tampering_and_extra_fields(self):
        for row in (link(send_enabled=True), link(send_enabled=0), link(mailbox='private@example.org'),
                    link(plan_id='0'*64), link(supplier_key='0'*64), link(thread_id='invalid'),
                    dict(link(), linkage_sha256='0'*64)):
            with self.assertRaises(ValueError):
                validate_history_link(row, plan_id=PLAN, supplier_key=SUPPLIER)

    def test_ambiguous_or_incomplete_candidates(self):
        for rows in ([link()], (link(), link()), (link(),)*101,
                     (link(), link(recipient_id='6'*64)),
                     (link(), link(recipient_id='6'*64, thread_id='7'*64, profile_revision='0'*64))):
            with self.assertRaises(ValueError):
                history_choices(rows, plan_id=PLAN, supplier_key=SUPPLIER)

    def test_revalidation_can_detect_thread_drift(self):
        original = validate_history_link(link(), plan_id=PLAN, supplier_key=SUPPLIER)
        current = validate_history_link(link(thread_head_sha256='9'*64), plan_id=PLAN, supplier_key=SUPPLIER)
        self.assertNotEqual(original, current)

    def test_clock_only_digest_change_is_not_thread_drift(self):
        original = link()
        current = link(context_sha256='9'*64, preview_sha256='8'*64)
        self.assertTrue(same_history_selection(original, current, plan_id=PLAN, supplier_key=SUPPLIER))
        for changed in (link(thread_head_sha256='9'*64), link(review_scope_sha256='0'*64)):
            self.assertFalse(same_history_selection(original, changed, plan_id=PLAN, supplier_key=SUPPLIER))

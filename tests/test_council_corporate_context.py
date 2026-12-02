from dataclasses import replace
from datetime import timedelta
import unittest
from unittest.mock import Mock

from nexus_exchange.atlas_candidate_attachment import bind_candidate_attachment
from nexus_exchange.cf_compiled_scope import CfCompiledScope
from nexus_exchange.context_packet import build_packet
from nexus_exchange.council_corporate_context import build_council_corporate_context
from nexus_exchange.local_advisory import _digest
from test_atlas_candidate_attachment import QUALIFICATION, DIGEST, SUPPLIER, REPORT, RESULT, EVIDENCE
from test_context_packet import NOW, PLAN, snapshot, rehash


class CorporateContextTests(unittest.TestCase):
    def setUp(self):
        self.snap = snapshot(held=True)
        self.snap['context']['source'] = 'uk_contracts'
        rehash(self.snap)
        self.attachment = bind_candidate_attachment(qualification=QUALIFICATION,
            declaration_sha256=DIGEST, supplier_key=SUPPLIER, report=REPORT, correlation=RESULT)
        self.link = CfCompiledScope(self.snap['context']['lead_key'],
            self.snap['context']['observation_sha256'], REPORT.opportunity_key,
            REPORT.observation_sha256, REPORT.manifest_sha256, EVIDENCE.release_key,
            ('CROSS_STORE_LINK_NOT_SCORING_EVIDENCE', 'OWNER_APPROVAL_REQUIRED'))
        self.args = dict(confirmed=True, inspect=Mock(return_value=self.snap),
            review_attachment=Mock(return_value=self.attachment),
            review_link=Mock(return_value=self.link), permit=Mock(), clock=lambda: NOW)

    def build(self, **changes):
        return build_council_corporate_context(PLAN, **dict(self.args, **changes))

    def test_exact_local_context_preserves_scoring_and_holds(self):
        result = self.build()
        self.assertEqual(result['council'], build_packet(self.snap, 'evidence', halted=False))
        self.assertEqual(result['corporate']['corporate_holds'], list(RESULT.holds))
        self.assertEqual(result['corporate']['linkage_holds'], list(self.link.holds))
        self.assertEqual(result['corporate']['response_sha256'], REPORT.response_sha256)
        self.assertEqual(result['context_sha256'], _digest({k:v for k,v in result.items() if k != 'context_sha256'}))
        for flag in ('history_used_for_scoring','current_decision','independently_verified',
                     'external_authority','dispatch_enabled','execution_eligible','release_eligible'):
            self.assertIs(result[flag], False)
        self.assertEqual(self.args['review_attachment'].call_count, 2)
        self.assertEqual(self.args['review_link'].call_count, 2)

    def test_declined_or_halted_does_not_inspect(self):
        for value in (False, 1, None):
            with self.assertRaises(PermissionError):
                self.build(confirmed=value)
        with self.assertRaises(PermissionError):
            self.build(permit=Mock(side_effect=PermissionError('halt')))
        self.args['inspect'].assert_not_called()
        self.args['review_link'].assert_not_called()
        self.args['review_attachment'].assert_not_called()

    def test_mismatched_archive_or_scout_scope(self):
        for key in ('scout_key','scout_sha256','compiled_key','compiled_sha256','manifest_sha256','release_key'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.build(review_link=lambda: replace(self.link, **{key:'9'*64}))

    def test_drift_in_either_local_review_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'changed during review'):
            self.build(review_attachment=Mock(side_effect=[self.attachment,
                replace(self.attachment, declaration_sha256='9'*64)]))
        with self.assertRaisesRegex(ValueError, 'changed during review'):
            self.build(review_link=Mock(side_effect=[self.link,
                replace(self.link, holds=('CROSS_STORE_LINK_NOT_SCORING_EVIDENCE','EXTRA_HOLD'))]))

    def test_scope_changes_and_expired_inspection(self):
        changed = snapshot(held=True)
        changed['context']['source'] = 'uk_contracts'
        changed['scenario_sha256'] = '9'*64
        rehash(changed)
        with self.assertRaises(ValueError):
            self.build(inspect=Mock(side_effect=[self.snap, changed]))
        with self.assertRaises(ValueError):
            self.build(clock=lambda: NOW+timedelta(days=1))

    def test_authority_and_noncanonical_flags_rejected(self):
        for value in (True, 0):
            altered = replace(self.link)
            object.__setattr__(altered, 'external_authority', value)
            with self.assertRaises(ValueError):
                self.build(review_link=lambda: altered)

    def test_final_inspection_rejects_late_saved_plan_change(self):
        changed = snapshot(held=True)
        changed['context']['source'] = 'uk_contracts'
        changed['scenario_sha256'] = '9'*64
        rehash(changed)
        inspect = Mock(side_effect=[self.snap, self.snap, changed])
        with self.assertRaises(ValueError):
            self.build(inspect=inspect)
        self.assertEqual(inspect.call_count, 3)
        self.assertEqual(self.args['review_attachment'].call_count, 2)

    def later_snapshot(self):
        later = snapshot(held=True)
        later['context']['source'] = 'uk_contracts'
        later['evaluated_at'] = (NOW+timedelta(microseconds=500)).isoformat(timespec='microseconds')
        later['modeled_collection_wait_us'] = 500
        later['schedule_sha256'] = '8'*64
        return rehash(later)

    def test_final_inspection_rejects_backward_clock(self):
        inspect = Mock(side_effect=[self.snap, self.later_snapshot(), self.snap])
        with self.assertRaises(ValueError):
            self.build(inspect=inspect, clock=lambda: NOW+timedelta(seconds=1))
        self.assertEqual(inspect.call_count, 3)

    def test_final_inspection_packet_uses_latest_scope(self):
        later = self.later_snapshot()
        inspect = Mock(side_effect=[self.snap, self.snap, later])
        result = self.build(inspect=inspect, clock=lambda: NOW+timedelta(seconds=1))
        self.assertEqual(result['council'], build_packet(later, 'evidence', halted=False))
        self.assertEqual(inspect.call_count, 3)
        self.assertEqual(self.args['review_link'].call_count, 2)
        self.assertFalse(result['external_authority'])

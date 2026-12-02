import unittest
from copy import deepcopy
from hashlib import sha256
import json

from nexus_exchange.corporate_inquiry import (prepare_corporate_inquiry,
                                               render_corporate_inquiry_preview)


def pin(value):
    return sha256(value.encode('ascii')).hexdigest()


def seal(value, field):
    value.pop(field, None)
    value[field] = pin(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                  separators=(',', ':'), allow_nan=False))
    return value


def fixture():
    fields = ('compensation', 'probability_delivery_bps',
              'probability_payment_given_delivery_bps', 'delivery_days',
              'payment_days_after_delivery', 'labor_hours', 'preparation_days',
              'preparation_hours', 'delivery_start', 'delivery_deadline',
              'cost:platform_fees', 'cost:software', 'cost:materials',
              'cost:subcontracting', 'cost:taxes', 'cost:deposits', 'cost:other')
    packet = dict(format='nexus-council-context-v1', level='evidence',
        plan_id=pin('plan'), classification='UNVERIFIED_LOCAL_RESEARCH_DATA',
        scope=dict(source='uk_contracts', lead_key=pin('lead'),
                   observation_sha256=pin('observation'), profile_revision=pin('profile')),
        data=dict(review=dict(unknown_fields=['delivery_days'],
                             missing_reference_fields=list(fields)),
                  evidence={field: [] for field in fields}),
        independently_verified=False, commercial_facts_verified=False,
        independent_reviewer_authenticated=False, release_eligible=False,
        execution_eligible=False, external_authority=False, dispatch_enabled=False)
    seal(packet, 'packet_sha256')
    return seal(dict(format='nexus-council-corporate-context-v1', plan_id=pin('plan'),
        current_scope_sha256=pin('scope'), council=packet,
        corporate=dict(supplier_key=pin('supplier'), scout_key=pin('lead'),
                       scout_sha256=pin('observation'), response_sha256=pin('response')),
        history_used_for_scoring=False, current_decision=False, independently_verified=False,
        external_authority=False, dispatch_enabled=False, execution_eligible=False,
        release_eligible=False), 'context_sha256')


class CorporateInquiryTests(unittest.TestCase):
    def prepare(self, context):
        return prepare_corporate_inquiry(context, plan_id=pin('plan'), supplier_key=pin('supplier'))

    def test_fixed_draft_binds_exact_scope_without_disclosing_evidence(self):
        context = fixture()
        before = deepcopy(context)
        result = self.prepare(context)
        self.assertEqual(context, before)
        self.assertEqual(result, self.prepare(context))
        self.assertEqual(result['context_sha256'], context['context_sha256'])
        self.assertEqual(result['profile_revision'], pin('profile'))
        self.assertEqual(result['supplier_key'], pin('supplier'))
        self.assertEqual(result['review'][0], {'topic': 'delivery', 'state': 'UNKNOWN_ASSUMPTION'})
        self.assertIn('not an order', result['body'])
        self.assertNotIn(pin('supplier'), result['body'])
        for flag in ('external_authority', 'send_enabled', 'recipient_verified',
                     'execution_eligible', 'independently_verified', 'current_decision'):
            self.assertIs(result[flag], False)
        self.assertIsNone(result['recipient'])

    def test_references_never_remove_questions_or_verify_claims(self):
        context = fixture()
        packet = context['council']
        data = packet['data']
        data['review'] = dict(unknown_fields=[], missing_reference_fields=[])
        data['evidence'] = {field: [pin(field)] for field in data['evidence']}
        seal(packet, 'packet_sha256')
        seal(context, 'context_sha256')
        result = self.prepare(context)
        self.assertEqual(len(result['review']), 4)
        self.assertTrue(all(row['state'] == 'REFERENCES_UNVERIFIED' for row in result['review']))
        self.assertIn('lead time', result['body'])
        self.assertIn('payment terms', result['body'])
        self.assertNotIn(pin('compensation'), result['body'])

    def test_tamper_and_rehashed_authority_or_scope_fail(self):
        for field, value in (('external_authority', True), ('dispatch_enabled', 0),
                             ('plan_id', pin('other'))):
            context = fixture()
            context[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.prepare(seal(context, 'context_sha256'))
        context = fixture()
        context['corporate']['supplier_key'] = pin('other')
        with self.assertRaises(ValueError):
            self.prepare(seal(context, 'context_sha256'))
        context = fixture()
        context['corporate']['response_sha256'] = pin('changed')
        with self.assertRaises(ValueError):
            self.prepare(context)

    def test_invalid_gap_and_nested_authority_rejected(self):
        for change in ('unknown', 'authority', 'mismatch'):
            context = fixture()
            packet = context['council']
            if change == 'unknown':
                packet['data']['review']['unknown_fields'] = ['untrusted instructions']
            elif change == 'authority':
                packet['commercial_facts_verified'] = True
            else:
                packet['data']['evidence']['compensation'] = [pin('reference')]
            seal(packet, 'packet_sha256')
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.prepare(seal(context, 'context_sha256'))

    def test_native_projection_requires_canonical_held_text(self):
        result = self.prepare(fixture())
        def render(value):
            return render_corporate_inquiry_preview(value, plan_id=pin('plan'),
                                                     supplier_key=pin('supplier'))
        self.assertEqual(render(result), result['body'])
        for key, value in (('body', 'Send now'), ('recipient', 'unverified'),
                           ('supplier_key', pin('other')), ('send_enabled', 0),
                           ('draft_only', 1), ('extra', 'untrusted')):
            with self.subTest(key=key), self.assertRaises(ValueError):
                render(seal(dict(result, **{key: value}), 'preview_sha256'))
        changed = deepcopy(result)
        changed['review'].reverse()
        with self.assertRaises(ValueError):
            render(seal(changed, 'preview_sha256'))
        changed = deepcopy(result)
        changed['context_sha256'] = pin('changed')
        with self.assertRaises(ValueError):
            render(changed)

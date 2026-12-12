"""Owned fixtures for the handoff's strict, non-executable schema boundary."""
import unittest

from nexus_exchange.agent_handoff import (AgentHandoff, handoff_sha256,
    parse_handoff, review_handoff, NextStep)


def proposal():
    return dict(task_id='TASK.schema', from_role='Scout', to_role='Council',
        objective='Review fixture', acceptance_criteria=['identity'],
        source_references=['fixture:1'], constraints=['offline only'], attempt=1)


class HandoffSchemaKeyTests(unittest.TestCase):
    def test_string_subclass_key_cannot_substitute_schema_member(self):
        class Alias(str):
            pass
        raw = proposal()
        raw[Alias('task_id')] = raw.pop('task_id')
        with self.assertRaisesRegex(ValueError, 'schema'):
            parse_handoff(raw)

    def test_object_key_rejected_without_hash_or_equality_callbacks(self):
        calls = []
        class Alias:
            def __hash__(self):
                calls.append('hash')
                return hash('task_id')

            def __eq__(self, other):
                calls.append('equality')
                return other == 'task_id'

        raw = proposal()
        raw[Alias()] = raw.pop('task_id')
        calls.clear()
        with self.assertRaisesRegex(ValueError, 'schema'):
            parse_handoff(raw)
        self.assertEqual(calls, [])

    def test_wrong_size_rejected_without_hash_or_equality_callbacks(self):
        calls = []
        class Alias:
            def __hash__(self):
                calls.append('hash')
                return hash('unknown')
        raw = proposal()
        raw[Alias()] = 'extra'
        calls.clear()
        with self.assertRaisesRegex(ValueError, 'schema'):
            parse_handoff(raw)
        self.assertEqual(calls, [])

    def test_uninitialized_handoff_rejected_as_invalid_input(self):
        malformed = object.__new__(AgentHandoff)
        with self.assertRaisesRegex(ValueError, 'invalid handoff'):
            handoff_sha256(malformed)
        with self.assertRaisesRegex(ValueError, 'invalid handoff'):
            review_handoff(malformed, verdict='PASS', evidence=['fixture'])

    def test_valid_schema_order_and_review_are_unchanged(self):
        raw = proposal()
        handoff = parse_handoff(raw)
        reordered = parse_handoff(dict(reversed(list(raw.items()))))
        self.assertEqual(handoff, reordered)
        self.assertEqual(handoff_sha256(handoff), handoff_sha256(reordered))
        self.assertEqual(review_handoff(handoff, verdict='PASS', evidence=['fixture']),
                         NextStep.ADVANCE)
        self.assertEqual(review_handoff(parse_handoff(raw | {'attempt': 3}),
                         verdict='FAIL', evidence=[]), NextStep.ESCALATE)

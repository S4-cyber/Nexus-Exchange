"""Synthetic presentation and native widget tests; no storage or external actions."""
import hashlib
import json
import unittest
from tk_case import NativeTkCase
from unittest.mock import Mock
import tkinter as tk
from tkinter import ttk

from nexus_exchange.award_revision_panel import install, revision_text, UNAVAILABLE

PLAN = 'a' * 64
AWARD = 'CONT_AWD_FIXTURE'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True).encode('ascii')).hexdigest()


def context():
    comparison = dict(award_id=AWARD, previous_batch_sha256='b'*64,
                      latest_batch_sha256='c'*64, previous_retrieved_at='2026-12-05T00:00:00+00:00',
                      latest_retrieved_at='2026-12-06T00:00:00+00:00',
                      previous_coverage='page_cap_reached', latest_coverage='pagination_terminated',
                      only_previous=1, only_latest=2, revised=1, unchanged=2,
                      obligation_increased=0, obligation_decreased=1, obligation_unknown_transition=0,
                      snapshot_verified=False, external_authority=False, execution_eligible=False)
    value = dict(format='nexus-council-award-revision-context-v1', plan_id=PLAN,
                 original_snapshot_sha256='d'*64, current_snapshot_sha256='e'*64,
                 current_scope_sha256='f'*64, history_sha256='1'*64, comparison=comparison,
                 historical_only=True, current_status='NOT_REVALIDATED', history_used_for_scoring=False,
                 current_decision=False, independently_verified=False, external_authority=False,
                 dispatch_enabled=False, execution_eligible=False, release_eligible=False)
    return dict(value, context_sha256=digest(value))


def rehash(value):
    value['context_sha256'] = digest({k:v for k,v in value.items() if k != 'context_sha256'})
    return value


class ProjectionTests(unittest.TestCase):
    def test_valid_reference_only(self):
        result = revision_text(context(), PLAN, AWARD)
        self.assertIn('HISTORICAL ONLY', result)
        self.assertIn('1 decreased', result)
        self.assertIn('page_cap_reached', result)
        self.assertIn('not proof', result)
        self.assertIn('b'*64, result)

    def test_invalid_contexts(self):
        for key, value in [('plan_id','0'*64), ('external_authority', True),
                           ('historical_only',1), ('dispatch_enabled',0), ('current_status','CURRENT')]:
            with self.subTest(key=key):
                changed = context(); changed[key] = value
                with self.assertRaises(ValueError):
                    revision_text(rehash(changed), PLAN, AWARD)
        for key, value in [('award_id','CONT_AWD_OTHER'), ('only_latest', True),
                           ('revised',75), ('obligation_decreased',2),
                           ('previous_retrieved_at','2026-12-07T00:00:00+00:00'),
                           ('raw_transactions',[])]:
            with self.subTest(key=key):
                changed = context(); changed['comparison'][key] = value
                with self.assertRaises(ValueError):
                    revision_text(rehash(changed), PLAN, AWARD)
        changed = context(); changed['history_sha256'] = '0'*64
        with self.assertRaises(ValueError):
            revision_text(changed, PLAN, AWARD)


class WidgetTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.blocked = False
        self.action = Mock(return_value=context())
        self.sync = install(self.root, PLAN, self.action, lambda: self.blocked)
        frame = self.root.winfo_children()[0]
        self.entry = next(w for w in frame.winfo_children() if isinstance(w, ttk.Entry))
        self.button = next(w for w in frame.winfo_children() if isinstance(w, ttk.Button))
        self.label = [w for w in frame.winfo_children() if isinstance(w, ttk.Label)][-1]
        self.entry.insert(0, AWARD)

    def test_explicit_read_and_blocked_clear(self):
        self.action.assert_not_called()
        self.button.invoke()
        self.action.assert_called_once_with('award_revision_context', PLAN, award_id=AWARD, confirmed=True)
        self.assertIn('HISTORICAL ONLY', self.label.cget('text'))
        self.blocked = True; self.sync()
        self.assertEqual(self.label.cget('text'), UNAVAILABLE)
        self.button.invoke()
        self.assertEqual(self.action.call_count, 1)
        self.blocked = False; self.sync()
        self.assertNotIn('HISTORICAL ONLY', self.label.cget('text'))

    def test_selection_round_trip_invalidates_in_flight_result(self):
        def read(*args, **kwargs):
            self.entry.delete(0,'end'); self.entry.insert(0,AWARD)
            return context()
        self.action.side_effect = read
        self.button.invoke()
        self.assertNotIn('HISTORICAL ONLY', self.label.cget('text'))

    def test_nested_read_and_observed_halt_resume_invalidates(self):
        def read(*args, **kwargs):
            self.button.invoke()
            self.blocked = True; self.sync()
            self.blocked = False; self.sync()
            return context()
        self.action.side_effect = read
        self.button.invoke()
        self.assertEqual(self.action.call_count,1)
        self.assertNotIn('HISTORICAL ONLY', self.label.cget('text'))

    def test_error_is_sanitized(self):
        self.action.side_effect = RuntimeError('private local path')
        self.button.invoke()
        self.assertEqual(self.label.cget('text'), UNAVAILABLE)

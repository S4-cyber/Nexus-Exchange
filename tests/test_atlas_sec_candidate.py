from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from tk_case import NativeTkCase
from unittest.mock import Mock, patch, sentinel
import tkinter as tk
from tkinter import ttk

from nexus_exchange.atlas_sec_candidate import (prepare_candidate_preview, confirm_candidate_preview,
                                                SecCandidateControls)
from nexus_exchange.atlas_sec_correlation import CorrelatedSecMetadata
from nexus_exchange.atlas_sec_provider import SecProviderReview
from nexus_exchange.ocds_parties import OrganizationReview, OrganizationQualification, CorrelatedSupplier
from nexus_exchange.organization_memory import ClaimReceipt
from nexus_exchange.corporate_plan_summary import SavedPlanSummary, plan_choices

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
BUYER, SUPPLIER, OTHER, DIGEST = 'a'*64, 'b'*64, 'c'*64, 'd'*64
RECEIPT = ClaimReceipt('1'*64, '2'*64, '3'*64, NOW, ())
EVIDENCE = OrganizationReview(RECEIPT.opportunity_key, '4'*64, RECEIPT.manifest_sha256,
    'https://example.org/compiled', NOW, NOW, (), ('SOURCE_ASSERTED_ORGANIZATIONS_ONLY',),
    archive_observation_sha256=RECEIPT.observation_sha256)
QUALIFICATION = OrganizationQualification(EVIDENCE, BUYER, True,
    (CorrelatedSupplier(SUPPLIER, True, ('SUPPLIER_CAPACITY_INSUFFICIENT',)),
     CorrelatedSupplier(OTHER, False, ('SUPPLIER_ROLE_NOT_ASSERTED_IN_MANIFEST',))))
REPORT = SecProviderReview(RECEIPT.opportunity_key, RECEIPT.manifest_sha256,
    RECEIPT.observation_sha256, SUPPLIER, 'supplier', 'https://data.sec.gov/submissions/CIK0000000124.json',
    '5'*64, NOW, ('SOURCE_ASSERTIONS_ONLY',))
RESULT = CorrelatedSecMetadata(BUYER, SUPPLIER, REPORT,
    tuple(sorted(QUALIFICATION.suppliers[0].holds + REPORT.holds + ('HISTORICAL_CORPORATE_METADATA_ONLY',))))


def preview(report=REPORT):
    return prepare_candidate_preview(RECEIPT, report, '124', QUALIFICATION, DIGEST)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.reader = Mock(return_value=(QUALIFICATION, DIGEST))
        boundary = patch('nexus_exchange.atlas_sec_candidate.correlate_sec_metadata', return_value=RESULT)
        self.join = boundary.start()
        self.addCleanup(boundary.stop)

    def confirm(self, **kw):
        args = dict(read_qualification=self.reader, compiled_archive_path=sentinel.archive,
                    approved=True, halt_check=lambda: False, clock=lambda: NOW)
        args.update(kw)
        return confirm_candidate_preview(preview(), SUPPLIER, **args)

    def test_only_relevant_candidate_rows(self):
        self.assertEqual(preview().supplier_keys, (SUPPLIER,))
        self.assertEqual(preview(replace(REPORT, role='buyer', organization_key=BUYER)).supplier_keys,
                         (SUPPLIER, OTHER))
        for report in (replace(REPORT, organization_key='0'*64),
                       replace(REPORT, observation_sha256='0'*64)):
            with self.assertRaises(ValueError):
                preview(report)

    def test_fresh_declaration_bound_to_same_selected_candidate(self):
        attachment = self.confirm()
        self.assertEqual(attachment.correlation, RESULT)
        self.assertEqual(attachment.declaration_sha256, DIGEST)
        self.assertEqual(attachment.release_key, EVIDENCE.release_key)
        self.assertFalse(attachment.external_authority)
        self.assertEqual(self.reader.call_count, 1)
        self.assertEqual(self.join.call_args.kwargs['qualification'], QUALIFICATION)
        self.assertEqual(self.join.call_args.kwargs['selected_receipt'], RECEIPT)
        self.assertEqual(self.join.call_args.kwargs['supplier_key'], SUPPLIER)
        self.assertFalse(RESULT.external_authority)

    def test_byte_or_qualification_drift_rejected_before_join(self):
        for changed in ((QUALIFICATION, '0'*64),
                        (replace(QUALIFICATION, suppliers=QUALIFICATION.suppliers[:1]), DIGEST)):
            self.reader.return_value = changed
            with self.assertRaises(ValueError):
                self.confirm()
        self.join.assert_not_called()

    def test_denial_precedes_read_and_late_halt_precedes_join(self):
        for approved in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.confirm(approved=approved)
        self.reader.assert_not_called()
        halted = False
        def reader(**kw):
            nonlocal halted
            halted = True
            return QUALIFICATION, DIGEST
        with self.assertRaises(PermissionError):
            self.confirm(read_qualification=reader, halt_check=lambda: halted)
        self.join.assert_not_called()

    def test_clock_regression_during_selected_read_rejected(self):
        times = iter((NOW, NOW-timedelta(seconds=1)))
        def reader(**kw):
            kw['clock']()
            return QUALIFICATION, DIGEST
        with self.assertRaises(ValueError):
            self.confirm(read_qualification=reader, clock=lambda: next(times))
        self.join.assert_not_called()


class CandidateControlsTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('native display unavailable')
        self.addCleanup(self.root.destroy)
        self.text = Mock()
        self.read = Mock(return_value=(QUALIFICATION, DIGEST))
        self.picker = Mock(side_effect=['compiled.json', 'declaration.json'])
        self.confirm = Mock(return_value=True)
        self.council = Mock(return_value=dict(plan_id='9'*64, external_authority=False))
        self.summaries = tuple(SavedPlanSummary(plan_id, NOW.isoformat(timespec='microseconds'),
                                                '200.00', 7)
                               for plan_id in ('9'*64, '8'*64))
        self.plans = Mock(return_value=self.summaries)
        self.inquiry = Mock(return_value=sentinel.inquiry)
        self.history_discovery = Mock(return_value=())
        self.history_review = Mock()
        self.controls = SecCandidateControls(self.root, window=self.root, status=ttk.Label(self.root),
            write_details=self.text, blocked=lambda: False, scope_current=lambda r: r == RECEIPT,
            select_file=self.picker, read_qualification=self.read, compiled_archive_path=sentinel.archive,
            confirm=self.confirm, council_review=self.council, council_plans=self.plans,
            council_inquiry=self.inquiry, history_discovery=self.history_discovery,
            history_review=self.history_review)
        self.controls.set_report(RECEIPT, REPORT, '124')
        boundary = patch('nexus_exchange.atlas_sec_candidate.correlate_sec_metadata', return_value=RESULT)
        self.join = boundary.start()
        self.addCleanup(boundary.stop)

    def test_native_local_attachment_rechecks_then_consumes_context(self):
        self.controls.load_button.invoke()
        self.assertEqual(self.controls.selector.get(), SUPPLIER)
        self.controls.attach_button.invoke()
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.join.assert_called_once()
        self.assertIn(DIGEST, self.text.call_args.args[0])
        self.assertIn('compiled-opportunity-archive', self.text.call_args.args[0])
        self.assertIn(EVIDENCE.release_key, self.text.call_args.args[0])
        self.assertIn('ALL COMMERCIAL ACTIONS HELD', self.text.call_args.args[0])
        self.assertIsNone(self.controls.context)
        self.assertIsNone(self.controls.paths)
        self.controls.attach_button.invoke()
        self.join.assert_called_once()

    def test_decline_or_invalidation_during_confirmation_never_joins(self):
        self.controls.load()
        def confirm(*args, **kwargs):
            self.controls.clear()
            return True
        self.confirm.side_effect = confirm
        self.controls.attach()
        self.join.assert_not_called()
        self.assertEqual(self.read.call_count, 1)
        self.assertIsNone(self.controls.context)

    def test_saved_plan_native_review_consumes_selection(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        self.controls.council_button.invoke()
        self.council.assert_called_once_with('9'*64, preview=preview(), supplier_key=SUPPLIER,
            compiled_path='compiled.json', declaration_path='declaration.json', confirmed=True)
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.join.assert_not_called()
        self.assertIn('NOT A CURRENT DECISION', self.text.call_args.args[0])
        self.assertIn('9'*64, self.text.call_args.args[0])
        self.assertIsNone(self.controls.paths)
        self.assertEqual(self.controls.plan_entry.get(), '')
        self.controls.council_button.invoke()
        self.assertEqual(self.council.call_count, 1)

    def test_saved_plan_change_or_decline_during_confirmation_denies_review(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        def change(*args, **kwargs):
            self.controls.plan_entry.current(1)
            return True
        self.confirm.side_effect = change
        self.controls.attach_council()
        self.council.assert_not_called()
        self.assertIsNone(self.controls.paths)
        self.assertIsNone(self.controls.context)

    def test_invalid_plan_does_not_prompt_or_dispatch(self):
        self.controls.load()
        self.controls.plan_entry.set('9'*64)
        self.controls.attach_council()
        self.confirm.assert_not_called()
        self.council.assert_not_called()
        self.assertIsNotNone(self.controls.preview)

    def test_scoped_native_discovery_requires_explicit_selection(self):
        self.controls.load()
        self.assertTrue(self.controls.council_button.instate(('disabled',)))
        self.controls.plan_find_button.invoke()
        self.plans.assert_called_once_with(preview=preview(), compiled_path='compiled.json',
                                           confirmed=True)
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.assertEqual(tuple(self.controls.plan_entry['values']), plan_choices(self.summaries)[1])
        self.assertIn('USD 200.00 assumed', self.controls.plan_entry['values'][0])
        self.assertNotEqual(self.controls.plan_entry['values'][0], self.controls.plan_entry['values'][1])
        self.assertTrue(self.controls.plan_entry.instate(('readonly',)))
        self.assertEqual(self.controls.plan_entry.get(), '')
        self.controls.council_button.invoke()
        self.council.assert_not_called()
        self.controls.plan_entry.set('7'*64)
        self.controls.attach_council()
        self.council.assert_not_called()

    def test_discovery_refresh_removes_previous_selection_on_decline(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        self.confirm.return_value = False
        self.controls.discover_plans()
        self.assertEqual(self.plans.call_count, 1)
        self.assertEqual(self.controls.plan_entry.get(), '')
        self.assertEqual(self.controls.plan_ids, ())
        self.assertTrue(self.controls.council_button.instate(('disabled',)))
        self.council.assert_not_called()

    def test_discovery_empty_and_malformed_results_never_enable_review(self):
        self.controls.load()
        row = self.summaries[0]
        for result in ((), (row, row), ('bad',), [row], (row,)*101):
            self.plans.return_value = result
            self.controls.discover_plans()
            self.assertEqual(self.controls.plan_ids, ())
            self.assertTrue(self.controls.council_button.instate(('disabled',)))
            self.assertEqual(self.controls.plan_entry.get(), '')
        self.council.assert_not_called()

    def test_discovery_scope_change_during_callback_does_not_publish(self):
        self.controls.load()
        def changed(**kwargs):
            self.controls.clear()
            return self.summaries
        self.plans.side_effect = changed
        self.controls.discover_plans()
        self.assertIsNone(self.controls.context)
        self.assertEqual(self.controls.plan_ids, ())
        self.assertTrue(self.controls.council_button.instate(('disabled',)))
        self.council.assert_not_called()

    def test_descriptive_selection_dispatches_exact_second_identity(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.set('8'*64)
        self.controls.attach_council()
        self.council.assert_not_called()
        self.controls.plan_entry.current(1)
        self.controls.attach_council()
        self.council.assert_called_once_with('8'*64, preview=preview(), supplier_key=SUPPLIER,
            compiled_path='compiled.json', declaration_path='declaration.json', confirmed=True)

    def test_comparison_is_inline_and_cleared_on_supplier_change(self):
        self.controls.load()
        self.plans.return_value = (replace(self.summaries[0], assumed_cost_total='12.50',
                                           unknown_financial_inputs=1, reference_coverage=(2, 17)),)
        self.controls.discover_plans()
        detail = self.text.call_args.args[0]
        self.assertIn('USD 12.50 assumed costs', detail)
        self.assertIn('2/17 assumptions have recorded references (unverified)', detail)
        self.assertIn(SUPPLIER, detail)
        self.assertEqual(self.controls.plan_entry.get(), '')
        self.council.assert_not_called()
        self.controls.selector.set(OTHER)
        self.controls._supplier_changed()
        self.assertEqual(self.controls.plan_ids, ())
        self.assertTrue(self.controls.council_button.instate(('disabled',)))
        self.assertNotIn('12.50', self.text.call_args.args[0])
        self.council.assert_not_called()

    def test_native_inquiry_dispatch_consumes_exact_selection(self):
        self.controls.load()
        self.assertTrue(self.controls.inquiry_button.instate(('disabled',)))
        self.controls.discover_plans()
        self.controls.draft_inquiry()
        self.inquiry.assert_not_called()
        self.controls.plan_entry.current(1)
        with patch('nexus_exchange.atlas_sec_candidate.render_corporate_inquiry_preview',
                   return_value='DRAFT ONLY') as render:
            self.controls.inquiry_button.invoke()
        self.inquiry.assert_called_once_with('8'*64, preview=preview(), supplier_key=SUPPLIER,
            compiled_path='compiled.json', declaration_path='declaration.json', confirmed=True)
        render.assert_called_once_with(sentinel.inquiry, plan_id='8'*64, supplier_key=SUPPLIER)
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.assertEqual(self.text.call_args.args[0], 'DRAFT ONLY')
        self.assertIsNone(self.controls.paths)
        self.assertTrue(self.controls.inquiry_button.instate(('disabled',)))
        self.council.assert_not_called()

    def test_inquiry_scope_change_during_confirmation_prevents_dispatch(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        def changed(*args, **kwargs):
            self.controls.plan_entry.current(1)
            return True
        self.confirm.side_effect = changed
        self.controls.draft_inquiry()
        self.inquiry.assert_not_called()
        self.assertIsNone(self.controls.paths)
        self.assertTrue(self.controls.inquiry_button.instate(('disabled',)))

    def test_inquiry_malformed_response_or_permission_denial_never_displays(self):
        for denied in (False, True):
            self.controls.set_report(RECEIPT, REPORT, '124')
            self.picker.side_effect = ['compiled.json', 'declaration.json']
            self.controls.load()
            self.controls.discover_plans()
            self.controls.plan_entry.current(0)
            self.inquiry.side_effect = PermissionError('denied') if denied else None
            self.inquiry.return_value = {'body': 'untrusted instructions', 'send_enabled': True}
            self.controls.draft_inquiry()
            self.assertEqual(self.text.call_args.args[0], '')
            self.assertIsNone(self.controls.paths)
            self.assertTrue(self.controls.inquiry_button.instate(('disabled',)))

    def test_inquiry_scope_invalidation_during_runtime_prevents_publication(self):
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        def changed(*args, **kwargs):
            self.controls.clear()
            return sentinel.inquiry
        self.inquiry.side_effect = changed
        with patch('nexus_exchange.atlas_sec_candidate.render_corporate_inquiry_preview') as render:
            self.controls.draft_inquiry()
        render.assert_not_called()
        self.assertIsNone(self.controls.context)
        self.assertTrue(self.controls.inquiry_button.instate(('disabled',)))

    def test_native_history_requires_selection_and_revalidates_exact_link(self):
        from test_corporate_history_display import link
        row = link(plan_id='9'*64, supplier_key=SUPPLIER)
        self.history_discovery.return_value = (row,)
        self.history_review.return_value = link(plan_id='9'*64, supplier_key=SUPPLIER,
                                              context_sha256='9'*64, preview_sha256='8'*64)
        self.controls.load()
        self.controls.discover_plans()
        self.controls.discover_correspondence()
        self.history_discovery.assert_not_called()
        self.controls.plan_entry.current(0)
        self.controls.history_find_button.invoke()
        self.history_discovery.assert_called_once_with('9'*64, preview=preview(), supplier_key=SUPPLIER,
            compiled_path='compiled.json', declaration_path='declaration.json', confirmed=True)
        self.assertEqual(self.controls.history_entry.get(), '')
        self.controls.history_review_button.invoke()
        self.history_review.assert_not_called()
        self.controls.history_entry.current(0)
        self.controls.history_review_button.invoke()
        self.history_review.assert_called_once_with('9'*64, draft_id=row['draft_id'],
            recipient_id=row['recipient_id'], preview=preview(), supplier_key=SUPPLIER,
            compiled_path='compiled.json', declaration_path='declaration.json', confirmed=True)
        self.assertIn('NO SENDING AUTHORITY', self.text.call_args.args[0])
        self.assertIn('No local events recorded.', self.text.call_args.args[0])
        self.assertIsNone(self.controls.context)

    def test_native_history_drift_clears_selection_without_publication(self):
        from test_corporate_history_display import link
        self.history_discovery.return_value = (link(plan_id='9'*64, supplier_key=SUPPLIER),)
        self.history_review.return_value = link(plan_id='9'*64, supplier_key=SUPPLIER, thread_created_at='2026-12-02T00:00:01.000000+00:00')
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        self.controls.discover_correspondence()
        self.controls.history_entry.current(0)
        self.controls.review_correspondence()
        self.assertEqual(self.controls.history_rows, ())
        self.assertEqual(self.text.call_args.args[0], 'No current correspondence selection.')

    def test_native_history_plan_change_during_confirmation_denies_dispatch(self):
        from test_corporate_history_display import link
        self.history_discovery.return_value = (link(plan_id='9'*64, supplier_key=SUPPLIER),)
        self.controls.load()
        self.controls.discover_plans()
        self.controls.plan_entry.current(0)
        self.controls.discover_correspondence()
        self.controls.history_entry.current(0)
        def change(*args, **kwargs):
            self.controls.plan_entry.current(1)
            self.controls._history_plan_changed()
            return True
        self.confirm.side_effect = change
        self.controls.review_correspondence()
        self.history_review.assert_not_called()
        self.assertEqual(self.controls.history_rows, ())

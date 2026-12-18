"""Offline owner review of actual saved Operator history, using synthetic data."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import governor, operator_recipients
from nexus_exchange.governor import Action, Decision
from nexus_exchange.operator_drafts import DraftStore
from nexus_exchange.operator_recipients import RecipientStore, prepare_recipient, render_correspondence
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_review_coordinator import AuthenticatedOwner
from nexus_exchange.owner_runtime_review import OWNER_AUTHORIZATION_DB
from nexus_exchange.runtime_guard import RuntimeGuard
from test_operator_recipients import NOW, REFERENCE, contact, draft


class OwnerHistoryFixture(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.guard = RuntimeGuard(self.root, clock=lambda: NOW)
        self.addCleanup(self.guard.close)
        self.epoch = OwnerAuthorizationEpoch(self.root / OWNER_AUTHORIZATION_DB)
        self.subject = 'a' * 32
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)
        self.guard.resume()
        self.login(1)
        self.draft = draft()
        self.drafts = self.root / 'operator.sqlite3'
        self.recipients = self.root / 'operator-recipients.sqlite3'
        with DraftStore(self.drafts) as store:
            store.save(self.draft, now=NOW, halted=False)
        self.candidate = self.save(REFERENCE)
        self.ids = dict(plan_id=self.draft['request']['plan_id'], draft_id=self.draft['draft_id'],
                        recipient_id=self.candidate['recipient_id'])

    def login(self, number):
        self.guard.start_owner_review(lambda: AuthenticatedOwner(self.subject, f'{number:032x}', 2))

    def save(self, reference):
        candidate = prepare_recipient(self.draft, contact(), organization_name='Synthetic supplier',
                                      evidence_reference=reference, now=NOW, halted=False)
        with RecipientStore(self.recipients) as store:
            store.save(self.draft, candidate, confirmed=True, now=NOW, halted=False)
        return candidate


class SavedRFQReviewTests(OwnerHistoryFixture):
    def prepare(self):
        return self.guard._prepare_saved_rfq_review(**self.ids)

    def confirm(self, token, *, confirmed=True, **changes):
        return self.guard._confirm_saved_rfq_review(token, **dict(self.ids, **changes),
                                                    confirmed=confirmed)

    def test_exact_read_only_render_and_single_use_confirmation(self):
        before = [p.read_bytes() for p in (self.drafts, self.recipients)]
        expected = render_correspondence(self.draft, self.candidate, halted=False)
        preview = self.prepare()
        token = preview.pop('token')
        self.assertEqual(preview, dict(text=expected, historical_only=True, send_enabled=False,
                                       external_authority=False, dispatch_enabled=False))
        result = self.confirm(token)
        self.assertEqual(result, dict(review_matched=True, historical_only=True, send_enabled=False,
                                      external_authority=False, dispatch_enabled=False))
        self.assertEqual(before, [p.read_bytes() for p in (self.drafts, self.recipients)])
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_same_display_with_different_evidence_burns_session(self):
        other = self.save('sha256:' + 'b'*64 + ';bytes:12')
        preview = self.prepare()
        self.assertEqual(preview['text'], render_correspondence(self.draft, other, halted=False))
        with self.assertRaises(PermissionError):
            self.confirm(preview['token'], recipient_id=other['recipient_id'])
        self.assertIsNone(self.guard._owner_review)

    def test_missing_history_never_recreated_and_errors_redacted(self):
        token = self.prepare()['token']
        self.recipients.unlink()
        with self.assertRaisesRegex(PermissionError, '^OWNER_RUNTIME_REVIEW_UNAVAILABLE$'):
            self.confirm(token)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.recipients.exists())

    def test_wrong_plan_or_draft_and_nonliteral_confirmation_deny(self):
        for i, change in enumerate((dict(plan_id='0'*64), dict(draft_id='0'*64), dict(confirmed=1))):
            if i:
                self.login(i+1)
            with self.subTest(change=change), self.assertRaises(PermissionError):
                self.confirm(self.prepare()['token'], **change)
            self.assertIsNone(self.guard._owner_review)

    def test_render_change_after_prepare_denies(self):
        preview = self.prepare()
        with patch.object(operator_recipients, 'render_correspondence', return_value=preview['text']+' '):
            with self.assertRaises(PermissionError):
                self.confirm(preview['token'])
        self.assertIsNone(self.guard._owner_review)

    def test_history_lost_during_coordinator_confirmation_withholds_match(self):
        token = self.prepare()['token']
        coordinator = self.guard._owner_review
        confirm = coordinator.confirm

        def remove_draft(*args, **kwargs):
            result = confirm(*args, **kwargs)
            self.drafts.unlink()
            return result

        with patch.object(coordinator, 'confirm', side_effect=remove_draft):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertFalse(self.drafts.exists())
        self.assertIsNone(self.guard._owner_review)

    def test_saved_and_generic_reviews_cannot_be_interchanged(self):
        coordinator = self.guard._owner_review
        with patch.object(coordinator, 'prepare', wraps=coordinator.prepare) as prepare:
            preview = self.prepare()
        scope = prepare.call_args.args[0]
        self.assertEqual(scope.payload_sha256, sha256(preview['text'].encode()).hexdigest())
        self.assertEqual(scope.recipient_sha256, self.ids['recipient_id'])
        with self.assertRaises(PermissionError):
            self.guard.confirm_owner_review(preview['token'], scope=scope, confirmed=True)
        self.login(2)
        generic = self.guard.prepare_owner_review(scope)
        with self.assertRaises(PermissionError):
            self.confirm(generic)

    def test_revocation_prevents_reading_sensitive_history(self):
        self.epoch.change(self.subject, expected=2, enabled=False)
        with patch.object(DraftStore, 'get') as read:
            with self.assertRaises(PermissionError):
                self.prepare()
            read.assert_not_called()

    def test_offline_policy_must_allow_review_at_entry_and_return(self):
        scope = ReviewScope(Action.SIMULATE, '1'*32, '2'*64, '3'*64)
        allowed = Decision(True, 'OFFLINE_ONLY')
        for i, denied in enumerate((Decision(False, 'DENIED'), Decision(True, 'OFFLINE_ONLY', True),
                                    Decision(1, 'OFFLINE_ONLY'), None)):
            if i:
                self.login(i+1)
            with patch.object(governor, 'decide', side_effect=[allowed, denied]):
                with self.subTest(denied=denied), self.assertRaises(PermissionError):
                    self.guard.prepare_owner_review(scope)
            self.assertIsNone(self.guard._owner_review)

    def test_halt_during_saved_review_withholds_preview(self):
        def halt(*args, **kwargs):
            text = render_correspondence(*args, **kwargs)
            self.guard.set()
            return text

        with patch.object(operator_recipients, 'render_correspondence', side_effect=halt):
            with self.assertRaises(PermissionError):
                self.prepare()
        self.assertIsNone(self.guard._owner_review)
        self.assertTrue(self.guard.is_set())

    def test_revocation_during_final_render_withholds_confirmation(self):
        token = self.prepare()['token']
        calls = 0

        def revoke(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.epoch.change(self.subject, expected=2, enabled=False)
            return render_correspondence(*args, **kwargs)

        with patch.object(operator_recipients, 'render_correspondence', side_effect=revoke):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertEqual(calls, 2)
        self.assertIsNone(self.guard._owner_review)

    def test_governor_denial_at_confirmation_precedes_operator_read(self):
        token = self.prepare()['token']
        with (patch.object(governor, 'decide', return_value=Decision(False, 'DENIED')),
                patch.object(DraftStore, 'get') as read):
            with self.assertRaises(PermissionError):
                self.confirm(token)
            read.assert_not_called()
        self.assertIsNone(self.guard._owner_review)

    def test_late_policy_denial_or_halt_withholds_saved_preview_and_confirmation(self):
        for index, (confirming, halt) in enumerate(((False, False), (False, True),
                                                    (True, False), (True, True))):
            with self.subTest(confirming=confirming, halt=halt):
                if self.guard.is_set():
                    self.guard.resume()
                if index:
                    self.login(index+1)
                token = self.prepare()['token'] if confirming else None
                calls = 0
                decide = governor.decide

                def policy(action, *, halted):
                    nonlocal calls
                    calls += 1
                    decision = decide(action, halted=halted)
                    if calls == 2:
                        if not halt:
                            return Decision(False, 'DENIED')
                        self.guard.set()
                    return decision

                with patch.object(governor, 'decide', side_effect=policy):
                    with self.assertRaises(PermissionError):
                        if confirming:
                            self.confirm(token)
                        else:
                            self.prepare()
                self.assertEqual(calls, 2)
                self.assertIsNone(self.guard._owner_review)
                self.assertFalse(self.guard._owner_review_busy)

    def test_saved_preview_expiry_during_final_render_withholds_token(self):
        coordinator = self.guard._owner_review
        stamp = 0
        coordinator._consent._clock = lambda: stamp
        calls = 0

        def render(*args, **kwargs):
            nonlocal calls, stamp
            calls += 1
            if calls == 2:
                stamp = 30_000_000_000
            return render_correspondence(*args, **kwargs)

        with patch.object(operator_recipients, 'render_correspondence', side_effect=render):
            with self.assertRaises(PermissionError):
                self.prepare()
        self.assertEqual(calls, 2)
        self.assertIsNone(self.guard._owner_review)
        self.assertIsNone(coordinator._consent._pending)
        self.assertFalse(self.guard._owner_review_busy)

    def test_preview_freshness_recheck_does_not_renew_original_deadline(self):
        coordinator = self.guard._owner_review
        stamp = 0
        coordinator._consent._clock = lambda: stamp
        calls = 0

        def render(*args, **kwargs):
            nonlocal calls, stamp
            calls += 1
            if calls == 2:
                stamp = 29_000_000_000
            return render_correspondence(*args, **kwargs)

        with patch.object(operator_recipients, 'render_correspondence', side_effect=render):
            token = self.prepare()['token']
        stamp = 30_000_000_000
        with self.assertRaises(PermissionError):
            self.confirm(token)
        self.assertIsNone(self.guard._owner_review)

    def test_revocation_during_final_policy_withholds_saved_confirmation(self):
        token = self.prepare()['token']
        calls = 0
        decide = governor.decide

        def policy(action, *, halted):
            nonlocal calls
            calls += 1
            result = decide(action, halted=halted)
            if calls == 2:
                self.epoch.change(self.subject, expected=2, enabled=False)
            return result

        with patch.object(governor, 'decide', side_effect=policy):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertEqual(calls, 2)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)

    def test_revocation_during_final_policy_withholds_generic_preview(self):
        scope = ReviewScope(Action.SIMULATE, '1'*32, '2'*64, '3'*64)
        calls = 0
        decide = governor.decide

        def policy(action, *, halted):
            nonlocal calls
            calls += 1
            result = decide(action, halted=halted)
            if calls == 2:
                self.epoch.change(self.subject, expected=2, enabled=False)
            return result

        with patch.object(governor, 'decide', side_effect=policy):
            with self.assertRaises(PermissionError):
                self.guard.prepare_owner_review(scope)
        self.assertEqual(calls, 2)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)

    def evidence_fixture(self):
        from nexus_exchange.evidence import fingerprint
        path = self.root / 'private-local-evidence.txt'
        path.write_bytes(b'owned reference')
        reference = fingerprint(path, halted=False)
        candidate = self.save(reference)
        return dict(self.ids, recipient_id=candidate['recipient_id'],
                    evidence_path=path, selected=True), candidate

    def test_evidence_review_binds_render_and_reference_and_rejects_replay(self):
        args, candidate = self.evidence_fixture()
        before = [p.read_bytes() for p in (self.drafts, self.recipients)]
        coordinator = self.guard._owner_review
        with patch.object(coordinator, 'prepare', wraps=coordinator.prepare) as prepare:
            preview = self.guard._prepare_evidence_rfq_review(**args)
        scope = prepare.call_args.args[0]
        self.assertEqual(scope.payload_sha256, sha256(preview['text'].encode()).hexdigest())
        self.assertEqual(scope.recipient_sha256, candidate['recipient_id'])
        self.assertIn(render_correspondence(self.draft, candidate, halted=False), preview['text'])
        self.assertIn(candidate['evidence_reference'], preview['text'])
        self.assertNotIn(args['evidence_path'].name, str(preview))
        self.assertNotIn('owned reference', str(preview))
        result = self.guard._confirm_evidence_rfq_review(preview['token'], **args, confirmed=True)
        for record in (preview, result):
            self.assertIs(record['byte_match'], True)
            self.assertIs(record['historical_only'], True)
            for flag in ('recipient_verified', 'contact_permission_verified', 'independently_verified',
                         'execution_eligible', 'send_enabled', 'external_authority', 'dispatch_enabled'):
                self.assertIs(record[flag], False)
        self.assertIs(result['review_matched'], True)
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(preview['token'], **args, confirmed=True)
            read.assert_not_called()
        self.assertEqual(before, [p.read_bytes() for p in (self.drafts, self.recipients)])
        self.assertFalse((self.root / 'operator-threads.sqlite3').exists())

    def test_evidence_review_rejects_replaced_file_and_burns_login(self):
        args, _ = self.evidence_fixture()
        token = self.guard._prepare_evidence_rfq_review(**args)['token']
        args['evidence_path'].write_bytes(b'other reference')
        with self.assertRaisesRegex(PermissionError, '^OWNER_RUNTIME_REVIEW_UNAVAILABLE$'):
            self.guard._confirm_evidence_rfq_review(token, **args, confirmed=True)
        self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_denies_missing_file_without_path(self):
        args, _ = self.evidence_fixture()
        args['evidence_path'].unlink()
        with self.assertRaisesRegex(PermissionError, '^OWNER_RUNTIME_REVIEW_UNAVAILABLE$'):
            self.guard._prepare_evidence_rfq_review(**args)
        self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_requires_literal_selection_and_confirmation_before_read(self):
        args, _ = self.evidence_fixture()
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._prepare_evidence_rfq_review(**dict(args, selected=1))
            read.assert_not_called()
        self.login(2)
        token = self.guard._prepare_evidence_rfq_review(**args)['token']
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(token, **args, confirmed=1)
            read.assert_not_called()

    def test_evidence_review_never_interchanges_with_saved_review(self):
        args, _ = self.evidence_fixture()
        self.ids['recipient_id'] = args['recipient_id']
        token = self.guard._prepare_evidence_rfq_review(**args)['token']
        with self.assertRaises(PermissionError):
            self.confirm(token)
        self.login(2)
        old = self.prepare()['token']
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(old, **args, confirmed=True)
            read.assert_not_called()

    def test_evidence_review_rechecks_file_after_consumption(self):
        args, _ = self.evidence_fixture()
        token = self.guard._prepare_evidence_rfq_review(**args)['token']
        coordinator = self.guard._owner_review
        confirm = coordinator.confirm

        def replace(*values, **kwargs):
            result = confirm(*values, **kwargs)
            args['evidence_path'].write_bytes(b'other reference')
            return result

        with patch.object(coordinator, 'confirm', side_effect=replace):
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(token, **args, confirmed=True)
        self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_revocation_before_confirm_denies_before_file_read(self):
        args, _ = self.evidence_fixture()
        token = self.guard._prepare_evidence_rfq_review(**args)['token']
        self.epoch.change(self.subject, expected=2, enabled=False)
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(token, **args, confirmed=True)
            read.assert_not_called()

    def test_evidence_review_late_halt_or_lost_recipient_withholds_confirmation(self):
        from nexus_exchange.evidence import fingerprint
        args, _ = self.evidence_fixture()
        for i, change in enumerate((self.guard.set, self.recipients.unlink)):
            if i:
                self.guard.resume()
                self.login(i+1)
            token = self.guard._prepare_evidence_rfq_review(**args)['token']
            calls = 0

            def interrupt(*values, **kwargs):
                nonlocal calls
                result = fingerprint(*values, **kwargs)
                calls += 1
                if calls == 2:
                    change()
                return result

            with patch('nexus_exchange.evidence.fingerprint', side_effect=interrupt):
                with self.assertRaises(PermissionError):
                    self.guard._confirm_evidence_rfq_review(token, **args, confirmed=True)
            self.assertEqual(calls, 2)
            self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_with_real_passphrase_store_and_equal_copy(self):
        from nexus_exchange.owner_passphrase import OwnerPassphraseStore
        from nexus_exchange.owner_runtime_review import OWNER_PASSPHRASE_DB
        args, _ = self.evidence_fixture()
        self.guard.logout_owner_review()
        phrase = 'owned local review test phrase'
        OwnerPassphraseStore(self.root / OWNER_PASSPHRASE_DB).initialize(self.subject, phrase)
        self.guard._start_owner_review_with_passphrase(self.subject, phrase)
        preview = self.guard._prepare_evidence_rfq_review(**args)
        copy = self.root / 'copy.txt'
        copy.write_bytes(args['evidence_path'].read_bytes())
        result = self.guard._confirm_evidence_rfq_review(
            preview['token'], **dict(args, evidence_path=copy), confirmed=True)
        self.assertIs(result['review_matched'], True)
        self.assertIs(result['external_authority'], False)
        self.assertNotIn(phrase, repr((preview, result)))

    def test_evidence_review_requires_offline_research_policy_before_read(self):
        args, _ = self.evidence_fixture()
        decide = governor.decide

        def inconsistent(action, **kwargs):
            if action is Action.RESEARCH_LOCAL:
                return Decision(True, 'OFFLINE_ONLY', True)
            return decide(action, **kwargs)

        with patch.object(governor, 'decide', side_effect=inconsistent), \
                patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._prepare_evidence_rfq_review(**args)
            read.assert_not_called()
        self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_expiry_during_final_file_read_withholds_preview(self):
        from nexus_exchange.evidence import fingerprint
        args, _ = self.evidence_fixture()
        stamp = 0
        calls = 0
        self.guard._owner_review._consent._clock = lambda: stamp

        def expire(*values, **kwargs):
            nonlocal stamp, calls
            calls += 1
            reference = fingerprint(*values, **kwargs)
            if calls == 2:
                stamp += 31_000_000_000
            return reference

        with patch('nexus_exchange.evidence.fingerprint', side_effect=expire):
            with self.assertRaises(PermissionError):
                self.guard._prepare_evidence_rfq_review(**args)
        self.assertEqual(calls, 2)
        self.assertIsNone(self.guard._owner_review)

    def test_evidence_review_revoked_during_prepare_render_skips_file_read(self):
        self._revoke_before_fingerprint(confirming=False)

    def test_evidence_review_revoked_during_confirmation_render_skips_file_read(self):
        self._revoke_before_fingerprint(confirming=True)

    def _revoke_before_fingerprint(self, *, confirming):
        from nexus_exchange.evidence import fingerprint
        args, _ = self.evidence_fixture()
        if confirming:
            token = self.guard._prepare_evidence_rfq_review(**args)['token']

        def revoke(*values, **kwargs):
            text = render_correspondence(*values, **kwargs)
            self.epoch.change(self.subject, expected=2, enabled=False)
            return text

        with patch.object(operator_recipients, 'render_correspondence', side_effect=revoke), \
                patch('nexus_exchange.evidence.fingerprint', wraps=fingerprint) as read:
            with self.assertRaises(PermissionError):
                if confirming:
                    self.guard._confirm_evidence_rfq_review(token, **args, confirmed=True)
                else:
                    self.guard._prepare_evidence_rfq_review(**args)
            read.assert_not_called()
        self.assertIsNone(self.guard._owner_review)


class FollowupOwnerReviewTests(OwnerHistoryFixture):
    def setUp(self):
        super().setUp()
        from nexus_exchange.correspondence_thread import ThreadStore
        self.db = self.root / 'operator-threads.sqlite3'
        self.path = self.root / 'private-synthetic-reply.txt'
        with ThreadStore(self.db) as store:
            self.thread = store.open(self.draft, self.candidate, now=NOW, confirmed=True, halted=False)
        self.append('SIMULATED_REPLY', b'private test reply')
        self.reply = self.thread['events'][-1]
        self.append('LOCAL_EVIDENCE_DECLARATION', b'additional declaration')
        self.args = dict(self.ids, evidence_path=self.path, selected=True,
                         expected_head=self.thread['head_sha256'], reply_event_sha256=self.reply['event_sha256'])

    def append(self, kind, data):
        from nexus_exchange.correspondence_thread import ThreadStore
        ref = 'sha256:' + sha256(data).hexdigest() + ';bytes:' + str(len(data))
        with ThreadStore(self.db, existing_only=True) as store:
            self.thread = store.append(self.draft, self.candidate, kind=kind, evidence_reference=ref,
                                       expected_head=self.thread['head_sha256'], confirmed=True,
                                       now=NOW, halted=False)
        if kind == 'SIMULATED_REPLY':
            self.path.write_bytes(data)

    def prepare(self, **updates):
        return self.guard._prepare_followup_review(**dict(self.args, **updates))

    def confirm(self, token, **updates):
        return self.guard._confirm_followup_review(token, **dict(self.args, confirmed=True, **updates))

    def test_review_binds_local_document_and_canonical_draft_without_writes(self):
        from nexus_exchange.correspondence_workspace import preview_followup_snapshot
        from offline_tripwire import forbid_python_network
        paths = [self.db, self.drafts, self.recipients]
        before = [p.read_bytes() for p in paths]
        preview = preview_followup_snapshot(self.draft, self.candidate, self.thread)
        keys = ('draft_id', 'recipient_id', 'thread_id', 'head', 'reply_event_sha256', 'evidence_reference')
        expected = preview['body'] + '\n\n' + ''.join(k + ': ' + preview[k] + '\n' for k in keys)
        with forbid_python_network():
            shown = self.prepare()
            self.assertEqual(shown['text'], expected)
            copy = self.root / 'identical.txt'
            copy.write_bytes(self.path.read_bytes())
            result = self.confirm(shown['token'], evidence_path=copy)
            self.assertIs(result['review_matched'], True)
            for record in (shown, result):
                self.assertNotIn(self.path.name, repr(record))
                self.assertNotIn('private test reply', repr(record))
                self.assertIs(record['historical_only'], True)
                self.assertIs(record['byte_match'], True)
                for flag in ('external_authority', 'dispatch_enabled', 'execution_eligible',
                             'send_enabled', 'contact_permission_verified', 'recipient_verified',
                             'reply_authenticated', 'delivery_verified', 'commitment_enabled'):
                    self.assertIs(record[flag], False)
            with self.assertRaises(PermissionError):
                self.confirm(shown['token'])
        self.assertEqual(before, [p.read_bytes() for p in paths])

    def test_wrong_pins_or_nonliteral_selection_rejected_before_read(self):
        with patch('nexus_exchange.evidence.fingerprint') as read:
            for i, change in enumerate((dict(expected_head='0'*64),
                                        dict(reply_event_sha256=self.thread['head_sha256']),
                                        dict(recipient_id='f'*64), dict(selected=1), dict(evidence_path=None))):
                if i:
                    self.login(i+1)
                with self.subTest(change=list(change)), self.assertRaises(PermissionError):
                    self.prepare(**change)
                self.assertIsNone(self.guard._owner_review)
            read.assert_not_called()

    def test_only_latest_reply_can_be_reviewed_and_recorded_followup_blocks_reuse(self):
        self.append('SIMULATED_REPLY', b'newer reply')
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.prepare(expected_head=self.thread['head_sha256'])
            self.login(2)
            latest = self.thread['events'][-1]['event_sha256']
            self.append('LOCAL_FOLLOWUP_DRAFT', b'registered draft')
            with self.assertRaises(PermissionError):
                self.prepare(expected_head=self.thread['head_sha256'], reply_event_sha256=latest)
            read.assert_not_called()

    def test_different_evidence_or_missing_document_denied_without_path(self):
        for i in range(2):
            if i:
                self.login(2)
            self.path.write_bytes(b'private test reply')
            token = self.prepare()['token']
            if i:
                self.path.unlink()
            else:
                self.path.write_bytes(b'private test wrong')
            with self.assertRaisesRegex(PermissionError, '^OWNER_RUNTIME_REVIEW_UNAVAILABLE$'):
                self.confirm(token)
            self.assertIsNone(self.guard._owner_review)

    def test_different_thread_head_invalidates_token_even_with_current_pins(self):
        token = self.prepare()['token']
        self.append('LOCAL_EVIDENCE_DECLARATION', b'late declaration')
        with self.assertRaises(PermissionError):
            self.confirm(token, expected_head=self.thread['head_sha256'])
        self.assertIsNone(self.guard._owner_review)

    def test_missing_confirmation_and_cross_mode_rejected_before_read(self):
        token = self.prepare()['token']
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_followup_review(token, **self.args)
            read.assert_not_called()
        self.login(2)
        token = self.prepare()['token']
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.guard._confirm_evidence_rfq_review(token, **self.ids, evidence_path=self.path,
                                                         selected=True, confirmed=True)
            read.assert_not_called()
        self.login(3)
        other = self.guard._prepare_saved_rfq_review(**self.ids)
        with patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.confirm(other['token'])
            read.assert_not_called()

    def test_final_readback_detects_thread_append_during_fingerprint(self):
        from nexus_exchange import evidence
        real = evidence.fingerprint
        token = self.prepare()['token']
        calls = []

        def change(*args, **kwargs):
            value = real(*args, **kwargs)
            calls.append(value)
            if len(calls) == 2:
                self.append('LOCAL_EVIDENCE_DECLARATION', b'late change')
            return value

        with patch.object(evidence, 'fingerprint', change), self.assertRaises(PermissionError):
            self.confirm(token)
        self.assertEqual(len(calls), 2)
        self.assertIsNone(self.guard._owner_review)

    def test_revocation_during_render_denies_before_read(self):
        from nexus_exchange import correspondence_workspace as workspace
        real = workspace.preview_followup_snapshot
        token = self.prepare()['token']

        def revoke(*args, **kwargs):
            value = real(*args, **kwargs)
            self.epoch.change(self.subject, expected=2, enabled=False)
            return value

        with patch.object(workspace, 'preview_followup_snapshot', revoke), \
             patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.confirm(token)
            read.assert_not_called()

    def test_halt_after_preview_or_denied_policy_withholds_confirmation(self):
        token = self.prepare()['token']
        with patch.object(governor, 'decide', return_value=Decision(True, 'OFFLINE_ONLY', True)), \
             patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.confirm(token)
            read.assert_not_called()
        self.login(2)
        token = self.prepare()['token']
        self.guard.set()
        self.guard.resume()
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_replayed_or_expired_confirmation_never_reopens_reply(self):
        for i, replay in enumerate((True, False)):
            if i:
                self.login(i+1)
            stamp = 0
            self.guard._owner_review._consent._clock = lambda: stamp
            token = self.prepare()['token']
            if replay:
                self.confirm(token)
            else:
                stamp = 31_000_000_000
            with self.subTest(replay=replay), patch('nexus_exchange.evidence.fingerprint') as read:
                with self.assertRaises(PermissionError):
                    self.confirm(token)
                read.assert_not_called()

    def test_expiry_during_confirmation_render_skips_reply_read(self):
        from nexus_exchange import correspondence_workspace as workspace
        stamp = 0
        self.guard._owner_review._consent._clock = lambda: stamp
        token = self.prepare()['token']
        original = workspace.preview_followup_snapshot

        def expire(*args, **kwargs):
            nonlocal stamp
            value = original(*args, **kwargs)
            stamp = 31_000_000_000
            return value

        with patch.object(workspace, 'preview_followup_snapshot', expire), \
             patch('nexus_exchange.evidence.fingerprint') as read:
            with self.assertRaises(PermissionError):
                self.confirm(token)
            read.assert_not_called()

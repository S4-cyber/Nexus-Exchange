from unittest import TestCase
from nexus_exchange import sam_accounting_oversight as oversight


def report(state, accounting=None):
    return dict(state=state, accounting=accounting,
                external_authority=False, dispatch_enabled=False)


class ResumePolicyTests(TestCase):
    def test_absence_allows_offline_only(self):
        self.assertIs(oversight.permits_offline_resume(report('ABSENT_OR_LOST')), True)

    def test_authenticated_closed_only(self):
        for state in ('NONE', 'RESERVED', 'CLAIMED', 'unknown', None, False):
            with self.subTest(state=state):
                accounting = dict(open_state=state, external_authority=False)
                self.assertIs(oversight.permits_offline_resume(report('AUTHENTICATED_LOCAL', accounting)),
                              state == 'NONE')

    def test_review_required_or_unknown(self):
        for state in ('REVIEW_REQUIRED', 'UNKNOWN', None, [], True):
            self.assertIs(oversight.permits_offline_resume(report(state)), False)

    def test_malformed_reports(self):
        good = report('AUTHENTICATED_LOCAL', dict(open_state='NONE', external_authority=False))
        for bad in (None, [], {}, dict(good, external_authority=0),
                    dict(good, dispatch_enabled=True), dict(good, extra=True),
                    dict(good, accounting=None), dict(good, accounting=[]),
                    dict(good, accounting={'open_state':'NONE'}),
                    dict(good, accounting={'open_state':'NONE','external_authority':0}),
                    report('ABSENT_OR_LOST', {})):
            self.assertIs(oversight.permits_offline_resume(bad), False)

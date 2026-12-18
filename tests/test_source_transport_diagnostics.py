"""Offline provider diagnostics: preserve fixed local validation codes, not payloads."""
from datetime import date, datetime, timedelta, timezone
import unittest
from unittest.mock import Mock, patch

from nexus_exchange import fts_search, sam_search, usaspending_search
from nexus_exchange.engagement import source_failure_detail

NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
KEY = "synthetic-test-key"
OPTS = dict(approved=True, halt_check=lambda: False, clock=lambda: NOW)
SAM = sam_search.Query(NOW.date() - timedelta(days=1), NOW.date(), "digital services")
SPENDING = usaspending_search.SpendingQuery("541511", NOW.date() - timedelta(days=1), NOW.date())
FTS = fts_search.FtsQuery(NOW - timedelta(days=1), NOW)
SearchError = sam_search.SearchError


class _UntrustedCode:
    def __eq__(self, other):
        raise AssertionError("Non-string reason compared")


class SourceTransportDiagnosticsTests(unittest.TestCase):
    def test_native_http_size_failures_reach_diagnostics(self):
        for module, invoke, expected in (
            (sam_search, lambda: sam_search.search(SAM, KEY, **OPTS), "SAM_RESPONSE_TOO_LARGE"),
            (usaspending_search, lambda: usaspending_search.search(SPENDING, **OPTS),
             "USASPENDING_RESPONSE_TOO_LARGE"),
        ):
            with self.subTest(module=module.__name__), patch.object(module.http.client, "HTTPSConnection") as factory:
                conn = factory.return_value
                response = conn.getresponse.return_value
                response.status = 200
                response.read.return_value = b"x" * (module.MAX_BYTES + 1)
                with self.assertRaises(SearchError) as raised:
                    invoke()
                self.assertEqual(raised.exception.args, (expected,))
                self.assertIn("size limit", source_failure_detail(raised.exception))
                factory.assert_called_once()
                conn.request.assert_called_once()
                response.read.assert_called_once_with(module.MAX_BYTES + 1)
                conn.close.assert_called_once()

    def test_fts_fixed_feed_validation_reaches_diagnostics(self):
        with patch.object(fts_search, "read_feed", side_effect=ValueError("private body")) as transport:
            with self.assertRaises(SearchError) as raised:
                fts_search.search(FTS, **OPTS)
        self.assertEqual(raised.exception.args, ("FTS_RESPONSE_TOO_LARGE_OR_INVALID",))
        self.assertIn("size limit", source_failure_detail(raised.exception))
        transport.assert_called_once()

    def test_unknown_exception_payloads_stay_redacted(self):
        for invoke, code, fallback in (
            (lambda transport: sam_search.search(SAM, KEY, transport=transport, **OPTS),
             "SAM_RESPONSE_TOO_LARGE", "SAM_TRANSPORT_FAILURE"),
            (lambda transport: usaspending_search.search(SPENDING, transport=transport, **OPTS),
             "USASPENDING_RESPONSE_TOO_LARGE", "USASPENDING_TRANSPORT_FAILURE"),
            (lambda transport: fts_search.search(FTS, transport=transport, **OPTS),
             "FTS_RESPONSE_TOO_LARGE_OR_INVALID", "FTS_TRANSPORT_FAILURE"),
        ):
            for error in (SearchError(code + " private"), SearchError(code, "private"),
                          SearchError(_UntrustedCode()), OSError("private")):
                with self.subTest(fallback=fallback, error_type=type(error).__name__):
                    transport = Mock(side_effect=error)
                    with self.assertRaises(SearchError) as raised:
                        invoke(transport)
                    self.assertEqual(raised.exception.args, (fallback,))
                    self.assertIn("connection failed", source_failure_detail(raised.exception))
                    transport.assert_called_once()

    def test_exact_known_codes_survive_injected_transport_boundary(self):
        for invoke, code in (
            (lambda transport: sam_search.search(SAM, KEY, transport=transport, **OPTS),
             "SAM_RESPONSE_TOO_LARGE"),
            (lambda transport: usaspending_search.search(SPENDING, transport=transport, **OPTS),
             "USASPENDING_RESPONSE_TOO_LARGE"),
            (lambda transport: fts_search.search(FTS, transport=transport, **OPTS),
             "FTS_RESPONSE_TOO_LARGE_OR_INVALID"),
        ):
            with self.subTest(code=code):
                transport = Mock(side_effect=SearchError(code))
                with self.assertRaises(SearchError) as raised:
                    invoke(transport)
                self.assertEqual(raised.exception.args, (code,))
                transport.assert_called_once()

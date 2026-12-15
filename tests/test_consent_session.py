"""The local consent lifetime begins at listener creation, not receipt polling."""
from http.client import HTTPConnection
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import consent_callback as callback


class ConsentSessionTests(TestCase):
    def setUp(self):
        with patch.object(callback, 'REDIRECT', 'http://127.0.0.1:0/callback'), \
                patch.object(callback, 'monotonic', return_value=100):
            self.server = callback.listener('test-state')
        self.addCleanup(self.server.server_close)

    def request(self):
        worker = Thread(target=self.server.handle_request, daemon=True)
        worker.start()
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            conn.request('GET', '/callback?state=test-state&code=abc',
                         headers={'Host': '127.0.0.1:54381'})
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()
            worker.join(2)

    def test_expired_listener_does_not_admit_callback(self):
        with patch.object(callback, 'monotonic', return_value=280):
            self.assertEqual(self.request(), 400)
        self.assertIsNone(self.server.code)

    def test_delayed_receive_cannot_extend_listener_lifetime(self):
        self.server.code = 'abc'
        with patch.object(callback, 'monotonic', return_value=280):
            with self.assertRaises(ValueError):
                callback.receive(self.server, lambda: False)
        self.assertIsNone(self.server.code)
        self.assertTrue(self.server.delivered)

    def test_unexpired_listener_retains_one_use_receipt(self):
        with patch.object(callback, 'monotonic', return_value=279):
            self.assertEqual(self.request(), 200)
            self.assertEqual(callback.receive(self.server, lambda: False), 'abc')
        self.assertIsNone(self.server.code)
        self.assertTrue(self.server.delivered)

    def test_poll_budget_is_capped_at_remaining_lifetime(self):
        observed = []
        def poll():
            observed.append(self.server.timeout)
            self.server.code = 'abc'
        with patch.object(self.server, 'handle_request', side_effect=poll), \
                patch.object(callback, 'monotonic', side_effect=[279.875, 280, 280]):
            with self.assertRaises(ValueError):
                callback.receive(self.server, lambda: False)
        self.assertEqual(observed, [0.125])
        self.assertIsNone(self.server.code)

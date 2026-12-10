"""Synthetic loopback-only OAuth callback tests; no provider access."""
from http.client import HTTPConnection
from socket import create_connection
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange import consent_callback as callback


class ConsentCallbackTests(TestCase):
    def setUp(self):
        with patch.object(callback, 'REDIRECT', 'http://127.0.0.1:0/callback'):
            self.server = callback.listener('test-state')
        self.addCleanup(self.server.server_close)

    def request(self, path, hosts=('127.0.0.1:54381',)):
        worker = Thread(target=self.server.handle_request, daemon=True)
        worker.start()
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            conn.putrequest('GET', path, skip_host=True)
            for host in hosts:
                conn.putheader('Host', host)
            conn.endheaders()
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()
            worker.join(2)

    def test_malformed_and_ambiguous_requests_do_not_complete(self):
        for query in ('state=test-state&state=&code=abc',
                      'state=test-state&code=abc&code=',
                      'state=test-state&code=abc&error=access_denied',
                      'state=test-state&error=', 'state=test-state',
                      'state=test-state&code=%00', 'state=test-state&code=%FF',
                      'state=test-state&code=%QZ', 'state=test-state&code=abc&bad',
                      'state=test-state&code=abc#fragment',
                      'state=test-state&code=abc&' + '&'.join('x%d=1' % i for i in range(12))):
            with self.subTest(query=query):
                status, body = self.request('/callback?' + query)
                self.assertEqual(status, 400)
                self.assertIsNone(self.server.code)
                self.assertFalse(self.server.denied)
                self.assertNotIn(b'test-state', body)

    def test_duplicate_host_and_absolute_target_denied(self):
        for path, hosts in [('/callback?state=test-state&code=abc',
                             ('127.0.0.1:54381', 'example.invalid')),
                            ('http://example.invalid/callback?state=test-state&code=abc',
                             ('127.0.0.1:54381',))]:
            with self.subTest(path=path):
                self.assertEqual(self.request(path, hosts)[0], 400)
                self.assertIsNone(self.server.code)

    def test_first_valid_code_is_terminal(self):
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)
        self.assertEqual(self.request('/callback?state=test-state&code=xyz')[0], 400)
        self.assertEqual(self.server.code, 'abc')
        self.assertEqual(callback.receive(self.server, lambda: False), 'abc')
        self.assertIsNone(self.server.code)
        self.assertEqual(self.request('/callback?state=test-state&code=xyz')[0], 400)
        with self.assertRaises(ValueError):
            callback.receive(self.server, lambda: False)

    def test_first_denial_is_terminal(self):
        self.assertEqual(self.request('/callback?state=test-state&error=access_denied')[0], 200)
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 400)
        self.assertIsNone(self.server.code)
        self.assertTrue(self.server.denied)

    def test_late_callback_cannot_return_code(self):
        server = Mock(code=None, denied=False, delivered=False, session_deadline=180)
        def arrive():
            server.code = 'abc'
        server.handle_request.side_effect = arrive
        with patch.object(callback, 'monotonic', side_effect=[179, 180]):
            with self.assertRaises(ValueError):
                callback.receive(server, lambda: False)
        self.assertIsNone(server.code)

    def test_cancelled_callback_clears_code(self):
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)
        with self.assertRaises(ValueError):
            callback.receive(self.server, lambda: True)
        self.assertIsNone(self.server.code)

    def test_normalized_network_path_is_not_a_callback(self):
        self.assertEqual(self.request('//callback?state=test-state&code=abc')[0], 400)
        self.assertIsNone(self.server.code)
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)
        self.assertEqual(callback.receive(self.server, lambda: False), 'abc')

    def test_nested_receive_cannot_consume_active_receipt(self):
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)

        def stopped():
            with self.assertRaises(ValueError):
                callback.receive(self.server, lambda: False)
            self.assertEqual(self.server.code, 'abc')
            return False

        self.assertEqual(callback.receive(self.server, stopped), 'abc')
        self.assertIsNone(self.server.code)

    def test_competing_receiver_cannot_consume_active_receipt(self):
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)
        entered, release = Event(), Event()
        results = []

        def stopped():
            entered.set()
            if not release.wait(3):
                return True
            return not self.server.code

        def owner():
            try:
                results.append(callback.receive(self.server, stopped))
            except Exception as exc:
                results.append(exc)

        worker = Thread(target=owner, daemon=True)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(ValueError):
                callback.receive(self.server, lambda: False)
            self.assertEqual(self.server.code, 'abc')
        finally:
            release.set()
            worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, ['abc'])
        self.assertIsNone(self.server.code)

    def test_trickling_header_has_absolute_service_budget(self):
        done = Event()

        def serve():
            try:
                self.server.handle_request()
            finally:
                done.set()

        with patch.object(callback, '_REQUEST_LIMIT_SECONDS', 0.2, create=True):
            with create_connection(('127.0.0.1', self.server.server_port), timeout=2) as peer:
                peer.sendall(b'GET /callback?state=test-state&code=abc HTTP/1.1\r\nX-Slow: ')
                worker = Thread(target=serve, daemon=True)
                worker.start()
                try:
                    for _ in range(40):
                        if done.wait(0.05):
                            break
                        try:
                            peer.sendall(b'x')
                        except OSError:
                            break
                    self.assertTrue(done.wait(0.1))
                finally:
                    peer.close()
                    worker.join(3)
                self.assertFalse(worker.is_alive())
        self.assertIsNone(self.server.code)
        self.assertFalse(self.server.denied)
        self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)

    def test_expired_parsed_request_cannot_latch_code(self):
        with patch.object(callback, 'monotonic', side_effect=[0, 3]):
            self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 400)
        self.assertIsNone(self.server.code)
        self.assertFalse(self.server.denied)

    def test_watchdog_is_cancelled_and_joined_after_normal_request(self):
        with patch.object(callback, 'Timer', create=True) as timer:
            self.assertEqual(self.request('/callback?state=test-state&code=abc')[0], 200)
        timer.return_value.start.assert_called_once_with()
        timer.return_value.cancel.assert_called_once_with()
        timer.return_value.join.assert_called_once_with()

#!/usr/bin/env python3
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import fetch_proxy_v2 as service


class QuietApp(service.App):
    def log_message(self, _fmt, *_args):
        pass


class OnlineTrackerTests(unittest.TestCase):
    def test_heartbeat_deduplicates_and_expires(self):
        tracker = service.OnlineTracker(ttl=90, limit=10)
        self.assertEqual(tracker.heartbeat('visitor_aaaaaaaa', now=100), 1)
        self.assertEqual(tracker.heartbeat('visitor_aaaaaaaa', now=120), 1)
        self.assertEqual(tracker.heartbeat('visitor_bbbbbbbb', now=130), 2)
        self.assertEqual(tracker.count(now=209), 2)
        self.assertEqual(tracker.count(now=210), 1)

    def test_invalid_ids_are_rejected(self):
        tracker = service.OnlineTracker()
        for visitor_id in ('', 'short', 'contains spaces 123', '../not-allowed-value'):
            with self.subTest(visitor_id=visitor_id):
                with self.assertRaises(ValueError):
                    tracker.heartbeat(visitor_id, now=100)

    def test_capacity_is_bounded(self):
        tracker = service.OnlineTracker(ttl=90, limit=2)
        tracker.heartbeat('visitor_aaaaaaaa', now=100)
        tracker.heartbeat('visitor_bbbbbbbb', now=101)
        tracker.heartbeat('visitor_cccccccc', now=102)
        self.assertEqual(tracker.count(now=102), 2)
        self.assertNotIn('visitor_aaaaaaaa', tracker.seen)


class OnlineHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_tracker = service.ONLINE
        service.ONLINE = service.OnlineTracker(ttl=90, limit=10)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), QuietApp)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = 'http://127.0.0.1:%d' % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        service.ONLINE = cls.previous_tracker

    def post_heartbeat(self, visitor_id):
        body = json.dumps({'visitor_id': visitor_id}).encode()
        request = urllib.request.Request(
            self.base_url + '/online/heartbeat', data=body,
            headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=2) as response:
            return response, json.load(response)

    def test_heartbeat_and_count_endpoints(self):
        response, payload = self.post_heartbeat('http_test_visitor')
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        self.assertEqual(payload['online'], 1)
        self.assertEqual(payload['ttl'], 90)

        self.post_heartbeat('http_test_visitor')
        with urllib.request.urlopen(self.base_url + '/online/count', timeout=2) as response:
            count = json.load(response)
        self.assertEqual(count['online'], 1)

    def test_invalid_http_id_returns_400(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post_heartbeat('bad')
        self.assertEqual(caught.exception.code, 400)


if __name__ == '__main__':
    unittest.main()

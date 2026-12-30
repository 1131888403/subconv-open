#!/usr/bin/env python3
import json
import base64
import threading
import unittest
import urllib.error
import urllib.parse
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


class RelayManageHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        import tempfile
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.store_file = os.path.join(cls.tmpdir.name, 'relays.json')
        cls.prev_store_path = service.STORE.path
        cls.prev_token = service.App.token

        class TestManageApp(QuietApp):
            token = 'test-service-secret'
            store_path = cls.store_file

            def public_url(self, raw):
                u = urllib.parse.urlsplit(str(raw or '').strip())
                if u.scheme not in ('http', 'https') or not u.hostname:
                    return False
                if u.hostname in ('127.0.0.1', 'localhost', '10.0.0.1'):
                    return False
                return True

        cls.app_cls = TestManageApp
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), TestManageApp)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = 'http://127.0.0.1:%d' % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        service.STORE.path = cls.prev_store_path
        with service.STORE.lock:
            service.STORE._stat = None
        service.App.token = cls.prev_token
        cls.tmpdir.cleanup()

    def _req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        hdrs = {'Content-Type': 'application/json'} if data is not None else {}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(self.base_url + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode('utf-8'))


    def test_store_capacity_does_not_evict_existing_links(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            store=service.RelayStore(os.path.join(td,'relays.json'),limit=1)
            store.put('one', {'url':'https://one.example.test/sub','created':1})
            with self.assertRaises(service.RelayStoreFull):
                store.put('two', {'url':'https://two.example.test/sub','created':2})
            self.assertIsNotNone(store.get('one'))
            self.assertIsNone(store.get('two'))

    def test_sub_query_target_override_supports_quick_import_formats(self):
        import time
        from unittest import mock
        created_q=urllib.parse.urlencode({
            'token':'test-service-secret',
            'url':'https://quick-import.example.test/sub?secret=fixture',
            'ua':'clash-verge/v1.3.6',
            'target':'singbox',
        })
        code,created=self._req('GET','/create?'+created_q)
        self.assertEqual(code,201)
        rid=created['id']
        uri='vless://11111111-2222-3333-4444-555555555555@node.example.test:443?encryption=none&security=tls&type=tcp#Node01\n'.encode()
        def fake_resolve(url,ua,force=False,budget=None):
            return {'body':uri,'ctype':'text/plain','userinfo':None,'title':None,'source':'cache','format':'uri','nodes':1,'ua':ua,'fetched_at':int(time.time()),'note':None}
        with mock.patch.object(service,'resolve',side_effect=fake_resolve):
            for target,content_type in (('clash','text/yaml'),('singbox','application/json'),('uri','text/plain')):
                with self.subTest(target=target):
                    req=urllib.request.Request(f'{self.base_url}/sub/{rid}?target={target}')
                    with urllib.request.urlopen(req,timeout=10) as response:
                        body=response.read().decode('utf-8')
                        self.assertEqual(response.status,200)
                        self.assertEqual(response.headers.get('X-Subconv-Format'),target)
                        self.assertEqual(response.headers.get('Content-Type','').split(';',1)[0],content_type)
                        if target=='clash':self.assertIn('proxies:',body)
                        elif target=='singbox':self.assertIn('"outbounds"',body)
                        else:self.assertIn('vless://',base64.b64decode(body).decode('utf-8'))

    def test_cache_status_redacts_upstream_secrets_and_reports_age(self):
        import tempfile
        now = 1_800_000_000
        old_cache = service.CACHE
        old_ttl = service.CACHE_TTL
        with tempfile.TemporaryDirectory() as td:
            service.CACHE = service.Cache(td)
            service.CACHE_TTL = 43200
            try:
                url = 'https://private.example.test/sub?token=DO_NOT_LEAK'
                key = url + '\n' + 'clash-verge/v1.3.6'
                record = service.make_record(
                    b'proxies: []\n', 'text/yaml', 'upload=1; download=2', 'secret-title',
                    'clash-verge/v1.3.6', now - 1000, url, 'clash', 4,
                )
                record['status'] = 'ok'
                service.CACHE.put(key, record)
                status = service.relay_cache_status({'url': url, 'ua': 'clash-verge/v1.3.6'}, 'test-relay', now)
                self.assertEqual(status['state'], 'fresh')
                self.assertEqual(status['age_seconds'], 1000)
                self.assertEqual(status['fresh_for_seconds'], 42200)
                self.assertNotIn('url', json.dumps(status))
                self.assertNotIn('DO_NOT_LEAK', json.dumps(status))
                self.assertNotIn('secret-title', json.dumps(status))
                failed = {'status': 'fail', 'fetched_at': now - 10, 'attempts': ['safe']}
                service.CACHE.put(key, failed)
                status2 = service.relay_cache_status({'url': url, 'ua': 'clash-verge/v1.3.6'}, 'test-relay', now)
                self.assertEqual(status2['state'], 'error')
            finally:
                service.CACHE = old_cache
                service.CACHE_TTL = old_ttl

    def test_refresh_requires_management_token_and_starts_one_job(self):
        from unittest import mock
        code, created = self._req('POST', '/create', {
            'url': 'https://refresh.example.test/sub',
            'ua': 'clash-verge/v1.3.6',
            'tag': 'off',
        }, headers={'X-Subconv-Token': 'test-service-secret'})
        self.assertEqual(code, 201)
        rid, mtok = created['id'], created['manage_token']
        with mock.patch.object(service, 'start_relay_refresh', return_value=({'state': 'queued'}, True)) as start:
            code, denied = self._req('POST', '/update?token=test-service-secret', {
                'id': rid, 'manage_token': 'wrong', 'action': 'refresh',
            })
            self.assertEqual(code, 403)
            self.assertEqual(start.call_count, 0)
            code, accepted = self._req('POST', '/update?token=test-service-secret', {
                'id': rid, 'manage_token': mtok, 'action': 'refresh',
            })
            self.assertEqual(code, 202)
            self.assertEqual(accepted['refresh']['state'], 'queued')
            self.assertEqual(start.call_count, 1)
        code, denied_service = self._req('POST', '/refresh', {'id': rid})
        self.assertEqual(code, 401)
        with mock.patch.object(service, 'start_relay_refresh', return_value=({'state': 'queued'}, True)):
            code, accepted_service = self._req('POST', '/refresh?token=test-service-secret', {'id': rid})
            self.assertEqual(code, 202)

    def test_create_update_and_delete_lifecycle(self):
        # 1. GET /create returns manage_token and stores only manage_hash on disk
        q = urllib.parse.urlencode({
            'token': 'test-service-secret',
            'url': 'https://airport-a.example.test/sub?k=1',
            'ua': 'clash-verge/v1.3.6',
            'tag': 'addr',
        })
        code, created = self._req('GET', '/create?' + q)
        self.assertEqual(code, 201)
        rid = created['id']
        mtok = created['manage_token']
        self.assertTrue(rid and mtok)

        with open(self.store_file, encoding='utf-8') as f:
            raw_disk = f.read()
        self.assertNotIn(mtok, raw_disk)
        stored = json.loads(raw_disk)[rid]
        self.assertEqual(stored['manage_hash'], service.hash_manage_token(mtok))
        self.assertEqual(stored['url'], 'https://airport-a.example.test/sub?k=1')
        code, status = self._req('GET', '/substat/' + rid)
        self.assertEqual(code, 200)
        self.assertEqual(status['state'], 'not_cached')
        self.assertNotIn('url', json.dumps(status))
        self.assertNotIn('secret', json.dumps(status))

        # 2. Wrong manage_token is rejected with 403
        code, err = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': 'wrong-token',
            'url': 'https://airport-b.example.test/sub',
        })
        self.assertEqual(code, 403)
        self.assertIn('error', err)

        # 3. Missing/wrong service token is rejected with 401
        code, _ = self._req('POST', '/update?token=bad', {
            'id': rid, 'manage_token': mtok, 'url': 'https://airport-b.example.test/sub',
        })
        self.assertEqual(code, 401)

        # 4. SSRF private URL is rejected with 403 and record stays intact
        code, _ = self._req('POST', '/update?token=test-service-secret', {
            'id': rid, 'manage_token': mtok, 'url': 'http://127.0.0.1:8080/internal',
        })
        self.assertEqual(code, 403)
        self.assertEqual(self.app_cls.load_store()[rid]['url'], 'https://airport-a.example.test/sub?k=1')

        # 5. Valid in-place update switches URL, tag and adds filters while keeping rid
        code, upd = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': mtok,
            'url': 'https://airport-b.example.test/sub?k=2',
            'ua': 'clash-verge/v1.3.6',
            'tag': 'ip',
            'filters': {'kw': 'hk 0.1x', 'drop_dup': True, 'hidden': []},
        })
        self.assertEqual(code, 200)
        self.assertEqual(upd['id'], rid)
        self.assertEqual(upd['mode'], 'filtered')
        rec = self.app_cls.load_store()[rid]
        self.assertEqual(rec['url'], 'https://airport-b.example.test/sub?k=2')
        self.assertEqual(rec['tag'], 'ip')
        self.assertEqual(rec['filters']['kw'], 'hk 0.1x')
        self.assertTrue(rec['filters']['drop_dup'])
        self.assertEqual(rec['created'], created['created'])

        # 6. Switch back to full mode with omitted URL (preserves existing URL)
        code, upd2 = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': mtok,
            'tag': 'off',
            'target': '',
            'filters': None,
        })
        self.assertEqual(code, 200)
        self.assertEqual(upd2['mode'], 'full')
        rec2 = self.app_cls.load_store()[rid]
        self.assertEqual(rec2['url'], 'https://airport-b.example.test/sub?k=2')
        self.assertNotIn('filters', rec2)
        self.assertNotIn('target', rec2)

        # 7. Switch to converted mode (singbox + options)
        code, upd3 = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': mtok,
            'target': 'singbox',
            'options': {'region': True, 'rule': True, 'evil_flag': True},
        })
        self.assertEqual(code, 200)
        self.assertEqual(upd3['mode'], 'converted')
        rec3 = self.app_cls.load_store()[rid]
        self.assertEqual(rec3['target'], 'singbox')
        self.assertEqual(rec3['options'], {'region': True, 'rule': True})

        # 8. Legacy record without manage_hash is rejected cleanly
        all_recs = self.app_cls.load_store()
        all_recs['legacy-rid'] = {'url': 'https://old.example.test/sub', 'ua': 'clash-verge/v1.3.6', 'tag': 'off', 'created': 1}
        self.app_cls.save_store(all_recs)
        code, legacy_err = self._req('POST', '/update?token=test-service-secret', {
            'id': 'legacy-rid', 'manage_token': mtok, 'tag': 'ip',
        })
        self.assertEqual(code, 403)
        self.assertIn('不支持原地更新', legacy_err['error'])

        # 9. Delete with wrong manage_token fails; valid manage_token deletes record
        code, _ = self._req('POST', '/update?token=test-service-secret', {
            'id': rid, 'manage_token': 'bad-token', 'action': 'delete',
        })
        self.assertEqual(code, 403)
        self.assertIn(rid, self.app_cls.load_store())

        code, deleted = self._req('POST', '/update?token=test-service-secret', {
            'id': rid, 'manage_token': mtok, 'action': 'delete',
        })
        self.assertEqual(code, 200)
        self.assertTrue(deleted['deleted'])
        self.assertNotIn(rid, self.app_cls.load_store())

        # 10. Deleting or updating non-existent id returns 404
        code, _ = self._req('POST', '/update?token=test-service-secret', {
            'id': rid, 'manage_token': mtok, 'tag': 'off',
        })
        self.assertEqual(code, 404)

    def test_post_create_json_works(self):
        code, data = self._req('POST', '/create', {
            'url': 'https://post-create.example.test/sub',
            'ua': 'clash-verge/v1.3.6',
            'tag': 'port',
            'filters': {'kw': 'expired', 'drop_dup': False, 'hidden': []},
        }, headers={'X-Subconv-Token': 'test-service-secret'})
        self.assertEqual(code, 201)
        self.assertTrue(data['id'] and data['manage_token'])
        rec = self.app_cls.load_store()[data['id']]
        self.assertEqual(rec['tag'], 'port')
        self.assertEqual(rec['filters']['kw'], 'expired')

    def test_multi_source_merge_relay_partial_fail_and_inplace_update(self):
        import base64
        import yaml
        from unittest import mock

        # 1. Reject > 10 sources and private SSRF source
        too_many = [{'url': f'https://s{i}.example.test/sub'} for i in range(11)]
        code, _ = self._req('POST', '/create?token=test-service-secret', {'sources': too_many})
        self.assertEqual(code, 400)

        code, _ = self._req('POST', '/create?token=test-service-secret', {
            'sources': [
                {'url': 'https://ok.example.test/sub', 'name': 'A'},
                {'url': 'http://127.0.0.1:8080/secret', 'name': 'Local'},
            ],
        })
        self.assertEqual(code, 403)

        # 2. Create 3-source merged relay with filters
        code, created = self._req('POST', '/create?token=test-service-secret', {
            'sources': [
                {'url': 'https://air-a.example.test/sub?k=secretA', 'name': '主力'},
                {'url': 'https://air-b.example.test/sub?k=secretB', 'name': '备用', 'ua': 'sing-box/1.8.0'},
                {'url': 'https://air-c.example.test/sub?k=secretC', 'name': '故障源'},
            ],
            'prefix': True,
            'ua': 'clash-verge/v1.3.6',
            'tag': 'off',
            'filters': {'kw': 'expired', 'drop_dup': True, 'hidden': []},
        })
        self.assertEqual(code, 201)
        self.assertTrue(created['merged'])
        self.assertEqual(created['source_count'], 3)
        rid = created['id']
        mtok = created['manage_token']

        # 3. Serve /sub/<id> with 2 succeeding and 1 failing source (graceful partial merge)
        sub_a_yaml = (
            "proxies:\n"
            "  - name: 香港 01\n"
            "    type: vless\n"
            "    server: a.example.test\n"
            "    port: 443\n"
            "    uuid: 11111111-2222-3333-4444-555555555555\n"
            "    network: tcp\n"
            "    flow: xtls-rprx-vision\n"
            "    tls: true\n"
            "    servername: sni-a.example.test\n"
            "    client-fingerprint: safari\n"
            "    reality-opts:\n"
            "      public-key: KEY_A\n"
            "      short-id: 01ab23cd\n"
            "  - name: Expired-Node\n"
            "    type: trojan\n"
            "    server: exp.example.test\n"
            "    port: 443\n"
            "    password: p\n"
        ).encode('utf-8')
        sub_b_yaml = (
            "proxies:\n"
            "  - name: 香港 01\n"
            "    type: trojan\n"
            "    server: b.example.test\n"
            "    port: 8443\n"
            "    password: pw-b\n"
            "    sni: sni-b.example.test\n"
            "  - name: 重复副本\n"
            "    type: vless\n"
            "    server: a.example.test\n"
            "    port: 443\n"
            "    uuid: 11111111-2222-3333-4444-555555555555\n"
            "    network: tcp\n"
            "    flow: xtls-rprx-vision\n"
            "    tls: true\n"
            "    servername: sni-a.example.test\n"
            "    client-fingerprint: safari\n"
            "    reality-opts:\n"
            "      public-key: KEY_A\n"
            "      short-id: 01ab23cd\n"
        ).encode('utf-8')

        def fake_resolve(url, ua, force=False, budget=None):
            if 'air-a' in url:
                return {'body': sub_a_yaml, 'ctype': 'text/yaml', 'userinfo': 'upload=10; download=20; total=100; expire=1900000000', 'title': 'A', 'source': 'live', 'format': 'clash', 'nodes': 2, 'ua': ua, 'fetched_at': 1700000000, 'note': None}
            if 'air-b' in url:
                return {'body': sub_b_yaml, 'ctype': 'text/yaml', 'userinfo': 'upload=30; download=40; total=200; expire=1800000000', 'title': 'B', 'source': 'live', 'format': 'clash', 'nodes': 2, 'ua': ua, 'fetched_at': 1700000000, 'note': None}
            raise RuntimeError(f'connect failed for {url}')

        with mock.patch.object(service, 'resolve', side_effect=fake_resolve):
            req = urllib.request.Request(f'{self.base_url}/sub/{rid}', method='GET')
            with urllib.request.urlopen(req, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                hdrs = resp.headers
                body_bytes = resp.read()
            self.assertEqual(hdrs.get('X-Subconv-Merged'), 'true')
            self.assertEqual(hdrs.get('X-Subconv-Merged-Sources'), '2/3')
            self.assertEqual(hdrs.get('Subscription-Userinfo'), 'upload=40; download=60; total=300; expire=1800000000')
            note = hdrs.get('X-Subconv-Note', '')
            self.assertNotIn('secretC', note)
            self.assertNotIn('air-c.example.test', note)

            cfg = yaml.safe_load(body_bytes.decode('utf-8'))
            names = [p['name'] for p in cfg['proxies']]
            # Expired-Node removed by kw filter; duplicate VLESS from air-b removed by exact dedup
            self.assertEqual(names, ['[主力] 香港 01', '[备用] 香港 01'])
            vless = cfg['proxies'][0]
            self.assertEqual(vless['client-fingerprint'], 'safari')
            self.assertEqual(vless['reality-opts']['public-key'], 'KEY_A')
            group_names = [g['name'] for g in cfg['proxy-groups']]
            self.assertIn('✈️ 主力', group_names)
            self.assertIn('✈️ 备用', group_names)

            # Query ?target=uri override works
            req_uri = urllib.request.Request(f'{self.base_url}/sub/{rid}?target=uri', method='GET')
            with urllib.request.urlopen(req_uri, timeout=10) as resp_uri:
                self.assertEqual(resp_uri.status, 200)
                decoded = base64.b64decode(resp_uri.read()).decode('utf-8')
                self.assertIn('vless://', decoded)
                self.assertIn('trojan://', decoded)

        # 4. /substat/<id> for merged relay never leaks upstream URLs
        code, stat = self._req('GET', f'/substat/{rid}')
        self.assertEqual(code, 200)
        self.assertTrue(stat['merged'])
        self.assertEqual(stat['source_count'], 3)
        self.assertNotIn('secretA', json.dumps(stat))

        # 5. In-place update: multi -> single -> multi
        code, upd_single = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': mtok,
            'url': 'https://single-only.example.test/sub',
            'sources': [],
            'ua': 'clash-verge/v1.3.6',
            'tag': 'off',
        })
        self.assertEqual(code, 200)
        self.assertFalse(upd_single['merged'])
        self.assertEqual(upd_single['source_count'], 1)
        self.assertNotIn('sources', self.app_cls.load_store()[rid])

        code, upd_multi = self._req('POST', '/update?token=test-service-secret', {
            'id': rid,
            'manage_token': mtok,
            'sources': [
                {'url': 'https://new-1.example.test/sub', 'name': '新A'},
                {'url': 'https://new-2.example.test/sub', 'name': '新B'},
            ],
            'prefix': False,
        })
        self.assertEqual(code, 200)
        self.assertTrue(upd_multi['merged'])
        self.assertEqual(upd_multi['source_count'], 2)
        rec_after = self.app_cls.load_store()[rid]
        self.assertEqual(len(rec_after['sources']), 2)
        self.assertIs(rec_after['prefix'], False)


if __name__ == '__main__':
    unittest.main()

import unittest
import yaml

import converter as CV
import fetch_proxy_v2 as relay


SOURCE = """proxies:
  - name: vision-safari
    type: vless
    server: edge.example.test
    port: 443
    uuid: 11111111-2222-3333-4444-555555555555
    network: tcp
    flow: xtls-rprx-vision
    tls: true
    servername: sni-a.example.test
    client-fingerprint: safari
    reality-opts:
      public-key: TEST_PUBLIC_KEY_A
      short-id: 01ab23cd
  - name: vision-ios
    type: vless
    server: edge.example.test
    port: 443
    uuid: 11111111-2222-3333-4444-555555555555
    network: tcp
    flow: xtls-rprx-vision
    tls: true
    servername: sni-b.example.test
    client-fingerprint: ios
    reality-opts:
      public-key: TEST_PUBLIC_KEY_B
      short-id: 89ef0123
  - name: exact-copy
    type: vless
    server: edge.example.test
    port: 443
    uuid: 11111111-2222-3333-4444-555555555555
    network: tcp
    flow: xtls-rprx-vision
    tls: true
    servername: sni-a.example.test
    client-fingerprint: safari
    reality-opts:
      public-key: TEST_PUBLIC_KEY_A
      short-id: 01ab23cd
"""


class RelayFilterTests(unittest.TestCase):
    def test_clash_reality_fields_survive_parse_and_rebuild(self):
        sub = CV.SubConv()
        self.assertTrue(sub.load_from_content(SOURCE, quiet=True))
        self.assertEqual(len(sub.nodes), 3)
        parsed = {n.name: n for n in sub.nodes}
        a = parsed['vision-safari']
        self.assertEqual(a.fingerprint, 'safari')
        self.assertEqual(a.flow, 'xtls-rprx-vision')
        self.assertEqual(a.reality_opts['public_key'], 'TEST_PUBLIC_KEY_A')
        self.assertEqual(a.reality_opts['short_id'], '01ab23cd')
        result = relay.convert_payload(SOURCE.encode(), 'clash', {}, 'off', None)
        self.assertIsNotNone(result)
        output = {p['name']: p for p in yaml.safe_load(result[0])['proxies']}
        self.assertEqual(output['vision-safari']['client-fingerprint'], 'safari')
        self.assertEqual(output['vision-safari']['reality-opts']['public-key'], 'TEST_PUBLIC_KEY_A')
        self.assertEqual(output['vision-safari']['reality-opts']['short-id'], '01ab23cd')
        self.assertEqual(output['vision-ios']['client-fingerprint'], 'ios')
        self.assertEqual(output['vision-ios']['servername'], 'sni-b.example.test')

    def test_exact_dedup_keeps_same_endpoint_parameter_variants(self):
        sub = CV.SubConv()
        self.assertTrue(sub.load_from_content(SOURCE, quiet=True))
        kept = relay.filter_nodes(sub.nodes, {'drop_dup': True, 'hidden': []})
        self.assertEqual({n.name for n in kept}, {'vision-safari', 'vision-ios'})
        output = relay.convert_payload(SOURCE.encode(), 'clash', {}, 'off', {'drop_dup': True, 'hidden': []})
        self.assertIsNotNone(output)
        proxies = yaml.safe_load(output[0])['proxies']
        self.assertEqual(len(proxies), 2)
        self.assertEqual({p['servername'] for p in proxies}, {'sni-a.example.test', 'sni-b.example.test'})
        self.assertTrue(all((p.get('reality-opts') or {}).get('public-key') for p in proxies))

    def test_merged_nodes_dedupe_and_airport_groups_no_50_cap(self):
        import json as _json
        nodes_a = []
        nodes_b = []
        for i in range(35):
            nodes_a.append(CV.Node(
                protocol=CV.Protocol.VLESS,
                name='香港 01' if i == 0 else f'HK-{i:02d}',
                server=f'a{i}.example.test',
                port=443,
                uuid='11111111-2222-3333-4444-555555555555',
                network='tcp',
                security='reality',
                sni='sni-a.example.test',
                flow='xtls-rprx-vision',
                fingerprint='safari',
                reality_opts={'public_key': 'PUBKEY_A', 'short_id': '01ab23cd'},
            ))
        for i in range(30):
            nodes_b.append(CV.Node(
                protocol=CV.Protocol.Trojan,
                name='香港 01' if i == 0 else f'JP-{i:02d}',
                server=f'b{i}.example.test',
                port=8443,
                password='secret-password',
                sni='sni-b.example.test',
            ))
        relay.apply_source_prefix(nodes_a, '机场A')
        relay.apply_source_prefix(nodes_b, '机场B')
        merged = nodes_a + nodes_b

        clash_res = relay.convert_nodes_to_payload(merged, 'clash', {'rule': True, 'test': True}, 'off', None)
        self.assertIsNotNone(clash_res)
        cfg = yaml.safe_load(clash_res[0])
        self.assertEqual(len(cfg['proxies']), 65)
        self.assertEqual(len({p['name'] for p in cfg['proxies']}), 65)
        groups = {g['name']: g for g in cfg['proxy-groups']}
        self.assertIn('✈️ 机场A', groups)
        self.assertIn('✈️ 机场B', groups)
        self.assertEqual(len(groups['✈️ 机场A']['proxies']), 35)
        self.assertEqual(len(groups['✈️ 机场B']['proxies']), 30)
        # Ensure AUTO and main selector include ALL 65 proxies (no [:50] truncation)
        self.assertEqual(len(groups['AUTO']['proxies']), 65)
        self.assertIn('✈️ 机场A', groups['🚀 节点选择']['proxies'])
        self.assertIn('✈️ 机场B', groups['🚀 节点选择']['proxies'])
        first_a = next(p for p in cfg['proxies'] if p['name'] == '[机场A] 香港 01')
        self.assertEqual(first_a['client-fingerprint'], 'safari')
        self.assertEqual(first_a['reality-opts']['public-key'], 'PUBKEY_A')
        self.assertEqual(first_a['reality-opts']['short-id'], '01ab23cd')

        sb_res = relay.convert_nodes_to_payload(merged, 'singbox', {'test': True}, 'off', None)
        self.assertIsNotNone(sb_res)
        sb = _json.loads(sb_res[0].decode('utf-8'))
        outs = {o['tag']: o for o in sb['outbounds']}
        self.assertEqual(len(outs['auto']['outbounds']), 65)
        self.assertIn('✈️ 机场A', outs)
        self.assertIn('✈️ 机场B', outs)
        self.assertIn('✈️ 机场A', outs['proxy']['outbounds'])

    def test_merge_userinfo_headers(self):
        merged = relay.merge_userinfo_headers([
            'upload=100; download=200; total=1000; expire=1900000000',
            'upload=50; download=300; total=2000; expire=1800000000',
            '',
        ])
        self.assertEqual(merged, 'upload=150; download=500; total=3000; expire=1800000000')

    def test_clash_ws_grpc_hy2_fields_and_interval_preserved(self):
        import json as _json
        mixed_yaml = """proxies:
  - name: vless-ws-node
    type: vless
    server: ws.example.test
    port: 443
    uuid: 11111111-2222-3333-4444-555555555555
    tls: true
    servername: ws.example.test
    client-fingerprint: safari
    network: ws
    ws-opts:
      path: /ws/path
      headers:
        Host: ws-host.example.test
  - name: trojan-grpc-node
    type: trojan
    server: gr.example.test
    port: 443
    password: pw-tr
    sni: gr.example.test
    network: grpc
    grpc-opts:
      grpc-service-name: my-grpc
  - name: hy2-hop-node
    type: hysteria2
    server: hy.example.test
    port: 60000
    ports: 60000-65530
    mport: 60000-65530
    up: 50 Mbps
    down: 200 Mbps
    password: pw-hy
    sni: sni-hy.example.test
    skip-cert-verify: true
    fingerprint: 2b6c9b75b2ef903fbe66ee91d1801941dea0ddb5429505ae3bce65e2fb17ad45
"""
        clash_res = relay.convert_payload(mixed_yaml.encode('utf-8'), 'clash', {'test': True, 'rule': True}, 'off', None)
        self.assertIsNotNone(clash_res)
        cfg = yaml.safe_load(clash_res[0].decode('utf-8'))
        proxies = {p['name']: p for p in cfg['proxies']}
        ws = proxies['vless-ws-node']
        self.assertEqual(ws['network'], 'ws')
        self.assertEqual(ws['ws-opts']['path'], '/ws/path')
        self.assertEqual(ws['ws-opts']['headers']['Host'], 'ws-host.example.test')
        tr = proxies['trojan-grpc-node']
        self.assertEqual(tr['network'], 'grpc')
        self.assertEqual(tr['grpc-opts']['grpc-service-name'], 'my-grpc')
        hy = proxies['hy2-hop-node']
        self.assertEqual(hy['ports'], '60000-65530')
        self.assertEqual(hy['mport'], '60000-65530')
        self.assertEqual(hy['up'], '50 Mbps')
        self.assertEqual(hy['down'], '200 Mbps')
        self.assertEqual(hy['fingerprint'], '2b6c9b75b2ef903fbe66ee91d1801941dea0ddb5429505ae3bce65e2fb17ad45')
        self.assertNotIn('alpn', hy)
        auto = next(g for g in cfg['proxy-groups'] if g['name'] == 'AUTO')
        self.assertEqual(auto['interval'], 3600)
        self.assertTrue(auto['lazy'])
        self.assertIn('223.5.5.5', cfg['dns']['nameserver'])
        self.assertIn('fallback', cfg['dns'])

        sb_res = relay.convert_payload(mixed_yaml.encode('utf-8'), 'singbox', {'test': True}, 'off', None)
        sb = _json.loads(sb_res[0].decode('utf-8'))
        auto_sb = next(o for o in sb['outbounds'] if o['tag'] == 'auto')
        self.assertEqual(auto_sb['interval'], '1h')

    def test_notice_detection_ua_cap_cooldown_and_audit(self):
        import io
        import tempfile
        import urllib.error
        import contextlib
        from unittest import mock

        notice_yaml = """proxies:
  - { name: "在线设备数量超过套餐允许值！", type: ss, server: 127.0.0.1, port: 1080, cipher: aes-128-gcm, password: x }
  - { name: "打开官网获取新订阅链接", type: ss, server: 127.0.0.1, port: 1080, cipher: aes-128-gcm, password: x }
  - { name: "请复制新订阅链接重新导入更新", type: ss, server: 127.0.0.1, port: 1080, cipher: aes-128-gcm, password: x }
"""
        hit, _ = relay.is_notice_only_payload(notice_yaml)
        self.assertTrue(hit)

        remote_alert_yaml = """proxies:
  - { name: "在线设备数量超过套餐允许值！", type: ss, server: warn.example.test, port: 443, cipher: aes-128-gcm, password: x }
  - { name: "请复制新订阅链接重新导入更新", type: ss, server: warn.example.test, port: 443, cipher: aes-128-gcm, password: x }
"""
        hit_remote, _ = relay.is_notice_only_payload(remote_alert_yaml)
        self.assertTrue(hit_remote)

        hit_normal, _ = relay.is_notice_only_payload(SOURCE)
        self.assertFalse(hit_normal)

        mixed_with_traffic = """proxies:
  - { name: "剩余流量：77.68 GB", type: vless, server: real.example.test, port: 443, uuid: 11111111-2222-3333-4444-555555555555 }
  - { name: "🇭🇰 香港 01", type: vless, server: hk.example.test, port: 443, uuid: 11111111-2222-3333-4444-555555555555 }
"""
        self.assertFalse(relay.is_notice_only_payload(mixed_with_traffic)[0])

        self.assertEqual(relay.MAX_UA_FALLBACKS, 1)
        self.assertEqual(relay.NEG_TTL, 120)

        with tempfile.TemporaryDirectory() as td:
            prev_cache = relay.CACHE
            relay.CACHE = relay.Cache(td)
            try:
                # 1. Notice-only page: not cached as ok, 1 upstream call, secret not logged
                url_notice = 'https://air.example.test/sub?token=TOP_SECRET_123'
                rid = 'RAW_RELAY_ID_XYZ'
                calls = []
                buf = io.StringIO()
                def fake_notice(_u, ua, timeout=12):
                    calls.append(ua)
                    return notice_yaml.encode('utf-8'), 'text/yaml', None, None
                with mock.patch.object(relay, 'http_get', side_effect=fake_notice), contextlib.redirect_stdout(buf):
                    with relay.audit_context('sub', relay_id=rid):
                        with self.assertRaises(RuntimeError) as ctx:
                            relay.resolve(url_notice, 'clash-verge/v1.3.6')
                self.assertIn('notice page', str(ctx.exception))
                self.assertEqual(len(calls), 1)
                cached = relay.CACHE.get(url_notice + '\nclash-verge/v1.3.6')
                self.assertEqual(cached['status'], 'fail')
                self.assertEqual(cached['fail_ttl'], relay.NOTICE_NEG_TTL)
                log_out = buf.getvalue()
                self.assertIn('UPSTREAM_AUDIT', log_out)
                self.assertIn('outcome=notice-blocked', log_out)
                self.assertNotIn('TOP_SECRET_123', log_out)
                self.assertNotIn('RAW_RELAY_ID_XYZ', log_out)
                self.assertNotIn('air.example.test', log_out)

                # 2. Stale good cache preserved when upstream later returns notice-only
                url_stale = 'https://air.example.test/sub?token=STALE_OK_456'
                good_entry = relay.make_record(
                    SOURCE.encode('utf-8'), 'text/yaml', None, None,
                    'clash-verge/v1.3.6', 1, url_stale, 'clash', 3,
                )
                good_entry['fetched_at'] = int(__import__('time').time()) - (relay.CACHE_TTL + 10)
                good_entry['notice_checked'] = True
                relay.CACHE.put(url_stale + '\nclash-verge/v1.3.6', good_entry)
                with mock.patch.object(relay, 'http_get', side_effect=fake_notice):
                    res = relay.resolve(url_stale, 'clash-verge/v1.3.6')
                self.assertEqual(res['source'], 'stale')
                self.assertIn('vision-safari', res['body'].decode('utf-8'))

                # 3. Varying empty responses stop after 1 primary + 1 UA fallback
                url_empty = 'https://air.example.test/sub?token=EMPTY_789'
                empty_calls = []
                def fake_empty(_u, ua, timeout=12):
                    empty_calls.append(ua)
                    return f'empty-{len(empty_calls)}'.encode('utf-8'), 'text/plain', None, None
                with mock.patch.object(relay, 'http_get', side_effect=fake_empty):
                    with self.assertRaises(RuntimeError):
                        relay.resolve(url_empty, 'clash-verge/v1.3.6')
                self.assertEqual(len(empty_calls), 2)

                # 4. HTTP 429 stops after 1 call with AUTH_NEG_TTL
                url_429 = 'https://air.example.test/sub?token=RATE_429'
                c429 = []
                def fake_429(_u, ua, timeout=12):
                    c429.append(ua)
                    raise urllib.error.HTTPError(_u, 429, 'Too Many Requests', {}, None)
                with mock.patch.object(relay, 'http_get', side_effect=fake_429):
                    with self.assertRaises(RuntimeError):
                        relay.resolve(url_429, 'clash-verge/v1.3.6')
                self.assertEqual(len(c429), 1)
                self.assertEqual(relay.CACHE.get(url_429 + '\nclash-verge/v1.3.6')['fail_ttl'], relay.AUTH_NEG_TTL)
            finally:
                relay.CACHE = prev_cache


if __name__ == '__main__':
    unittest.main()

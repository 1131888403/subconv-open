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


if __name__ == '__main__':
    unittest.main()

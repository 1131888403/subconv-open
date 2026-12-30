import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import converter
import fetch_proxy_v2 as v2
import fetch_proxy as v1


class SecurityBoundaryTests(unittest.TestCase):
    def test_upstream_urls_reject_private_credentials_ports_and_controls(self):
        for raw in (
            "http://127.0.0.1/x", "http://10.0.0.1/x",
            "http://[::1]/x", "http://[64:ff9b::7f00:1]/x", "http://[2002:7f00:1::]/x",
            "https://user:pass@example.com/x",
            "https://example.com:8443/x", "https://example.com/a\nX: y",
        ):
            self.assertFalse(converter._valid_public_url(raw), raw)
            self.assertFalse(v2.validate_public_url(raw), raw)
            self.assertFalse(v1.parse_public_url(raw), raw)

    def test_url_loader_rejects_before_network(self):
        c = converter.SubConv()
        with mock.patch.object(converter._SAFE_URL_OPENER, "open") as opened:
            self.assertFalse(c.load_from_url("http://127.0.0.1/secret", quiet=True))
            opened.assert_not_called()

    def test_yaml_loader_is_bounded_and_safe(self):
        value = converter.safe_load_subscription_yaml("__proto__: {polluted: true}\nproxies: []\n")
        self.assertIsInstance(value, dict)
        self.assertEqual(value["proxies"], [])
        with self.assertRaises(ValueError):
            converter.safe_load_subscription_yaml("a: " + ("x" * (converter.MAX_SUBSCRIPTION_BYTES + 1)))

    def test_untrusted_response_headers_and_mime_are_neutralized(self):
        self.assertIsNone(v2.safe_upstream_header("ok\r\nX-Leak: yes"))
        self.assertEqual(v2.payload_content_type("text/html", "clash"), "text/yaml; charset=utf-8")
        self.assertEqual(v1.safe_content_type("text/html"), "text/plain; charset=utf-8")

    def test_legacy_yaml_rejects_unknown_directives_without_using_unsafe_loader(self):
        with self.assertRaises(ValueError):
            converter.safe_load_subscription_yaml("!!python/object/apply:os.system ['true']\n")

    def test_generated_python_configs_disable_unauthenticated_controllers(self):
        nodes = []
        self.assertNotIn("external-controller", json.dumps(converter.SingBoxConverter.convert(nodes)))
        clash = converter.ClashConverter.convert(nodes)
        self.assertFalse(clash['allow-lan'])
        self.assertEqual(clash['bind-address'], '127.0.0.1')
        self.assertNotIn('external-controller', json.dumps(clash))

    def test_generated_mihomo_clash_config_has_safe_local_defaults(self):
        page = Path(__file__).with_name('app.js').read_text()
        js = re.search(r"'mixed-port':7890, 'allow-lan':!!opt\.lan, 'bind-address':([^,]+)", page)
        self.assertIsNotNone(js)
        self.assertIn("opt.lan?'*':'127.0.0.1'", js.group(1))
        self.assertNotIn("'external-controller'", page)
        self.assertNotIn("allow-origins", page)

    def test_public_surges_templates_omit_unauthenticated_management_and_mitm(self):
        page = Path(__file__).with_name('app.js').read_text()
        self.assertNotIn("L.push('http-api = 1')", page)
        self.assertNotIn("L.push('skip-certificate-check = 1')", page)
        self.assertNotIn("L.push('[MITM]')", page)


if __name__ == "__main__":
    unittest.main()

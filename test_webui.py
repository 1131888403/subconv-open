import os
import time
import unittest
from unittest.mock import patch

import webui


class FakeConverter:
    def __init__(self):
        self.nodes = []

    def load_from_content(self, content):
        self.nodes = [type('Node', (), {'protocol': type('P', (), {'value': 'vless'})(), 'name': content, 'server': 'example.test', 'port': 443})()]
        return True

    def load_from_url(self, _url):
        return self.load_from_content('url-node')

    def export_clash(self, path):
        with open(path, 'w', encoding='utf8') as f:
            f.write('proxies: []\n')
        return True

    export_singbox = export_clash
    export_v2ray = export_clash


class WebUITests(unittest.TestCase):
    def setUp(self):
        webui.app.config.update(TESTING=True)
        self.client = webui.app.test_client()

    def test_legacy_notice_and_local_only_default_bind(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('旧版本地界面'.encode(), response.data)
        self.assertIn('URL 抓取已停用'.encode(), response.data)
        self.assertIn('id="tab-text" class="tab-content active"'.encode(), response.data)
        with open(webui.__file__, 'rb') as source:
            self.assertIn("app.run(host='127.0.0.1'".encode(), source.read())

    def test_rejects_unknown_target(self):
        response = self.client.post('/api/convert', data={'target': 'evil', 'input_type': 'text', 'input': 'x'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()['success'])

    def test_disables_server_side_url_fetch(self):
        response = self.client.post('/api/convert', data={'target': 'clash', 'input_type': 'url', 'input': 'http://127.0.0.1/'})
        self.assertEqual(response.status_code, 410)
        self.assertIn('停用 URL 抓取', response.get_json()['error'])

    def test_limits_request_size(self):
        response = self.client.post('/api/convert', data={'input_type': 'text', 'input': 'x' * (2 * 1024 * 1024)})
        self.assertEqual(response.status_code, 413)
        self.assertIn('2 MiB', response.get_json()['error'])

    def test_export_is_private_and_download_is_cleaned(self):
        with patch.object(webui, 'SubConv', FakeConverter):
            response = self.client.post('/api/convert', data={'target': 'clash', 'input_type': 'text', 'input': 'node'})
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['success'])
        filename = payload['download_url'].rsplit('/', 1)[-1]
        path = os.path.join(webui.OUTPUT_DIR, filename)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        downloaded = self.client.get(payload['download_url'])
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.data, b'proxies: []\n')
        downloaded.close()
        self.assertTrue(os.path.exists(path))  # stale sweep handles abandoned downloads
        old = time.time() - webui.OUTPUT_TTL - 2
        os.utime(path, (old, old))
        webui.cleanup_outputs()
        self.assertFalse(os.path.exists(path))

    def test_download_rejects_path_traversal(self):
        response = self.client.get('/download/../../etc/passwd')
        self.assertEqual(response.status_code, 404)


if __name__ == '__main__':
    unittest.main()

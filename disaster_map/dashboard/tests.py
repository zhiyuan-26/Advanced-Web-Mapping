import json

from django.contrib.staticfiles import finders
from django.test import TestCase


class PWATests(TestCase):
    """The pieces a browser needs to install the dashboard as an app"""

    def test_service_worker_served_from_root(self):
        response = self.client.get('/sw.js')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/javascript')
        self.assertEqual(response['Cache-Control'], 'no-cache')
        content = response.content.decode()
        self.assertIn("addEventListener('fetch'", content)
        self.assertIn('/offline/', content) # {% url "offline" %} was filled in
        self.assertNotIn('{%', content) # no template tags left over

    def test_offline_page(self):
        response = self.client.get('/offline/')
        self.assertEqual(response.status_code, 200)
        self.assertIn("You're offline", response.content.decode())

    def test_manifest_is_valid(self):
        path = finders.find('manifest.json')
        self.assertIsNotNone(path)
        with open(path, encoding='utf-8') as f:
            manifest = json.load(f)
        self.assertEqual(manifest['start_url'], '/')
        self.assertEqual(manifest['display'], 'standalone')
        sizes = [icon['sizes'] for icon in manifest['icons']]
        self.assertIn('192x192', sizes)
        self.assertIn('512x512', sizes)
        for icon in manifest['icons']:
            self.assertIsNotNone(finders.find(icon['src']), icon['src'])

    def test_dashboard_links_manifest_and_registers_worker(self):
        content = self.client.get('/').content.decode()
        self.assertIn('rel="manifest"', content)
        # With DEBUG=False the file name carries a content hash (js/pwa.<hash>.js)
        self.assertRegex(content, r'js/pwa(\.[0-9a-f]+)?\.js')

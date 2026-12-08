from django.contrib.staticfiles import finders
from django.test import TestCase


class MapViewTests(TestCase):
    """The dashboard page and the front-end files it depends on"""

    def test_map_view_loads(self):
        """The dashboard renders with Leaflet, the map script and the report form"""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('leaflet', content)
        # With DEBUG=False the file name carries a content hash (js/map.<hash>.js)
        self.assertRegex(content, r'js/map(\.[0-9a-f]+)?\.js')
        self.assertIn('id="hazardDescription"', content)
        self.assertIn('id="useLocationBtn"', content)

    def test_static_files_exist(self):
        """
        The scripts and styles the dashboard links to can be found by staticfiles.
        (Looked up with the finders rather than over HTTP: tests run with DEBUG=False,
        where only collectstatic output is served.)
        """
        for path in ['js/map.js', 'js/pwa.js', 'css/base.css', 'css/map.css', 'css/dashboard.css']:
            self.assertIsNotNone(finders.find(path), path)

    def test_api_docs_available(self):
        """drf-spectacular serves the OpenAPI schema and the Swagger UI"""
        self.assertEqual(self.client.get('/api/schema/').status_code, 200)
        self.assertEqual(self.client.get('/api/docs/').status_code, 200)

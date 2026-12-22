from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
from fastapi.testclient import TestClient


class StartupTest(unittest.TestCase):
    def test_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            from main import app
            paths = dict(DATA_DIR=Path(folder), DATABASE=Path(folder)/"test.db")
            for module in ("main", "config.settings"):
                context = patch.multiple(module, **paths)
                context.start()
                self.addCleanup(context.stop)
            for _ in range(2):
                with TestClient(app) as client:
                    self.assertEqual(client.get("/", follow_redirects=False).headers["location"], "http://127.0.0.1:5173/")
                    self.assertEqual(client.get("/api/health").json()["sqlite"], "ready")
                    self.assertEqual(client.get("/docs").status_code, 200)

    def test_vue_pages(self):
        from frontend.server import app
        with TestClient(app) as client:
            for path in ("/", "/rules", "/search", "/analysis"):
                page = client.get(path)
                self.assertIn("Vue.createApp", page.text)
                self.assertIn("/vendor/vue.global.prod.js", page.text)
            self.assertIn("3.5.13", client.get("/vendor/vue.global.prod.js").text)

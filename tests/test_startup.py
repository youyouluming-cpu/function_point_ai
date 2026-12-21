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
                    self.assertIn("智能功能点", client.get("/").text)
                    self.assertEqual(client.get("/api/health").json()["sqlite"], "ready")
                    self.assertEqual(client.get("/docs").status_code, 200)

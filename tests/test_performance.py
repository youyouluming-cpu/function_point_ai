import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from main import app
from processor.analysis_processor import analyzer
from processor.import_processor import main_graph
from processor.import_processor.parser import parse
from utils import milvus_utils


class PerformanceRegressionTest(unittest.TestCase):
    def test_legacy_summaries_and_review(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = dict(DATA_DIR=Path(folder), DATABASE=Path(folder) / "test.db")
            with patch.multiple("main", **paths), patch.multiple("config.settings", **paths):
                main_graph.initialize()
                analyzer.initialize_analysis()
                with main_graph.database() as db:
                    db.execute("ALTER TABLE rules DROP COLUMN chunk_count")
                    db.execute("ALTER TABLE analyses DROP COLUMN totals")
                    db.execute("""INSERT INTO rules(id,status,chunks) VALUES('r','ready','[{},{}]')""")
                    db.execute("""INSERT INTO analyses(id,status,points)
                                  VALUES('a','ready',?)""",
                               (json.dumps([dict(name="客户", type="ILF", ufp=7)]),))
                for _ in range(2):
                    with TestClient(app) as api:
                        api.headers["Authorization"] = "Bearer " + app.state.role_keys["PMO"]
                        self.assertEqual(api.get("/api/rules").json()[0]["total"], 2)
                        self.assertNotIn("chunk_count", api.get("/api/rules/r").json())
                        listing = api.get("/api/analysis").json()[0]
                        self.assertEqual(listing["totals"], api.get("/api/analysis/a").json()["totals"])
                        self.assertEqual(listing["totals"]["ufp"], 7)
                        self.assertNotIn("points", listing)
                        for path in ("rules", "analysis"):
                            self.assertEqual(api.get(f"/api/{path}/missing/events").status_code, 404)
                main_graph.update("r", "ready", chunks=[])
                with main_graph.database() as db:
                    self.assertEqual(db.execute("SELECT chunk_count FROM rules").fetchone()[0], 0)
                for points in ([dict(name="客户", type="ILF", ufp=10)], []):
                    saved = analyzer.save_points("a", points)
                    self.assertEqual(analyzer.list_analyses()[0]["totals"], saved["totals"])

    def test_proxy_writes_and_headers(self):
        from frontend import server

        async def check(request, *, stream):
            self.assertTrue(stream)
            self.assertEqual(request.headers["Authorization"], "Bearer test")
            self.assertNotIn("cookie", request.headers)
            self.assertEqual(json.loads(await request.aread()), {"points": []})
            return httpx.Response(200, json={"method": request.method},
                                  headers={"set-cookie": "demo=1"})

        with TestClient(server.app) as api:
            shared = server.app.state.upstream
            shared.cookies.set("demo", "1")
            with patch.object(shared, "send", side_effect=check):
                for method in ("PUT", "POST"):
                    response = api.request(method, "/api/analysis/a/points", json={"points": []},
                                           headers={"Authorization": "Bearer test"})
                    self.assertEqual(response.json()["method"], method)
                    self.assertFalse(shared.is_closed)
        self.assertTrue(shared.is_closed)

    def test_table_context(self):
        parts = parse(".md", ("## 矩阵\n### EI\n|字段|复杂度|\n|4|低|\n"
                              "### 算例\n示例说明\n## 新章\n|其他表|").encode())
        self.assertEqual([p["source"] for p in parts], ["正文 矩阵 / EI", "正文 算例", "正文 新章"])

    def test_concurrent_model_start(self):
        @lru_cache(maxsize=1)
        def cold_load():
            time.sleep(.03)
            return object()

        with patch.object(milvus_utils, "_load_model", cold_load), ThreadPoolExecutor(8) as pool:
            models = list(pool.map(lambda _: milvus_utils.get_model(), range(8)))
        self.assertEqual(cold_load.cache_info().misses, 1)
        self.assertTrue(all(m is models[0] for m in models))

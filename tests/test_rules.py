import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from main import app
from processor.import_processor.parser import parse


class RulesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for module in ("main", "config.settings"):
            context = patch.multiple(module, DATA_DIR=Path(temp.name), DATABASE=Path(temp.name)/"test.db")
            context.start()
            self.addCleanup(context.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.client.headers["Authorization"] = "Bearer " + app.state.role_keys["PMO"]
        self.addCleanup(self.client.__exit__, None, None, None)

    def upload(self, version="1", body="# 查询\nEQ-01 查询列表\nEO-02 统计总额", day="2020-01-01", name="模拟规范"):
        return self.client.post("/api/rules", data=dict(name=name, scope="演示",
            version=version, effective=day), files={"file": ("demo.md", body.encode())})

    @patch("processor.import_processor.main_graph.index_rules")
    def test_publish(self, index):
        self.assertEqual(self.client.get("/rules", follow_redirects=False).headers["location"], "http://127.0.0.1:5173/rules")
        path = "/api/rules/" + self.upload().json()["id"]
        self.assertTrue(self.upload().json()["duplicate"])
        index.assert_called_once()
        self.assertEqual(self.upload(body="变更").status_code, 409)
        self.assertIn("data: ready", self.client.get(path+"/events").text)
        chunks = self.client.get(path).json()["chunks"]
        self.assertEqual([c["kind"] for c in chunks], ["EQ","EO"])
        self.assertEqual(self.client.post(path+"/publish").status_code, 200)
        future = self.upload("2", "未来", "2099-01-01").json()["id"]
        self.assertEqual(self.client.post(f"/api/rules/{future}/publish").status_code, 409)
        index.side_effect = RuntimeError()
        failed = self.upload("3", "新规范").json()["id"]
        self.assertEqual(self.client.get("/api/rules/"+failed).json()["status"], "failed")
        self.assertEqual(self.client.get(path).json()["status"], "active")
        index.side_effect = None
        new = self.upload("3", "新规范").json()["id"]
        self.assertEqual(self.client.post(f"/api/rules/{new}/publish").status_code, 200)
        self.assertEqual(self.client.get(path).json()["status"], "inactive")
        self.assertEqual(self.client.get(path).json()["chunks"], chunks)

    @patch("processor.import_processor.main_graph.index_rules")
    def test_multiple_documents(self, index):
        first = self.upload(name="规范甲").json()["id"]
        second = self.upload(name="规范乙", body="# 其他\nEQ-09 其他条文").json()["id"]
        self.assertEqual(self.client.post(f"/api/rules/{first}/publish").status_code, 200)
        self.assertEqual(self.client.post(f"/api/rules/{second}/publish").status_code, 200)
        self.assertEqual(self.client.get(f"/api/rules/{first}").json()["status"], "active")
        self.assertEqual(self.client.get(f"/api/rules/{second}").json()["status"], "active")
        newer = self.upload(name="规范甲", version="2", body="# 新版\nEQ-01 新版").json()["id"]
        self.assertEqual(self.client.post(f"/api/rules/{newer}/publish").status_code, 200)
        self.assertEqual(self.client.get(f"/api/rules/{first}").json()["status"], "inactive")
        self.assertEqual(self.client.get(f"/api/rules/{second}").json()["status"], "active")
        self.assertEqual(self.client.get(f"/api/rules/{newer}").json()["status"], "active")

    @patch("processor.import_processor.main_graph.index_rules")
    @patch("web.search.search_rules")
    def test_search(self, search_rules, index):
        body = {"query": " 查询列表 ", "limit": 2}
        self.assertEqual(self.client.post("/api/rules/search", json=body).status_code, 409)
        active = self.upload().json()["id"]
        other = self.upload(name="另一规范", body="# 其他\nEQ-09 其他条文").json()["id"]
        self.assertEqual(self.client.post(f"/api/rules/{active}/publish").status_code, 200)
        self.assertEqual(self.client.post(f"/api/rules/{other}/publish").status_code, 200)
        hit = {"id": f"{active}_0", "task": active, "number": "EQ-01", "kind": "EQ",
               "source": "demo.md", "text": "查询列表"}
        search_rules.return_value = [hit]
        res = self.client.post("/api/rules/search", json={"query": " 查询列表 ", "limit": 2})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"rules": [
            {"id": other, "name": "另一规范", "version": "1", "scope": "演示", "effective": "2020-01-01"},
            {"id": active, "name": "模拟规范", "version": "1", "scope": "演示", "effective": "2020-01-01"},
        ], "hits": [hit]})
        self.assertEqual(search_rules.call_args.args, ([other, active], "查询列表", 2))

        for uid, audience in [(active, "产品"), (other, "开发")]:
            self.assertEqual(self.client.post(f"/api/rules/{uid}/audience",
                                              data={"audience": audience}).status_code, 200)
        for role, visible in [("产品", active), ("开发", other)]:
            headers = {"Authorization": "Bearer " + app.state.role_keys[role], "X-Role": "PMO"}
            result = self.client.post("/api/rules/search", json=body, headers=headers).json()
            self.assertEqual([r["id"] for r in result["rules"]], [visible])
            self.assertEqual(result["hits"], [hit] if visible == active else [])
            self.assertEqual(search_rules.call_args.args[0], [visible])
            self.assertEqual(self.client.get("/api/rules", headers=headers).status_code, 403)

        search_rules.return_value = []
        empty = self.client.post("/api/rules/search", json={"query": "无关内容"})
        self.assertEqual(empty.json()["hits"], [])
        self.assertEqual(search_rules.call_args.args, ([other, active], "无关内容", 5))

        self.assertEqual(self.client.post("/api/rules/search", json={"query": "  "}).status_code, 422)
        self.assertEqual(self.client.post("/api/rules/search", json={"query": "a", "limit": 11}).status_code, 422)

        def unavailable(uids, query, limit):
            raise RuntimeError("milvus down")
        search_rules.side_effect = unavailable
        with self.assertLogs("web.search", level="ERROR"):
            self.assertEqual(self.client.post("/api/rules/search", json=body).status_code, 503)

        newer = self.upload("2", "# 查询\nEQ-01 新版条文").json()["id"]

        def switched(uids, query, limit):
            self.assertEqual(uids, [other, active])
            self.client.post(f"/api/rules/{newer}/publish")
            return []
        search_rules.side_effect = switched
        res = self.client.post("/api/rules/search", json=body)
        self.assertEqual(res.status_code, 409)

        search_rules.side_effect = lambda uids, query, limit: [hit] if newer in uids else []
        res = self.client.post("/api/rules/search", json=body)
        self.assertEqual(res.status_code, 200)
        self.assertEqual([r["id"] for r in res.json()["rules"]], [other, newer])

    def test_role(self):
        self.client.headers["Authorization"] = "Bearer invalid"
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.client.post("/api/rules/1/publish").status_code, 403)
        self.assertEqual(self.client.post("/api/rules/search", json={"query": "查询"}).status_code, 403)

    def test_documents(self):
        from docx import Document
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject
        doc = Document()
        doc.add_heading("章节", 1)
        doc.add_paragraph("第一条 维护")
        buf = BytesIO()
        doc.save(buf)
        self.assertEqual(parse(".docx", buf.getvalue())[0]["number"], "第一条")
        pdf = PdfWriter()
        page = pdf.add_blank_page(400, 400)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 40 40 Td (EI-01 Input) Tj ET")
        page[NameObject("/Contents")] = pdf._add_object(stream)
        buf = BytesIO()
        pdf.write(buf)
        self.assertEqual(parse(".pdf", buf.getvalue())[0]["number"], "EI-01")
        chunks = parse(".md", "## 1. 总则\n第一条 维护\n第二条 查询".encode())
        self.assertEqual([c["text"] for c in chunks], ["第一条 维护", "第二条 查询"])
        self.assertEqual(chunks[0]["source"], "正文 1. 总则")
        with self.assertRaises(ValueError):
            parse(".txt", b" ")

    def test_chunking(self):
        chunks = parse(".md", "## 1. 总则\n1. 列出范围\n2. 统计数量\n3. 查表".encode())
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["number"], "")
        self.assertEqual(chunks[0]["source"], "正文 1. 总则")
        self.assertIn("3. 查表", chunks[0]["text"])
        with patch.multiple("processor.import_processor.parser", CHUNK_SIZE=10, CHUNK_OVERLAP=3):
            parts = parse(".md", ("## 1. 总则\n" + "甲" * 25).encode())
        self.assertEqual([len(c["text"]) for c in parts], [10, 10, 10, 4])
        self.assertTrue(parts[1]["text"].startswith(parts[0]["text"][-3:]))
        with patch.multiple("processor.import_processor.parser", CHUNK_SIZE=10, CHUNK_OVERLAP=10):
            with self.assertRaises(ValueError):
                parse(".md", "正文内容".encode())

    def test_rank_hits(self):
        from utils.milvus_utils import rank_hits
        intro = {"id": "a_0", "task": "a", "source": "正文 功能点计算与案例（IFPUG 详细计数法）",
                 "number": "", "kind": "", "text": "本文计算未调整功能点 UFP"}
        steps = {"id": "a_1", "task": "a", "source": "正文 1. 计算步骤与公式",
                 "number": "", "kind": "ILF,EIF", "text": "1. 列出范围"}
        candidates = {
            "a_0": {"entity": intro, "dense": 0.6958, "sparse": 0.1726},
            "a_1": {"entity": steps, "dense": 0.6307, "sparse": 0.2241},
        }
        self.assertEqual(rank_hits("功能点计算步骤与公式", candidates, 3), [steps, intro])
        self.assertEqual(rank_hits("功能点计算步骤与公式", candidates, 1), [steps])
        self.assertEqual(rank_hits("查询", {}, 5), [])
        dense_only = {"a_2": {"entity": dict(intro, id="a_2"), "dense": 0.4, "sparse": 0.0}}
        self.assertEqual(rank_hits("查询", dense_only, 1)[0]["id"], "a_2")

    @unittest.skipUnless(os.getenv("FP_REAL_TEST") == "1", "需显式启用真实 Milvus")
    def test_real(self):
        uid = self.upload().json()["id"]
        row = self.client.get("/api/rules/"+uid).json()
        self.assertEqual(row["status"], "ready", row["error"])

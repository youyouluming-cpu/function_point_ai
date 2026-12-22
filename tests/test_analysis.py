import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from utils.llm_utils import LLMError, parse_json


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for module in ("main", "config.settings"):
            context = patch.multiple(module, DATA_DIR=Path(temp.name), DATABASE=Path(temp.name) / "test.db")
            context.start()
            self.addCleanup(context.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.client.headers["Authorization"] = "Bearer " + app.state.role_keys["PMO"]
        self.addCleanup(self.client.__exit__, None, None, None)

    def payload(self, **extra):
        data = {"project": "演示项目", "title": "客户管理需求", "requirement": "用户需要新增客户并查看客户详情。"}
        data.update(extra)
        return data

    def test_parse_json(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json('前缀 {"a": {"b": 2}} 后缀'), {"a": {"b": 2}})
        with self.assertRaises(LLMError):
            parse_json("不是 JSON")
        with self.assertRaises(LLMError):
            parse_json("[1, 2]")

    @patch("processor.analysis_processor.analyzer.chat_json")
    @patch("processor.analysis_processor.analyzer.search_rules")
    @patch("processor.analysis_processor.analyzer._active_rules")
    def test_analysis_flow(self, active, search, chat):
        active.return_value = [{"id": "rule1", "name": "测试规范", "version": "V1.0",
                                "scope": "演示", "effective": "2020-01-01"}]
        search.return_value = [{"id": "rule1_0", "task": "rule1", "source": "正文 1. 功能点衡量什么",
                                "number": "1", "kind": "EI", "text": "功能点（Function Point）是衡量软件规模的单位。"}]
        chat.return_value = {
            "summary": "共识别 2 个候选功能点",
            "function_points": [
                {"name": "新增客户", "type": "ei", "description": "录入客户信息", "data_groups": ["客户档案"],
                 "ret": 0, "ftr": 2, "det": 12, "complexity": "中", "ufp": 4,
                 "evidence": ["C1", "C9"], "confidence": 0.9, "questions": ["是否需要唯一性校验？"]},
                {"name": "查看详情", "type": "EQ", "ret": 1, "ftr": 1, "det": 10,
                 "complexity": "中", "ufp": 4, "evidence": "C1", "confidence": 2},
                {"name": "非法类型", "type": "XX", "ufp": 5},
            ],
            "questions": ["需求未说明删除行为"],
        }
        res = self.client.post("/api/analysis", data=self.payload())
        self.assertEqual(res.status_code, 202)
        uid = res.json()["id"]
        detail = self.client.get(f"/api/analysis/{uid}").json()
        self.assertEqual(detail["status"], "ready", detail["error"])
        self.assertEqual(detail["summary"], "共识别 2 个候选功能点")
        self.assertEqual(detail["questions"], ["需求未说明删除行为"])
        self.assertEqual(len(detail["rules"]), 1)
        self.assertEqual(detail["evidence"][0]["key"], "C1")
        self.assertEqual(detail["evidence"][0]["rule_name"], "测试规范")
        points = detail["points"]
        self.assertEqual([p["name"] for p in points], ["新增客户", "查看详情"])
        self.assertEqual(points[0]["type"], "EI")
        self.assertEqual(points[0]["evidence"], ["C1"])
        self.assertEqual(points[1]["evidence"], ["C1"])
        self.assertEqual(points[1]["confidence"], 1.0)
        self.assertEqual(detail["totals"]["ufp"], 8)
        self.assertEqual(detail["totals"]["by_type"]["EI"], {"count": 1, "ufp": 4})
        self.assertEqual(search.call_args.args[0], ["rule1"])

        listing = self.client.get("/api/analysis").json()
        self.assertEqual(listing[0]["id"], uid)
        self.assertEqual(listing[0]["totals"]["count"], 2)
        self.assertNotIn("requirement", listing[0])
        self.assertIn("data: ready", self.client.get(f"/api/analysis/{uid}/events").text)

        points[0]["name"] = "新增客户档案"
        points[0]["ufp"] = 6
        res = self.client.put(f"/api/analysis/{uid}/points", json={"points": points})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["points"][0]["name"], "新增客户档案")
        self.assertEqual(res.json()["totals"]["ufp"], 10)

    @patch("processor.analysis_processor.analyzer.chat_json")
    @patch("processor.analysis_processor.analyzer.search_rules")
    @patch("processor.analysis_processor.analyzer._active_rules")
    def test_docx_upload(self, active, search, chat):
        from docx import Document
        doc = Document()
        doc.add_heading("客户管理", 1)
        doc.add_paragraph("业务人员可以新增客户，并查询客户详情。")
        buf = BytesIO()
        doc.save(buf)
        active.return_value = [{"id": "rule1", "name": "测试规范", "version": "V1.0",
                                "scope": "演示", "effective": "2020-01-01"}]
        search.return_value = []
        chat.return_value = {"summary": "ok", "function_points": [], "questions": []}
        res = self.client.post("/api/analysis", data={"project": "项目", "title": "客户管理"},
                               files={"file": ("req.docx", buf.getvalue())})
        self.assertEqual(res.status_code, 202)
        detail = self.client.get(f"/api/analysis/{res.json()['id']}").json()
        self.assertEqual(detail["status"], "ready", detail["error"])
        self.assertEqual(detail["filename"], "req.docx")
        self.assertIn("新增客户", detail["requirement"])
        prompt = chat.call_args.args[0][1]["content"]
        self.assertIn("【需求文档】", prompt)
        self.assertIn("新增客户", prompt)

    def test_validation_and_role(self):
        self.assertEqual(self.client.post("/api/analysis", data=self.payload(project=" ")).status_code, 422)
        self.assertEqual(self.client.post("/api/analysis", data=self.payload(requirement="")).status_code, 422)
        res = self.client.post("/api/analysis", data=self.payload(), files={"file": ("a.exe", b"x")})
        self.assertEqual(res.status_code, 415)
        self.assertEqual(self.client.get("/api/analysis/missing").status_code, 404)
        self.assertEqual(self.client.put("/api/analysis/missing/points", json={"points": []}).status_code, 404)
        self.client.headers["Authorization"] = "Bearer invalid"
        self.assertEqual(self.client.post("/api/analysis", data=self.payload()).status_code, 403)
        self.assertEqual(self.client.get("/api/analysis").status_code, 403)

    @patch("processor.analysis_processor.analyzer.chat_json")
    @patch("processor.analysis_processor.analyzer.search_rules")
    @patch("processor.analysis_processor.analyzer._active_rules")
    def test_failures(self, active, search, chat):
        active.side_effect = ValueError("暂无生效规范，请先在规范知识库发布版本")
        uid = self.client.post("/api/analysis", data=self.payload()).json()["id"]
        detail = self.client.get(f"/api/analysis/{uid}").json()
        self.assertEqual(detail["status"], "failed")
        self.assertIn("暂无生效规范", detail["error"])
        self.assertEqual(self.client.put(f"/api/analysis/{uid}/points", json={"points": []}).status_code, 409)

        active.side_effect = None
        active.return_value = [{"id": "rule1", "name": "测试规范", "version": "V1.0",
                                "scope": "演示", "effective": "2020-01-01"}]
        search.return_value = []
        chat.side_effect = LLMError("大模型接口返回 401：invalid key")
        uid = self.client.post("/api/analysis", data=self.payload()).json()["id"]
        detail = self.client.get(f"/api/analysis/{uid}").json()
        self.assertEqual(detail["status"], "failed")
        self.assertIn("identifying", detail["error"])
        self.assertIn("401", detail["error"])


if __name__ == "__main__":
    unittest.main()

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
        self.client = TestClient(app, headers={"X-Role": "PMO"})
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def upload(self, version="1", body="# 查询\nEQ-01 查询列表\nEO-02 统计总额", day="2020-01-01"):
        return self.client.post("/api/rules", data=dict(name="模拟规范", scope="演示",
            version=version, effective=day), files={"file": ("demo.md", body.encode())})

    @patch("processor.import_processor.main_graph.index_rules")
    def test_publish(self, index):
        self.assertEqual(self.client.get("/rules").status_code, 200)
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

    def test_role(self):
        self.client.headers["X-Role"] = "user"
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.client.post("/api/rules/1/publish").status_code, 403)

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
        with self.assertRaises(ValueError):
            parse(".txt", b" ")

    @unittest.skipUnless(os.getenv("FP_REAL_TEST") == "1", "需显式启用真实 Milvus")
    def test_real(self):
        uid = self.upload().json()["id"]
        row = self.client.get("/api/rules/"+uid).json()
        self.assertEqual(row["status"], "ready", row["error"])

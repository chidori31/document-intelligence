import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

from api import create_app
from search import init


class UploadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "index.db"
        with closing(sqlite3.connect(path)) as db:
            init(db)
        self.client = TestClient(create_app(path, {"local": "a", "other": "b"}, writers=frozenset({"local"})))
        self.addCleanup(self.client.close)
        self.client.headers["Authorization"] = "Bearer local"

    def upload(self, kind, data):
        r = self.client.post("/documents?format=" + kind, content=data)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["file"]

    def ask(self, question):
        return self.client.post("/ask", json={"question": question}).json()["evidence"]

    def test_scoped_and_general_sources(self):
        project = self.upload("txt", "Проект Север. Срок поставки: 14 дней.\nДепозит 900 рублей.".encode())
        contract = Document()
        contract.add_paragraph("Депозит 550 рублей.")
        contract.add_paragraph("Срок поставки: 8 дней.")
        buf = io.BytesIO()
        contract.save(buf)
        general = self.upload("docx", buf.getvalue())
        self.assertEqual([x["file"] for x in self.ask("Какой депозит?")], [general])
        self.assertEqual([x["file"] for x in self.ask("Срок поставки?")], [general])
        self.assertEqual([x["file"] for x in self.ask("Срок поставки Север?")], [project])
        self.assertFalse(self.ask("Депозит Север?"))
        self.assertFalse(self.ask("Депозит проекта Полюс?"))
        ledgers = []
        for amount in (17, 23):
            wb = Workbook()
            sheet = wb.active
            assert sheet is not None
            sheet.append(["Проект", "Сумма, RUB"])
            sheet.append(["Север", amount])
            buf = io.BytesIO()
            wb.save(buf)
            wb.close()
            ledgers.append(self.upload("xlsx", buf.getvalue()))
        report = self.client.post("/reports/ledgers", json={"files": ledgers}).json()
        self.assertEqual(report["totals_kopecks"], {"Север": "4000"})
        for kind, code in (("exe", 415), ("docx", 422), ("xlsx", 422), ("pdf", 422)):
            self.assertEqual(self.client.post("/documents?format=" + kind, content=b"bad").status_code, code)
        self.assertEqual(len(self.client.get("/documents").json()), 4)
        self.client.headers["Authorization"] = "Bearer other"
        self.assertFalse(self.ask("Какой депозит?"))
        self.assertFalse(self.ask("Срок поставки Север?"))

    @unittest.skipUnless(os.getenv("RUN_OCR_DOCKER") == "1", "needs Docker OCR")
    @patch.dict(os.environ, DOCUMENT_OCR="docker")
    def test_scan_uploads(self):
        font = ImageFont.truetype(os.getenv("OCR_TEST_FONT", "arial.ttf"), 58)
        with Image.new("RGB", (1300, 500), "white") as image:
            ImageDraw.Draw(image).text((60, 100), "Депозит 550 рублей.", font=font, fill="black")
            for kind in ("png", "jpeg", "pdf"):
                buf = io.BytesIO()
                image.save(buf, format=kind.upper(), resolution=150)
                name = self.upload(kind, buf.getvalue())
                self.assertIn(name, [x["file"] for x in self.ask("Какой депозит?")])

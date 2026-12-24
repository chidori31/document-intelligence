import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from api import create_app
from readers import passages_from
from search import init, replace_document


class LedgerTests(unittest.TestCase):
    def test_multi_workbook_report(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "index.db"
            with closing(sqlite3.connect(path)) as db:
                init(db)
                for name, org, amount in [
                    ("jan", "a", 19.9),
                    ("feb", "a", "0,11"),
                    ("missing", "a", None),
                    ("bad", "a", 1.001),
                    ("private", "b", 500),
                ]:
                    source = root / (name + ".xlsx")
                    book = Workbook()
                    sheet = book.active
                    assert sheet is not None
                    sheet.title = "Оплата"
                    sheet.append(["Проект", "Сумма, RUB"])
                    sheet.append(["Маяк", amount])
                    sheet.append(["Бриз", 5])
                    book.save(source)
                    book.close()
                    replace_document(db, org, name, passages_from(source))
            with TestClient(create_app(path, {"local": "a"})) as client:

                def report(other):
                    return client.post("/reports/ledgers", json={"files": ["jan", other]})

                self.assertEqual(report("feb").status_code, 401)
                client.headers["Authorization"] = "Bearer local"
                result = report("feb").json()
                self.assertEqual(result["totals_kopecks"], {"Маяк": "2001", "Бриз": "1000"})
                self.assertEqual(len(result["evidence"]), 4)
                self.assertEqual(result["evidence"][2]["locator"], "Оплата!B2")
                for invalid in ("jan", "private", "unknown", "bad", "missing"):
                    self.assertEqual(report(invalid).status_code, 422)

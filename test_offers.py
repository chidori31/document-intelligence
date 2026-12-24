import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from api import create_app
from offers import HEADER
from readers import passages_from
from search import init, replace_document


class QuoteTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "index.db"
        self.db = self.enterContext(closing(sqlite3.connect(path)))
        init(self.db)
        doc = Document()
        table = doc.add_table(rows=3, cols=3)
        for i, line in enumerate([HEADER, "A | 2 | 10,05", "B | 1 | 1.01"]):
            for j, value in enumerate(line.split(" | ")):
                table.cell(i, j).text = value
        doc.save(str(root / "a.docx"))
        replace_document(self.db, "org", "a", passages_from(root / "a.docx"))
        self.put("b", "B | 1 | 1", "A | 2 | 9.99")
        app = create_app(path, {"reader": "org", "limited": "org"},
                         grants={"reader": "*", "limited": ["a"]})
        self.client = self.enterContext(TestClient(app))

    def put(self, file, *lines):
        replace_document(self.db, "org", file, [(str(i), x) for i, x in enumerate([HEADER, *lines])])

    def compare(self, files, token="reader"):
        return self.client.post("/reports/offers", json={"files": files},
                                headers={"Authorization": "Bearer " + token})

    def test_exact_costs_and_scope(self):
        report = self.compare(["a", "b"]).json()
        self.assertEqual(report["status"], "same_basket")
        self.assertEqual(report["offers"], [{"file": "b", "kopecks": "2098"}, {"file": "a", "kopecks": "2111"}])
        self.assertEqual(len(report["evidence"]), 6)
        self.assertEqual(report["evidence"][1]["locator"], "table:1/row:2")
        self.assertEqual(self.compare(["a", "b"], "limited").status_code, 422)
        self.assertEqual(self.compare(["a", "a"]).status_code, 422)

    def test_no_ranking_with_different_quantities(self):
        self.put("c", "B | 2 | 0.01")
        report = self.compare(["a", "c"]).json()
        self.assertEqual(report["status"], "different_baskets")
        self.assertEqual(report["differences"], ["A", "B"])
        self.assertEqual(report["offers"][0]["file"], "a")

    def test_invalid_offer_and_large_totals(self):
        for line in ["=X | 1 | 1", "A | 1 | 1", "B | 2 | 2 USD", "B | 0 | 10", "C | 1 | 1.999"]:
            self.put("c", "A | 1 | 2", line)
            self.assertEqual(self.compare(["a", "c"]).status_code, 422)
        self.put("c", "Z | 9999999 | 999999999999.99")
        result = self.compare(["a", "c"]).json()
        self.assertEqual(result["offers"][1]["kopecks"], str(9999999 * 99999999999999))

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "lab.db"
        self.email = "fixture@example.org"
        with closing(sqlite3.connect(path)) as db:
            init(db)
            for org in ("a", "b"):
                replace_document(
                    db,
                    org,
                    self.email,
                    [
                        (
                            "+7 (900) 123-45-67",
                            "Срок поставки: 10 дней. Получатель: "
                            + self.email
                            + " ИНН 123456789012 паспорт 1234 567890 Bearer xyz 1111 2222 3333 4444",
                        ),
                    ],
                )
                replace_document(
                    db,
                    org,
                    "contract",
                    [
                        ("§2", "Проект Дом. Комплектация: кабель " + self.email + "."),
                    ],
                )
            for idx in ("1", "2"):
                replace_document(
                    db,
                    "a",
                    idx + self.email,
                    [
                        ("S!A1", "Проект"),
                        ("S!B1", "Сумма, RUB"),
                        ("S!A2", idx + self.email),
                        ("S!B2", "890012345.67"),
                    ],
                )
        self.client = TestClient(create_app(path, {"a": "a", "b": "b"}))
        self.addCleanup(self.client.close)
        self.client.headers["Authorization"] = "Bearer a"

    def test_scoped_citations_and_answers(self):
        response = self.client.get("/delivery-terms")
        file, locator, body = response.json()["sources"][0]
        self.assertNotIn("fixture", response.text)
        self.assertNotIn("900", locator)
        for tag in ("[EMAIL]", "[ID]", "[CARD]", "[SECRET]", "10 дней"):
            self.assertIn(tag, body)
        params = {"file": file, "locator": locator}
        self.assertEqual(self.client.get("/source", params=params).json()["body"], body)
        other = self.client.get(
            "/source", params=params, headers={"Authorization": "Bearer b"}
        )
        self.assertEqual(other.status_code, 404)
        for response in (
            self.client.get("/projects/Дом/facts/contents"),
            self.client.post("/ask", json={"question": "Кто получатель?"}),
        ):
            self.assertIn("[EMAIL]", response.text)
            self.assertNotIn("fixture", response.text)
        invalid = self.client.post("/ask", json={"question": [self.email]})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("fixture", invalid.text)

    def test_ledger_keys_do_not_merge_or_change_amounts(self):
        docs = self.client.get("/documents")
        self.assertNotIn("fixture", docs.text)
        files = [d["file"] for d in docs.json() if d["count"] == 4]
        report = self.client.post("/reports/ledgers", json={"files": files})
        self.assertNotIn("fixture", report.text)
        self.assertEqual(
            list(report.json()["totals_kopecks"].values()), ["89001234567"] * 2
        )

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


class GrantsTests(unittest.TestCase):
    def test_revocation_after_reload_and_foreign_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            name = "hidden@example.org"
            with closing(sqlite3.connect(path)) as db:
                init(db)
                replace_document(db, "org", name, [("1", "restricted")])
            tokens = {"reader": "org"}
            headers = {"Authorization": "Bearer reader"}
            with TestClient(
                create_app(path, tokens, grants={"reader": [name]}), headers=headers
            ) as c:
                alias = c.get("/documents").json()[0]["file"]
                params = {"file": alias, "locator": "1"}
                response = c.get("/source", params=params)
                self.assertEqual(response.json(), {"body": "restricted"})
                self.assertIn("no-store", response.headers["Cache-Control"])
            with TestClient(create_app(path, tokens, grants={}), headers=headers) as c:
                self.assertEqual(c.get("/source", params=params).status_code, 404)
                self.assertEqual(c.get("/documents").json(), [])

    def test_scoped_index(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            with closing(sqlite3.connect(path)) as db:
                init(db)
                for name, days in [("public", 10), ("annex", 10), ("private", 99)]:
                    replace_document(
                        db,
                        "org",
                        name,
                        [("1", f"Проект Дом. Срок поставки: {days} дней.")],
                    )
                replace_document(db, "other", "public", [("1", "outside")])
                for name in ("sheet", "secret"):
                    replace_document(
                        db,
                        "org",
                        name,
                        [
                            ("S!A1", "Проект"),
                            ("S!B1", "Сумма, RUB"),
                            ("S!A2", "Дом"),
                            ("S!B2", "5"),
                        ],
                    )
            tokens = dict.fromkeys(["owner", "reader", "none"], "org")
            grants = {"reader": ["public", "annex", "sheet"], "owner": "*"}
            with TestClient(
                create_app(path, tokens, writers=frozenset(tokens), grants=grants)
            ) as c:
                c.headers["Authorization"] = "Bearer reader"
                self.assertEqual(len(c.get("/documents").json()), 3)
                self.assertFalse(c.get("/permissions").json()["upload"])
                self.assertEqual(c.post("/documents", content=b"x").status_code, 403)
                self.assertEqual(
                    c.get("/source?file=private&locator=1").status_code, 404
                )
                self.assertEqual(
                    c.get("/delivery-terms").json()["status"], "consistent"
                )
                self.assertEqual(
                    c.get("/projects/Дом/facts/delivery").json()["status"], "supported"
                )
                query = {"question": "Срок поставки Дом?"}
                report = {"files": ["sheet", "secret"]}
                self.assertEqual(
                    c.post("/ask", json=query).json()["status"], "supported"
                )
                self.assertEqual(
                    c.post("/reports/ledgers", json=report).status_code, 422
                )
                c.headers["Authorization"] = "Bearer owner"
                self.assertEqual(
                    c.post("/ask", json=query).json()["status"], "conflict"
                )
                self.assertEqual(
                    c.post("/reports/ledgers", json=report).status_code, 200
                )
                c.headers["Authorization"] = "Bearer none"
                self.assertEqual(c.get("/documents").json(), [])
                self.assertEqual(c.post("/ask", json=query).json()["evidence"], [])
                self.assertEqual(
                    c.get("/source?file=public&locator=1").status_code, 404
                )
            with self.assertRaises(ValueError):
                create_app(path, tokens, grants={"owner": None})

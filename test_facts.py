import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


class FactTests(unittest.TestCase):
    def test_scoped_facts_and_refusal_over_http(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lab.db"
            with closing(sqlite3.connect(path)) as db:
                init(db)
                replace_document(
                    db,
                    "a",
                    "terms",
                    [
                        ("1", "Проект Исток. Срок поставки: 5 дней."),
                        ("2", "Проект Исток. Срок поставки: 7 дней."),
                        ("3", "Проект Исток. Аванс обсуждается."),
                        ("4", "Проект Исток Север. Аванс: 500 рублей."),
                        ("5", "Проект Исток. Страховка груза: отсутствует."),
                    ],
                )
                replace_document(db, "b", "invoice", [("1", "Проект Исток. Аванс: 300 рублей.")])
            with TestClient(create_app(path, {"alice": "a", "bob": "b"})) as client:
                url = "/projects/Исток/facts/"
                self.assertEqual(client.get(url + "advance").status_code, 401)
                client.headers["Authorization"] = "Bearer alice"
                self.assertEqual(client.get(url + "advance?org=b").status_code, 400)
                self.assertEqual(
                    client.get(url + "advance").json(), {"status": "insufficient_evidence", "evidence": []}
                )
                delivery = client.get(url + "delivery").json()
                self.assertEqual(delivery["status"], "conflict")
                self.assertEqual({row["value"] for row in delivery["evidence"]}, {"5 дней", "7 дней"})
                self.assertEqual(client.get(url + "insurance").json()["evidence"][0]["value"], "отсутствует")
                client.headers["Authorization"] = "Bearer bob"
                self.assertEqual(
                    client.get(url + "advance").json()["evidence"],
                    [{"file": "invoice", "locator": "1", "value": "300 рублей"}],
                )

    def test_conflict_after_hundred_matches_and_longer_project_name(self):
        from facts import ask

        with closing(sqlite3.connect(":memory:")) as db:
            init(db)
            replace_document(
                db, "a", "base", [(str(i), "Проект Исток. Аванс: 500 рублей.") for i in range(101)]
            )
            replace_document(
                db,
                "a",
                "update",
                [
                    ("1", "Проект Исток. Аванс: 700 рублей."),
                    ("2", "Проект Исток Север. Аванс: 900 рублей."),
                ],
            )
            self.assertEqual(ask(db, "a", "Аванс Исток?")["status"], "conflict")
            self.assertEqual(ask(db, "a", "Аванс Исток Север?")["evidence"][0]["value"], "900 рублей")
            self.assertFalse(ask(db, "a", "Аванс Исток Север и Исток?")["evidence"])

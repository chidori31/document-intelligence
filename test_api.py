import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


class ScopeTests(unittest.TestCase):
    def test_token_binds_collection_and_prevents_query_override(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "document.db"
            with closing(sqlite3.connect(filename)) as db:
                init(db)
                replace_document(db, "a", "a-contract", [("§1", "Срок поставки: 10 дней.")])
                replace_document(db, "a", "a-annex", [("§1", "Срок поставки: 11 дней.")])
                replace_document(db, "b", "b-contract", [("§1", "Срок поставки: 99 дней.")])
                replace_document(db, "b", "b-annex", [("§1", "Срок поставки: 98 дней.")])
            with TestClient(create_app(filename, {"test-a": "a", "test-b": "b"})) as client:
                self.assertEqual(client.get("/delivery-terms").status_code, 401)
                header = {"Authorization": "Bearer test-a"}
                result = client.get("/delivery-terms", headers=header)
                self.assertEqual(result.status_code, 200)
                self.assertEqual({source["days"] for source in result.json()["evidence"]}, {10, 11})
                other = client.get("/delivery-terms", headers={"Authorization": "Bearer test-b"})
                self.assertEqual({source["days"] for source in other.json()["evidence"]}, {98, 99})
                self.assertEqual(client.get("/delivery-terms?org=b", headers=header).status_code, 400)

    def test_scoped_browser_upload_and_source(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "document.db"
            with closing(sqlite3.connect(filename)) as db:
                init(db)
            tokens = {"viewer": "a", "write": "a", "outside": "b"}
            with TestClient(create_app(filename, tokens, writers=frozenset({"write"}))) as client:
                self.assertEqual(client.get("/documents").status_code, 401)
                client.headers["Authorization"] = "Bearer viewer"
                self.assertEqual(client.post("/documents", content=b"data").status_code, 403)
                client.headers["Authorization"] = "Bearer write"
                self.assertEqual(client.post("/documents", content=b"\xff").status_code, 422)
                self.assertEqual(client.post("/documents", content=b"a" * 1048577).status_code, 413)
                added = client.post("/documents", content="Проект Север. Аванс: 800 рублей.".encode())
                self.assertEqual(added.status_code, 201)
                source = {"file": added.json()["file"], "locator": "line:1"}
                client.headers["Authorization"] = "Bearer viewer"
                self.assertEqual(client.get("/documents").json(), [added.json()])
                self.assertIn("800", client.get("/source", params=source).json()["body"])
                client.headers["Authorization"] = "Bearer outside"
                self.assertEqual(client.get("/documents").json(), [])
                self.assertEqual(client.get("/source", params=source).status_code, 404)

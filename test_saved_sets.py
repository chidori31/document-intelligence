import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


class SavedSetTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        with closing(sqlite3.connect(self.path)) as db:
            init(db)
            for name, days in [("a", 9), ("b", 15)]:
                replace_document(db, "org", name, [("1", f"Проект Север. Срок поставки: {days} дней.")])
            replace_document(db, "foreign", "c", [("1", "Private")])

    def client(self, token, files):
        app = create_app(self.path, {"admin": "org", "reader": "org", "other": "foreign"},
                         writers=frozenset({"admin", "other"}), grants={"admin": "*", "reader": files, "other": "*"})
        return TestClient(app, headers={"Authorization": "Bearer " + token})

    def test_scoped_reads_restart_revocation_and_removal(self):
        with self.client("admin", []) as c:
            body = {"name": "Основной", "files": ["a"]}
            identity = c.post("/collections", json=body).json()["id"]
            self.assertEqual(c.post("/collections", json=body).status_code, 409)
            self.assertEqual(c.post("/collections", json={"name": "X", "files": ["c"]}).status_code, 422)
            self.assertEqual(c.get("/delivery-terms").json()["status"], "conflict")
        route = "/collections/" + identity
        headers = {"X-Collection": identity}
        with self.client("reader", ["a", "b"]) as c:
            self.assertEqual(c.get("/collections").json(), [{"id": identity, "name": "Основной"}])
            self.assertEqual(c.delete(route).status_code, 403)
            self.assertEqual(c.post("/collections", json=body).status_code, 403)
            self.assertEqual(c.get("/documents", headers=headers).json(), [{"file": "a", "count": 1}])
            data = c.post("/ask", json={"question": "Срок поставки проекта Север?"}, headers=headers).json()
            self.assertEqual(data["evidence"][0]["days"], 9)
            self.assertEqual(len(data["evidence"]), 1)
            self.assertEqual(c.get("/source?file=b&locator=1", headers=headers).status_code, 404)
        for token in ("reader", "other"):
            with self.client(token, ["b"]) as c:
                self.assertEqual(c.get("/collections").json(), [])
                self.assertEqual(c.get("/documents", headers=headers).status_code, 404)
        with self.client("admin", []) as c:
            self.assertEqual(c.delete(route).status_code, 200)
            self.assertEqual(c.get("/documents", headers=headers).status_code, 404)
            self.assertEqual(len(c.get("/documents").json()), 2)

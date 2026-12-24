import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import create_app
from search import init


class ProbeTests(unittest.TestCase):
    def test_request_log_uses_templates_and_server_generated_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Path(folder) / "missing", {"hidden-token": "hidden-org"})
            with TestClient(app, headers={"Authorization": "Bearer hidden-token",
                                          "X-Request-ID": "hidden-header"}) as client:
                with self.assertLogs("uvicorn.error.document_requests", level="INFO") as logs:
                    responses = [
                        client.get("/hidden-file?question=hidden-question"),
                        client.delete("/collections/hidden-set"),
                        client.post("/ask", json={"question": "hidden-body"}),
                    ]
                records = [json.loads(row.getMessage()) for row in logs.records]
                self.assertEqual([row["status"] for row in records], [404, 403, 503])
                self.assertEqual([row["route"] for row in records],
                                 ["unmatched", "/collections/{identity}", "/ask"])
                self.assertNotIn("hidden", str(records))
                ids = [r.headers["x-request-id"] for r in responses]
                self.assertEqual(len(set(ids)), 3)
                self.assertEqual(ids, [row["request_id"] for row in records])

    @patch("api.parse_upload", return_value=[("p1", "fixture")])
    def test_missing_index_cannot_be_recreated_by_requests(self, parser):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.db"
            app = create_app(path, {"writer": "org"}, writers=frozenset({"writer"}))
            with TestClient(app, headers={"Authorization": "Bearer writer"}) as client:
                for response in (
                    client.get("/documents"), client.post("/ask", json={"question": "Example?"}),
                    client.get("/collections"),
                    client.post("/documents", content=b"fixture"),
                    client.post("/collections", json={"name": "Demo", "files": ["a"]}),
                    client.delete("/collections/demo"),
                ):
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json(), {"detail": "Index unavailable"})
                    self.assertIn("no-store", response.headers["cache-control"])
                self.assertFalse(path.exists())
                parser.assert_called_once()
                path.write_bytes(b"bad sqlite file content" * 20)
                self.assertEqual(client.get("/documents").status_code, 503)
                path.unlink()
                with closing(sqlite3.connect(path)) as db:
                    init(db)
                    db.commit()
                self.assertEqual(client.get("/documents").json(), [])

    def test_outage_and_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "private-name.db"
            with TestClient(create_app(path, {"secret": "org"})) as client:
                self.assertEqual(client.get("/health").status_code, 200)
                response = client.get("/ready")
                self.assertEqual(response.status_code, 503)
                self.assertNotIn(path.name, response.text)
                self.assertFalse(path.exists())
                path.write_bytes(b"malformed database contents")
                self.assertEqual(client.get("/ready").status_code, 503)
                path.unlink()
                with closing(sqlite3.connect(path)) as db:
                    init(db)
                    db.commit()
                self.assertEqual(client.get("/ready").status_code, 200)
                self.assertEqual(client.get("/documents").status_code, 401)
                path.unlink()
                self.assertEqual(client.get("/ready").status_code, 503)
                self.assertEqual(client.get("/health").status_code, 200)

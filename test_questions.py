import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from api import create_app
from evaluate_portfolio import build_corpus
from search import init, replace_document


def expected_values(case):
    """Check the synthetic contract values separately from the answer extractor."""
    expected = {}
    for locator in case["expected"]:
        _, number, source = locator.split("-", 2)
        i = int(number)
        expected[locator] = {
            "contract:§2": f"{8 + i} календарных дней",
            "amendment:§1": f"{11 + i} календарных дней",
            "service:§1": f"{12 + i} месяцев",
            "invoice:B2": f"{10000 + 1375 * i} рублей",
            "packing:§1": "кабель питания и калибровочный сертификат",
        }[source]
    return expected


def evaluate():
    docs, private, cases = build_corpus()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "lab.db"
        with closing(sqlite3.connect(path)) as db:
            init(db)
            for org, corpus in (("a", docs), ("b", private)):
                for name, passages in corpus.items():
                    replace_document(db, org, name, passages)
        with TestClient(create_app(path, {"local": "a"})) as client:
            assert client.post("/ask", json={"question": "test"}).status_code == 401
            client.headers.update({"Authorization": "Bearer local"})
            frozen = json.loads(Path(__file__).with_name("free_questions.json").read_text("utf-8-sig"))
            for group, items in [
                ("original", [(case["question"], expected_values(case)) for case in cases]),
                ("additional", frozen),
            ]:
                for question, expected in items:
                    start = perf_counter()
                    response = client.post("/ask", json={"question": question})
                    response.raise_for_status()
                    result = response.json()
                    elapsed = (perf_counter() - start) * 1000
                    values = {e["file"] + ":" + e["locator"]: e["value"] for e in result["evidence"]}
                    status = ("insufficient_evidence", "supported", "conflict")[len(expected)]
                    ok = values == expected and result["status"] == status and len(values) == len(result["evidence"])
                    for row in result["evidence"]:
                        params = {"file": row["file"], "locator": row["locator"]}
                        source = client.get("/source", params=params)
                        source.raise_for_status()
                        ok &= row["value"] in source.json()["body"]
                    yield {
                        "group": group,
                        "question": question,
                        "expected": expected,
                        "actual": result,
                        "ok": ok,
                        "ms": elapsed,
                    }


class Questions(unittest.TestCase):
    def test_questions(self):
        rows = list(evaluate())
        self.assertEqual(len(rows), 114)
        self.assertEqual([row for row in rows if not row["ok"]], [])

    def test_clause_citations(self):
        from evaluate_free import evaluate as check_clauses

        self.assertEqual([row for row in check_clauses() if not row["ok"]], [])


if __name__ == "__main__":
    print(json.dumps(list(evaluate()), ensure_ascii=False))

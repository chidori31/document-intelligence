"""Transfer evaluation. Do not tune the development threshold on this file."""
import argparse
import hashlib
import json
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from api import create_app
from evaluate_portfolio import compare_dense, evaluate, percentile95
from search import init, replace_document


def load():
    raw = Path(__file__).with_name("transfer_v1.json").read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != "b37a642d0bf14858bbaa95b52d22dae0fcb89dfba88dbf71c079a1bae9a450a6":
        raise ValueError("Frozen evaluation set changed")
    data = json.loads(raw)
    return data["docs"], data["foreign"], data["cases"]


def check_answers(client, cases, *, simulate_confirmation=False):
    results = []
    for case in cases:
        start = perf_counter()
        response = client.post("/ask", json={"question": case["question"]})
        elapsed = (perf_counter() - start) * 1000
        response.raise_for_status()
        body = response.json()
        confirmed = None
        if simulate_confirmation and body.get("suggestions") and not body["evidence"]:
            # Simulate an explicit selection by the user. Never choose by answer value.
            prefix = {"advance": "Какой аванс", "warranty": "Какой срок гарантии"}.get(case["kind"])
            choices = [q for q in body["suggestions"] if prefix and q.startswith(prefix)]
            if len(choices) == 1:
                confirmed = choices[0]
                start = perf_counter()
                response = client.post("/ask", json={"question": confirmed})
                elapsed += (perf_counter() - start) * 1000
                body = response.raise_for_status().json()
        evidence = body["evidence"]
        actual = {f"{r['file']}:{r['locator']}": r["value"] for r in evidence}
        expected = case["expected"]
        status = ("insufficient_evidence", "supported", "conflict")[len(expected)]
        for row in evidence:
            source = client.get("/source", params={k: row[k] for k in ("file", "locator")})
            source.raise_for_status()
            if row["value"] not in source.json()["body"]:
                raise ValueError("Answer not supported by cited source")
        ok = body["status"] == status and actual == expected and len(evidence) == len(expected)
        outcome = "correct" if ok else "false_refusal" if not evidence else "wrong_evidence"
        results.append({"question": case["question"], "kind": case["kind"], "expected": expected,
                        "status": body["status"], "values": actual, "outcome": outcome,
                        "clarification": body.get("reason"), "ms": elapsed, "confirmed": confirmed})
    return results


def answers(docs, foreign, cases, *, simulate_confirmation=False):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "transfer.db"
        with closing(sqlite3.connect(path)) as db:
            init(db)
            for org, files in [("local", docs), ("foreign", foreign)]:
                for name, chunks in files.items():
                    replace_document(db, org, name, chunks)
        with TestClient(create_app(path, {"trial": "local"}), headers={"Authorization": "Bearer trial"}) as client:
            rows = check_answers(client, cases, simulate_confirmation=simulate_confirmation)
    return {"by_kind": {k: Counter(r["outcome"] for r in rows if r["kind"] == k)
                        for k in sorted({c["kind"] for c in cases})},
            "p95_ms": percentile95([r["ms"] for r in rows]), "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    documents, private, labels = load()
    queries = [dict(c, expected=list(c["expected"])) for c in labels]
    result = evaluate((documents, private, queries), "transfer_v1")
    result["dense_comparison"] = compare_dense(args.model, result, documents)
    result["answers"] = answers(documents, private, labels)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

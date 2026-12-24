"""Recompute top-1 hits and full top-5 evidence by question type from saved runs."""
import json
import sys
from collections import defaultdict
from pathlib import Path


def breakdown(cases, reranked):
    results = {r["question"]: r["ranking"] for r in reranked}
    questions = {r["question"] for r in cases}
    if len(questions) != len(cases) or len(results) != len(reranked) or questions != results.keys():
        raise ValueError("Runs must contain the same unique questions")
    groups = defaultdict(list)
    for row in cases:
        expected = set(row["expected"])
        if not expected:
            continue
        rankings = {"BM25": row["ranking"], "E5": row["dense"]["ranking"],
                    "RRF": row["rrf"]["ranking"], "rerank": results[row["question"]]}
        if sorted(rankings["RRF"][:10]) != sorted(rankings["rerank"][:10]):
            raise ValueError("Reranking changed the candidate pool")
        for method, ids in rankings.items():
            groups[row["kind"], len(expected), method].append(
                (bool(expected.intersection(ids[:1])), expected.issubset(ids[:5])))
    for (kind, sources, method), rows in sorted(groups.items()):
        yield {"kind": kind, "sources": sources, "method": method, "n": len(rows),
                   "hit1": sum(r[0] for r in rows), "complete5": sum(r[1] for r in rows)}


if __name__ == "__main__":
    a, b = [json.loads(Path(p).read_text(encoding="utf-8-sig")) for p in sys.argv[1:]]
    print(json.dumps(list(breakdown(a["cases"], b["rows"])), indent=2))

"""Reproduce the exact cosine ranking in an isolated persistent pgvector container."""
import argparse
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from statistics import mean

import numpy as np
import psycopg

from compare_rankings import local_e5_embed
from evaluate_portfolio import percentile95, score
from evaluate_transfer import load

IMAGE = "pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=180).strip()


def connect(container, password):
    port = int(docker("port", container, "5432/tcp").rsplit(":", 1)[1])
    for _ in range(40):
        try:
            return psycopg.connect(host="127.0.0.1", port=port, password=password, user="postgres",
                                   dbname="postgres", connect_timeout=2)
        except psycopg.OperationalError:
            time.sleep(0.5)
    raise TimeoutError("pgvector did not become ready")


def encode(vector):
    return json.dumps(vector, separators=(",", ":"), allow_nan=False)


def rank(db, vector, org="local", user="viewer"):
    return [row[0] for row in db.execute("""
        SELECT v.file || ':' || v.locator AS citation
        FROM passages v JOIN permissions p USING (org, file)
        WHERE v.org = %s AND p.reader = %s
        ORDER BY v.embedding <=> %s::vector, v.file COLLATE "C", v.locator COLLATE "C" LIMIT 10
    """,
        (org, user, encode(vector)))]


def evaluate(model):
    docs, foreign, cases = load()
    rows = [(file, loc, text) for file, items in docs.items() for loc, text in items]
    others = [(file, loc, text) for file, items in foreign.items() for loc, text in items]
    vectors, _ = local_e5_embed(model, [r[2] for r in rows] + [c["question"] for c in cases], len(rows))
    foreign_vectors, _ = local_e5_embed(model, [r[2] for r in others], len(others))
    matrix = np.asarray(vectors, dtype=np.float64)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    similarities = matrix[len(rows):] @ matrix[:len(rows)].T
    password = secrets.token_hex(24)
    container = subprocess.check_output(
        ["docker", "run", "--rm=false", "-d", "-e", "POSTGRES_PASSWORD",
         "-p", "127.0.0.1::5432", IMAGE],
        env=dict(os.environ, POSTGRES_PASSWORD=password), text=True, timeout=180,
    ).strip()
    try:
        with connect(container, password) as db:
            db.execute("CREATE EXTENSION vector")
            db.execute("""CREATE TABLE passages(org text, file text, locator text,
                       embedding vector(384) NOT NULL, PRIMARY KEY(org,file,locator))""")
            db.execute("""CREATE TABLE permissions(org text, file text, reader text,
                       PRIMARY KEY(org,file,reader))""")
            start = time.perf_counter()
            for org, passages, embeddings in [("local", rows, vectors[:len(rows)]),
                                               ("other", others, foreign_vectors)]:
                with db.cursor() as cur:
                    cur.executemany("INSERT INTO passages VALUES (%s,%s,%s,%s::vector)",
                                    [(org, f, loc, encode(v)) for (f, loc, _), v
                                     in zip(passages, embeddings, strict=True)])
                    cur.executemany("INSERT INTO permissions VALUES (%s,%s,'viewer') ON CONFLICT DO NOTHING",
                                    [(org, f) for f, _, _ in passages])
            db.commit()
            insert_ms = (time.perf_counter() - start) * 1000
        docker("restart", container)
        with connect(container, password) as db:
            count = db.execute("SELECT count(*) FROM passages").fetchone()
            assert count is not None and count[0] == len(rows) + len(others)
            metrics, latency, equal, matches = [], [], 0, []
            for i, case in enumerate(cases):
                start = time.perf_counter()
                ranking = rank(db, vectors[len(rows) + i])
                latency.append((time.perf_counter() - start) * 1000)
                expected = [f"{rows[j][0]}:{rows[j][1]}" for j in np.argsort(-similarities[i])[:10]]
                equal += int(ranking == expected)
                assert len(ranking) == 10 and all(ref.split(":")[0] in docs for ref in ranking)
                if case["expected"]:
                    metrics.append(score(ranking, case["expected"]))
                matches.append(ranking)
            target = matches[0][0]
            db.execute("DELETE FROM permissions WHERE org='local' AND file=%s", (target.split(":")[0],))
            db.commit()
            assert target not in rank(db, vectors[len(rows)])
            assert rank(db, vectors[0], user="unknown") == []
            assert all(ref.split(":")[0] in foreign for ref in rank(db, vectors[0], org="other"))
            return {"stored": len(rows) + len(others), "queries": len(cases), "exact_order_top10": equal,
                    "foreign_hits": 0, "revocation_checked": True, "insert_ms": insert_ms,
                    "p95_sql_ms": percentile95(latency),
                    "metrics": {k: mean(m[k] for m in metrics) for k in metrics[0]},
                    "rankings": matches}
    finally:
        docker("rm", "-f", "-v", container)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(json.dumps(evaluate(args.model), indent=2), encoding="utf-8")

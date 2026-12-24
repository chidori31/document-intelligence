"""Compare BM25, local dense retrieval, and RRF on the frozen holdout."""

import argparse
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.request import ProxyHandler, Request, build_opener

from evaluate import CASES as DEVELOPMENT_CASES
from evaluate import DOCUMENTS as DEVELOPMENT_DOCUMENTS
from evaluate import natural_terms
from evaluate_holdout import CASES, DOCUMENTS
from search import init, replace_document, search


def reciprocal_rank_fusion(*rankings, k=60):
    scores = {}
    for ranking in rankings:
        for rank, passage_id in enumerate(dict.fromkeys(ranking), 1):
            scores[passage_id] = scores.get(passage_id, 0) + 1 / (k + rank)
    return sorted(scores, key=lambda passage_id: (-scores[passage_id], passage_id))


def cosine(left, right):
    left_norm = math.sqrt(sum(x * x for x in left))
    right_norm = math.sqrt(sum(x * x for x in right))
    if len(left) != len(right) or not left_norm or not right_norm:
        raise ValueError("Invalid embedding")
    return sum(x * y for x, y in zip(left, right, strict=True)) / (left_norm * right_norm)


def ollama_embed(model, texts):
    request = Request(
        "http://127.0.0.1:11434/api/embed",
        data=json.dumps({"model": model, "input": texts, "keep_alive": 0, "truncate": False}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with build_opener(ProxyHandler({})).open(request, timeout=180) as response:
        payload = json.load(response)
    vectors = payload["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError("Unexpected embedding batch size")
    return vectors, payload.get("total_duration")


def local_e5_embed(model_dir, texts, passages):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    tokenizer.enable_padding()
    tokenizer.enable_truncation(max_length=512)
    inputs = [
        ("passage: " if i < passages else "query: ") + text
        for i, text in enumerate(texts)
    ]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model_dir / "model.onnx"), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    vectors = []
    provider_ns = 0
    for offset in range(0, len(inputs), 32):
        encoded = tokenizer.encode_batch(inputs[offset:offset + 32])
        mask = np.asarray([item.attention_mask for item in encoded], dtype=np.int64)
        feeds = {
            "input_ids": np.asarray([item.ids for item in encoded], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.asarray([item.type_ids for item in encoded], dtype=np.int64),
        }
        start = perf_counter()
        hidden, = session.run(["last_hidden_state"], {item.name: feeds[item.name] for item in session.get_inputs()})
        provider_ns += int((perf_counter() - start) * 1_000_000_000)
        if not isinstance(hidden, np.ndarray) or hidden.ndim != 3 or hidden.shape[:2] != mask.shape:
            raise ValueError("Invalid embedding output shape")
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        vectors.extend(pooled.tolist())
    return vectors, provider_ns


def evaluate_rankings(embed, *, documents=DOCUMENTS, cases=CASES):
    # This fixture represents the already-authorized collection. Do not send a
    # foreign tenant's documents to the embedding model, even in a local run.
    with closing(sqlite3.connect(":memory:")) as db:
        init(db)
        passages = {}
        for file, fragments in documents.items():
            replace_document(db, "holdout", file, fragments)
            passages.update({f"{file}:{locator}": text for locator, text in fragments})
        questions = [question for question, _, _ in cases]
        start = perf_counter()
        vectors, provider_ns = embed([*passages.values(), *questions])
        embedding_ms = (perf_counter() - start) * 1000
        indexed = dict(zip(passages, vectors[:len(passages)], strict=True))
        details = []
        for (question, _, expected), vector in zip(cases, vectors[len(passages):], strict=True):
            timings = {}
            start = perf_counter()
            bm25 = [f"{file}:{locator}" for file, locator, _ in
                    search(db, "holdout", natural_terms(question), match_any=True)]
            timings["bm25"] = (perf_counter() - start) * 1000
            start = perf_counter()
            scores = {passage_id: cosine(vector, candidate) for passage_id, candidate in indexed.items()}
            dense = sorted(scores, key=lambda passage_id: (-scores[passage_id], passage_id))[:5]
            timings["embeddings"] = (perf_counter() - start) * 1000
            start = perf_counter()
            fused = reciprocal_rank_fusion(bm25, dense)[:5]
            timings["rrf"] = (perf_counter() - start) * 1000 + timings["bm25"] + timings["embeddings"]
            details.append({
                "question": question, "expected": expected.split(), "top_dense_score": scores[dense[0]],
                "rankings": {"bm25": bm25, "embeddings": dense, "rrf": fused}, "rank_ms": timings,
            })
    positives = [case for case in details if case["expected"]]
    negatives = [case for case in details if not case["expected"]]
    metrics = {}
    for mode in ("bm25", "embeddings", "rrf"):
        hits = [[rank for rank, passage_id in enumerate(case["rankings"][mode], 1)
                 if passage_id in case["expected"]] for case in positives]
        metrics[mode] = {
            "recall_at_5": sum(len(ranks) / len(case["expected"])
                               for case, ranks in zip(positives, hits, strict=True)) / len(positives),
            "mrr": sum(1 / ranks[0] if ranks else 0 for ranks in hits) / len(positives),
            "empty_negative_rankings": sum(not case["rankings"][mode] for case in negatives),
            "median_rank_ms": median(case["rank_ms"][mode] for case in details),
        }
    return {
        "questions": len(details), "positives": len(positives), "negatives": len(negatives),
        "passages": len(passages), "dimensions": len(vectors[0]), "embedding_batch_ms": embedding_ms,
        "embedding_provider_ns": provider_ns, "rrf_k": 60, "metrics": metrics, "cases": details,
    }


def calibrate(development, holdout):
    """Gate dense/hybrid candidates above every development negative."""
    threshold = max(case["top_dense_score"] for case in development if not case["expected"])
    negatives = [case for case in holdout if not case["expected"]]
    positives = [case for case in holdout if case["expected"]]
    metrics = {}
    for mode in ("embeddings", "rrf"):
        recalls = [
            len(set(case["expected"]) & set(case["rankings"][mode])) / len(case["expected"])
            if case["top_dense_score"] > threshold else 0
            for case in positives
        ]
        metrics[mode] = {
            "recall_at_5": sum(recalls) / len(positives),
            "empty_negative_rankings": sum(case["top_dense_score"] <= threshold for case in negatives),
            "rejected_positive_queries": sum(case["top_dense_score"] <= threshold for case in positives),
        }
    return {"threshold": threshold, "rule": "strictly_above_max_development_negative", "metrics": metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="embeddinggemma")
    parser.add_argument("--e5-model-dir", type=Path)
    parser.add_argument("--calibrate", action="store_true")
    args = parser.parse_args()
    model = "Xenova/multilingual-e5-small@761b726 quantized ONNX" if args.e5_model_dir else args.model

    def run(documents, cases):
        count = sum(map(len, documents.values()))

        def embed(texts):
            if args.e5_model_dir:
                return local_e5_embed(args.e5_model_dir, texts, count)
            return ollama_embed(args.model, texts)

        return evaluate_rankings(embed, documents=documents, cases=cases)

    result = run(DOCUMENTS, CASES)
    if args.calibrate:
        development = run(DEVELOPMENT_DOCUMENTS, DEVELOPMENT_CASES)
        result["development_gate"] = calibrate(development["cases"], result["cases"])
    print(json.dumps({"model": model, **result}, indent=2, ensure_ascii=True))

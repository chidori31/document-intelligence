"""Reorder the frozen RRF top ten with a local ONNX pair scorer."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from evaluate_portfolio import percentile95, score
from evaluate_transfer import load

MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"
HASHES = {
    "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    "model.onnx": "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
}


def evaluate(model, report):
    docs, _, cases = load()
    passages = {f"{file}:{loc}": text for file, items in docs.items() for loc, text in items}
    for filename, digest in HASHES.items():
        with (model / filename).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected {filename}")
    tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
    tokenizer.enable_padding()
    tokenizer.enable_truncation(max_length=512)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model / "model.onnx"), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    outputs, durations, metrics = [], [], []
    for truth, row in zip(cases, report["cases"], strict=True):
        refs = row["rrf"]["ranking"]
        if row["question"] != truth["question"] or len(set(refs)) != 10 or len(refs) != 10:
            raise ValueError("Invalid candidate set")
        start = perf_counter()
        pairs = tokenizer.encode_batch([(row["question"], passages[ref]) for ref in refs])
        values = session.run(["logits"], {
            "input_ids": np.array([pair.ids for pair in pairs], dtype=np.int64),
            "attention_mask": np.array([pair.attention_mask for pair in pairs], dtype=np.int64),
        })[0]
        if not isinstance(values, np.ndarray) or values.shape != (len(refs), 1):
            raise ValueError("Invalid reranker output shape")
        values = values[:, 0]
        if not np.isfinite(values).all():
            raise ValueError("Invalid model output")
        order = [refs[i] for i in np.argsort(-values, kind="stable")]
        durations.append((perf_counter() - start) * 1000)
        if truth["expected"]:
            metrics.append(score(order, truth["expected"]))
        outputs.append({"question": row["question"], "ranking": order, "max_logit": float(values.max())})
    return {"model": MODEL, "revision": REVISION, "p95_rerank_ms": percentile95(durations),
            "metrics": {key: mean(r[key] for r in metrics) for key in metrics[0]}, "rows": outputs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(args.model, json.loads(args.report.read_text(encoding="utf-8")))
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

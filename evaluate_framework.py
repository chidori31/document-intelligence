"""Pass synthetic E5 vectors to an isolated LlamaIndex environment over stdin."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter


def framework():
    from llama_index.core.schema import TextNode
    from llama_index.core.vector_stores.simple import SimpleVectorStore
    from llama_index.core.vector_stores.types import VectorStoreQuery

    data = json.load(sys.stdin)
    with tempfile.TemporaryDirectory() as folder:
        store = SimpleVectorStore()
        start = perf_counter()
        store.add([TextNode(id_=key, embedding=value) for key, value in data["passages"].items()])
        path = str(Path(folder) / "index.json")
        store.persist(persist_path=path)
        store = SimpleVectorStore.from_persist_path(path)
        build_ms = (perf_counter() - start) * 1000

        def rank(vector, allowed):
            if not allowed:
                return []
            request = VectorStoreQuery(query_embedding=vector, node_ids=allowed, similarity_top_k=10)
            return store.query(request).ids

        allowed = data["visible"]
        rows, times = [], []
        for vector in data["queries"]:
            start = perf_counter()
            rows.append(rank(vector, allowed))
            times.append((perf_counter() - start) * 1000)
        restricted = [ref for ref in allowed if ref != rows[0][0]]
        assert rows[0][0] not in rank(data["queries"][0], restricted)
        assert not rank(data["queries"][0], [])
        return {"build_save_reload_ms": build_ms, "bytes": Path(path).stat().st_size,
                "rankings": rows, "p95_rank_ms": sorted(times)[94]}


def compare(model, python):
    import numpy as np

    from compare_rankings import local_e5_embed
    from evaluate_transfer import load

    docs, foreign, cases = load()
    visible = {f"{file}:{loc}": text for file, items in docs.items() for loc, text in items}
    hidden = {f"{file}:{loc}": text for file, items in foreign.items() for loc, text in items}
    embeddings, _ = local_e5_embed(model, [*visible.values(), *(c["question"] for c in cases)], len(visible))
    private, _ = local_e5_embed(model, list(hidden.values()), len(hidden))
    refs = list(visible)
    data = {"passages": dict(zip([*visible, *hidden], embeddings[:len(refs)] + private, strict=True)),
            "visible": refs, "queries": embeddings[len(refs):]}
    proc = subprocess.run([python, __file__, "--worker"], input=json.dumps(data), text=True,
                          stdout=subprocess.PIPE, check=True, timeout=120)
    result = json.loads(proc.stdout)
    matrix = np.asarray(embeddings, dtype=np.float64)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    scores = matrix[len(refs):] @ matrix[:len(refs)].T
    expected = [[refs[j] for j in np.argsort(-row)[:10]] for row in scores]
    assert all(len(row) == 10 and set(row) <= visible.keys() for row in result["rankings"])
    result["exact_order_top10"] = sum(a == b for a, b in zip(expected, result["rankings"], strict=True))
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        print(json.dumps(framework()))
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("--model", type=Path, required=True)
        parser.add_argument("--python", type=Path, required=True)
        parser.add_argument("--out", type=Path, required=True)
        args = parser.parse_args()
        args.out.write_text(json.dumps(compare(args.model, args.python), indent=2), encoding="utf-8")

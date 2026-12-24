"""Reproduce the 200-document synthetic retrieval evaluation."""

import argparse
import json
import math
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from statistics import mean
from time import perf_counter

from evaluate import natural_terms
from search import init, replace_document, search

PROJECTS = (
    "Аврора", "Бриз", "Вега", "Гранит", "Дюна", "Енисей", "Жасмин", "Зенит", "Иртыш", "Кварц",
    "Лотос", "Маяк", "Нева", "Орион", "Парус", "Риф", "Сапфир", "Тайга", "Урал", "Факел",
)


def build_corpus():
    documents, private, cases = {}, {}, []
    for index, project in enumerate(PROJECTS, 1):
        prefix = f"project-{index:02d}"
        asset = ("насос", "контроллер", "датчик", "дозатор")[index % 4]
        days = 8 + index
        warranty = 12 + index
        advance = 10000 + index * 1375
        records = {
            "contract": [
                ("§1", f"Проект {project}. Поставщик обязуется передать {asset} после подписания договора."),
                ("§2", f"Проект {project}. Срок поставки: {days} календарных дней."),
                ("§3", f"Проект {project}. Право собственности переходит в момент приёмки."),
            ],
            "amendment": [
                ("§1", f"Проект {project}. Поправка меняет срок поставки на {days + 3} календарных дней."),
                ("§2", f"Проект {project}. Остальные условия договора сохраняются."),
            ],
            "service": [
                ("§1", f"Проект {project}. Гарантия на {asset} составляет {warranty} месяцев со дня приёмки."),
                ("§2", f"Проект {project}. После окончания гарантии выезд мастера оплачивается отдельно."),
            ],
            "invoice": [
                ("B2", f"Проект {project}. Аванс: {advance} рублей."),
                ("B3", f"Проект {project}. Остаток выставляется после получения акта приёмки."),
            ],
            "packing": [
                ("§1", f"Проект {project}. Комплектация: кабель питания и калибровочный сертификат."),
                ("§2", f"Проект {project}. Склад проверяет наличие двух упаковочных пломб."),
            ],
            "warehouse": [("§1", f"Проект {project}. Склад принимает груз по будням с 09:00 до 16:00.")],
            "acceptance": [("§1", f"Проект {project}. В акт приёмки вносят модель и серийный номер.")],
            "offer": [("§1", f"Проект {project}. Цена действительна до конца текущего месяца; аванс обсуждается.")],
            "delivery-log": [("§1", f"Проект {project}. Склад подтвердил окно поставки, разгрузка займёт час.")],
            "checklist": [("§1", f"Проект {project}. Оператор проверяет упаковку и подтверждает получение.")],
        }
        documents.update({f"{prefix}-{kind}": passages for kind, passages in records.items()})

        def case(category, question, *sources, prefix=prefix):
            cases.append({"kind": category, "question": question,
                          "expected": [f"{prefix}-{source}" for source in sources]})

        case("conflict", f"Через сколько дней привезут оборудование по проекту {project} по договору и поправке?",
             "contract:§2", "amendment:§1")
        case("warranty", f"Сколько времени действует гарантия на {asset} в проекте {project}?", "service:§1")
        case("finance", f"Какую сумму надо перечислить заранее по проекту {project}?", "invoice:B2")
        case("completeness", f"Что входит в комплект поставки по проекту {project}?", "packing:§1")
        if index % 2:
            case("absent", f"Предусмотрена ли страховка груза по проекту {project}?")
        else:
            case("foreign", f"Какой внутренний тариф согласован по проекту {project}?")
            private[f"other-{index:02d}"] = [("§1", f"Проект {project}. Внутренний тариф равен {index * 100} рублей.")]
    return documents, private, cases


def percentile95(samples):
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1]


def score(ranking, expected):
    relevant = set(expected)
    if not relevant:
        return None
    hits = [rank for rank, passage in enumerate(ranking, 1) if passage in relevant]
    return {
        "recall_at_5": sum(rank <= 5 for rank in hits) / len(relevant),
        "recall_at_10": len(hits) / len(relevant),
        "mrr_at_10": 1 / hits[0] if hits else 0,
        "ndcg_at_10": sum(1 / math.log2(rank + 1) for rank in hits)
        / sum(1 / math.log2(rank + 1) for rank in range(1, min(10, len(relevant)) + 1)),
        "citation_precision_at_5": sum(rank <= 5 for rank in hits) / min(5, len(ranking)) if ranking else 0,
        "complete_evidence_at_5": int(sum(rank <= 5 for rank in hits) == len(relevant)),
    }


def evaluate(corpus=None, name="portfolio-synthetic-v1"):
    docs, private, cases = corpus if corpus is not None else build_corpus()
    with tempfile.TemporaryDirectory() as folder, closing(sqlite3.connect(Path(folder) / "index.db")) as db:
        init(db)
        for doc, passages in private.items():
            replace_document(db, "foreign", doc, passages)
        start = perf_counter()
        for doc, passages in docs.items():
            replace_document(db, "portfolio", doc, passages)
        index_ms = (perf_counter() - start) * 1000
        for case in cases:
            start = perf_counter()
            rows = search(db, "portfolio", natural_terms(case["question"]), match_any=True, limit=10)
            case["query_ms"] = (perf_counter() - start) * 1000
            case["ranking"] = [f"{doc}:{locator}" for doc, locator, _ in rows]
            case["metrics"] = score(case["ranking"], case["expected"])

    positive = [case for case in cases if case["metrics"] is not None]
    negative = [case for case in cases if case["metrics"] is None]
    return {
        "corpus": name,
        "retrieval": "SQLite FTS5 BM25 with natural terms (OR)",
        "documents": len(docs),
        "passages": sum(map(len, docs.values())),
        "foreign_documents": len(private),
        "questions": len(cases),
        "positives": len(positive),
        "negatives": len(negative),
        "index_ms": index_ms,
        "p95_query_ms": percentile95([case["query_ms"] for case in cases]),
        "correct_refusals": sum(not case["ranking"] for case in negative),
        "foreign_source_results": sum(
            citation.split(":", 1)[0] in private for case in cases for citation in case["ranking"]
        ),
        **{name: mean(case["metrics"][name] for case in positive) for name in positive[0]["metrics"]},
        "cases": cases,
    }


def compare_dense(model_dir, baseline, docs=None):
    import numpy as np

    from compare_rankings import local_e5_embed, reciprocal_rank_fusion
    from evaluate import CASES as DEVELOPMENT_CASES
    from evaluate import DOCUMENTS as DEVELOPMENT_DOCUMENTS

    def normalized(vectors):
        matrix = np.asarray(vectors, dtype=np.float64)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if not np.all(np.isfinite(matrix)) or np.any(norms == 0):
            raise ValueError("Invalid embedding")
        return matrix / norms

    if docs is None:
        docs, _, _ = build_corpus()
    passages = [(f"{doc}:{locator}", text) for doc, chunks in docs.items() for locator, text in chunks]
    cases = baseline["cases"]
    start = perf_counter()
    vectors, provider_ns = local_e5_embed(
        model_dir, [text for _, text in passages] + [case["question"] for case in cases], len(passages),
    )
    embedding_ms = (perf_counter() - start) * 1000
    matrix = normalized(vectors)
    passages_only, questions = matrix[:len(passages)], matrix[len(passages):]
    development_passages = [text for chunks in DEVELOPMENT_DOCUMENTS.values() for _, text in chunks]
    development_negatives = [question for question, _, expected in DEVELOPMENT_CASES if not expected]
    development_vectors, _ = local_e5_embed(
        model_dir, development_passages + development_negatives, len(development_passages),
    )
    development = normalized(development_vectors)
    split = len(development_passages)
    threshold = float((development[split:] @ development[:split].T).max())
    for case, vector in zip(cases, questions, strict=True):
        start = perf_counter()
        similarities = passages_only @ vector
        indices = sorted(range(len(passages)), key=lambda index: (-similarities[index], passages[index][0]))[:10]
        dense = [passages[index][0] for index in indices]
        dense_ms = (perf_counter() - start) * 1000
        case["top_dense_score"] = float(similarities[indices[0]])
        start = perf_counter()
        fused = reciprocal_rank_fusion(case["ranking"], dense)[:10]
        fusion_ms = (perf_counter() - start) * 1000
        case["dense"] = {"ranking": dense, "rank_ms": dense_ms, "metrics": score(dense, case["expected"])}
        case["rrf"] = {"ranking": fused, "rank_ms": case["query_ms"] + dense_ms + fusion_ms,
                       "metrics": score(fused, case["expected"])}

    summaries = {}
    for method in ("dense", "rrf"):
        positives = [case[method]["metrics"] for case in cases if case["expected"]]
        accepted = [case[method]["metrics"]["recall_at_5"] if case["top_dense_score"] > threshold else 0
                    for case in cases if case["expected"]]
        summaries[method] = {
            **{metric: mean(row[metric] for row in positives) for metric in positives[0]},
            "correct_refusals": sum(not case[method]["ranking"] for case in cases if not case["expected"]),
            "p95_rank_ms": percentile95([case[method]["rank_ms"] for case in cases]),
            "gated_recall_at_5": mean(accepted),
        }
    return {"embedding_batch_ms": embedding_ms, "embedding_provider_ns": provider_ns,
            "rrf_k": 60, "metrics": summaries, "development_gate": {
                "rule": "strictly above the highest score on separate development negatives",
                "threshold": threshold, "development_negative_questions": len(development_negatives),
                "correct_refusals": sum(case["top_dense_score"] <= threshold for case in cases if not case["expected"]),
                "rejected_positive_queries": sum(case["top_dense_score"] <= threshold
                                                 for case in cases if case["expected"]),
            }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--e5-model-dir", type=Path)
    args = parser.parse_args()
    result = evaluate()
    if args.e5_model_dir:
        result["dense_comparison"] = compare_dense(args.e5_model_dir, result)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

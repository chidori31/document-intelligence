"""Frozen synthetic retrieval questions: explicit terms and source expectations."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from statistics import median
from time import perf_counter

from search import init, replace_document, search

DOCUMENTS = {
    "contract": [
        ("§1", "Покупатель принимает оборудование. Поставщик подписывает накладную."),
        ("§2", "Срок поставки: 10 дней. Доставка включена в цену."),
        ("§3", "Гарантия составляет 24 месяца. Ремонт по гарантии бесплатный."),
        ("§4", "Штраф за просрочку 100 рублей за день."),
    ],
    "annex": [
        ("§1", "Срок поставки: 15 дней. Адрес склада: Лесная 10."),
        ("§2", "Упаковка: ящик. Маркировка: синяя этикетка."),
        ("§3", "Комплектация: кабель и батарея."),
    ],
    "invoice": [
        ("B2", "Сумма 15000 рублей. НДС включен."),
        ("B3", "Аванс 5000 рублей. Остаток после поставки."),
    ],
}

CASES = [
    ("Кто подписывает накладную?", "накладную", "contract:§1"),
    ("Что принимает покупатель?", "оборудование", "contract:§1"),
    ("Где указан срок поставки?", "срок поставки", "contract:§2 annex:§1"),
    ("Включена ли доставка?", "доставка", "contract:§2"),
    ("Где есть срок 10 дней?", "10 дней", "contract:§2"),
    ("Где есть срок 15 дней?", "15 дней", "annex:§1"),
    ("Каков гарантийный срок?", "24 месяца", "contract:§3"),
    ("Что сказано о ремонте?", "ремонт", "contract:§3"),
    ("Каков штраф?", "штраф", "contract:§4"),
    ("Какой адрес склада?", "адрес склада", "annex:§1"),
    ("Где упомянута Лесная?", "лесная", "annex:§1"),
    ("Как упаковывается товар?", "упаковка", "annex:§2"),
    ("Какого цвета этикетка?", "синяя этикетка", "annex:§2"),
    ("Где указана батарея?", "батарея", "annex:§3"),
    ("Входит ли кабель?", "кабель", "annex:§3"),
    ("Где указана сумма?", "сумма", "invoice:B2"),
    ("Есть ли НДС?", "ндс", "invoice:B2"),
    ("Каков аванс?", "аванс", "invoice:B3"),
    ("Когда оплачивается остаток?", "остаток", "invoice:B3"),
    ("Где указана цена 15000?", "15000", "invoice:B2"),
    ("Какие документы упоминают поставку?", "поставки", "contract:§2 annex:§1 invoice:B3"),
    ("В каких источниках фигурируют рубли?", "рублей", "contract:§4 invoice:B2 invoice:B3"),
    ("Где описана страховка?", "страховка", ""),
    ("Кто отвечает за таможню?", "таможню", ""),
    ("Какая подсудность?", "подсудность", ""),
    ("Где указан арбитраж?", "арбитраж", ""),
    ("Где пароль Север?", "север", ""),
    ("Где секретный тариф?", "тариф", ""),
    ("Где скрытый регламент?", "регламент", ""),
    ("Где секретный идентификатор?", "идентификатор", ""),
]


def natural_terms(question):
    stop = {"в", "на", "и", "где", "как", "ли", "есть", "за", "кто", "что", "какой", "какие", "когда"}
    return [term for term in re.findall(r"[^\W_]+", question.casefold()) if term not in stop]


def evaluate(mode="keywords", *, documents=DOCUMENTS, cases=CASES):
    with closing(sqlite3.connect(":memory:")) as db:
        init(db)
        for file, fragments in documents.items():
            replace_document(db, "first", file, fragments)
        replace_document(db, "second", "private", [
            ("§1", "Север тариф регламент идентификатор"),
        ])
        details = []
        for question, terms, expected in cases:
            expected = set(expected.split())
            start = perf_counter()
            query = terms.split() if mode == "keywords" else natural_terms(question)
            results = search(db, "first", query, match_any=(mode == "natural"))
            actual = [f"{file}:{locator}" for file, locator, _ in results]
            elapsed = (perf_counter() - start) * 1000
            relevant = [i for i, locator in enumerate(actual, 1) if locator in expected]
            details.append({
                "question": question, "expected": sorted(expected), "actual": actual,
                "latency_ms": elapsed, "recall": len(relevant) / len(expected) if expected else None,
                "rr": 1 / min(relevant) if relevant else 0,
            })
        positives = [case for case in details if case["expected"]]
        negatives = [case for case in details if not case["expected"]]
        return {
            "mode": mode, "questions": len(details), "positives": len(positives), "negatives": len(negatives),
            "recall_at_5": sum(case["recall"] for case in positives) / len(positives),
            "mrr": sum(case["rr"] for case in positives) / len(positives),
            "correct_refusals": sum(not case["actual"] for case in negatives),
            "private_source_results": sum("private:§1" in case["actual"] for case in details),
            "median_ms": median(case["latency_ms"] for case in details), "cases": details,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    result = [evaluate("keywords"), evaluate("natural")] if args.compare else evaluate()
    print(json.dumps(result, ensure_ascii=True, indent=2))

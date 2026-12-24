import json
import sqlite3
from contextlib import closing

from evaluate_holdout import CASES, DOCUMENTS
from facts import ask
from search import init, replace_document


def evaluate():
    with closing(sqlite3.connect(":memory:")) as db:
        init(db)
        for file, passages in DOCUMENTS.items():
            replace_document(db, "a", file, passages)
        for question, _, sources in CASES:
            result = ask(db, "a", question)
            actual = sorted({item["file"] + ":" + item["locator"] for item in result["evidence"]})
            yield dict(
                question=question,
                expected=sources.split(),
                result=result,
                ok=actual == sorted(sources.split()),
            )


if __name__ == "__main__":
    print(json.dumps(list(evaluate()), ensure_ascii=False))

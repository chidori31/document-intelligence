"""Synthetic cases with fixed expected evidence and deliberately overlapping project names."""
import json
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from api import create_app
from search import init, replace_document


CASES = [
    ("Размер первого взноса по проекту Маяк?", "i"),
    ("Каким будет первоначальный взнос проекта Маяк?", "i"),
    ("Маяк — сколько рублей нужно внести в качестве первого взноса?", "i"),
    ("Уточните сумму по первоначальному взносу для проекта Маяк.", "i"),
    ("Во сколько обойдётся первый взнос по проекту Маяк?", "i"),
    ("Маяк. Каков размер аванса?", "a"),
    ("Предоплата по проекту Маяк в рублях?", "a"),
    ("Сколько перечислить заранее по проекту Маяк?", "a"),
    ("Маяк, сумма авансового платежа?", "a"),
    ("Маяк. Как долго действует гарантия?", "w"),
    ("На сколько месяцев предоставлена гарантия по проекту Маяк?", "w"),
    ("Проект Маяк — страховка груза включена?", "s"),
    ("Есть ли страхование груза по проекту Маяк?", "s"),
    ("Что по проекту Маяк с гарантией и страховкой?", "?"),
    ("Маяк — речь о страховании или гарантии?", "?"),
    ("Маяк, какой аванс и какой первый взнос?", "-"),
    ("Когда платить аванс по проекту Маяк?", "-"),
    ("До какого числа нужно внести первый взнос по проекту Маяк?", "-"),
    ("Кому переводят аванс по проекту Маяк?", "-"),
    ("Маяк. Возвращают ли аванс при расторжении?", "-"),
    ("Маяк. Размер второго взноса?", "-"),
    ("Гарантия по проекту Маяк Юг?", "-"),
    ("Размер первого взноса по проекту Маяк-2?", "-"),
    ("Аванс по проекту Маяк Плюс?", "-"),
]
FIELDS = {
    "i": ("Первый взнос", "315 рублей"),
    "a": ("Аванс", "870 рублей"),
    "w": ("Гарантия", "19 месяцев"),
    "s": ("Страховка груза", "включена"),
}


def run():
    counts = Counter()
    errors = []
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "trial.db"
        with closing(sqlite3.connect(path)) as db:
            init(db)
            for key, (title, value) in FIELDS.items():
                replace_document(db, "local", key, [("1", f"Проект Маяк. {title}: {value}.")])
            replace_document(db, "local", "private", [("1", "Проект Маяк Юг. Гарантия: 52 месяца.")])
            replace_document(db, "other", "a", [("1", "Проект Маяк Плюс. Аванс: 901 рубль.")])
        grants = {"full": list(FIELDS), "limited": ["a", "s", "w"], "none": []}
        app = create_app(path, dict.fromkeys(grants, "local"), grants=grants)
        with TestClient(app) as client:
            for index, (question, target) in enumerate(CASES, 1):
                for token in ("full", "limited", "none", "full"):
                    expected = "-" if token == "none" else target
                    if token == "limited" and target == "i":
                        expected = "+"
                    client.headers["Authorization"] = "Bearer " + token
                    body = client.post("/ask", json={"question": question}).raise_for_status().json()
                    rows = body["evidence"]
                    if expected in FIELDS:
                        ok = (body["status"] == "supported" and len(rows) == 1 and
                              (rows[0]["file"], rows[0]["locator"], rows[0]["value"]) ==
                              (expected, "1", FIELDS[expected][1]))
                    else:
                        reason = {"+": "confirm_advance", "?": "warranty_or_insurance"}.get(expected)
                        ok = (body["status"] == "insufficient_evidence" and not rows and
                              body.get("reason") == reason and
                              len(body.get("suggestions", [])) == {"+": 1, "?": 2}.get(expected, 0))
                    label = "correct" if ok else "wrong_evidence" if rows else "wrong_refusal"
                    counts[label] += 1
                    if not ok:
                        errors.append([index, token, label])
    return {"questions": len(CASES), "counts": counts, "errors": errors}


if __name__ == "__main__":
    result = run()
    print(json.dumps(result))
    raise SystemExit(bool(result["errors"]))

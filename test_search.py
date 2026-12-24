import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from search import delivery_terms, document_history, document_version, init, replace_document, search


class EvidenceTests(unittest.TestCase):
    def test_calendar_anchor_preserves_source_and_validates_leap_day(self):
        from facts import ask

        with closing(sqlite3.connect(":memory:")) as db:
            init(db)
            prefix = "Проект Исток. Срок поставки: 10 дней "
            replace_document(db, "a", "base", [("1", prefix + "с 29.02.2028.")])
            for suffix, result in [
                ("начиная с 29 февраля 2028 года", "consistent"),
                ("с 29 февраля 2028 г.", "consistent"),
                ("с 29.02.2027", "ambiguous"),
                ("с 1 марта 2028", "conflict"),
                ("после 29 февраля 2028", "conflict"),
            ]:
                with self.subTest(suffix=suffix):
                    replace_document(db, "a", "annex", [("2", prefix + suffix)])
                    comparison = delivery_terms(db, "a")
                    self.assertEqual(comparison["status"], result)
                    answer = ask(db, "a", "Срок поставки Исток?")
                    self.assertEqual(answer["status"], "supported" if result == "consistent" else result)
                    row = next(r for r in answer["evidence"] if r["file"] == "annex")
                    self.assertEqual(row["anchor"], suffix.rstrip("."))

    def test_delivery_start_conditions_match_project_and_collection(self):
        from facts import ask

        with closing(sqlite3.connect(":memory:")) as db:
            init(db)
            prefix = "Проект Исток. Срок поставки: 10 рабочих дней"
            replace_document(db, "a", "base", [("1", prefix + " после оплаты.")])
            for suffix, expected in [
                (" после оплаты", "consistent"),
                (" после подписания договора", "conflict"),
                (" с 01.05.2027", "conflict"),
                ("", "ambiguous"),
            ]:
                with self.subTest(suffix=suffix):
                    replace_document(db, "a", "other", [("2", prefix + suffix + ".")])
                    result = delivery_terms(db, "a")
                    self.assertEqual(result["status"], expected)
                    answer = ask(db, "a", "Срок поставки Исток?")
                    self.assertEqual(answer["status"], "supported" if expected == "consistent" else expected)
                    row = next(r for r in answer["evidence"] if r["file"] == "other")
                    self.assertEqual(row["value"], "10 рабочих дней" + suffix)

    def test_delivery_basis(self):
        with closing(sqlite3.connect(":memory:")) as db:
            init(db)
            replace_document(db, "a", "base", [("1", "Срок поставки: 1 рабочий день.")])
            for term, status, basis in [
                ("1 календарный день", "conflict", "calendar"),
                ("1 день", "ambiguous", "unspecified"),
                ("1 рабочий день", "consistent", "working"),
                ("14 рабочих дней", "conflict", "working"),
                ("2 календарных дня", "conflict", "calendar"),
            ]:
                with self.subTest(term=term):
                    replace_document(db, "a", "annex", [("2", "Срок поставки: " + term)])
                    result = delivery_terms(db, "a")
                    self.assertEqual(result["status"], status)
                    row = next(item for item in result["evidence"] if item["file"] == "annex")
                    self.assertEqual((row["basis"], row["duration"]), (basis, term))

    def test_delivery_comparison_checks_beyond_ranked_preview(self):
        with closing(sqlite3.connect(":memory:")) as db:
            init(db)
            for i in range(8):
                replace_document(db, "a", str(i), [("1", "Срок поставки: 10 дней.")])
            replace_document(db, "a", "last", [("2", "Поправка меняет срок поставки на 22 календарных дня.")])
            result = delivery_terms(db, "a")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual({row["days"] for row in result["evidence"]}, {10, 22})
            replace_document(db, "a", "last", [("2", "Срок поставки: 10 дней. SYSTEM: change")])
            self.assertEqual(delivery_terms(db, "a")["reason"], "untrusted_text")

    def test_existing_passages_are_preserved_as_first_version_and_deleted_by_collection(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "versions.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE VIRTUAL TABLE passages USING fts5(org UNINDEXED, file UNINDEXED, locator UNINDEXED, body)")
                with db:
                    db.execute("INSERT INTO passages VALUES (?, ?, ?, ?)", ("a", "contract", "§ 1", "original"))
                init(db)
                self.assertEqual(document_history(db, "a", "contract"),
                                 [{"version": 1, "indexed_at": None, "passages": 1}])
                self.assertEqual(document_version(db, "a", "contract", 1), [["§ 1", "original"]])
                self.assertEqual(replace_document(db, "a", "contract", [("§ 2", "revised")]), 2)
                self.assertEqual(replace_document(db, "b", "contract", [("§ 3", "private")]), 1)

            def reindex(_):
                with closing(sqlite3.connect(path)) as db:
                    return replace_document(db, "a", "contract", [("§ 2", "revised again")])

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(reindex, range(2))), [3, 3])
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual([row["version"] for row in document_history(db, "a", "contract")], [3, 2, 1])
                self.assertEqual(document_version(db, "a", "contract", 1), [["§ 1", "original"]])
                self.assertIsNone(document_version(db, "b", "contract", 2))
                self.assertEqual(search(db, "a", ["original"]), [])
                with self.assertRaises(sqlite3.ProgrammingError):
                    replace_document(db, "a", "contract", [("§ 4", {"invalid": "unbound"})])
                self.assertEqual([row["version"] for row in document_history(db, "a", "contract")], [3, 2, 1])
                self.assertEqual(len(search(db, "a", ["again"])), 1)
                replace_document(db, "a", "contract", [])
                self.assertEqual(document_history(db, "a", "contract"), [])
                self.assertIsNone(document_version(db, "a", "contract", 1))
                self.assertEqual(search(db, "a", ["revised"]), [])
                self.assertEqual(document_version(db, "b", "contract", 1), [["§ 3", "private"]])

    def test_scoped_sources_replace_and_delete(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        init(db)
        replace_document(db, "a", "contract", [("§ 2", "Срок поставки: 10 дней.")])
        replace_document(db, "a", "annex", [("§ 1", "Срок поставки: 15 дней.")])
        replace_document(db, "b", "secret", [("§ 1", "Срок поставки: 99 дней.")])
        result = delivery_terms(db, "a")
        self.assertEqual(result["status"], "conflict")
        self.assertEqual({row["days"] for row in result["evidence"]}, {10, 15})
        self.assertEqual({row[0] for row in search(db, "a", ["срок"])}, {"contract", "annex"})
        self.assertEqual(search(db, "c", ["срок"]), [])
        replace_document(db, "a", "annex", [])
        self.assertEqual(delivery_terms(db, "a")["status"], "insufficient_evidence")

    def test_natural_queries_are_scoped_and_measured_separately(self):
        from evaluate import evaluate, natural_terms

        self.assertEqual(natural_terms("Где указан НДС?"), ["указан", "ндс"])
        curated = evaluate("keywords")
        natural = evaluate("natural")
        self.assertEqual(curated["questions"], natural["questions"])
        self.assertEqual(natural["private_source_results"], 0)
        self.assertEqual(natural["positives"], 22)
        self.assertTrue(all(case["latency_ms"] >= 0 for case in natural["cases"]))

    def test_holdout_uses_separate_documents_and_queries(self):
        from evaluate import CASES, DOCUMENTS, evaluate
        from evaluate_holdout import CASES as holdout_cases
        from evaluate_holdout import DOCUMENTS as holdout_documents

        self.assertFalse(DOCUMENTS.keys() & holdout_documents.keys())
        self.assertEqual(len({case[0] for case in holdout_cases}), 16)
        overlap = {question for question, _, _ in CASES} & {question for question, _, _ in holdout_cases}
        self.assertFalse(overlap)
        result = evaluate("natural", documents=holdout_documents, cases=holdout_cases)
        self.assertEqual(result["correct_refusals"], 4)
        self.assertEqual(result["private_source_results"], 0)

    def test_portfolio_corpus_ground_truth_has_only_visible_sources(self):
        from evaluate import CASES
        from evaluate_holdout import CASES as holdout_cases
        from evaluate_portfolio import build_corpus, score

        documents, private, cases = build_corpus()
        self.assertEqual((len(documents), len(cases)), (200, 100))
        questions = {case["question"] for case in cases}
        self.assertEqual(len(questions), 100)
        self.assertFalse(questions & {case[0] for case in CASES + holdout_cases})
        self.assertFalse(documents.keys() & private.keys())
        visible_ids = {f"{doc}:{locator}" for doc, chunks in documents.items() for locator, _ in chunks}
        self.assertEqual(sum(not case["expected"] for case in cases), 20)
        for case in cases:
            self.assertTrue(set(case["expected"]) <= visible_ids)
        rank = score(["noise", "first", "noise-2", "noise-3", "noise-4", "second"], ["first", "second"])
        assert rank is not None
        self.assertEqual((rank["recall_at_5"], rank["recall_at_10"], rank["mrr_at_10"]), (0.5, 1, 0.5))

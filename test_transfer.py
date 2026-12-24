import unittest

from evaluate_portfolio import build_corpus
from evaluate_transfer import load
from transfer_breakdown import breakdown


class TransferTests(unittest.TestCase):
    def test_paired_evidence(self):
        rank = {"ranking": ["b", "c", "d", "e", "f", "a"]}
        case = dict(rank, question="q", kind="delivery", expected=["a", "b"], dense=rank, rrf=rank)
        row = {"question": "q", "ranking": list(reversed(rank["ranking"]))}
        stats = {r["method"]: r for r in breakdown([case], [row])}
        self.assertEqual(stats["RRF"]["hit1"], 1)
        self.assertEqual(stats["RRF"]["complete5"], 0)
        self.assertEqual(stats["rerank"]["complete5"], 0)
        for invalid in ([], [row, row], [dict(row, ranking=["a"])]):
            with self.assertRaises(ValueError):
                list(breakdown([case], invalid))

    def test_holdout_integrity(self):
        docs, private, cases = load()
        self.assertEqual((len(docs), len(private), len(cases)), (200, 20, 100))
        original = {row["question"] for row in build_corpus()[2]}
        questions = {row["question"] for row in cases}
        self.assertEqual(len(questions), 100)
        self.assertFalse(questions & original)
        self.assertFalse(docs.keys() & private.keys())
        self.assertEqual(sum(not row["expected"] for row in cases), 40)
        for case in cases:
            for ref, value in case["expected"].items():
                file, locator = ref.split(":")
                self.assertIn(value, dict(docs[file])[locator])

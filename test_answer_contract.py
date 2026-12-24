import unittest

from evaluate_payments import run

from evaluate_transfer import answers, load


class AnswerContract(unittest.TestCase):
    def test_scoped_payment_questions(self):
        result = run()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["counts"], {"correct": 96})

    def test_frozen_answers_and_sources(self):
        report = answers(*load())
        self.assertEqual(len(report["rows"]), 100)
        floors = {"delivery": 20, "advance": 15, "warranty": 15, "foreign": 20, "absent": 20}
        self.assertEqual(report["by_kind"].keys(), floors.keys())
        for kind, floor in floors.items():
            with self.subTest(kind=kind):
                counts = report["by_kind"][kind]
                self.assertEqual(sum(counts.values()), 20)
                self.assertEqual(counts["wrong_evidence"], 0)
                self.assertGreaterEqual(counts["correct"], floor)
        # A refusal must never stand in for a missing conflict or a partial answer.
        for row in report["rows"]:
            if row["outcome"] == "false_refusal":
                self.assertEqual(row["status"], "insufficient_evidence")
                self.assertEqual(len(row["expected"]), 1)

import unittest

from compare_rankings import cosine, evaluate_rankings, reciprocal_rank_fusion


class RankingTests(unittest.TestCase):
    def test_rrf_rewards_agreement_and_deduplicates(self):
        self.assertEqual(reciprocal_rank_fusion(["a", "a", "b"], ["b", "c"]), ["b", "a", "c"])
        self.assertEqual(cosine([1, 0], [1, 0]), 1)

    def test_ranking_pipeline_does_not_embed_foreign_passages(self):
        def fake_embed(texts):
            self.assertNotIn("Север тариф регламент идентификатор", texts)
            return [[1, index + 1] for index, _ in enumerate(texts)], None

        result = evaluate_rankings(fake_embed)
        self.assertEqual(result["questions"], 16)
        self.assertEqual(result["positives"], 12)
        self.assertEqual(result["metrics"]["bm25"]["empty_negative_rankings"], 4)
        self.assertEqual(result["metrics"]["embeddings"]["empty_negative_rankings"], 0)

    def test_gate_threshold_is_learned_only_from_development_negatives(self):
        from compare_rankings import calibrate

        development = [{"expected": [], "top_dense_score": 0.6}]
        holdout = [
            {"expected": [], "top_dense_score": 0.9},
            {"expected": ["x"], "top_dense_score": 0.7,
             "rankings": {"embeddings": ["x"], "rrf": ["x"]}},
        ]
        outcome = calibrate(development, holdout)
        self.assertEqual(outcome["threshold"], 0.6)
        self.assertEqual(outcome["metrics"]["rrf"]["empty_negative_rankings"], 0)
        self.assertEqual(outcome["metrics"]["rrf"]["recall_at_5"], 1)

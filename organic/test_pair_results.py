import itertools
import unittest

from pair_results import summarize


class PairResultsTests(unittest.TestCase):
    @staticmethod
    def pair(pair_id, a, b):
        return {
            "manifest": "a" * 64,
            "pair_id": pair_id,
            "games": [{"score_twice": score, "end_code": 2 if score == 1 else 1}
                      for score in (a, b)],
        }

    def test_all_outcomes(self):
        for a, b in itertools.product(range(3), repeat=2):
            self.assertEqual(summarize([self.pair(0, a, b)])["score"], (a + b) / 4)
        combined = [self.pair(i, a, b) for i, (a, b) in
                    enumerate(itertools.product(range(3), repeat=2))]
        self.assertEqual(summarize(combined)["pentanomial"], [1, 2, 3, 2, 1])
        self.assertAlmostEqual(summarize(combined)["ci95"], 1.96 * (3 / 32) ** .5 / 3)

    def test_resume_and_overlap(self):
        a, b, c = [self.pair(i, 2, 1) for i in range(3)]
        self.assertEqual(summarize([a, b, b, c], expected_ids=range(3))["pairs"], 3)
        self.assertEqual(summarize([a, c], expected_ids=range(3))["missing_pair_ids"], [1])
        with self.assertRaisesRegex(ValueError, "conflicting"):
            summarize([a, self.pair(0, 0, 1)])
        with self.assertRaisesRegex(ValueError, "different comparison"):
            summarize([a, dict(b, manifest="b" * 64)])

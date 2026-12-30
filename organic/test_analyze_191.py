"""analyze_191 on a real sample log written by gorge-organic's TestPrefixDepthLog (hashed toy network, 4 games)."""
import unittest
from pathlib import Path

import analyze_191 as A

LOG = Path(__file__).with_name("testdata_191_prefix.jsonl")


class Analyze191(unittest.TestCase):
    def test_sample(self):
        recs = A.load(LOG)
        a = A.part_a(recs)
        self.assertEqual(a["prefix_err_max"], 0)
        self.assertTrue(a["prefix_same_all"])
        savings = [a["caps"][x]["saving"] for x in A.CAPS]
        self.assertEqual(savings, sorted(savings, reverse=True))      # a lower cap never costs more
        self.assertEqual(a["cap64"]["missing_scores"], 0)
        self.assertGreater(A.part_b(recs)["decisions"], 0)

    def test_c_equals_t_contributes_zero_loss(self):
        r = dict(game=1, ncand=2, worlds=72, cost=[8, 16, 32, 64], pick=[1, 1, 1, 1], best=1, top=0, sel=5, pfav=.5,
                 fresh={"0": .4, "1": .6})
        a = A.part_a([r, dict(r, game=2, sel=0, pick=[0, 0, 0, 0], best=0)])["cap64"]
        self.assertEqual(a["loss_points"], 0)
        self.assertAlmostEqual(a["retention"], 1.0)


if __name__ == "__main__":
    unittest.main()

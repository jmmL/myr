"""Data-only checks for experiment 185. No model, network or engine required."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

import check_185 as check


class LessonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for k in range(6):
            root = check.source_root(self.base, k)
            root.mkdir(parents=True)
            args = dict(seed=21850 + 97*k, split="train", go=check.MODEL+".orgw", ckpt=check.MODEL+".pt",
                        tau=.0067, target_tau=.05, playout=144, cap=16, turns=2, depth=40,
                        playout_frac=.25, stop_z=2, stop_eq=.005, stop_step=8, belief=28366)
            (root/"config.json").write_text(json.dumps({"args": args}))
            # Same game ID across sources is legitimate. Softer stored target favours move 0,
            # the actual search favours move 1. Include a raw row with no tried actions.
            self.row = {name: np.zeros(2) for name in check.FIELDS}
            w = np.array([.9, .1 * np.exp(.04/.05)])
            self.row.update(meta=json.dumps(dict(games=1, target_tau=.05, t=k)), game=[1, 1],
                            nopt=[2, 2], act=[1, 0], rec=[1, 2], logpi=np.log([.9, .1, .5, .5]),
                            candn=[8, 8, 0, 0], candq=[.5, .54, -1, -1], rootq=[.54, 0],
                            tgt=np.r_[w/w.sum(), 0., 0.])
            self.path = root/"shard_00000.npz"
            np.savez(self.path, **self.row)

    def test_temperatures_and_split(self):
        report = check.manifest(self.base)
        self.assertEqual((report["games"], report["searched"], report["rows"]), (6, 6, 12))
        self.assertEqual(len([r for r in report["shards"] if r["split"] == "val"]), 1)
        self.assertTrue(all(Path(r["path"]).exists() for r in report["shards"]))
        self.assertEqual(check.manifest(self.base, mac=())["games"], 5)

    def test_bad_data(self):
        for changes in (dict(act=[0, 0], rootq=[.5, 0]), dict(opp_hand=[0]), dict(tgt=[0, 1, 0, 0])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                np.savez(self.path, **(self.row | changes))
                check.inspect_shard(self.path, .0067, .05)

    def test_repeated_game(self):
        np.savez(self.path.with_name("shard_00001.npz"), **(self.row | {"value": [.2, .3]}))
        with self.assertRaisesRegex(ValueError, "game split"):
            check.manifest(self.base)

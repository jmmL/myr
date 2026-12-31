import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from perf import benchmark as bench


def example(trial=95):
    rows = bench.schedule()
    for row in rows:
        row["base"] = dict(ok=True, units=32, elapsed_ns=100, trace="a" * 64)
        row["trial"] = dict(row["base"], elapsed_ns=trial)
    return rows


class BenchmarkTests(unittest.TestCase):
    def test_order(self):
        for name in bench.WEIGHTS:
            rows = [r for r in bench.schedule() if r["workload"] == name]
            self.assertEqual(len({r["seed"] for r in rows}), 12)
            self.assertEqual([r["order"][0] for r in rows], ["base", "trial"] * 6)

    def test_flat_and_win(self):
        self.assertFalse(bench.score(example(100))["timing_pass"])
        result = bench.score(example())
        self.assertTrue(result["timing_pass"])
        self.assertAlmostEqual(result["speedup"], 100 / 95)

    def test_workload_guard(self):
        rows = example()
        for row in rows:
            if row["workload"] == "inference":
                row["trial"]["elapsed_ns"] = 103
        result = bench.score(rows)
        self.assertAlmostEqual(result["speedup"], (100 / 95)**.9 * (100 / 103)**.1)
        self.assertFalse(result["timing_pass"])

    def test_noise(self):
        rows = example()
        for row in rows:
            row["trial"]["elapsed_ns"] = 85 if row["block"] % 2 else 110
        result = bench.score(rows)
        self.assertGreater(result["speedup"], 1.01)
        self.assertLess(result["ci95"][0], 1)
        self.assertFalse(result["timing_pass"])

    def test_bad_samples(self):
        for change in [dict(ok=False), dict(units=31), dict(trace="b" * 64),
                       dict(trace=""), dict(elapsed_ns=0), dict(elapsed_ns=True)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                rows = example()
                rows[0]["trial"].update(change)
                bench.score(rows)

    def test_incomplete_or_duplicate(self):
        rows = example()
        with self.assertRaises(ValueError):
            bench.score(rows[:-1])
        rows[-1] = rows[0]
        with self.assertRaises(ValueError):
            bench.score(rows)

    def test_assets(self):
        digest = hashlib.sha256(b"test").hexdigest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(bench, "PINS", {}):
            root = Path(tmp)
            config = root / bench.RESOLVED
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"sets": {"fdn": {"files": {
                "net": {"path": "net", "sha256": digest}}}}}))
            pools = root / "organic/pools/bo1-dec27"
            pools.mkdir(parents=True)
            for code in ("fdn", "mh3"):
                (pools / f"{code}.report.json").write_text(json.dumps({"sha256": digest}))
                (pools / f"{code}.tsv.gz").write_bytes(b"test")
            self.assertEqual(list(bench.check(root)), ["missing or empty: net"])
            (root / "net").write_bytes(b"wrong")
            self.assertEqual(list(bench.check(root)), ["hash mismatch: net"])
            (root / "net").write_bytes(b"test")
            self.assertEqual(list(bench.check(root)), [])

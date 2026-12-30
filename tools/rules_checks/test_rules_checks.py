#!/usr/bin/env python3
"""The checks must not say "pass" about a run that was cut short: python3 tools/rules_checks/test_rules_checks.py (under a second)"""
import contextlib, io, json, pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import better_land_rule, extra_source_rule  # noqa: E402
from board_gate import compared, faulty, newly  # noqa: E402
from long_tests import judge  # noqa: E402
from small_boards import strays  # noqa: E402

PASS, FAIL = "--- PASS: TestA (0.1s)\n", "--- FAIL: TestB (0.1s)\n"


class LongTests(unittest.TestCase):
    def judge(self, text, rc, want=("TestA", "TestB"), before=("TestB",)):
        return judge(text, rc, want, set(before), {"TestPool"})

    def test_known_failure_alone_is_fine(self):
        self.assertFalse(self.judge(PASS + FAIL, 1))

    def test_new_failure(self):
        self.assertTrue(self.judge(PASS + FAIL, 1, before=()))

    def test_panic_after_a_known_failure(self):
        self.assertTrue(self.judge(PASS + FAIL + "panic: boom\n", 2))
        self.assertIn("TestC did not finish", self.judge(PASS + FAIL + "panic: test timed out\n", 2, want=("TestA", "TestB", "TestC")))

    def test_skips(self):
        self.assertTrue(self.judge("--- SKIP: TestA (0.0s)\n", 0, want=("TestA",)))
        pool = "=== RUN   TestPool\n    pool_test.go:44: %s\n--- SKIP: TestPool (0.0s)\n"
        self.assertFalse(self.judge(pool % "no fdn deck pool (set GORGE_POOLS)", 0, want=("TestPool",)))
        self.assertTrue(self.judge(pool % "review: bad fixture", 0, want=("TestPool",)))

    def test_nothing_ran(self):
        self.assertTrue(self.judge("testing: warning: no tests to run\nPASS\n", 0, want=("TestA",)))


class BoardGate(unittest.TestCase):
    LINE = "1000 boards, 19476 decisions in 26s (2284 boards a minute): 986 agree, 12 not dealt, 2 fault; 0 legal payments differ"

    def test_same_run(self):
        self.assertEqual(compared(self.LINE, 1000, 19476, 12), "")

    def test_short_or_refused(self):
        self.assertIn("played", compared(self.LINE, 12000, 19476, 12))
        self.assertIn("not compared", compared("1000 boards, 19476 decisions in 26s (1 boards a minute): 1000 refused; 0 legal payments differ", 1000, 19476, 12))
        self.assertIn("decisions", compared(self.LINE, 1000, 40000, 12))
        self.assertTrue(compared("something else", 1000, 1, 1))

    def test_another_fault_on_a_known_board(self):
        old = {5: ["options options :: K'rrik"], 7: ["the starts differ: decision kind"]}
        self.assertEqual(newly(old, dict(old)), {})
        self.assertEqual(newly(old, {5: ["panic outside the game"]}), {5: ["panic outside the game"]})
        self.assertEqual(list(newly(old, {**old, 9: ["the starts differ: decision kind"]})), [9])  # one more board not compared
        self.assertEqual(list(faulty(old)), [5])


class SwapRules(unittest.TestCase):
    def test_results_must_match_the_boards(self):
        boards = [{"name": f"Meltdown|hand|0|0|{t}"} for t in ("base", "0:Solar Transformer")]
        row = [json.dumps({"name": b["name"], "position": {"cards": []}, "plays": []}) for b in boards]
        for mod in (better_land_rule, extra_source_rule):
            with contextlib.redirect_stdout(io.StringIO()):
                mod.judge(boards, row)
            for wrong in (row[:1], row[::-1]):
                with self.assertRaises(SystemExit):
                    mod.judge(boards, wrong)


class SmallBoards(unittest.TestCase):
    def test_a_play_of_a_card_the_player_does_not_have(self):
        cards = [{"ref": 0, "zone": "hand", "ctrl": 0}, {"ref": 40, "zone": "battlefield", "ctrl": 1}]
        row = lambda kind, ref: {"name": "x", "position": {"cards": cards}, "plays": [{"kind": kind, "ref": ref, "code": "c"}]}
        self.assertFalse(strays([row("play", 0), {"name": "y", "error": "refused", "position": {"cards": None}, "plays": None}]))
        for kind, ref in (("cast", 90), ("play", 40)):
            self.assertEqual(len(strays([row(kind, ref)])), 1)


if __name__ == "__main__":
    unittest.main()

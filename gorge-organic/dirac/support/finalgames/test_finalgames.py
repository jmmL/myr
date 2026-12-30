"""python3 -m unittest dirac/support/finalgames/test_finalgames.py: the report's arithmetic, no engine needed."""
import contextlib, io, json, os, pathlib, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finalgames as fg

LOG = """bot menu: 1 added plays, 2 other payments and 3 hand-tapped menus compared with gorge, over 4 different plays
steps: 5 positions held against the rules; 1 copies played on beside their games, 6 questions compared; 1 random lines on copies, 1 on the bots' settings, 9 decisions
"""


def run_json(d, **k): (d / "run.json").write_text(json.dumps({"engine": "x", "seed": 1, "set": "s", "draft": "mh3", "real": 1, "random": 0, "odd": 0, "cards": "c", "c1": 0, "part": "1/1", "decks": "d", "net": None, **k}))


class Odd(unittest.TestCase):
    COST = {**{f"{c}{i}": {c} for c in "WUBRG" for i in range(30)}, **{f"gold{i}": set("WUB") for i in range(5)}, **{f"land{i}": None for i in range(5)}, "Plains": None, "Forest": None}

    def test_decks_are_legal_and_reach_every_shape(self):
        decks = [{n: int(c) for c, n in (e.split(" ", 1) for e in d["cards"].split("|"))} for d in fg.made_decks("odd", 7, 2000, self.COST)]
        self.assertEqual(decks, [{n: int(c) for c, n in (e.split(" ", 1) for e in d["cards"].split("|"))} for d in fg.made_decks("odd", 7, 2000, self.COST)])
        basics = set(fg.BASIC.values())
        seen = {"colours": set(), "large": 0, "copies": 0, "few": 0, "most": 0}
        for d in decks:
            size, lands = sum(d.values()), sum(c for n, c in d.items() if n in basics)
            self.assertGreaterEqual(size, 40)
            self.assertLessEqual(size - lands, fg.DRAFTED)
            seen["colours"].add(len(set(d) & basics))
            seen["large"] += size > 60
            seen["copies"] += max((c for n, c in d.items() if n not in basics), default=0) >= 10
            seen["few"] += lands <= size * .15
            seen["most"] += lands >= size * .6
        self.assertLessEqual({1, 2, 3, 4, 5}, seen.pop("colours"))
        self.assertGreater(min(seen.values()), 50, seen)


    def test_random_decks_are_of_the_listed_cards(self):
        for d in fg.made_decks("random", 7, 500, self.COST):
            deck = {n: int(c) for c, n in (e.split(" ", 1) for e in d["cards"].split("|"))}
            basics = {n for n in deck if n in fg.BASIC.values()}
            self.assertEqual((sum(deck.values()), sum(deck[n] for n in basics)), (40, 17))
            self.assertIn(len(basics), (2, 3))
            self.assertLessEqual(set(deck) - basics, set(self.COST))
            mine = {c for c, n in fg.BASIC.items() if n in basics}
            self.assertTrue(all((self.COST[n] or set()) <= mine for n in set(deck) - basics))


class Report(unittest.TestCase):
    def report(self, blocks, asked=None, outs=None, **k):
        """blocks: [(games, log)], one a file; games [(outcome, cause)]."""
        with tempfile.TemporaryDirectory() as d:
            o, n = pathlib.Path(d), 0
            (o / "real").mkdir()
            for games, log in blocks:
                (o / f"real/games-{n:06d}.tsv").write_text("".join(f"{n + i}\t9\ta|b\t{what}\t{why}\t10\t100\n" for i, (what, why) in enumerate(games)))
                (o / f"real/games-{n:06d}.log").write_text(log)
                n += len(games)
            run_json(o, real=asked or n, **k)
            out = io.StringIO()
            with contextlib.redirect_stdout(out): bad = fg.report([o])
            return bad, out.getvalue()

    def test_clean(self):
        bad, out = self.report([([("completed", "")] * 99 + [("stopped", "kernel: full")], LOG)])
        self.assertFalse(bad, out)
        self.assertIn("100 accounted for, 99 completed", out)
        self.assertIn("kernel: full  (games 99)", out)
        self.assertIn("random: NOT ASKED FOR", out)

    def test_one_refused_game_fails(self):
        bad, out = self.report([([("completed", "")] * 999 + [("refused-pair", "interaction r: K'rrik, Son of Yawgmoth, Fury: why: more")], LOG)])
        self.assertTrue(bad)
        self.assertIn("K'rrik, Son of Yawgmoth, Fury  (games 999)", out)

    def test_faults_fail(self):
        for what in ("differs", "hang", "error", "a new word"): self.assertTrue(self.report([([("completed", ""), (what, "x")], LOG)])[0], what)

    def test_games_not_played_fail(self): self.assertTrue(self.report([([("completed", "")], LOG)], asked=2)[0])

    def test_a_check_missing_from_one_block_fails(self):
        full = [("completed", "")] * fg.BLOCK
        self.assertFalse(self.report([(full, LOG), (full, LOG)])[0])
        for log in ("", LOG.replace("steps: 5", "steps: 0"), LOG.replace("and 3 hand", "and 0 hand"), LOG.splitlines()[1]): self.assertTrue(self.report([(full, LOG), (full, log)])[0], log)

    def test_too_many_stopped_or_none_completed_fails(self):
        self.assertTrue(self.report([([("refused-pair", "x")] * 3, "")])[0])
        self.assertTrue(self.report([([("completed", "")] * 49 + [("stopped", "x")], LOG)])[0])

    def test_a_run_with_no_games_fails(self): self.assertTrue(self.report([([], "")], asked=0)[0])

    def test_one_part_is_judged_on_its_own_games(self):
        bad, out = self.report([([("completed", "")] * fg.BLOCK, LOG)], asked=2 * fg.BLOCK, part="1/2")
        self.assertFalse(bad, out)
        self.assertIn("ONLY 1 OF 2 PARTS", out)
        self.assertNotIn("PASS", out)

    def final(self, n=2 * fg.BLOCK, stopped=(), read=(), log=LOG, drop=(), turns=10, seed=lambda i: i, decks=lambda i: f"a{i}|b{i}", least=None, **k):
        """A strict report on a run of n games of each population, in blocks."""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fg, "LEAST", {p: least or n for p in fg.KINDS}):
            o = pathlib.Path(d)
            for p in fg.KINDS:
                (o / p).mkdir()
                (o / p / "pairs.tsv").write_text("".join(f"a{i}\tb{i}\n" for i in range(n)))
                for first in range(0, n, fg.BLOCK):
                    (o / p / f"games-{first:06d}.tsv").write_text("".join(f"{i}\t{seed(i)}\t{decks(i)}\t{'stopped' if (p, i) in stopped else 'completed'}\tkernel board\t{turns}\t100\n"
                                                                          for i in range(first, min(n, first + fg.BLOCK)) if (p, i) not in drop))
                    (o / p / f"games-{first:06d}.log").write_text(log if p == "odd" else LOG)
            run_json(o, **{**{p: n for p in fg.KINDS}, "net": "n", **k})
            (o / "read").write_text("\n".join(read))
            out = io.StringIO()
            with contextlib.redirect_stdout(out): bad = fg.report([o], final=True, reviewed=o / "read")
            return bad, out.getvalue()

    def test_final_wants_everything(self):
        bad, out = self.final()
        self.assertFalse(bad, out)
        self.assertIn("PASS: every part", out)
        silent = LOG.replace("1 added plays, 2 other", "0 added plays, 0 other") + "bot menu: NO PLAY WAS COMPARED\n"
        crowd = LOG + "bot menu not compared: 9 too many sources to try by hand: Fury\n"
        for why, k in {"parts": {"part": "1/2"}, "not asked for": {"random": 0}, "not played": {"drop": {("c1", 3)}}, "no play was compared": {"log": silent}, "a final run plays": {"least": 10**4},
                       "without a turn": {"turns": 0}, "one seed": {"seed": lambda i: 9}, "not the decks": {"decks": lambda i: "a0|b0"}, "payments not compared": {"log": crowd}}.items():
            bad, out = self.final(**k)
            self.assertTrue(bad, why)
            self.assertIn(why, out.split("FAIL")[1])

    def test_final_wants_each_stopped_game_reviewed(self):
        k = {"stopped": {("random", 7)}}
        bad, out = self.final(**k)
        self.assertTrue(bad)
        self.assertIn("    x 1 random 7 kernel board", out)
        self.assertFalse(self.final(read=["# read by a person", "x 1 random 7 kernel board"], **k)[0])
        for other in ("x 1 random 8 kernel board", "y 1 random 7 kernel board", "x 2 random 7 kernel board", "x 1 random 7 kernel tables", "random 7"):  # another game, engine, seed or cause
            self.assertTrue(self.final(read=[other], **k)[0], other)

    def test_no_play_compared_fails_without_final_too(self):
        log = LOG.replace("1 added plays, 2 other", "0 added plays, 0 other") + "bot menu: NO PLAY WAS COMPARED\n"
        bad, out = self.report([([("completed", "")] * fg.BLOCK, log)])
        self.assertTrue(bad, out)
        self.assertIn("no play was compared", out)

    def accepting(self, blocks, n=fg.BLOCK, line=True, **k):
        """A run with the switch on, a list of accepted payments a block, over two parts; each payment: (game, play, waste)."""
        with tempfile.TemporaryDirectory() as d:
            outs = [pathlib.Path(d, "a"), pathlib.Path(d, "b")]
            for i, o in enumerate(outs):
                (o / "real").mkdir(parents=True)
                run_json(o, real=len(blocks) * n, accept=True, part=f"{i + 1}/2")
            for b, rows in enumerate(blocks):
                o, first = outs[b % 2] / "real", b * n
                (o / f"games-{first:06d}.tsv").write_text("".join(f"{first + i}\t9\ta|b\tcompleted\t\t10\t100\n" for i in range(n)))
                games = {i for i, _, _ in rows}
                (o / f"games-{first:06d}.log").write_text(LOG + (f"accepted payments: {k.get('payments', len(rows))} in {k.get('counted', len(games))} games, 0 of them spent more than gorge's own\n" if line else ""))
                if not rows: continue
                (o / f"repros/{first:06d}/accepted").mkdir(parents=True)
                for i in games - k.get("gone", set()): (o / f"repros/{first:06d}/accepted/accepted-pair{first + i}.repro.json").write_text("{}")
                (o / f"repros/{first:06d}/accepted-payments.jsonl").write_text("".join(json.dumps({"pair": first + i, "game": f"accepted-pair{first + i}.repro.json", "play": play, "cause": "why",
                                                                                          **({"waste": waste} if waste else {})}) + "\n" for i, play, waste in rows)[:-9 if k.get("cut") else None])
            out = io.StringIO()
            with contextlib.redirect_stdout(out): bad = fg.report(outs)
            return bad, out.getvalue()

    def test_accepted_payments_are_added_up_over_blocks_and_parts(self):
        bad, out = self.accepting([[(1, "Archway", ""), (1, "Archway", "")], [(2, "Archway", ""), (3, "Henge", "1 life")]])
        self.assertFalse(bad, out)
        self.assertIn("accepted payments: 4 in 3 of 500 games (at most 3); 1 spent more", out)
        self.assertIn("3  Archway: why  (in 2 games)", out)
        for path in ("a/real/repros/000000/accepted/accepted-pair1.repro.json", "b/real/repros/000250/accepted/accepted-pair252.repro.json"): self.assertEqual(out.count(path), 1, out)
        cheap, dear = out.split("SPENT MORE")
        self.assertIn("Henge: 1 life", dear)
        self.assertNotIn("Henge", cheap)

    def test_too_many_accepted_is_judged_over_the_run(self):
        four = [(i, "Archway", "") for i in range(4)]
        self.assertFalse(self.accepting([four] + [[]] * 12)[0])  # 4 of 3,250
        bad, out = self.accepting([four] + [[]] * 11)  # 4 of 3,000
        self.assertTrue(bad)
        self.assertIn("too many games with accepted payments", out)
        self.assertTrue(self.accepting([four[:2], four[:2]])[0])  # spread over blocks

    def test_an_incomplete_list_of_accepted_payments_fails(self):
        rows = [[(1, "Archway", "")], []]
        for k in ({"line": False}, {"counted": 2}, {"payments": 2}, {"gone": {1}}, {"cut": True}): self.assertTrue(self.accepting(rows, **k)[0], k)

    def test_different_runs_are_not_joined(self):
        for k in ({"decks": "e"}, {"net": "n"}, {"set": "t"}, {"engine": "y"}, {"accept": True}, {"part": "1/2"}, {"part": "2/3"}, {"part": "3/2"}, {"part": "0/2"}):
            with tempfile.TemporaryDirectory() as d:
                a, b = pathlib.Path(d, "a"), pathlib.Path(d, "b")
                a.mkdir(), b.mkdir()
                run_json(a, part="1/2")
                run_json(b, **{"part": "2/2", **k})
                with self.assertRaises(SystemExit): fg.report([a, b])


if __name__ == "__main__":
    unittest.main()

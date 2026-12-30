#!/usr/bin/env python3
"""The direct check must not pass what isn't on its list: python3 tools/direct_cards/test_direct.py (under a second)"""
import copy, json, pathlib, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import direct  # noqa: E402

BOT = json.loads((direct.TOOLS.parent / "organic/bots/resolved/c1.json").read_text())
ENV = (direct.HERE / "env-settings.txt").read_text()
SOURCE = "\n".join("\t" + x for x in ENV.split("func ")[0].splitlines()[:-1]) + "\n\nfunc " + ENV.split("func ")[1] + "\n"


def result(verdict, *notes):
    return {"verdict": verdict, "notes": list(notes)} if notes else {"verdict": verdict}


class Judge(unittest.TestCase):
    known = {"a": ("wrong", "-", "why"), "b": ("cant", "-", "why"), "n": ("pass", direct.mark(result("pass", "hm")), "why")}

    def judge(self, **r):
        return direct.judge({"n": result("pass", "hm"), "a": result("wrong"), "b": result("cant"), **r}, self.known)

    def test_as_listed(self):
        self.assertEqual(self.judge(c=result("pass")), ([], [], []))

    def test_new(self):
        for v in ("wrong", "stopped", "cant", "not-asked", "refused", "not-offered"):
            self.assertEqual(self.judge(c=result(v))[0], ["c"])
        self.assertEqual(self.judge(c=result("pass", "a new note"))[0], ["c"])

    def test_listed_test_changes(self):
        self.assertEqual(self.judge(a=result("pass"), b=result("wrong"), n=result("pass", "other"))[1], ["a", "b", "n"])
        self.assertEqual(self.judge(a={"verdict": "wrong", "fails": ["in another way"]})[1], ["a"])

    def test_listed_test_is_gone(self):
        self.assertEqual(direct.judge({"a": result("wrong")}, self.known)[2], ["b", "n"])


class Settings(unittest.TestCase):
    def check(self, env=SOURCE, bot=BOT):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "organic").mkdir()
            (pathlib.Path(d) / "organic/env.go").write_text(env)
            direct.same_settings(pathlib.Path(d), bot)

    def test_today(self):
        self.check()

    def test_bot_gets_another_switch(self):
        for s in ("solver", "sac_mana", "sac_treasure", "old_fees", "something_new"):
            bot = copy.deepcopy(BOT)
            bot["sets"]["mh3"]["settings"][s] = True
            self.assertRaises(direct.Broken, self.check, bot=bot)
        bot = copy.deepcopy(BOT)
        del bot["sets"]["fdn"]["settings"]["keep_hand"]
        self.assertRaises(direct.Broken, self.check, bot=bot)

    def test_environment_changes_a_setting(self):
        for old, new in (("AutoTrample = true", "AutoTrample = false"), ("\n\nfunc", "\n\tif x { e.dcfg.AutoDivide = true }\n\nfunc"),
                         ("\treturn c", "\tc.KeepBest = 3\n\treturn c"), ("c.OfferAll |=", "c.OfferAll &=")):
            self.assertIn(old, SOURCE)
            self.assertRaises(direct.Broken, self.check, env=SOURCE.replace(old, new))


class List(unittest.TestCase):
    def test_every_line_has_a_reason(self):
        for c, (v, _, why) in direct.read_known(direct.KNOWN.read_text()).items():
            self.assertTrue(why.strip() and "TODO" not in why, c)
            self.assertIn(v, ("pass", "wrong", "not-offered", "not-asked", "stopped", "refused", "cant"))


if __name__ == "__main__":
    unittest.main()

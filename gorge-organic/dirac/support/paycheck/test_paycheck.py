"""python3 -m unittest dirac/support/paycheck/test_paycheck.py: the judge's rules on fixed positions, no engine needed."""
import contextlib, io, json, os, subprocess, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paycheck as pc


def position(life=20, energy=0, active=0, **zones):
    cards, power = [], {"Serra Angel": 4, "Hill Giant": 3, "Savannah Lions": 2}
    for zone, names in zones.items():
        for n in names:
            cards.append({"ref": len(cards), "name": n, "zone": zone, "owner": 0, "ctrl": 0, "power": power.get(n, 0), "token": n.endswith("Token")})
    return {"cards": cards, "life": [life, 20], "energy": [energy, 0]}, active


def ways(name, **k):
    """{(way, choice, target name, life for Phyrexian mana)}, without those the judge doesn't miss."""
    p = pc.Pos(position(**k)[0], 0, k.get("active", 0))
    me = next(x for x in p.all.values() if x.name == name)
    return {(s.name, o["key"], p.all[t].name if t in p.all else t, lf) for s, o, t, lf, own in pc.legal(p, me) if not own}


def line(**k): return {"answers": [], "tapped": [], "moved": {}, "targets": [], "life": [0, 0], "energy": [0, 0], "pool": [0] * 6, "stack": 1, **k}


class Rules(unittest.TestCase):
    def test_life_is_paid_with_what_a_painful_source_left(self):
        k = dict(hand=["Dismember"], battlefield=["Barbarian Ring", "Savannah Lions"])
        self.assertEqual(ways("Dismember", life=4, **k), set())  # 3 left, 4 to pay
        self.assertEqual({w[3] for w in ways("Dismember", life=6, **k)}, {4})
        self.assertEqual(ways("Dismember", life=5, **k), set())  # legal, and dead: not missed

    def test_life_for_a_cost_and_for_mana_add_up(self):
        got = ways("Toxic Deluge", life=5, hand=["Toxic Deluge"], battlefield=["Island", "Island", "K'rrik, Son of Yawgmoth"])
        self.assertEqual({w[1] for w in got}, {"X=0", "X=1", "X=2", "X=3"})

    def test_a_line_that_pays_more_life_than_there_is(self):
        p = pc.Pos(position(life=4, hand=["Dismember"], battlefield=["Barbarian Ring", "Savannah Lions"])[0], 0, 0)
        ln = line(tapped=[1], moved={"0": "stack"}, targets=["2"], life=[-5, 0])
        self.assertFalse(pc.explain(p, p.all[0], ln, pc.legal(p, p.all[0])))

    def test_the_payer_chooses_what_tower_sacrifices(self):
        got = ways("Spymaster's Vault", battlefield=["Spymaster's Vault", "Phyrexian Tower", "Serra Angel", "Savannah Lions"])
        self.assertEqual({w[2] for w in got}, {"Serra Angel", "Savannah Lions"})

    def test_timing_and_graveyard(self):
        k = dict(battlefield=["Swamp"] * 3, graveyard=["Nethergoyf", "Ornithopter", "Island", "Divination"])
        self.assertEqual({w[:2] for w in ways("Nethergoyf", **k)}, {("escape", "exile 4+5+6")})
        self.assertEqual(ways("Nethergoyf", active=1, **k), set())

    def test_six_and_herigast(self):
        k = dict(battlefield=["Six", *["Plains"] * 4], hand=["Island"], graveyard=["Nyxborn Unicorn"])
        self.assertEqual({w[0] for w in ways("Nyxborn Unicorn", **k)}, {"retrace (Six)", "bestow, retrace (Six)"})
        self.assertIn("emerge (Herigast)", {w[0] for w in ways("Serra Angel", hand=["Serra Angel"], battlefield=["Herigast, Erupting Nullkite", "Plains", "Plains"])})

    def test_a_kicked_cast_at_the_plain_price(self):
        pos, _ = position(hand=["Orim's Chant"], battlefield=["Plains", "Plains"])
        play = lambda mode, tapped: {"kind": "cast", "ref": 0, "name": "Orim's Chant", "mode": mode, "code": f"cast(#0,-,{mode})",
                                     "lines": [line(tapped=tapped, moved={"0": "stack"}, targets=[t]) for t in ("p0", "p1")]}
        probe = [{"name": "x", "seat": 0}]
        with contextlib.redirect_stdout(io.StringIO()):
            good = pc.judge(probe, [{"name": "x", "position": pos, "plays": [play(0, [1]), play(1, [1, 2])]}])
            bad = pc.judge(probe, [{"name": "x", "position": pos, "plays": [play(0, [1]), play(1, [1])]}])
            none = pc.judge(probe, [{"name": "x", "position": pos, "plays": []}])
        self.assertEqual((good, bad > 0, none), (0, True, 1))

    def judged(self, pos, plays):
        """The faults of one position, and those that known.txt doesn't excuse."""
        row = {"name": "x", "position": pos, "plays": plays}
        with contextlib.redirect_stdout(io.StringIO()): n = pc.judge([{"name": "x", "seat": 0}], [row], show=99)
        self.assertEqual(n, sum(map(len, pc.judge.found.values())))  # all of them reach the standing test
        with mock.patch.object(pc, "kept", return_value=[{"name": "x", "seat": 0}]), \
                mock.patch.object(pc.os, "cpu_count", return_value=1), mock.patch.object(pc.concurrent.futures, "ProcessPoolExecutor", pc.concurrent.futures.ThreadPoolExecutor), \
                mock.patch.object(pc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(row), "")), contextlib.redirect_stdout(io.StringIO()):
            return n, sum(map(len, pc.standing("payprobe", 0, 0).values()))

    def test_the_price_is_the_modes_own(self):
        pos, _ = position(hand=["Orim's Chant"], battlefield=["Plains", "Plains"])
        play = lambda mode, tapped: {"kind": "cast", "ref": 0, "name": "Orim's Chant", "mode": mode, "code": f"cast(#0,-,{mode})",
                                     "lines": [line(tapped=tapped, moved={"0": "stack"}, targets=[t]) for t in ("p0", "p1")]}
        self.assertEqual(self.judged(pos, [play(0, [1]), play(1, [1, 2])]), (0, 0))
        self.assertGreater(self.judged(pos, [play(0, [1, 2]), play(1, [1])])[1], 0)

    def test_every_mode_and_its_own_targets(self):
        pos, _ = position(hand=["Collective Resistance"], battlefield=["Forest", "Forest", "Solar Transformer", "Basking Broodscale"])
        pos["cards"][3]["tapped"] = True
        pos["cards"][4].update(ctrl=1, owner=1)
        play = lambda *lines: [{"kind": "cast", "ref": 0, "name": "Collective Resistance", "mode": 0, "code": "cast(#0,-,0)",
                                "lines": [line(tapped=[1, 2], moved={"0": "stack"}, answers=[m, "target"], targets=[t]) for m, t in lines]}]
        artifact, creature = ("mode", "3"), ("mode(-,-,1)", "4")
        self.assertEqual(self.judged(pos, play(artifact, creature)), (0, 0))
        for wrong in ([artifact], [creature], [artifact, creature, ("mode", "1")], [("mode", "4"), ("mode(-,-,1)", "3")], [artifact, ("mode(-,-,2)", "4")]):
            self.assertGreater(self.judged(pos, play(*wrong))[1], 0, wrong)

    def test_targets_of_a_when_you_cast_ability(self):
        # Depth Defiler's creature is chosen after the Spawn was sacrificed for mana.
        pos, _ = position(hand=["Depth Defiler"], battlefield=["Island"] * 4 + ["Eldrazi Spawn Token"])
        cast = lambda *lines: [{"kind": "cast", "ref": 0, "name": "Depth Defiler", "mode": 0, "code": "cast(#0,-,0)",
                                "lines": [line(tapped=[1, 2, 3, 4], moved={"0": "stack", "5": ""}, answers=["mode"], targets=[t]) for t in lines]}]
        self.assertEqual(self.judged(pos, cast("p0", "p1")), (0, 0))
        self.assertGreater(self.judged(pos, cast("p0", "p1", "5"))[1], 0)

    def test_a_play_of_nothing_is_a_fault(self):
        pos, _ = position(battlefield=["Forest"])
        self.assertEqual(self.judged(pos, [{"kind": "cast", "ref": 90, "mode": 0, "code": "cast(#90,-,0)", "lines": []}]), (1, 1))

    def test_known_faults_hide_no_other_choice(self):
        pos, _ = position(life=2, hand=["Toxic Deluge"], battlefield=["Swamp"] * 3)
        cast = lambda *xs: [{"kind": "cast", "ref": 0, "name": "Toxic Deluge", "mode": 0, "code": "cast(#0,-,0)",
                             "lines": [line(tapped=[1, 2, 3], moved={"0": "stack"}, life=[-x, 0], answers=[f"choose:x(-,-,{x})"]) for x in xs]}]
        self.assertEqual(self.judged(pos, cast(0, 1, 2)), (0, 0))
        for xs in ((0, 1), (0, 2), (1, 2)): self.assertEqual(self.judged(pos, cast(*xs)), (1, 1), xs)
        # X short by the Tower's {B}{B} is known, and one less than that isn't
        pos, _ = position(hand=["Meltdown"], battlefield=["Mountain", "Phyrexian Tower", "Savannah Lions"])
        melt = lambda *lines: [{"kind": "cast", "ref": 0, "name": "Meltdown", "mode": 0, "code": "cast(#0,-,0)", "lines":
                                [line(tapped=t, moved={"0": "stack", **m}, answers=[f"choose:x(-,-,{x})"]) for x, t, m in lines]}]
        zero, one, two = (0, [1], {}), (1, [1, 2], {}), (2, [1, 2], {"3": "graveyard"})
        self.assertEqual(self.judged(pos, melt(zero, one, two)), (0, 0))
        self.assertEqual(self.judged(pos, melt(zero, one)), (1, 0))
        self.assertEqual(self.judged(pos, melt(zero, two)), (1, 1))

    def test_known_faults_are_about_the_black_mana(self):
        k = dict(battlefield=["Plains", "Swamp", "Bloom Tender", "K'rrik, Son of Yawgmoth", "Savannah Lions"])
        for name, answers in (("Expel the Unworthy", ()), ("Fangs of Kalonia", ())):  # no {B} in the cost, so a missing target is new
            pos, _ = position(hand=[name], **{**k, "battlefield": [x if name != "Fangs of Kalonia" else "Forest" if x == "Plains" else x for x in k["battlefield"]]})
            p = pc.Pos(pos, 0, 0)
            targets = sorted({str(w[2]) for w in pc.legal(p, p.all[0]) if not w[1]["key"] and w[0].name == "cast"})
            play = lambda ts: [{"kind": "cast", "ref": 0, "name": name, "mode": 0, "code": "cast(#0,-,0)", "lines": [line(tapped=[1, 2], moved={"0": "stack"}, targets=[t]) for t in ts]}]
            full, less = self.judged(pos, play(targets)), self.judged(pos, play(targets[1:]))
            self.assertEqual(less[1], full[1] + 1, name)

    def test_an_abilitys_number_is_its_place_on_the_card(self):
        pos, _ = position(battlefield=["Short Sword", "Plains", "Savannah Lions"])
        equip = lambda n: [{"kind": "activate", "ref": 0, "name": "Short Sword", "mode": n, "code": f"activate(#0,-,{n})", "lines": [line(tapped=[1], targets=["2"])]}]
        self.assertEqual(self.judged(pos, equip(0)), (0, 0))
        self.assertGreater(self.judged(pos, equip(1))[1], 0)

    def test_x_counts_in_the_mana_value_on_the_stack(self):
        k = dict(hand=["Kozilek's Command"])
        for wastes, most in ((6, 5), (5, 3)):  # X = 5: seven, so one less with It That Heralds the End
            got = ways("Kozilek's Command", battlefield=["It That Heralds the End"] + ["Wastes"] * wastes, **k)
            self.assertEqual(max(int(w[1][2:]) for w in got), most)

    def test_a_replicated_price_is_not_the_plain_cast(self):
        pos, _ = position(energy=3, hand=["Reiterating Bolt"], battlefield=["Mountain", "Mountain", "Savannah Lions"])
        cast = lambda mode, e: {"kind": "cast", "ref": 0, "name": "Reiterating Bolt", "mode": mode, "code": f"cast(#0,-,{mode})",
                                "lines": [line(tapped=[1, 2], moved={"0": "stack"}, targets=["3"], energy=[-e, 0])]}
        self.assertEqual(self.judged(pos, [cast(0, 0), cast(1, 3)]), (0, 0))
        self.assertGreater(self.judged(pos, [cast(0, 3), cast(1, 0)])[1], 0)

    def test_a_line_that_stops_the_engine_is_a_fault(self):
        pos, _ = position(hand=["Savannah Lions"], battlefield=["Plains"])
        good = line(tapped=[1], moved={"0": "stack"})
        play = lambda *more: [{"kind": "cast", "ref": 0, "name": "Savannah Lions", "mode": 0, "code": "cast(#0,-,0)", "lines": [good, *more]}]
        self.assertEqual(self.judged(pos, play({**good, "failed": "reversed"})), (0, 0))
        for why in ("stopped: kernel full", "no end"): self.assertEqual(self.judged(pos, play({**good, "failed": why})), (1, 1))

    def test_a_line_without_its_x_or_with_a_mode_the_card_lacks(self):
        pos, _ = position(hand=["Meltdown"], battlefield=["Mountain"])
        play = lambda a: [{"kind": "cast", "ref": 0, "name": "Meltdown", "mode": 0, "code": "cast(#0,-,0)", "lines": [line(tapped=[1], moved={"0": "stack"}, answers=a)]}]
        self.assertEqual(self.judged(pos, play(["choose:x"])), (0, 0))
        for a in ([], ["choose:x", "mode"], ["choose:x(-,-,1)"]): self.assertGreater(self.judged(pos, play(a))[1], 0, a)

    def test_a_set_up_that_can_be_paid_is_not_excused(self):
        with contextlib.redirect_stdout(io.StringIO()):
            for field, new in ((["Mountain", "Mountain"], 1), (["Mountain", "Mountain", "Charitable Levy"], 0)):
                q = {"name": "x", "seat": 0, "prelude": ["cast:p0:Dragon Fodder"], "setup": {"p0": {"battlefield": field}}}
                pc.judge([q, q | {"name": "y"}], [{"name": "x", "error": "prelude cast:p0:Dragon Fodder is not offered: []"}, {"name": "y", "position": position(hand=["Savannah Lions"])[0], "plays": []}])
                self.assertEqual("not offered" in str(pc.judge.found), bool(new))

    def test_input_that_stops_early(self):
        for results in ([], [{"name": "x", "error": "no such card"}]):
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()): pc.judge([{"name": "x", "seat": 0}], results)


    def test_a_card_that_died_is_left_out_only_when_tower_killed_it(self):
        # Nethergoyf escapes by exiling the Lions with three cards of the graveyard.
        pos, _ = position(battlefield=["Phyrexian Tower", "Swamp", "Swamp", "Swamp", "Savannah Lions"], graveyard=["Nethergoyf", "Short Sword", "Island", "Divination"])
        def run(tapped):
            ln = line(tapped=tapped, moved={"5": "stack", **dict.fromkeys("4678", "exile")})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                pc.judge([{"name": "x", "seat": 0}], [{"name": "x", "position": pos, "plays": [{"kind": "cast", "ref": 5, "name": "Nethergoyf", "mode": 15, "code": "cast(#5,-,15)", "lines": [ln]}]}])
            return out.getvalue()
        tower, swamps = run([0, 1]), run([1, 2, 3])
        self.assertIn("a card that died for the mana", tower)
        self.assertNotIn("ILLEGAL", tower)
        self.assertIn("ILLEGAL", swamps)

    def test_escalate_counts_untapped_lands_and_modes_with_a_target(self):
        k = dict(hand=["Collective Resistance"])
        self.assertEqual({w[1] for w in ways("Collective Resistance", battlefield=["Forest"] * 4 + ["Solar Transformer", "Path of Annihilation"], **k)}, {"1 modes", "2 modes"})
        self.assertEqual({w[1] for w in ways("Collective Resistance", battlefield=["Forest"] * 4 + ["Short Sword"], **k)}, {"1 modes"})

    def test_x_counts_a_mana_ability_that_reads_the_board(self):
        got = ways("Wildwood Scourge", hand=["Wildwood Scourge"], battlefield=["Forest", "Plains", "Plains", "Bloom Tender", "Serra Angel"])
        self.assertEqual({w[1] for w in got}, {f"X={n}" for n in range(5)})

    def test_hybrid_symbols_and_krriks_life(self):
        k = dict(hand=["Revitalizing Repast"])
        self.assertTrue(ways("Revitalizing Repast", battlefield=["Swamp", "Grizzly Bears"], **k))
        self.assertTrue(ways("Revitalizing Repast", battlefield=["Forest", "Grizzly Bears"], **k))
        self.assertFalse(ways("Revitalizing Repast", battlefield=["Plains", "Grizzly Bears"], **k))
        self.assertEqual({w[3] for w in ways("Revitalizing Repast", battlefield=["K'rrik, Son of Yawgmoth"], **k)}, {2})

    def test_mana_with_a_price_or_a_restriction(self):
        self.assertTrue(ways("Reiterating Bolt", hand=["Reiterating Bolt"], battlefield=["Arena of Glory", "Mountain", "Grizzly Bears"]))
        self.assertFalse(ways("Skoa, Embermage", hand=["Skoa, Embermage"], battlefield=["Arena of Glory"] + ["Mountain"] * 4))  # five mana
        self.assertTrue(ways("Skoa, Embermage", hand=["Skoa, Embermage"], battlefield=["Arena of Glory"] + ["Mountain"] * 5))
        sage = ["Sage of the Unknowable", "Plains"]
        self.assertFalse(ways("Pacifism", hand=["Pacifism"], battlefield=sage))
        self.assertTrue(ways("Idol of False Gods", hand=["Idol of False Gods"], battlefield=sage))

    def test_cheaper_and_dearer(self):
        lands = ["Forest"] * 2
        self.assertTrue(ways("Trickster's Elk", hand=["Trickster's Elk"], battlefield=lands + ["Grizzly Bears"]))
        self.assertFalse(ways("Trickster's Elk", hand=["Trickster's Elk"], battlefield=lands + ["Grizzly Bears", "Charitable Levy"]))  # bestowed: no creature spell
        self.assertTrue(ways("Warped Tusker", hand=["Warped Tusker"], battlefield=["Forest"] * 6 + ["It That Heralds the End"]))
        self.assertFalse(ways("Frogmyr Enforcer", hand=["Frogmyr Enforcer"], battlefield=["Mountain"] * 3 + ["It That Heralds the End"]))  # prototyped: red, and 4

    def test_foundations_costs(self):
        k = dict(hand=["Eaten Alive"], battlefield=["Swamp", "Swamp", "Mocking Sprite", "Bloom Tender"])
        self.assertIn("or pay {3}{B}", {w[1] for w in ways("Eaten Alive", **k)})  # {3}{B}{B}, one less, from B, B and Tender's U and G
        k["battlefield"].remove("Mocking Sprite")
        self.assertNotIn("or pay {3}{B}", {w[1] for w in ways("Eaten Alive", **k)})
        self.assertEqual(ways("Serra Angel", hand=["Serra Angel"], battlefield=["Giada, Font of Hope", "Plains", "Plains", "Plains", "Plains"]) != set(), True)
        self.assertEqual(ways("Ajani's Pridemate", hand=["Ajani's Pridemate"], battlefield=["Giada, Font of Hope", "Plains"]), set())  # no Angel

    def test_a_prototyped_spell_is_coloured(self):
        k = dict(hand=["Frogmyr Enforcer"], battlefield=["Swamp", "Sage of the Unknowable", "Mountain", "Mountain"])
        self.assertNotIn("prototype", {w[0] for w in ways("Frogmyr Enforcer", **k)})

    def test_selftest_needs_something_to_spoil(self):
        for results in ([], [{"name": "x", "error": "no such card"}]):
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()): pc.selftest([{"name": "x", "seat": 0}], results)


if __name__ == "__main__":
    unittest.main()

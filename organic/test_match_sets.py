"""The two-set match (organic/match_sets.py): its verdicts, what is left out, and its false wins. No game library needed."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_sets as M  # noqa: E402

PLAN = M.load(M.ROOT / "organic/matches/crown-template-a10-k2.json")   # the matches that crowned a10 and K2


def rec(s, **kw):
    return {"score": s, "worst": s, "games": 2, "stopped": [], "panics": 0, "cut": 0, "PoSeatNanos": [1e9, 1e9],
            "PoSeatDecisions": [10, 10], **kw}


def pairs(mean, n, side=0.13):
    """n pairs with this exact mean (to a pair) and a real match's spread."""
    d = mean - 0.5
    win, loss = round((side + d) * n), round((side - d) * n)
    x = np.array([1.0] * win + [0.0] * loss + [0.5] * (n - win - loss))
    np.random.default_rng(0).shuffle(x)
    return x


def match(fdn, mh3, n=2000):
    return {"fdn": dict(enumerate(map(rec, pairs(fdn, n)))), "mh3": dict(enumerate(map(rec, pairs(mh3, n))))}


def verdict(by, rule, look=2000, **kw):
    return M.judge(by, {**PLAN, "rule": rule, **kw}, look)["verdict"]


def stand_in_root(tmp_path, monkeypatch):
    """The project folder with the real bots and plans, and made-up copies of the files that a bot's opening rules are read
    from. The real ones (a network and its fitted rules) are run output, so only the Mac has them."""
    root = tmp_path / "root"
    (root / "organic").mkdir(parents=True)
    for d in ("bots", "matches"):
        shutil.copytree(M.ROOT / "organic" / d, root / "organic" / d)
    for f in (root / "organic/bots").glob("*.json"):
        b = json.loads(f.read_text())
        for r in (b.get("rules") or {}).values():
            if r and "from" in r:
                net, rules = root / b["net"], root / r["from"]
                net.parent.mkdir(parents=True, exist_ok=True)
                net.write_bytes(b["name"].encode())
                rules.parent.mkdir(parents=True, exist_ok=True)
                rules.write_text(json.dumps({"net_sha256": hashlib.sha256(net.read_bytes()).hexdigest(),
                                             **{k: str(rules.parent.relative_to(root) / f"{k}.json") for k in ("open_rule", "bottom_rule")}}))
    monkeypatch.setattr(M, "ROOT", root)
    return root


def test_each_rule():
    # clear on MH3, level on Foundations: only "both" wants more
    by = match(0.50, 0.545)
    assert verdict(by, "average") == "win"
    assert verdict(by, "both") in ("inconclusive", "stop: no gain")
    assert verdict(by, "separate") in ("fdn: inconclusive and mh3: win", "fdn: stop: no gain and mh3: win")
    # better on both
    by = match(0.53, 0.53)
    assert verdict(by, "average") == verdict(by, "both") == "win"
    # much better on MH3, 2.5 points worse on Foundations: the average alone must not crown it
    by = match(0.475, 0.56)
    assert "not ruled out on fdn" in verdict(by, "average")
    assert verdict(by, "average", max_loss=6) == "win"
    assert verdict(match(0.45, 0.47), "average") == "loss"


def test_no_rule_never_ends_a_match():
    r = M.judge(match(0.56, 0.56), {**PLAN, "rule": None}, 1000)
    assert r["verdict"] == "play on" and r["looks"][0]["under_each_rule"]["both"] == "win"


def test_a_crown_won_at_the_look_stands():
    q1 = {"fdn": {"score": 0.55, "se": 0.008}, "mh3": {"score": 0.505, "se": 0.008}}
    v, each = M.decide(q1, "separate", 2.797, 1.5, False)
    assert v == "play on" and each["fdn"] == "win"
    q2 = {"fdn": {"score": 0.505, "se": 0.0056}, "mh3": {"score": 0.505, "se": 0.0056}}
    assert M.decide(q2, "separate", 1.977, 1.5, True, each)[0] == "fdn: win and mh3: inconclusive"


def test_left_out_and_no_verdict():
    by = match(0.54, 0.54)
    for k in range(0, 300, 10):
        by["mh3"][k] = rec(None, games=0, worst=None)          # refused: 1.5%
    r = M.judge(by, {**PLAN, "rule": "average"}, 2000)
    assert r["verdict"] == "win" and r["looks"][0]["mh3"]["refused"] == 30 and r["looks"][0]["mh3"]["pairs"] == 970
    for k in range(1, 1000, 20):
        by["mh3"][k] = rec(1.0, stopped=["loop"], worst=0.5)   # stopped games in 5% of pairs
    assert "stopped games" in verdict(by, "average")
    by = match(0.54, 0.54)
    for k in range(20):
        by["fdn"][k] = rec(0.5, panics=1)
    assert "crashes" in verdict(by, "average")
    with pytest.raises(SystemExit):
        verdict({"fdn": by["fdn"], "mh3": {k: by["mh3"][k] for k in range(900)}}, "average")


def test_a_slower_bot_needs_a_rematch():
    by = match(0.55, 0.55)
    by["fdn"] = {k: {**r, "PoSeatNanos": [1.3e9, 1e9]} for k, r in by["fdn"].items()}
    assert "rematch" in verdict(by, "average")
    assert verdict(by, "average", mode="raw") == "win"


def test_plans_and_bots(tmp_path, monkeypatch):
    root = stand_in_root(tmp_path, monkeypatch)
    for f in sorted((M.ROOT / "organic/matches").glob("*.json")):
        if json.loads(f.read_text()).keys() & {"matches", "sets"} == {"matches"}:
            continue                             # a reading rule for score_next.py, not a match plan: test_next.py tests those
        p = M.load(f)
        assert all(b["net"].endswith(".orgw") for k in M.SETS for b in M.seats(p, k))
    assert M.bot("organic/bots/mh3-k2.json", "mh3")["open_rule"] and not M.bot("organic/bots/mh3-k2.json", "fdn")["open_rule"]
    (root / json.loads((root / "organic/bots/mh3-k2.json").read_text())["net"]).write_bytes(b"another network")
    with pytest.raises(SystemExit, match="fitted to another network"):
        M.bot("organic/bots/mh3-k2.json", "mh3")
    a9 = M.bot("organic/bots/a9.json", "fdn")
    assert a9["worlds"] == 56 and a9["open_rule"] and not M.bot("organic/bots/a9.json", "mh3")["open_rule"]
    bad = json.loads((M.ROOT / "organic/matches/crown-template.json").read_text())
    for change in ({"rule": "best"}, {"looks": [[1000, 1.96]]}, {"sets": {"fdn": bad["sets"]["fdn"]}}):
        (tmp_path / "p.json").write_text(json.dumps({**bad, **change}))
        with pytest.raises(SystemExit):
            M.load(tmp_path / "p.json")


def test_the_settings_are_the_champions_own(tmp_path, monkeypatch):
    """MH3: 311's match, with its two dealing fixes on both seats (311 left them out of the old bot's). Foundations: a10's, that is 305's (a9's crowning match) with 297's bundle on both seats, apart from the two bots."""
    pytest.importorskip("torch")                 # match_297 needs it, and a cloud clone may not have it
    import match_297
    import match_305
    import match_311
    monkeypatch.setattr(M.imagined_lists, "pool", lambda s: f"list of {M.F.pool(s).parent.name}")
    monkeypatch.setenv("ORGANIC_SPEED", "0")
    p311 = json.loads((M.ROOT / "organic/matches/crown-template-a10-k2.json").read_text())   # 311's old bot, no longer the template's
    p311["old"]["mh3"] = "organic/bots/mh3-j2.json"
    k2 = json.loads((M.ROOT / "organic/bots/mh3-k2.json").read_text())   # K2 as it played then, before 313's opening rules
    k2.pop("rules")
    (tmp_path / "k2.json").write_text(json.dumps(k2))
    p311["new"] = str(tmp_path / "k2.json")
    (tmp_path / "p311.json").write_text(json.dumps(p311))
    ours = M.config(M.load(tmp_path / "p311.json"), "mh3", tmp_path)
    assert (ours.pop("open_rule"), ours.pop("bottom_rule")) == (["", ""], ["", ""])
    assert (ours.pop("opp_unbiased_deal"), ours.pop("opp_seen_worlds")) == (True, True)
    assert ours == match_311.config(tmp_path)
    ours = M.config(PLAN, "fdn", tmp_path)
    crown = match_305.config({"worlds": 56, "open_rule": "", "bottom_rule": ""}, "n0", "n1")
    for k in ("look_ext", "look_ext_rule"):
        assert k not in crown
    for k in ("go_net", "open_rule", "bottom_rule", "playout", "opp_playout"):
        ours.pop(k), crown.pop(k)
    bundle = {k: [v[0]] * 2 if isinstance(v, list) else v for k, v in match_297.members().items()}   # the new bot's half of 297, for both
    assert ours == {**crown, **bundle, "opp_unbiased_deal": True, "cache_key128": True}


QUICK = M.load(M.ROOT / "organic/matches/319-quick-check.json")


@pytest.mark.parametrize("name", ["319-quick-check", "319-on-bundle"])
def test_a_change_is_the_only_difference(name, tmp_path, monkeypatch):
    """Exp 319: both seats are the same bot, whatever the base, but for the setting under test."""
    stand_in_root(tmp_path, monkeypatch)
    monkeypatch.setattr(M.imagined_lists, "pool", lambda s: f"list of {M.F.pool(s).parent.name}")
    p = M.load(M.ROOT / f"organic/matches/{name}.json")
    for side in M.SETS:
        ex = M.config(p, side, tmp_path)
        assert ex["playout_stop_steps"] == [4, 0] and ex["playout_drop_from"] == [8, 0] and ex["playout_stop_step"] == 8
        assert ex["playout_stop_early_z"] == [3, 0]
        for k, v in ex.items():
            if f"opp_{k}" in ex and k != "belief":
                assert ex[f"opp_{k}"] == v, k
            if isinstance(v, list) and k not in (*p["change"], "opp_belief_pools"):
                assert len(v) == 2 and v[0] == v[1], k
        for k in ("unbiased_deal", "seen_worlds"):
            assert ex.get(k, False) == ex.get(f"opp_{k}", False)


def test_a_budget_is_the_only_difference(tmp_path, monkeypatch):
    """Exp 340: the new bot is the old one with 4 times the limits, and nothing else differs."""
    stand_in_root(tmp_path, monkeypatch)
    monkeypatch.setattr(M.imagined_lists, "pool", lambda s: f"list of {M.F.pool(s).parent.name}")
    crown = json.loads((M.ROOT / "organic/matches/crown-template-a10-k2.json").read_text())
    (tmp_path / "p.json").write_text(json.dumps({**crown, "new": "old", "budget": 4}))
    p = M.load(tmp_path / "p.json")
    for side, worlds in (("fdn", 56), ("mh3", 64)):
        ex = M.config(p, side, tmp_path)
        assert (ex["playout"], ex["opp_playout"]) == (4 * worlds, worlds)
        assert ex.get("playout_max_asks") == ([40000, 10000] if side == "fdn" else None)
        for k, v in ex.items():
            if f"opp_{k}" in ex and k not in ("belief", "playout"):
                assert ex[f"opp_{k}"] == v, k
            if isinstance(v, list) and k not in ("playout_max_asks", "opp_belief_pools"):
                assert len(v) == 2 and v[0] == v[1], k
        for k in ("unbiased_deal", "seen_worlds"):
            assert ex.get(k, False) == ex.get(f"opp_{k}", False)
    for bad in (0, 1, 4.0, True):
        (tmp_path / "p.json").write_text(json.dumps({**crown, "new": "old", "budget": bad}))
        with pytest.raises(SystemExit):
            M.load(tmp_path / "p.json")


def test_no_worse():
    def at(fdn, mh3, look=3000, n=3000, **kw):
        return M.judge({"fdn": dict(enumerate(map(rec, pairs(fdn, n, 0.06)))), "mh3": dict(enumerate(map(rec, pairs(mh3, n, 0.06))))},
                       {**QUICK, "max_slower": 1.0, **kw}, look)["verdict"]
    assert at(0.4975, 0.4975) == "win"
    assert at(0.50, 0.50, look=1500, n=1500) == "win"      # an early pass
    assert at(0.50, 0.483, max_loss_average=2.0) == "inconclusive"   # fine on average, too much lost on MH3
    assert at(0.48, 0.48) == "loss"
    assert "saves too little" in at(0.50, 0.50, max_slower=0.9)
    assert M.chance(QUICK, {"fdn": -1, "mh3": -1}, "no_worse", (0.17, 0.17), 8000)[0] < 0.035   # a full point lost must not pass


def test_a_change_needs_the_same_bot(tmp_path):
    p = json.loads((M.ROOT / "organic/matches/319-quick-check.json").read_text())
    for bad in ({"change": {}}, {"new": "organic/bots/a9.json"}, {"change": {"playout_tau": 1}}, {"mode": "raw"}, {"max_loss_average": None}):
        q = {k: v for k, v in {**p, **bad}.items() if v is not None}
        (tmp_path / "p.json").write_text(json.dumps(q))
        with pytest.raises(SystemExit):
            M.load(tmp_path / "p.json")


def test_rules_fitted_to_another_network_are_refused(tmp_path):
    (tmp_path / "net.orgw").write_bytes(b"net")
    (tmp_path / "rules.json").write_text(json.dumps({"net_sha256": "0" * 64, "open_rule": "r", "bottom_rule": "b"}))
    (tmp_path / "bot.json").write_text(json.dumps({"name": "x", "net": str(tmp_path / "net.orgw"),
                                                   "rules": {"mh3": {"from": str(tmp_path / "rules.json")}}}))
    assert M.bot(tmp_path / "bot.json", "fdn")["open_rule"] == ""
    with pytest.raises(SystemExit):
        M.bot(tmp_path / "bot.json", "mh3")


@pytest.mark.parametrize("rule,limit", [("average", 0.032), ("both", 0.01), ("separate", 0.06)])
def test_false_wins(rule, limit):
    """Two equal bots. The average's one-sided rate is 2.5%; "separate" gives each set its own chance."""
    assert M.chance(PLAN, {"fdn": 0, "mh3": 0}, rule, n=8000)[0] < limit


def test_345_the_champions_play_as_crowned(tmp_path, monkeypatch):
    """Exp 345: whatever the candidate plays with, a10 and K2 keep the search settings they were crowned with."""
    monkeypatch.setattr(M, "bot", lambda path, side: {"name": path, "net": path, "net_sha256": "", "open_rule": path, "bottom_rule": "",
                                                      "worlds": {"fdn": 56, "mh3": 64}[side], "search": {}, "raw": {}})   # the plan alone
    monkeypatch.setattr(M.imagined_lists, "pool", lambda s: f"list of {M.F.pool(s).parent.name}")
    p = M.load(M.ROOT / "organic/matches/345-crown.json")
    rules = json.loads((M.ROOT / p["new"]).read_text())["rules"]   # without its own rules the candidate gives away about a point
    for side in M.SETS:
        r = json.loads((M.ROOT / rules[side]["from"]).read_text())
        assert r["use"] and ("mh3" in r["deck_pool"]) == (side == "mh3") and (M.ROOT / r["open_rule"]).exists()
    assert (p["rule"], p["max_loss"], p["looks"]) == ("average", 1.5, [(1000, 2.797), (2000, 1.977)])   # the rule of 24 Dec
    a10 = json.loads((M.ROOT / "organic/bots/a10.json").read_text())["search_settings"]["fdn"]
    crowned = {"fdn": {**p, "extra": {"fdn": a10}}, "mh3": {**p, "extra": {}}}   # K2: 311's search and dealing fixes, nothing of 297's
    for side in M.SETS:
        now, then = M.config(p, side, tmp_path), M.config(crowned[side], side, tmp_path)
        old, was = M.seat(now, 1), M.seat(then, 1)
        for k in ("all_options", "keep_hand"):
            assert old.pop(k) is False and (now[k] if k == "all_options" else now[k][0]) is True, k
        if side == "mh3":   # shared by both seats: the first two act only where look_ext is on, the last never changes a move
            assert old.pop("look_ext") is False and (old.pop("playout_drop_z"), old.pop("playout_max_asks")) == (0, 0)
            for k in ("look_ext_combat_cap", "look_ext_rule", "cache_key128"):
                old.pop(k)
        assert old == was, side
        assert now["unbiased_deal"] and now["opp_unbiased_deal"]


def against(tmp_path, bot):
    """The crown template with this bot in both seats, whoever is the champion."""
    t = json.loads((M.ROOT / "organic/matches/crown-template.json").read_text())
    (tmp_path / "against.json").write_text(json.dumps({**t, "new": bot, "old": dict.fromkeys(M.SETS, bot)}))
    return tmp_path / "against.json"


def test_the_crown_template_names_the_champion():
    t = json.loads((M.ROOT / "organic/matches/crown-template.json").read_text())
    cur = json.loads((M.ROOT / "organic/bots/current.json").read_text())
    want = {s: M.WIDENED.get(f, f) for s, f in (("fdn", cur["foundations"]["file"]), ("mh3", cur["mh3"]["file"]))}
    assert t["old"] == want and t["new"] in want.values()


def test_a_new_crown_match_plays_c1_as_crowned(tmp_path, monkeypatch):
    """With c1 as both bots of the template, its two seats are both c1, from its bot file alone, with exactly what it had as the candidate of exp 345, but for
    c1w's network: c1's with rows added for new cards. Its rule files are the ones fitted to c1."""
    rules = {s: json.loads((M.ROOT / f"organic/bots/345/{s}/rules.json").read_text()) for s in M.SETS}
    stand_in_root(tmp_path, monkeypatch)
    monkeypatch.setattr(M.imagined_lists, "pool", lambda s: f"list of {M.F.pool(s).parent.name}")
    won, new = M.load(M.ROOT / "organic/matches/345-crown.json"), M.load(against(tmp_path, "organic/bots/c1w.json"))
    assert new["extra"] == {}
    assert (new["rule"], new["max_loss"], new["looks"], new["max_slower"]) == (won["rule"], won["max_loss"], won["looks"], won["max_slower"])
    for side in M.SETS:
        crowned, now = M.seat(M.config(won, side, tmp_path), 0), M.config(new, side, tmp_path)
        files = {"go_net": "organic/bots/345/avg5-27dec.orgw", **{k: rules[side][k] for k in ("open_rule", "bottom_rule")}}
        want = {**crowned, **{k: str(M.ROOT / f) for k, f in files.items()}}
        assert M.seat(now, 0) == want and M.seat(now, 1) == want, side
        assert all(now[k] is True for x in ("all_options", "unbiased_deal") for k in (x, f"opp_{x}")), side   # seat() would take a missing twin from seat 0
    for k, v in M.bot("organic/bots/c1.json", "fdn")["raw"].items():
        assert v == crowned[k]


def plan_of(tmp_path, new, old, **kw):
    """A plan file with these bots: a path, or the search settings to give a copy of c1 on both sets (None: no word on them)."""
    def file(x, name):
        if isinstance(x, str):
            return x
        b = json.loads((M.ROOT / "organic/bots/c1.json").read_text())
        b["name"] = name
        b.pop("search_settings"), b.pop("raw_settings")
        if x is not None:
            b["search_settings"] = {k: x for k in M.SETS}
        (tmp_path / f"{name}.json").write_text(json.dumps(b))
        return str(tmp_path / f"{name}.json")
    p = json.loads((M.ROOT / "organic/matches/crown-template.json").read_text())
    (tmp_path / "p.json").write_text(json.dumps({**p, "new": file(new, "new"), "old": dict.fromkeys(M.SETS, file(old, "old")), **kw}))
    return M.load(tmp_path / "p.json")


def test_each_seat_plays_its_own_file(tmp_path, monkeypatch):
    stand_in_root(tmp_path, monkeypatch)
    ex = M.config(plan_of(tmp_path, {"look_ext": True, "look_ext_combat_cap": 4, "all_options": True, "playout_tau": 0.01, "playout_drop_z": 2.0},
                          {"keep_hand": True}), "fdn", None)
    assert (ex["look_ext"], ex["keep_hand"], ex["playout_drop_z"]) == ([True, False], [False, True], [2.0, 0.0])
    assert ex["all_options"] is True and not ex.get("opp_all_options") and (ex["playout_tau"], ex["opp_playout_tau"]) == (0.01, 0.0067)
    ex = M.config(plan_of(tmp_path, {}, {"all_options": True}), "fdn", None)
    assert not ex.get("all_options") and ex["opp_all_options"] is True
    # the engine gives the old bot the new one's horizon unless its own is there, and reads turns and depth together
    ex = M.config(plan_of(tmp_path, {"playout_turns": 3}, {}), "fdn", None)
    assert [ex[f"{o}playout_{k}"] for o in ("", "opp_") for k in ("turns", "depth")] == [3, 40, 2, 40]
    # without search: the switches of raw_settings, on the bot's own seat
    ex = M.config(plan_of(tmp_path, "organic/bots/c1.json", "organic/bots/a9.json", mode="raw"), "fdn", None)
    assert ex["keep_hand"] == [True, False] and ex["all_options"] is True and "opp_all_options" not in ex and "look_ext" not in ex


@pytest.mark.parametrize("new,old,kw,why", [
    (None, {}, {"extra": {"fdn": {"playout_tau": 0.0034}}}, "doesn't say what its search has"),
    ({"look_ext": True, "look_ext_combat_cap": 4}, {"look_ext": True, "look_ext_combat_cap": 6}, {}, "differ in look_ext_combat_cap"),
    ({"look_ext": True, "look_ext_combat_cap": 4}, {"look_ext": True}, {}, "differ in look_ext_combat_cap"),
    ({"keep_hands": True}, {}, {}, "doesn't know how the engine keeps keep_hands"),
    ({"keep_hand": [True, False]}, {}, {}, "keep_hand has two values"),
    ({"all_options": True, "opp_all_options": False}, {}, {}, "opp_all_options differs"),
    ({}, {"all_options": True}, {"extra": {"fdn": {"opp_all_options": False}}}, "gives old another all_options"),
    ({"keep_hand": True}, {}, {"extra": {"fdn": {"keep_hand": [False, False]}}}, "gives new another keep_hand"),
    ({}, {"playout_turns": 0}, {}, "playout_turns is 0"),
    ({}, {}, {"extra": {"fdn": {"playout_turns": 3}}}, "playout_turns without its opp_ twin")])
def test_settings_that_would_go_wrong_in_silence_are_refused(new, old, kw, why, tmp_path, monkeypatch):
    stand_in_root(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match=why):
        M.config(plan_of(tmp_path, new, old, **kw), "fdn", None)


def test_a_bot_keeps_its_switches_with_search():
    b = json.loads((M.ROOT / "organic/bots/c1.json").read_text())
    b["search_settings"]["fdn"].pop("keep_hand")
    with pytest.raises(SystemExit, match="lack keep_hand"):
        M.settings_of(b, "fdn")
    assert M.settings_of(b, "mh3")[1] == {"keep_hand": True, "all_options": True}


def test_the_read_shows_the_95_percent_range_beside_the_rules_own(capsys):
    p = {**PLAN, "name": "x", "rule": "average"}
    r = M.judge(match(0.51, 0.51), p, 1000)                 # what do_read shows, average and all
    M.show(r, p)
    said, x = capsys.readouterr().out, r["looks"][-1]
    for q in (x["fdn"], x["mh3"], x["average"]):
        assert f"{q['score']:.4f} +- {1.96 * q['ci95'] / x['z']:.4f} (+- {q['ci95']:.4f})" in said
    assert abs(1.96 * x["fdn"]["ci95"] / x["z"] - 1.96 * x["fdn"]["se"]) < 1e-5 and f": {r['verdict']}" in said


def test_the_resolved_file_is_up_to_date(monkeypatch):
    """organic/bots/resolved/: what the bots in use play with. Opening-rule files that only the Mac has keep the sha256 they were written with."""
    for f in {v["file"] for v in json.loads((M.ROOT / "organic/bots/current.json").read_text()).values() if isinstance(v, dict)}:
        kept = json.loads(M.resolved_file(f).read_text())
        real = Path.read_bytes
        known = {str(M.ROOT / x["path"]): x["sha256"] for s in kept["sets"].values() for x in s["files"].values() if x}
        missing = {p for p in known if not Path(p).exists()}
        monkeypatch.setattr(M, "file_sha", lambda p: known[str(p)] if str(p) in missing else hashlib.sha256(real(p)).hexdigest())
        assert M.resolved(f) == kept
        for side in M.SETS:
            assert kept["sets"][side]["settings"]["playout"] == json.loads((M.ROOT / f).read_text())["worlds"][side]


def test_a_match_against_c1_widened_is_a_match_against_c1(tmp_path, monkeypatch, capsys):
    """Its waiting jobs name c1, so they are held if another bot takes its place; and a plan that gate.py writes names a bot the engine takes."""
    import argparse
    import gate
    now = stand_in_root(tmp_path, monkeypatch) / "organic/bots/current.json"
    now.write_text(json.dumps({k: {"bot": "c1", "file": "organic/bots/c1.json"} for k in ("foundations", "mh3")}))
    p = M.load(against(tmp_path, "organic/bots/c1w.json"))
    M.do_jobs(argparse.Namespace(exp_id="900", plan_rel="organic/matches/crown-template.json", engine="e", submit=False, block=500), p)
    assert {j.get("target_bot") for j in json.loads(capsys.readouterr().out)["jobs"]} == {"c1"}
    a = argparse.Namespace(name="900-x", bot=str(M.ROOT / "organic/bots/c1.json"), target=None, pairs=2000, seed=7, max_loss_pooled=1.0, force=True)
    monkeypatch.setattr(gate, "ROOT", M.ROOT)
    monkeypatch.setattr(gate, "champions", lambda: dict.fromkeys(M.SETS, "organic/bots/c1.json"))
    gate.do_plan(a)
    assert set(json.loads((M.ROOT / "organic/matches/900-x.json").read_text())["old"].values()) == {"organic/bots/c1w.json"}


def test_a_list_that_stops_every_game_is_found(monkeypatch):
    """One Disruptor Flute deck in MH3's imagined list, 30 Dec 2026: every deck dealt alone, no game did beside the whole list."""
    import env
    made = []

    class Fake:
        def __init__(self, decks, batch, deals, extra, **_):
            made.append((len(decks), extra))
            self.n = batch

        def reset(self):
            on = np.arange(self.n) >= refuse
            return {"deal": np.arange(self.n), "active": on.astype(int), "end_deal": np.zeros(0, int), "end_game": np.zeros(0, int)}

        def stats(self):
            return {"CutWhy": json.dumps({"refused: Disruptor Flute": 1})}

        def close(self):
            pass

    monkeypatch.setattr(env, "Env", Fake)
    monkeypatch.setattr(M, "eval_decks", lambda side, decks: list(range(120)))
    refuse = 0
    M.check_tables("mh3", "sealed", {"opp_belief": 9, "opp_belief_pools": ["a"], "worlds": 56})
    assert made == [(n, {"opp_belief": 9, "opp_belief_pools": ["a"]}) for n in (50, 50, 20)]
    refuse = 1            # 3 of 120
    M.check_tables("mh3", "open", {})
    with pytest.raises(SystemExit, match="3 of the 120.*Disruptor Flute"):
        M.check_tables("mh3", "sealed", {})
    refuse = 2            # 5%: up to a tenth of the pairs
    with pytest.raises(SystemExit, match="6 of the 120"):
        M.check_tables("mh3", "open", {})

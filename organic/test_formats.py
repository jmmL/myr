"""The list of sets (organic/formats.json), the sealed decks, the slices and the promotion rule. No game library needed."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deck_lists as D  # noqa: E402
import formats as F  # noqa: E402
import match_sets as M  # noqa: E402
import sealed_lists as S  # noqa: E402
import slices  # noqa: E402

TEMPLATE = json.loads((M.ROOT / "organic/matches/crown-template.json").read_text())


def load(tmp_path, **change):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({**TEMPLATE, **change}))
    return M.load(f)


def test_every_set_has_what_the_tools_read():
    for s, spec in F.FORMATS.items():
        assert {"code", "pool", "min_deck", "imagined", "engine", "spread", "anchors"} <= set(spec), s
        assert set(spec["imagined"]) <= set(F.SETS) and D.booster(spec["code"])
        assert set(D.booster(spec["code"])) <= set(slices.mana()), f"{s}: organic/boosters/mana.tsv lacks cards"
    assert F.by_code("BLB") == {} and D.old_train_wr("MH3") == 2 and D.old_train_wr("FDN") == 0.6


def test_the_sealed_mh3_decks():
    rows = S.read("mh3")
    draftable = set(D.booster("MH3"))
    assert len(rows) == len({r["draft"] for r in rows}) == 500
    for r in rows:
        assert set(r["list"]) <= draftable and sum(r["list"].values()) >= 40
        assert D.held_out(r["draft"])
    sealed, _ = D.sealed_drafts("MH3")
    drafts = {r["draft"] for r in rows}
    before = {r["draft"] for r in S.read("mh3", M.ROOT / "organic/sealed/mh3.tsv")}
    assert set(sealed) == drafts | before and not drafts & before
    assert D.split_of("MH3", {"draft": rows[0]["draft"], "wr": 0.7}, {**D.closed_drafts("MH3"), **sealed}) == "sealed"
    lists = D.read_list(str(D.CURRENT), "MH3")  # the crown decks must not be training decks
    assert not {D.list_id(r["list"]) for r in lists if r["split"] == "train"} & {D.list_id(r["list"]) for r in rows}


def test_the_sealed_fdn_decks():
    rows = S.read("fdn")
    draftable = set(D.booster("FDN"))
    assert len(rows) == len({r["draft"] for r in rows}) == 500
    assert all(set(r["list"]) <= draftable and D.held_out(r["draft"]) for r in rows)
    lists = D.read_list(str(D.CURRENT), "FDN")   # never a training deck or draft
    train = [r for r in lists if r["split"] == "train"]
    assert not {r["draft"] for r in train} & {r["draft"] for r in rows}
    assert not {D.list_id(r["list"]) for r in train} & {D.list_id(r["list"]) for r in rows}


def test_an_edited_sealed_file_is_refused(tmp_path):
    f = tmp_path / "s.tsv"
    f.write_text(S.path("mh3").read_text().replace("Plains", "Island", 1))
    with pytest.raises(SystemExit, match="edited"):
        S.read("mh3", f)


def test_the_crown_decks_are_drawn_from_held_out_decks_and_open_leaves_them_out():
    held = {r["draft"]: r for r in D.read_list(str(D.CURRENT), "MH3") if r["split"] == "held"}
    rows = S.read("mh3")
    assert all(r["draft"] in held and D.held_out(r["draft"]) for r in rows)
    assert not {f.stem for f in M.list_decks("mh3")} & {d["deck"] for k, d in held.items() if k in {r["draft"] for r in rows}}


def test_sealed_choice():
    held = [d for d in (f"d{i}" for i in range(2000)) if D.held_out(d)]
    train = next(f"t{i}" for i in range(100) if not D.held_out(f"t{i}"))

    def deck(draft, main="W", n=40, card="A", build=0, plains=None):
        return {"draft": draft, "build": build, "main": main, "splash": "", "cards": {card: 1, "Plains": plains or n - 1}}

    decks = [deck(d, "W" if i < 90 else "U", plains=39 + i) for i, d in enumerate(held[:120])]   # 90 W, 30 U, no two alike
    bad = [deck(train), deck(held[120], n=39), deck(held[121], card="Not In Boosters"), deck(held[122]), deck(held[123], main="")]
    trained = {D.list_id(decks[0]["cards"])}
    pick = S.choose(decks + bad + [deck(held[1], build=1, plains=500)], 20, {"A", "Plains"}, {held[122]: "eval"}, trained)
    got = {d["draft"] for d in pick}
    assert len(pick) == len(got) == 20 and not got & {d["draft"] for d in bad} and held[0] not in got
    assert all(d["build"] == 0 for d in pick)
    assert sum(d["main"] == "W" for d in pick) == 15
    assert pick == S.choose(list(reversed(decks)), 20, {"A", "Plains"}, {}, trained)


def test_sealed_deck_files(tmp_path):
    files = S.deck_files("mh3", tmp_path)
    assert len(files) == 500 and files == S.deck_files("mh3", tmp_path)
    d = json.loads(files[0].read_text())
    assert sum(c["count"] for c in d["cards"]) >= 40 and not list(tmp_path.glob("*.tmp"))


def test_old_lists_still_pass_and_new_ones_are_held_to_the_sealed_decks():
    draft = next(iter(D.sealed_drafts("MH3")[0]))
    held, train = ({"deck": x, "draft": draft, "split": x, "list": {}} for x in ("held", "train"))
    closed, bad, note = D.sealed_check("MH3", [held], {})
    assert draft not in closed and not bad and "1 of their drafts" in note
    assert D.sealed_check("MH3", [train], {})[1]
    closed, bad, note = D.sealed_check("MH3", [held], {"sealed_sha256": D.sealed_drafts("MH3")[1]})
    assert closed[draft] == "sealed" and not bad and not note
    assert D.sealed_check("MH3", [held], {"sealed_sha256": "0"})[1]


def test_a_plan_with_sealed_mh3(tmp_path):
    sets = {**TEMPLATE["sets"], "mh3": {**TEMPLATE["sets"]["mh3"], "decks": "sealed"}}
    p = load(tmp_path, sets=sets)
    assert len(M.eval_decks("mh3", "sealed")) == 500
    assert p["sets"]["mh3"]["decks"] == "sealed"


def test_plans_that_make_no_sense(tmp_path):
    fdn, mh3 = TEMPLATE["sets"]["fdn"], TEMPLATE["sets"]["mh3"]
    for change in ({"sets": {"fdn": fdn}}, {"sets": {"fdn": fdn, "blb": mh3}}, {"sets": {"fdn": fdn, "mh3": {**mh3, "role": "legacy"}}},
                   {"rule": "promote", "max_loss_pooled": 1}, {"rule": "promote", "sets": {"fdn": {**fdn, "role": "legacy"}, "mh3": mh3}},
                   {"sets": {"fdn": fdn, "mh3": {**mh3, "pairs": 1000}}}):
        with pytest.raises(SystemExit):
            load(tmp_path, **change)
    assert load(tmp_path, sets={"mh3": mh3}, rule=None)["rule"] is None


def promote_plan(tmp_path, old=1000):
    fdn, mh3 = TEMPLATE["sets"]["fdn"], TEMPLATE["sets"]["mh3"]
    return load(tmp_path, rule="promote", max_loss_pooled=1.0, max_slower=None,
                sets={"fdn": {**fdn, "role": "legacy", "pairs": old}, "mh3": mh3})


def test_a_legacy_set_may_have_fewer_pairs(tmp_path):
    p = promote_plan(tmp_path)
    assert [M.pairs_at(p, "fdn", n) for n, _ in p["looks"]] == [500, 1000]
    assert [M.pairs_at(p, "mh3", n) for n, _ in p["looks"]] == [1000, 2000]


def q(**kw):
    return {k: {"score": v, "se": 0.004} for k, v in kw.items()}


def test_promotion():
    legacy = ("fdn", "dsk")

    def v(last=True, **kw):
        return M.decide(q(**kw), "promote", 1.977, 1.5, last, legacy=legacy, max_pooled=1.0)[0]

    assert v(mh3=0.52, fdn=0.50, dsk=0.50) == "win"
    assert v(mh3=0.52, fdn=0.496, dsk=0.504) == "win"        # one earlier set need not be proven on its own
    assert v(mh3=0.52, fdn=0.46, dsk=0.54) == "loss"         # but one that is clearly worse fails
    assert v(mh3=0.52, fdn=0.482, dsk=0.482) == "loss"       # neither clearly worse alone, the two together are
    assert v(mh3=0.502, fdn=0.50, dsk=0.50) == "inconclusive"
    assert v(False, mh3=0.495, fdn=0.50, dsk=0.50) == "stop: no gain"
    assert v(mh3=0.47, fdn=0.50, dsk=0.50) == "loss"


def test_judge_promotion_reads_each_set_to_its_own_look(tmp_path):
    p = promote_plan(tmp_path)

    def recs(mean, n):
        return {i: {"score": 1.0 if i % 100 < mean else 0.0, "worst": 1.0 if i % 100 < mean else 0.0, "games": 2, "stopped": [],
                    "panics": 0, "cut": 0, "PoSeatNanos": [1, 1], "PoSeatDecisions": [1, 1]} for i in range(n)}

    r = M.judge({"mh3": recs(60, 2000), "fdn": recs(50, 1000)}, p, 2000)
    assert r["looks"][0]["fdn"]["tried"] == 500 and r["looks"][0]["mh3"]["tried"] == 1000
    assert list(r["looks"][0]["under_each_rule"]) == ["promote"]


def test_jobs_cover_a_legacy_sets_pairs_once(tmp_path, capsys):
    import argparse
    p = promote_plan(tmp_path, old=600)
    M.do_jobs(argparse.Namespace(exp_id="0", engine="e", block=500, submit=False, plan_rel="p.json"), p)
    jobs = json.loads(capsys.readouterr().out)["jobs"]
    spans = [j["kaggle"]["extra_env"]["RUN_ENV"].split()[2] for j in jobs if "kaggle" in j and "SET=fdn" in j["kaggle"]["extra_env"]["RUN_ENV"]]
    assert spans == ["PAIRS=0-300", "PAIRS=300-600"]


def test_slices(tmp_path):
    decks = []
    for name, card in (("a", "Cheap"), ("b", "Mid"), ("c", "Dear")):
        decks.append(tmp_path / f"{name}.json")
        D.write_deck(decks[-1], name, {card: 2, "Plains": 3})
    speed = slices.speeds(decks, {"Cheap": (1, False), "Mid": (3, False), "Dear": (6, False), "Plains": (0, True)})
    assert speed == {"a": "fast", "b": "middle", "c": "slow"}
    got = slices.group([(1.0, decks[0], decks[1]), (0.0, decks[2], decks[2])], speed)
    assert got["fast"]["score"] == got["middle"]["score"] == 1.0 and got["slow"] == {"pairs": 1, "score": 0.0, "ci95": 0.0}


def test_a_missing_pool_never_holds_up_a_verdict(monkeypatch):
    p = M.load(M.ROOT / "organic/matches/crown-template.json")

    def gone(side, which):
        raise FileNotFoundError("no pool here")

    monkeypatch.setattr(M, "eval_decks", gone)
    out = M.by_slice(p, {"fdn": {}, "mh3": {}}, 1000)
    assert "no pool here" in out["fdn"]["skipped"]
    slices.show(out)


def test_the_cheap_gate_compares_pair_by_pair():
    import gate
    old = {"a7": [0.5, 1.0, 0.0, 0.5] * 50, "K2": [0.5, 0.5, 0.5, None] * 50}
    worse = {"a7": [0.0, 0.5, 0.0, 0.5] * 50, "K2": [0.5, 0.5, 0.0, 0.5] * 50}
    r = gate.compare(worse, old)
    assert r["verdict"] == "worse" and r["pairs"] == 150 and r["gain"] < 0
    assert gate.compare(old, old)["verdict"] == "no difference shown"
    assert gate.compare(old, worse)["verdict"] == "better"
    assert "skipped" in gate.compare({"a3": [1.0]}, old)


def test_the_cheap_gate_runs_both_bots_on_every_set(tmp_path, monkeypatch):
    import argparse
    import gate
    asked = []
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(gate, "champions", lambda: {"fdn": "organic/bots/c1.json", "mh3": "organic/bots/c1.json"})

    def ladder(bot, sets, pairs, folder):
        asked.append((Path(bot).stem, sets))
        score = 0.0 if Path(bot).stem == "new" else 1.0
        return {s: {"a7": [score] * 4} for s in sets}

    monkeypatch.setattr(gate, "ladder", ladder)
    monkeypatch.setattr(gate, "blind_spots", lambda new, old, sets, runs, out: {"moved the wrong way": [f"{Path(old).stem} on {'+'.join(sets)}"]})
    (tmp_path / "lib.so").write_text("x")
    monkeypatch.setenv("ORGANIC_LIB", str(tmp_path / "lib.so"))
    (tmp_path / "new.json").write_text('{"name": "new"}')
    with pytest.raises(SystemExit) as e:
        gate.cheap(argparse.Namespace(bot=str(tmp_path / "new.json"), pairs=4, lists=""))
    assert e.value.code == 1 and asked == [("new", ["fdn", "mh3"]), ("c1w", ["fdn", "mh3"])]   # c1 with a row for every card
    res = json.loads((tmp_path / "organic/runs/gate-new/gate.json").read_text())
    assert not res["passed"] and res["sets"]["mh3"]["verdict"] == "worse"
    assert res["blind_spots"] == {"organic/bots/c1w.json": {"moved the wrong way": ["c1w on fdn+mh3"]}}


def test_the_blind_spot_report_makes_its_positions_once(tmp_path, monkeypatch):
    import gate
    asked = []
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    (tmp_path / "c1.orgw").write_text("net")
    for n in ("new", "c1"):
        (tmp_path / f"{n}.json").write_text(json.dumps({"net": f"{n}.orgw"}))

    def run(cmd, **kw):
        asked.append(cmd[2])
        Path(cmd[3]).write_text(json.dumps({"moved the wrong way": {"champion": ["x"]}}))

    monkeypatch.setattr(gate.subprocess, "run", run)
    monkeypatch.setattr(gate.draw_decks, "decks", lambda *a: None)   # test_draw_decks covers drawing
    for _ in range(2):
        got = gate.blind_spots(str(tmp_path / "new.json"), str(tmp_path / "c1.json"), ["fdn", "mh3"], tmp_path, tmp_path / "r.json")
    assert got["moved the wrong way"] == ["x"] and asked == ["positions", "positions", "report", "report"]


def test_a_promotion_plan(tmp_path):
    import gate
    champ = {s: "organic/bots/c1.json" for s in F.SETS}
    for targets, rule in ((list(F.SETS), "average"), (["mh3"], "promote")):
        f = tmp_path / "p.json"
        f.write_text(json.dumps(gate.plan("organic/bots/c1.json", targets, 2000, 7, 1.0, champ)))
        p = M.load(f)
        assert p["rule"] == rule and all(p["sets"][s]["decks"] == "sealed" for s in F.SETS)
    assert p["sets"]["fdn"]["pairs"] == 2000 and M.legacy_of(p) == ("fdn",)
    cur = json.loads((gate.ROOT / "organic/bots/current.json").read_text())
    assert gate.champions() == {"fdn": cur["foundations"]["file"], "mh3": cur["mh3"]["file"]}


def test_the_default_promotion_match_can_be_passed():
    import gate
    p = gate.plan("organic/bots/c1.json", ["mh3"], 2000, 7, 1.5, {s: "x" for s in F.SETS})
    assert gate.pass_chance({**p, "looks": [tuple(x) for x in p["looks"]]}, n=1000) > 0.65
    assert gate.unplayable("fdn") == 0


def test_human_training_leaves_out_the_sealed_drafts(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    pa = pytest.importorskip("pyarrow")
    import human_pretrain as H
    assert H.sealed_drafts() == set(D.sealed_drafts("MH3")[0]) | set(D.sealed_drafts("FDN")[0])
    one = sorted(H.sealed_drafts())[0]
    cols = {k: ["1", "1"] for k in H.KEY}
    cols.update(draft_id=[one, "other"], on_play=[True, True], won=[True, True], opening_hand=["", ""],
                num_mulligans=[0, 0], opp_num_mulligans=[0, 0])
    pq.write_table(pa.table(cols), tmp_path / "r.parquet")
    got = H.selected_games(tmp_path / "r.parquet", 5, 5, 1)
    assert [k[0] for half in got.values() for k in half] == ["other"]

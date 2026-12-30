"""Tests of exp 308's rules (no engine, no torch needed except for the last one)."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules_308 as R  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

BUILD = {"leanrow": "1", "gonet": "vec", "lib_sha": R.LIB}
ROW = {"v_loss": .1, "entropy": .26, "kl": .002, "pi_loss": 0., "build": BUILD}


def session(d, arm, before, n, every=5, final=True):
    d = d / "out/organic/runs/308-mh3-next" / arm
    (d / "ckpt").mkdir(parents=True)
    (d / "resume.json").write_text(json.dumps({"arm": arm, "before": before}))
    (d / "log.jsonl").write_text("".join(json.dumps({"update": i, "wall_h": i / 80, **ROW}) + "\n" for i in range(n)))
    for u in range(0, n, every):
        (d / "ckpt" / f"u{u:05d}.pt").write_text(f"{arm}{before + u + 1}")
    if final:
        (d / "final.pt").write_text(f"{arm}{before + n}")


def test_goes_on_from_the_furthest_save_of_its_own_arm(tmp_path):
    session(tmp_path / "a", "A", 0, 200)
    session(tmp_path / "b1", "B", 0, 100)
    session(tmp_path / "l1", "A", 200, 33, final=False)   # cut off
    s = R.saves(tmp_path, "A")
    assert s[-1][0] == 231 and s[-1][1].endswith("u00030.pt")
    assert R.saves(tmp_path, "B")[-1][0] == 100 and R.saves(tmp_path, "B")[-1][1].endswith("final.pt")
    assert R.saves(tmp_path, "C") == []


def test_a_crashed_trys_saves_beside_the_next_try_do_not_count(tmp_path):
    """run_308.sh goes on in the same folder after a crash, and Kaggle's copies only add files (331's review, 24 Dec)."""
    d = tmp_path / "k/out/organic/runs/308-mh3-next/A"
    session(tmp_path / "k", "A", 0, 60, final=False)       # the first try, up to 60 updates
    session(tmp_path / "next", "A", 56, 20)                # the second goes on from the save after 56: the session ends at 76
    shutil.copytree(tmp_path / "next/out/organic/runs/308-mh3-next/A", d, dirs_exist_ok=True)
    shutil.rmtree(tmp_path / "next")
    n, f = R.saves(tmp_path, "A")[-1]
    assert (n, Path(f).read_text()) == (76, "A76")         # not 56 + 56 = 112 with the network of update 56
    assert all(Path(f).read_text() == f"A{n}" for n, f in R.saves(tmp_path, "A"))


def test_points(tmp_path):
    session(tmp_path / "kaggle/k", "A", 0, 121, final=False)   # cut off, continued by a second session
    session(tmp_path / "kaggle/k2", "A", 121, 79)
    R.points(tmp_path, "A", ["50", "100", "200"])
    assert [(tmp_path / f"nets/A{u}.pt").read_text() for u in (50, 100, 200)] == ["A51", "A101", "A200"]
    assert json.loads((tmp_path / "nets/A_speed.json").read_text())["seconds_an_update"] == 45
    for u in ("260", "last:200"):
        with pytest.raises(AssertionError):
            R.points(tmp_path, "A", [u])
    R.points(tmp_path, "A", ["last:121"])
    assert (tmp_path / "nets/Alast.pt").read_text() == "A200"


@pytest.mark.parametrize("change, why", [({}, None), ({"kl": float("nan")}, "not finite"), ({"entropy": .36}, "entropy"),
                                         ({"build": {**BUILD, "leanrow": "0"}}, "engine"), ({"build": {**BUILD, "lib_sha": "x"}}, "engine")])
def test_stops(change, why):
    got = R.why_stop([{"update": 0, **ROW}, {"update": 1, **ROW, **change}])
    assert got is None if why is None else why in got


def test_gap_at_the_end():
    assert R.at_end(-1.0, -0.8, 100, 200, 800) == pytest.approx(-0.8 ** 3)     # 20% less with each doubling
    assert R.at_end(-0.5, -0.6, 100, 200, 800) == -0.6                          # growing: stays as measured
    assert R.at_end(-0.1, 0.1, 100, 200, 800) == 0.1
    assert R.at_end(0.2, 0.1, 100, 200, 400) == pytest.approx(0.05)             # a lead shrinks by the same rule


K2 = {"name": "k2", "gap": 0., "se": 0.}


def j2(gap, se=5.):
    return {"name": "j2", "gap": gap, "se": se}


def chances(m1, m2, f1, f2, bot=K2, se=.0025):
    return R.crown_chances({("mh3", 1): (m1, se), ("mh3", 2): (m2, se), ("fdn", 1): (f1, se), ("fdn", 2): (f2, se)}, 100, 200, 1880, bot, draws=3000)[0]


def test_crown_match_follows_the_users_rule():
    rng = R.random.Random(1)
    p = lambda f, m: sum(R.crown_match(rng, 6.95 * f, 6.95 * m) for _ in range(4000)) / 4000   # noqa: E731  points on each set
    for f, m, want in ((1, 1, .67), (1.5, 1.5, .96), (0, 3, .75), (-1, 3, .14), (0, 0, .03)):   # match_sets.py's own power figures
        assert p(f, m) == pytest.approx(want, abs=.04)


def test_verdicts():
    c = chances(.40, .44, .53, .53)             # still behind on MH3 but catching up, ahead on Foundations: the way to a crown
    assert c["B"] > c["A"] and c["B_308"] > c["A_308"] and c["A_308"] < .3
    c = chances(.33, .34, .53, .53)             # hardly catching up on MH3
    assert c["B"] < c["A"] - .2
    c = chances(.42, .45, .49, .48)             # its Foundations lead is gone
    assert c["B"] < c["A"]
    assert chances(.30, .34, .53, .53, j2(48))["B"] > chances(.30, .34, .53, .53)["B"] + .2   # an easier MH3 bot leaves Foundations to decide


def test_half_mark_follows_the_gap():
    assert [round(R.half_mark(x), 2) for x in (K2, j2(10), j2(48), j2(-20))] == [.44, .43, .37, .47]
    c = [chances(.31, .35, .53, .53, x)["B"] for x in (j2(-20), K2, j2(10), j2(48))]
    assert c == sorted(c) and c[-1] > c[0] + .2             # the stronger the MH3 bot, the less B is worth


def put(d, tag, score, ci=.007):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tag}_s30801.json").write_text(json.dumps({"score": score, "ci95": ci, "pairs": 5000}))


def half_way(d, mh3, fdn, log=""):
    (d / "nets").mkdir(parents=True, exist_ok=True), (d / "kaggle/k").mkdir(parents=True, exist_ok=True)
    (d / "nets/half.json").write_text(json.dumps({"updates": 1250}))
    (d / "kaggle/k/command.log").write_text(log)
    put(d / "half", "mh3", mh3), put(d / "half", "fdn", fdn)
    rc = R.main(["half", str(d / "half"), str(d)])
    return rc, json.loads((d / "half/plan.json").read_text())


def test_half(tmp_path, monkeypatch):
    monkeypatch.delenv("GO_ON", raising=False)
    rc, p = half_way(tmp_path / "a", .512, .497)
    assert (rc, p["pass"], p["need"], p["rounds_ok"]) == (0, True, 1250, True)
    assert half_way(tmp_path / "b", .512, .482)[0] == 1      # a set clearly worse
    assert half_way(tmp_path / "c", .505, .498)[0] == 1      # no growth to be seen, neither set clearly worse
    assert half_way(tmp_path / "f", .505, .499)[0] == 0      # the mark itself: 0.502
    monkeypatch.setenv("GO_ON", "1")                         # set by hand: goes past the scores, not past a trainer that crashed twice
    rc, p = half_way(tmp_path / "g", .500, .500)
    assert (rc, p["pass"], p["scores_good"], p["by_hand"]) == (0, True, False, True)
    assert half_way(tmp_path / "h", .51, .51, "going on with the ordinary one\n")[0] == 1
    monkeypatch.delenv("GO_ON")
    rc, p = half_way(tmp_path / "d", .51, .51, "[308] STEP_ROUNDS=16 is not the same here: one round a call\n")
    assert (rc, p["rounds_ok"]) == (0, False)
    assert half_way(tmp_path / "e", .51, .51, "x: going on with one round a call\ny: going on with the ordinary one\n")[0] == 1


def test_final(tmp_path):
    def e(d, mh3, fdn):
        for t, s in (("mh3", mh3), ("fdn", fdn), ("info_mh3_vs_k2", .55), ("info_fdn_vs_a9", .49)):
            put(tmp_path / d, t, s, .0035)
        assert R.main(["final", str(tmp_path / d)]) == 0
        return json.loads((tmp_path / d / "result.json").read_text())
    r = e("a", .512, .508)
    assert r["pass"] and r["scores"]["average"][0] == .51 and .05 < r["crown_chance"] < .9
    assert "hand_on" not in r
    for t, x in (("info_avg_mh3", .52), ("info_avg_fdn", .51)):   # the average of the last five saves: no part of the marks
        put(tmp_path / "a", t, x, .0035)
    r2 = e("a", .512, .508)
    assert r2["hand_on"] == "average" and r2["low_ends"] == r["low_ends"] and e("a", .53, .53)["hand_on"] == "last save"
    assert e("b", .512, .4955)["pass"] and not e("c", .515, .492)["pass"] and not e("d", .501, .502)["pass"]


def test_start(tmp_path):
    (tmp_path / "net.pt").write_text("net")
    s = {"start": "net.pt", "start_sha256": R.hashlib.sha256(b"net").hexdigest(), "start_what": "w", "start_entropy": .2}
    (tmp_path / "s.json").write_text(json.dumps(s))
    assert R.start(tmp_path / "s.json", tmp_path / "starts", tmp_path)["entropy_band"] == [.13, .27]
    assert (tmp_path / "starts/A.pt").read_text() == "net" and json.loads((tmp_path / "starts/A.json").read_text())["entropy"] == .2
    (tmp_path / "net.pt").write_text("other")
    with pytest.raises(SystemExit):
        R.start(tmp_path / "s.json", tmp_path / "again", tmp_path)
    assert not (tmp_path / "again").exists()


def test_setup_names_what_is_there():
    s = json.loads((ROOT / "organic/setup_308.json").read_text())
    jobs = {j["id"]: j for j in json.loads((ROOT / "experiments/queue_specs/308_jobs.json").read_text())}
    assert all((ROOT / s["lists"] / f"{x}.tsv.gz").exists() for x in ("mh3", "fdn"))
    gpu = [j for j in jobs.values() if j["resource"] == "kaggle-gpu"]
    assert len(gpu) == 2 and all(j["env"]["DS_SLUG"] == s["box"] and not j["approved"] for j in gpu)      # never the box with the old decks
    assert s["box"] not in ("mtg-rl-box-308", "mtg-rl-box-308-r16", "mtg-rl-box-308c", "mtg-rl-box-308-g8m")


def test_guard_reads_the_starts_own_band(tmp_path, monkeypatch):
    (tmp_path / "A.json").write_text(json.dumps({"entropy_band": [.1, .2]}))
    (tmp_path / "log.jsonl").write_text(json.dumps({"update": 0, **ROW}) + "\n")       # 0.26: inside 301's band, outside this one
    monkeypatch.setenv("START_JSON", str(tmp_path / "A.json")), monkeypatch.setenv("WANT_LIB", R.LIB)
    R.guard(tmp_path)
    assert "entropy" in (tmp_path / "STOPPED").read_text()


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="the guard runs on Kaggle")
def test_guard_kills_only_a_trainer_that_stands_still(tmp_path):
    fake = tmp_path / "organic/train_a4.py"                  # logs an update every 0.3 s, six times, then hangs
    fake.parent.mkdir()
    fake.write_text("import sys, time\nfor i in range(6):\n    open(sys.argv[1], 'a').write(sys.argv[2].replace('N', str(i)) + '\\n'); time.sleep(.3)\ntime.sleep(60)\n")
    row = json.dumps({"update": 0, **ROW}).replace('"update": 0', '"update": N')
    sh = f"""cd {tmp_path}; {sys.executable} organic/train_a4.py other.jsonl '{row}' & other=$!
bash -c "{sys.executable} {Path(R.__file__).resolve()} guard . & {sys.executable} organic/train_a4.py log.jsonl '"'{row}'"'; echo rc=\\$?"
kill -0 $other && echo other lives; kill $other"""
    env = {**os.environ, "STALL_S": "1.5", "GUARD_S": ".1", "WANT_LIB": R.LIB}
    env.pop("START_JSON", None)
    t = time.monotonic()
    out = subprocess.run(["bash", "-c", sh], env=env, capture_output=True, text=True, timeout=50).stdout
    assert "after 6 updates: killing the trainer" in out and "rc=137" in out and "other lives" in out, out
    assert time.monotonic() - t < 30


def test_graft():
    torch = pytest.importorskip("torch")
    from start_308 import graft

    def net(v, rows, names):
        shape = {"cards.ids.weight": (rows, 3), "cards.fx_a": (2,), "glo_lin.weight": (2, 30), "x": (2,)}
        return {"cfg": rows, "state": {n: torch.full(shape[n], v) for n in names}, "extra": {"opt": {"param_groups": [{"lr": v, "params": []}], "state": {
            i: {"step": v, **{k: torch.full(shape[n], v) for k in ("exp_avg", "exp_avg_sq")}} for i, n in enumerate(names)}}}}
    b, m = net(1., 2, ["cards.ids.weight", "glo_lin.weight", "x"]), net(2., 4, ["cards.ids.weight", "cards.fx_a", "glo_lin.weight", "x"])
    r = graft(b, m)
    o = r["extra"]["opt"]
    for get in (lambda i, n: r["state"][n], lambda i, n: o["state"][i]["exp_avg"], lambda i, n: o["state"][i]["exp_avg_sq"]):
        assert get(0, "cards.ids.weight")[:, 0].tolist() == [1, 1, 2, 2]
        assert get(1, "cards.fx_a").tolist() == [2, 2] and get(3, "x").tolist() == [1, 1]
        assert get(2, "glo_lin.weight")[0, 15:23].tolist() == [1, 2, 2, 2, 2, 2, 2, 1]
    assert o["param_groups"][0] == {"lr": 1., "params": [0, 1, 2, 3]} and {s["step"] for s in o["state"].values()} == {1.} and r["cfg"] == 4
    with pytest.raises(AssertionError):
        graft(b, net(2., 4, ["x", "cards.ids.weight", "cards.fx_a", "glo_lin.weight"]))

"""python organic/test_rule_339.py: the readings of exp 339 on made-up results."""
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rule_339 as r  # noqa: E402


def run(*a):
    return subprocess.run([sys.executable, str(HERE / "rule_339.py"), *map(str, a)], capture_output=True, text=True).returncode


def log(d, secs, n=4, kept=0.33, entropy=0.25, fp=10.3, mps=4.6):
    d.mkdir(parents=True)
    (d / "log.jsonl").write_text("".join(json.dumps({
        "update": u, "games": 1000 * (u + 1), "wall_h": (90 + secs * u) / 3600, "pi_loss": 0.0, "v_loss": 0.1, "entropy": entropy if u else 0.25,
        "kl": 0.002, "pick": {"by_pool": [kept, kept]}, "mem": {"peaks": {"wait": {"fp": 5.0, "mps": 1.0}, "update": {"fp": fp, "mps": mps}}}}) + "\n"
        for u in range(n)))
    (d / "final.pt").touch()


def bench(third, quarter, every=41, large=(), **mem):
    """Seconds an update of 1,000 games; the exit code and the share chosen. large: shares whose second run was out of memory."""
    with tempfile.TemporaryDirectory() as t:
        for i, (s, sec) in enumerate([("all", every), ("0.33", third), ("0.25", quarter), ("0.25", quarter), ("0.33", third), ("all", every)]):
            if s in large and i > 2:
                (Path(t) / str(i)).mkdir()      # the trainer may have written nothing
                (Path(t) / str(i) / "too_large").touch()
            else:
                log(Path(t) / str(i), sec, **(mem if s == "0.33" else {}))
            (Path(t) / str(i) / "share").write_text(s + "\n")
        (Path(t) / "share").write_text("0.33\n")      # an earlier bench's choice must not stand
        code, f = run("bench", t), Path(t) / "share"
        return code, f.read_text().strip() if f.exists() else None, json.loads((Path(t) / "bench.json").read_text())["mark_met"]


assert bench(18, 16.5) == (0, "0.33", True)    # a quarter 1.09x as fast as a third: not worth its noise
assert bench(18, 15) == (0, "0.25", True)      # 1.2x: worth it
assert bench(25, 24) == (0, "0.33", False)     # mark missed, still worth it
assert bench(30, 29) == (3, None, False)
assert bench(34, 33, every=60) == (3, None, False)              # fast enough by ratio, but a leg would outlast its job
assert bench(18, 17, fp=11.6) == (0, "0.25", True)              # a third needs too much memory
assert bench(18, 17, mps=5.2) == (0, "0.25", True)
assert bench(18, 17, large=["0.33"]) == (0, "0.25", True)
assert bench(18, 17, large=["0.33", "0.25"]) == (3, None, False)
hot = [{"games": 1000 * (u + 1), "wall_h": w / 3600} for u, w in enumerate([90, 110, 130, 155, 185])]
assert round(r.games_per_hour(hot)) == 144000 and r.seconds(hot) == [20, 20, 25, 30]       # 3 updates in 75 s

with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    log(t / "good", 18)
    log(t / "short", 18, n=3)
    log(t / "kept", 18, kept=0.45)
    log(t / "flat", 18, entropy=0.40)
    assert [run("leg", t / x, 4, 0.33) for x in ("good", "short", "kept", "flat")] == [0, 4, 4, 4]

for reading, code, state in (("steady growth fits", 0, {"phase": "done"}), ("undecided", 0, {"phase": "stopped", "why": "out of time"}),
                             ("undecided", 4, {"phase": "stopped", "why": "flat"}), ("no growth to be seen", 4, {"phase": "done"}),
                             ("lost strength", 4, {"phase": "done"}), (None, 4, {"phase": "done"})):
    with tempfile.TemporaryDirectory() as t:
        old, new = Path(t) / "334-scaling", Path(t) / "339"
        (old / "run/curve").mkdir(parents=True), new.mkdir()
        (old / "run/progress.json").write_text('{"games": 8036210}')       # the run's end; its newest curve save is older
        (old / "run/state.json").write_text(json.dumps(state))
        for g in ("g04000100", "g08000412"):
            (old / f"run/curve/{g}.pt").touch()
        (old / "score/g04000100").mkdir(parents=True)
        (old / "score/g04000100/result.json").write_text('{"reading": "steady growth fits"}')      # an earlier score must not count
        if reading:
            (old / "score/g08000412").mkdir(parents=True)
            (old / "score/g08000412/result.json").write_text(json.dumps({"reading": reading}))
        assert run("ready", old, new) == code and (new / "start.json").exists() == (code == 0)
        if not code:
            assert json.loads((new / "start.json").read_text())["games"] == 2.75e6 + 8036210

G = 10.75e6


def res(m, f):
    return {"mh3": {"score": m, "ci95": 0.0035}, "fdn": {"score": f, "ci95": 0.0035}}


def on(start, prev, k, k_prev):
    return r.verdict(start, prev, k, k_prev, G)["go_on"]


assert abs(r.steady(5, G) - 0.74) < 0.01 and abs(r.steady(15, G, 5) - 1.19) < 0.01
assert on(res(.5074, .5074), None, 5, 0) and on(res(.512, .497), None, 5, 0)           # steady growth, also when uneven
assert not on(res(.500, .500), None, 5, 0) and not on(res(.525, .490), None, 5, 0)     # none; one set lost
assert on(res(.519, .519), res(.512, .512), 15, 5)
assert not on(res(.508, .508), res(.505, .505), 15, 5)                                 # 0.8 points where steady growth gives 1.9
assert not on(res(.519, .519), res(.500, .500), 25, 15)                                # flat since the check before

with tempfile.TemporaryDirectory() as t:                                               # the new pool's decks count in "since", never against the start
    (Path(t) / "match").mkdir()
    (Path(t) / "start.json").write_text(json.dumps({"games": G}))

    def put(tag, s, score):
        (Path(t) / f"match/{tag}15_{s}_s33901.json").write_text(json.dumps({"score": score, "ci95": .004}))
    for tag, m, new, f in (("start", .519, .70, .519), ("prev", .500, .510, .505)):
        put(tag, "mh3", m), put(tag, "mh3new", new), put(tag, "fdn", f), put(tag, "fdnnew", f)
    r.check(t, 15, 5)
    out = json.loads((Path(t) / "match/check15.json").read_text())
    assert abs(out["points"] - 1.9) < 1e-9 and abs(out["since"]["points"] - .5) < 1e-9 and out["new_pool"]["start"]["mh3"]["score"] == .70
with tempfile.TemporaryDirectory() as t:                                               # the averages of five saves on each side
    (Path(t) / "match").mkdir()
    (Path(t) / "start.json").write_text(json.dumps({"games": 10.77e6}))

    def sharper(elo, ci=.0015):
        x = 1 / (1 + 10 ** (-elo / 400))
        for s in ("mh3", "fdn"):
            (Path(t) / f"match/avg5_{s}_s33902.json").write_text(json.dumps({"score": x, "ci95": ci}))
        r.sharper(t)
        return json.loads((Path(t) / "match/sharper.json").read_text())
    for true in (0, .45, 1):                                                          # a picked game that taught this much is read back
        e = r.ELO_PER_DOUBLING * math.log2((10.77e6 + 1.6e6 * true) / (10.77e6 - .52e6))
        assert abs(sharper(e)["teaches"] - true) < .02, true
    assert sharper(9)["reading"] == "faster than every row" and sharper(0)["reading"] == "no faster than every row"
    assert sharper(5.0)["reading"] == "undecided, leaning to faster" and sharper(2.5)["reading"] == "undecided, leaning to no faster"
print("rule_339: all pass")

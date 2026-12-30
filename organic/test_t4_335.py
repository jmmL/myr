"""python organic/test_t4_335.py (seconds; no engine, GPU or Kaggle): kaggle_t4_335.py on a made-up clock and machine. Which parts
run and which give way when time is short, that nothing runs past the end, what a failed check or a missing tracer leaves out,
the order of the tracers, and the verdict's numbers."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path[:0] = [str(ORG), str(ORG / "cloud")]
TMP = Path(tempfile.mkdtemp(prefix="t335."))
os.chdir(TMP)
os.environ.update(DEVICE="cuda", BASE="out")
import kaggle_t4_335 as m  # noqa: E402
import prof2_206 as p2  # noqa: E402

REAL = {k: getattr(m, k) for k in ("check", "train", "trace", "time", "tidy", "verdict")}


class Clock:
    now = 1_798_200_000.0   # 25 Dec, before the hours end

    def time(self):
        return self.now

    def strftime(self, *_):
        return "00:00:00"


def session(minutes, ok=True, nsight=True, broken=()):
    """main() with parts that last as long as `minutes` says (at most their limit); returns the result and the minutes used."""
    clock = m.time = Clock()
    t0, limits = clock.now, {}
    m.TRACERS[:] = ["nsight", "nsight, card only", "torch"]
    m.r.TOOLS.clear()
    shutil.rmtree(m.OUT, ignore_errors=True)

    def spend(name, limit):
        limits[name] = limit
        clock.now += min(60 * minutes.get(name, minutes.get(name.split("_")[0], 4.6)), limit)
        if name in broken:
            raise RuntimeError("broken")

    def check(limit):
        spend("check", limit)
        if not ok:
            raise RuntimeError("the bundle's gradients did not pass")
        return {"ok": ok is True, "sound": True, "failed": [] if ok is True else [ok]}

    def trace(name, arm, limit):
        spend(name, limit)
        return {"arm": arm, "tracer": m.TRACERS[0]}

    def nsys():
        if not nsight:
            raise RuntimeError("nsys.deb is not mounted")
        m.r.TOOLS["nsys"] = "nsys"
        return "nsys"
    m.check, m.trace, m.get_nsys = check, trace, nsys
    m.within = lambda limit, f: (limits.__setitem__("now", limit), f())[1]

    def train(name, arm, counters=False):
        spend(name, limits["now"])
        s = {"base": 30.0, "bundle": 29.0}[arm] + 0.1 * int(name[-1] if name[-1].isdigit() else 0)
        return {"arm": arm, "update_s": s, "train_s": s - 5, "wait_s": 5.0, "rows": 290000, "ms_a_1000_rows": 1e6 * s / 290000,
                "entropy": 0.25, "v_loss": 0.1, "kl": 0.004, "slowed": False}
    m.train = train
    m.main()
    res = json.loads((m.OUT / "result.json").read_text())
    assert res["done"]
    return res, (clock.now - t0) / 60


def plan():
    usual = {"check": 4.5, "base_1": 6.0, "trace": 4.8}
    res, used = session(usual)
    assert list(res["parts"]) == m.PLAN[:9] and list(res["left_out"]) == ["counters"] and used <= 47, (list(res["parts"]), used)
    res, used = session({**usual, "base": 5.6, "bundle": 5.6, "base_1": 7})   # slow: the third pair gives way, the traces don't
    assert list(res["parts"]) == [*m.PLAN[:7], "counters"] and used <= 47, (list(res["parts"]), used)
    assert res["left_out"]["bundle_3"] == "its pair was left out"
    res, used = session({**usual, "bundle_1": 6.5})   # its cold start isn't expected of the later runs
    assert list(res["parts"]) == m.PLAN[:9] and used <= 47, (list(res["parts"]), used)
    m.verdict = lambda parts: 1 / 0   # whatever the verdict trips over, the parts are kept
    res, _ = session(usual)
    m.verdict = REAL["verdict"]
    assert list(res["parts"]) == m.PLAN[:9] and "ZeroDivisionError" in res["verdict"]["error"]
    res, used = session({k: 99 for k in ("check", "base", "bundle", "trace")})   # everything hangs until its limit
    assert list(res["parts"])[:5] == m.PLAN[:5] and used <= 47.01, (list(res["parts"]), used)
    res, used = session({"check": 1, "base": 2, "bundle": 2, "trace": 2, "counters": 2})   # fast: all of it
    assert list(res["parts"]) == m.PLAN and not res["parts"]["counters"]["timed"] and res["verdict"]["runs"] == {"base": 3, "bundle": 3}
    res, _ = session(usual, ok=False)   # no bundle without its check, and no more base than its trace needs
    assert list(res["parts"]) == ["check", "base_1", "trace_base"] and res["verdict"]["use_it"] == "not judged"
    res, _ = session(usual, ok="nothing recorded")   # sound gradients: timed and traced all the same, but not to be used
    assert list(res["parts"]) == m.PLAN[:9] and res["verdict"]["use_it"] is False and res["verdict"]["check_failed"] == ["nothing recorded"]
    assert res["verdict"]["ms_a_1000_rows"]["times_as_fast"] - 1 > res["verdict"]["ms_a_1000_rows"]["margin"]
    res, _ = session(usual, nsight=False)
    assert res["parts"]["trace_base"]["tracer"] == "torch" and "no_nsys" in res and "counters" in res["left_out"]
    res, _ = session(usual, broken=("bundle_1",))   # a part that breaks is noted; the rest goes on
    assert "error" in res["parts"]["bundle_1"] and res["verdict"]["runs"]["bundle"] == 2 and "bundle_3" in res["parts"]
    m.time = type("Late", (Clock,), {"now": 1_798_242_000.0})()   # 23:40 UTC
    try:
        m.main()
        raise AssertionError("started too late in the day")
    except SystemExit as ex:
        assert "not started" in str(ex)


def verdict():
    run = lambda arm, s, **k: {"arm": arm, "timed": True, "update_s": s, "train_s": s - 5, "wait_s": 5, "rows": 1000, "ms_a_1000_rows": s,   # noqa: E731
                               "entropy": 0.25, "v_loss": 0.1, "kl": 0.004, **k}
    parts = {"check": {"ok": True}, "a": run("base", 30.0), "b": run("base", 30.3), "c": run("bundle", 28.5), "d": run("bundle", 28.8)}
    v = m.verdict(parts)
    assert v["use_it"] is True and v["ms_a_1000_rows"]["times_as_fast"] == round(30.15 / 28.65, 4) and 0 < v["ms_a_1000_rows"]["margin"] < 0.02
    assert m.verdict({**parts, "c": run("bundle", 28.5, v_loss=0.13)})["use_it"] is False         # another loss: not the same training
    assert m.verdict({**parts, "c": run("bundle", 27.0), "d": run("bundle", 32.0)})["use_it"] is False   # within its spread
    assert m.verdict({**parts, "d": run("bundle", 28.8, slowed=True)})["use_it"] == "not judged"
    assert m.verdict({**parts, "check": {"error": "x"}})["use_it"] is False
    assert m.verdict({**parts, "c": run("bundle", 28.5, wait_s=0), "d": run("bundle", 28.8, wait_s=0)})["use_it"] is True   # no waiting at all
    assert m.verdict({})["use_it"] == "not judged"


def checks():
    """The real check() on answers check_332.py could write: a wrong gradient or noisy card stops the bundle, a graph rule doesn't."""
    m.time = REAL["time"]
    good = {"ok": True, "first": {"ok": True}, "refilled": {"ok": True}, "must": {m.NOISE: True, "nothing recorded": True}}
    assert m.NOISE in (ORG / "cloud/check_332.py").read_text().replace('"', "").replace("\\", "")
    m.train_env = lambda **k: k
    m.OUT.mkdir(exist_ok=True)
    for change, sound, failed in (({}, True, []), ({"ok": False, "must": {m.NOISE: True, "nothing recorded": False}}, True, ["nothing recorded"]),
                                  ({"ok": False, "first": {"ok": False}}, False, 0), ({"ok": False, "refilled": {"ok": False}}, False, 0),
                                  ({"ok": False, "must": {m.NOISE: False}}, False, 0), (None, False, 0)):
        def run(self, cmd, *_, **__):
            if change is not None:
                Path(cmd[-1]).write_text(json.dumps({**good, **change}))
            return 1
        p2.Bench.run = run
        (m.OUT / "check.json").unlink(missing_ok=True)
        try:
            got = REAL["check"](500)
            assert sound and got["failed"] == failed and got["ok"] is (not failed), got
        except RuntimeError as ex:
            assert not sound and "did not pass" in str(ex)


def timing():
    """The real train() on 325-t4's own shape of run: a slow start, a third update that hasn't settled, then 28 s."""
    m.train, m.tidy = REAL["train"], lambda name: None
    ends = [150, 180, 213, 241, 269, 297]

    def rows(late_graph=0, late_growth=0):
        return [{"wall_h": e / 3600, "train_s": 99 if i < 3 else 24, "wait_s": 4, "gather_s": 1, "rows": 280000, "entropy": .2, "v_loss": .1, "kl": .004,
                 "clip": .04, "wait_cores": 3.9, "sched": {"learner_cpu_s": 13, "learner_queue_s": 4},
                 "compile": {"compiled": 5, "eager": 0, "few_ops": True, "graphs": 9 if i == 0 else late_graph * (i == 4), "grown": 4 + late_growth * (i == 5)}}
                for i, e in enumerate(ends)]
    m.r.trainer = lambda *a, **k: {"update_s": 1, "train_s": 1}
    for more, slowed in (({}, False), ({"late_graph": 1}, True), ({"late_growth": 1}, True)):
        m.r.rows_of = lambda _: rows(**more)   # noqa: B023
        res = m.train("bundle_1", "bundle")
        assert abs(res["update_s"] - 28) < 1e-6 and res["train_s"] == 24 and res["updates"] == 3 and res["slowed"] is slowed, res
        assert abs(res["ms_a_1000_rows"] - 100) < 1e-6
    try:
        m.train("base_1", "base")
        raise AssertionError("the wrong learner passed")
    except RuntimeError as ex:
        assert "wrong learner" in str(ex)


def tracers():
    """The real trace(), on trainers that fail: Nsight, then Nsight without thread switches, then PyTorch's."""
    m.trace, m.time, m.tidy, m.within = REAL["trace"], REAL["time"], REAL["tidy"], lambda s, f: f()
    m.r.TOOLS["nsys"], seen = "nsys", []
    m.START.parent.mkdir(parents=True)
    m.train_env, m.two_gpus = lambda **k: {"CORES": "4", **k}, lambda: True

    def run(self, cmd, limit, log, env=None, until=None):
        cmd = [str(c) for c in cmd]
        seen.append(cmd)
        assert env["GOMAXPROCS"] == "4" and limit > 100
        if "--torch-trace" in cmd and "torch" not in fail:
            (self.out / "torch-trace.json.gz").write_bytes(b"x")
        elif "--torch-trace" not in cmd and "nsight" not in fail:
            (self.out / "timeline.nsys-rep").write_bytes(b"x")
            (self.out / "capture.ended").touch()
        return 1
    p2.Bench.run = run
    p2.Bench.export = lambda self, name: (_ for _ in ()).throw(RuntimeError("no tables"))
    for fail, want, tries in (((), "nsight", 1), (("nsight",), "torch", 3), (("nsight",), "torch", 1)):
        if tries != 1 or not fail:
            m.TRACERS[:] = ["nsight", "nsight, card only", "torch"]   # the third case goes on from the second: failed ones stay out
        seen.clear()
        res = m.trace("trace_bundle", "bundle", 450)
        assert res["tracer"] == want and len(seen) == tries, (res, len(seen))
        assert ("not_read" in res) == (want == "nsight")
        assert all("--few-ops" in c and c[c.index("--eval-device") + 1] == "cuda:1" for c in seen)
        kept = m.OUT / "trace_bundle" / ("timeline.nsys-rep" if want == "nsight" else "torch-trace.json.gz")
        assert kept.exists() and not (m.WORK / "trace_bundle").exists()
        if want == "nsight":
            assert "--cuda-graph-trace=node" in seen[0]
        shutil.rmtree(m.OUT / "trace_bundle")
    fail = ("nsight", "torch")
    try:
        m.trace("trace_base", "base", 450)
        raise AssertionError("no trace, and no word of it")
    except RuntimeError as ex:
        assert "torch" in str(ex)


try:
    plan()
    verdict()
    checks()
    timing()
    tracers()
    print("ok")
finally:
    os.chdir("/")
    shutil.rmtree(TMP, ignore_errors=True)

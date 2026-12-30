"""Exp 253: the post-build speed check. The queue hook (organic/expq/speedhook.py) finds libraries a finished job
built and queues a check after it; speed_check.py's comparison logic (interleaved A/B, confirmation, baselines,
learner settings) runs here with stand-in measurements (no engine, no torch)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import speed_check as sc  # noqa: E402
from expq import speedhook  # noqa: E402
from expq.store import utc_now  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

EXP_QUEUE = Path(__file__).resolve().parent / "exp_queue.py"


def job(i, **kw):
    d = {"id": i, "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu", "command": ["true"],
         "wall_cap_h": 0.05}
    d.update(kw)
    return d


def _lib(root: Path, name: str, mtime: float | None = None) -> Path:
    p = root / "organic" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"lib")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


# ---- hook ----------------------------------------------------------------------------------------------------------
def test_built_libs_by_mtime_and_by_name(tmp_path):
    now = time.time()
    _lib(tmp_path, "liborganic-100.dylib", now - 3600)         # older than the job: not its build
    _lib(tmp_path, "liborganic-252.dylib", now - 5)
    _lib(tmp_path, "liborganic-252.dylib.tmp", now - 5)        # partial outputs are not libraries
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))
    assert speedhook.built_libs(job("b", started_utc=started), tmp_path, now) == ["organic/liborganic-252.dylib"]
    assert speedhook.built_libs(job("b", started_utc=started, speedcheck=False), tmp_path, now) == []
    assert speedhook.built_libs(job("b", started_utc=started, resource="kaggle-cpu"), tmp_path, now) == []
    assert speedhook.built_libs(job("b", started_utc=started, exp_id=speedhook.EXP_ID), tmp_path, now) == []
    # named in the spec: taken as given (if it exists), whatever its mtime
    assert speedhook.built_libs(job("b", builds_lib="organic/liborganic-100.dylib"), tmp_path, now) == \
        ["organic/liborganic-100.dylib"]
    # named but not there: still returned, so its check runs and fails instead of never being queued
    assert speedhook.built_libs(job("b", builds_lib="organic/liborganic-404.dylib"), tmp_path, now) == \
        ["organic/liborganic-404.dylib"]


def test_a_library_a_submitted_job_built_is_not_laid_to_a_job_that_ran_beside_it(tmp_path):
    now = time.time()
    _lib(tmp_path, "liborganic-326.dylib", now - 5)
    (tmp_path / "organic/runs/queue-v2").mkdir(parents=True, exist_ok=True)
    (tmp_path / "organic/runs/queue-v2/built.json").write_text('{"organic/liborganic-326.dylib": {"job": "326-build"}}')
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))
    assert speedhook.built_libs(job("match", started_utc=started), tmp_path, now) == []
    assert speedhook.built_libs(job("326-build", builds_lib="organic/liborganic-326.dylib"), tmp_path, now) == ["organic/liborganic-326.dylib"]


def test_after_finish_queues_one_check_right_after_the_build(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("b"), job("later")])
    _lib(tmp_path, "liborganic-252.dylib")
    b = dict(env.job("b"), status="done", started_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30)))
    msgs = []
    assert speedhook.after_finish(env.queue, b, tmp_path, time.time(), out=msgs.append) == ["speed-b"]
    assert [j["id"] for j in env.jobs()] == ["b", "speed-b", "later"]
    s = env.job("speed-b")
    assert s["command"] == ["bash", "organic/run_253.sh", "check", "organic/liborganic-252.dylib"]
    assert s["timing_sensitive"] is True and s["depends_on"] == ["b"] and s["status"] == "pending"
    # a second call (e.g. a restarted scheduler) adds nothing
    assert speedhook.after_finish(env.queue, b, tmp_path, time.time(), out=msgs.append) == []
    assert any("queued speed check speed-b" in m for m in msgs)


def test_a_rebuild_under_the_same_job_id_gets_its_own_check(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("b")])
    now = time.time()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))
    b = dict(env.job("b"), status="done", started_utc=started)
    _lib(tmp_path, "liborganic-252.dylib", now - 20)
    assert speedhook.after_finish(env.queue, b, tmp_path, now) == ["speed-b"]
    _lib(tmp_path, "liborganic-252.dylib", now - 5)
    assert speedhook.after_finish(env.queue, b, tmp_path, now) == ["speed-b-2"]
    assert speedhook.after_finish(env.queue, b, tmp_path, now) == []
    assert env.job("speed-b-2")["log_path"].endswith("queue_speed-b-2.log")


def test_a_named_library_that_is_missing_still_gets_a_check(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("b", builds_lib="organic/liborganic-404.dylib")])
    assert speedhook.after_finish(env.queue, env.job("b"), tmp_path, time.time()) == ["speed-b"]


def test_after_finish_never_raises_but_sends_an_event(tmp_path):
    msgs, events = [], []
    assert speedhook.after_finish(tmp_path / "missing.json", job("b", builds_lib="organic/x.dylib"), tmp_path,
                                  time.time(), out=msgs.append, event=lambda *a, **k: events.append((a[0], k))) == []
    assert "speed-check hook failed" in msgs[0]
    assert events[0][0] == "speed-check-hook-failed" and events[0][1]["reason"]


def test_scheduler_adds_the_check_after_a_real_build_job(tmp_path):
    """The real scheduler: a job that writes a library gets speed-<id> queued after it (which then runs and fails
    here, since the test root has no organic/run_253.sh: that also checks it really is a normal queue job)."""
    build = job("x-build", command=["bash", "-c", "mkdir -p organic && echo lib > organic/liborganic-999.dylib"])
    env = QueueEnv.create(tmp_path, jobs=[build, job("other")])
    e = dict(os.environ, QUEUE_TEST="1", QUEUE_TEST_HOST="quiet")
    p = subprocess.run([sys.executable, str(EXP_QUEUE), "run", *env.argv("--poll-s", "0.1"), "--until-empty",
                        "--allow-attached"], env=e, capture_output=True, text=True, timeout=120)
    ids = [j["id"] for j in env.jobs()]
    assert ids == ["x-build", "speed-x-build", "other"], p.stdout + p.stderr
    assert env.job("x-build")["status"] == "done"
    assert env.job("speed-x-build")["status"] in ("failed", "done")
    assert "queued speed check speed-x-build" in p.stdout + p.stderr


# ---- comparison logic ----------------------------------------------------------------------------------------------
@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "BASE", tmp_path / "runs")
    monkeypatch.setattr(sc, "ROOT", tmp_path)
    (tmp_path / "experiments").mkdir()
    return tmp_path


def fake(values: dict):
    """A measurement returning values[lib name] (a list consumed in order, or a constant)."""
    calls = []

    def fn(lib, out):
        calls.append(lib.name)
        v = values[lib.parent.name if lib.parent.name.startswith("base") else "new"]
        x = v.pop(0) if isinstance(v, list) else v
        return {"games_per_s": x}
    fn.calls = calls
    return fn


def test_ab_interleaves_and_flags_only_a_confirmed_slowdown(base, tmp_path):
    (tmp_path / "base").mkdir()
    bl, nl = tmp_path / "base" / "b.dylib", tmp_path / "n.dylib"
    same = fake({"base": 100.0, "new": 99.0})
    r = sc.ab("selfplay", same, "games_per_s", bl, nl, 3, 0.05, tmp_path)
    assert r["verdict"] == "same" and "confirm" not in r and len(r["runs"]) == 3
    assert [x["order"] for x in r["runs"]] == [["base", "new"], ["new", "base"], ["base", "new"]]
    slow = fake({"base": 100.0, "new": 90.0})
    r = sc.ab("selfplay", slow, "games_per_s", bl, nl, 3, 0.05, tmp_path)
    assert r["verdict"] == "slower" and r["confirm"] and len(r["runs"]) == 5 and r["median_slowdown"] == 0.1
    # one noisy pair, then the confirmation runs say it was noise
    noisy = fake({"base": 100.0, "new": [80.0, 80.0, 99.0, 100.0, 100.0]})
    r = sc.ab("selfplay", noisy, "games_per_s", bl, nl, 3, 0.05, tmp_path)
    assert r["confirm"] and r["verdict"] == "same"


def test_ms_per_move_slowdown_sign():
    assert sc.slowdown("ms_per_move", 100, 110) == pytest.approx(0.10)
    assert sc.slowdown("games_per_s", 100, 90) == pytest.approx(0.10)


def test_learner_names_a_settings_change(base, monkeypatch):
    runs = iter([{"rows_per_s": 100.0, "torch": "2.15"}])
    monkeypatch.setattr(sc, "m_learner", lambda prof, lib, cores, out, bg: next(runs))
    p8 = {"settings": {"len_chunks": 8}, "flags": ["--len-chunks", "8"]}
    r = sc.learner_check(p8, base, 4, 0.05, base, 200)
    assert r["verdict"] == "baseline-set"
    (sc.BASE / "learner_baseline.json").parent.mkdir(parents=True, exist_ok=True)
    (sc.BASE / "learner_baseline.json").write_text(json.dumps({"rows_per_s": 100.0, "profile": p8, "torch": "2.15"}))
    runs = iter([{"rows_per_s": 66.0, "torch": "2.15"}, {"rows_per_s": 67.0, "torch": "2.15"}])
    monkeypatch.setattr(sc, "m_learner", lambda prof, lib, cores, out, bg: next(runs))
    r = sc.learner_check({"settings": {"len_chunks": 32}, "flags": []}, base, 4, 0.05, base, 200)
    assert r["verdict"] == "slower" and r["confirm"] and r["changed"] == {"len_chunks": [8, 32]}
    assert r["slowdown"] == pytest.approx(0.33)


def test_learner_result_for_another_batch_is_not_compared(base, monkeypatch):
    monkeypatch.setattr(sc, "m_learner", lambda *a: {"rows_per_s": 50.0, "batch": "new", "device": "mps"})
    sc.BASE.mkdir(parents=True)
    (sc.BASE / "learner_baseline.json").write_text(json.dumps({"rows_per_s": 100.0, "profile": {"settings": {}}}))
    r = sc.learner_check({"settings": {}, "flags": []}, base, 4, 0.05, base, 200)
    assert r["verdict"] == "baseline-set" and "not compared" in r["note"]


def test_learner_profile_reads_the_trainer_flags():
    p = sc.learner_profile({"len_chunks": 32, "minibatch": 2048, "chunk_backward": True, "sdpa": True,
                            "packed": 0, "init": "gone.pt", "deck_pool": "gone.tsv"}, "x")
    assert p["flags"] == ["--len-chunks", "32", "--minibatch", "2048", "--chunk-backward", "--sdpa"]
    assert p["init"] == sc.A7      # the job itself is fixed: nothing borrowed from the run but its settings
    # off is off, however it is written; a missing key is train_a4's default
    assert sc.norm_settings({"packed": 0, "sdpa": False}) == sc.norm_settings({"packed": None})
    assert sc.norm_settings({})["len_chunks"] == 8


def test_learner_flags_exist_in_both_programs():
    src = [(Path(__file__).resolve().parent / f).read_text() for f in ("train_a4.py", "bench_train.py")]
    for name, flag in sc.LEARNER_FLAGS.items():
        assert flag == "--" + name.replace("_", "-")
        assert all(f'"{flag}"' in t for t in src), flag


def _config(root: Path, name: str, age: float, lib="organic/liborganic-228b.dylib", **args) -> Path:
    p = root / "organic/runs" / name / "config.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"args": {"len_chunks": 32, "minibatch": 2048, "updates": 100, **args},
                             "build": {"lib": lib}}))
    os.utime(p, (time.time() - age,) * 2)
    return p


def test_only_a_real_training_run_on_this_machine_sets_the_settings(base):
    """The three kinds of newer config.json seen on 22-23 Dec: fetched from Kaggle, another tool's, a short bench."""
    good = _config(base, "239/J1", 1000)
    _config(base, "239/J2", 50, lib="/tmp/mtg-rl/organic/prebuilt/liborganic.so")
    _config(base, "282/arms/c_1", 40, updates=3)
    gate = base / "organic/runs/272/gate/config.json"
    gate.parent.mkdir(parents=True)
    gate.write_text(json.dumps({"args": {"len_chunks": 8}, "build": {"lib": "organic/liborganic-272.dylib"}}))
    (base / "organic/runs/list").mkdir()
    (base / "organic/runs/list/config.json").write_text("[1]")
    assert sc.newest_trainer_config()[0] == good


def test_check_end_to_end_with_stand_ins(base, tmp_path, monkeypatch):
    """First check stores a baseline; an identical library is 'unchanged'; a slower one fails with an event and
    leaves the baseline alone; --accept takes it anyway."""
    monkeypatch.setattr(sc, "run_learner", lambda a, lib, out: {"verdict": "same"})
    speed = {"v": 100.0}
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: {"games_per_s": 100.0 if "baselines" in str(lib)
                                                                   else speed["v"]})
    monkeypatch.setattr(sc, "m_search", lambda lib, c, p, out: {"ms_per_move": 80.0})
    lib = tmp_path / "organic" / "liborganic-252.dylib"
    lib.parent.mkdir()
    lib.write_bytes(b"v1")

    def check(**kw):
        d = dict(lib=str(lib), job="t", cores=2, phases={"selfplay", "search", "learner"}, reps=3, threshold=0.05,
                 selfplay_games=10, search_pairs=1, batch_games=10, accept=False, warn_only=False, force_ab=False, learner_settings="")
        a = type("A", (), {**d, **kw})()
        return sc.cmd_check(a)

    assert check() == 0
    assert (sc.BASE / "baselines/liborganic-252.dylib/liborganic-252.dylib").read_bytes() == b"v1"
    assert check() == 0
    hist = [json.loads(x) for x in (sc.BASE / "history.jsonl").read_text().splitlines()]
    assert [h["verdict"] for h in hist] == ["baseline-set", "unchanged"]
    lib.write_bytes(b"v2")
    speed["v"] = 90.0
    assert check() == 1
    ev = [json.loads(x) for x in (tmp_path / "experiments/queue_events.jsonl").read_text().splitlines()]
    assert ev[-1]["event"] == "speed-regression" and "selfplay" in ev[-1]["slower"]
    assert (sc.BASE / "baselines/liborganic-252.dylib/liborganic-252.dylib").read_bytes() == b"v1"
    assert check(warn_only=True) == 0
    assert check(accept=True) == 1   # still reported as a regression, but now the baseline
    assert (sc.BASE / "baselines/liborganic-252.dylib/liborganic-252.dylib").read_bytes() == b"v2"
    # a new library name compares with the most recent baseline of any name
    other = tmp_path / "organic" / "liborganic-245.dylib"
    other.write_bytes(b"v3")
    speed["v"] = 100.0
    lib = other
    assert check() == 0
    last = json.loads((sc.BASE / "history.jsonl").read_text().splitlines()[-1])
    assert last["verdict"] == "pass" and last["lib"] == "organic/liborganic-245.dylib"


def test_utc_now_format_matches_hook_parser():
    assert speedhook._epoch(utc_now()) is not None


def test_replay_of_the_17_dec_chunk_change_is_flagged(base, monkeypatch):
    """253-replay: learner at len_chunks 8 accepted into a separate base dir, then 32 must be flagged (exit 0 with
    --expect-regression), without touching the real baselines or writing an event."""
    cfg = {"args": {"len_chunks": 32, "init": "m.pt", "deck_pool": "p.tsv"}, "build": {"lib": "organic/l.dylib"}}
    monkeypatch.setattr(sc, "newest_trainer_config", lambda: (base / "config.json", cfg))
    monkeypatch.setattr(sc, "other_running_jobs", lambda own: [])
    speed = {8: 100.0, 32: 70.0}
    monkeypatch.setattr(sc, "m_learner", lambda prof, lib, c, out, bg: {"rows_per_s": speed[prof["settings"]["len_chunks"]],
                                                                    "torch": "2.15"})
    real = sc.BASE
    _lib(base, "liborganic-9.dylib")
    argv = ["speed_check.py", "learner", "--base-dir", "runs/replay", "--cores", "2"]
    monkeypatch.setattr(sys, "argv", argv + ["--learner-settings", '{"len_chunks": 8}', "--accept"])
    assert sc.main() == 0
    monkeypatch.setattr(sys, "argv", argv + ["--expect-regression"])
    assert sc.main() == 0
    monkeypatch.setattr(sys, "argv", argv + ["--learner-settings", '{"len_chunks": 8}', "--expect-regression"])
    assert sc.main() == 1          # no slowdown: the planted-regression check fails
    assert not (real / "learner_baseline.json").exists()
    assert not (base / "experiments/queue_events.jsonl").exists()


# ---- a metric that did not run is never a pass ---------------------------------------------------------------------
@pytest.fixture
def check(base, monkeypatch):
    """check(...) -> (exit code, last history line, events); everything measured and fine unless overridden."""
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: {"games_per_s": 100.0})
    monkeypatch.setattr(sc, "m_search", lambda lib, c, p, out: {"ms_per_move": 80.0})
    monkeypatch.setattr(sc, "m_learner", lambda *a: {"rows_per_s": 100.0, "batch": "b", "device": "mps"})
    lib = base / "organic" / "liborganic-1.dylib"
    lib.parent.mkdir()
    _config(base, "train", 10)

    def go(content: bytes, *argv):
        lib.write_bytes(content)
        monkeypatch.setattr(sys, "argv", ["speed_check.py", "check", "--lib", str(lib), "--cores", "2", "--job", "t",
                                          *argv])
        rc = sc.main()
        ev = base / "experiments/queue_events.jsonl"
        return rc, json.loads((sc.BASE / "history.jsonl").read_text().splitlines()[-1]), \
            [json.loads(x) for x in ev.read_text().splitlines()] if ev.exists() else []
    return go


def _stored(name="liborganic-1.dylib") -> bytes:
    return (sc.BASE / "baselines" / name / name).read_bytes()


def broken_learner(*_a):
    return {"error": "the learner's timing run failed, rc=1"}


def test_unmeasured_learner_fails_with_an_event(check, monkeypatch):
    assert check(b"v1")[0] == 0
    monkeypatch.setattr(sc, "m_learner", broken_learner)
    rc, h, ev = check(b"v2")
    assert (rc, h["verdict"], h["not_measured"]) == (3, "not-measured", ["learner"])
    assert ev[-1]["event"] == "speed-not-measured" and "rc=1" in ev[-1]["not_measured"]["learner"]
    assert _stored() == b"v2"                          # the engine's own metrics passed: it is the next baseline
    assert check(b"v3", "--warn-only")[0] == 3         # --warn-only is about slowdowns only


def test_unmeasured_learner_fails_when_the_engine_was_not_compared(check, monkeypatch):
    """The first check of all and an unchanged library used to end 0 whatever the learner did."""
    monkeypatch.setattr(sc, "m_learner", broken_learner)
    assert check(b"v1")[:2][0] == 3                    # first check
    rc, h, _ = check(b"v1")                            # same bytes
    assert rc == 3 and h["verdict"] == "not-measured"


def test_slower_learner_fails_on_an_unchanged_library(check, monkeypatch):
    assert check(b"v1")[0] == 0
    monkeypatch.setattr(sc, "m_learner", lambda *a: {"rows_per_s": 60.0, "batch": "b", "device": "mps"})
    rc, h, ev = check(b"v1")
    assert rc == 1 and h["verdict"] == "regression" and "learner" in ev[-1]["slower"]


def test_a_regression_names_the_metric_that_did_not_run(check, monkeypatch, capsys):
    """23 Dec: 228c and 252 were reported as slower and nobody saw that the learner had not run."""
    assert check(b"v1")[0] == 0
    monkeypatch.setattr(sc, "m_learner", broken_learner)
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: {"games_per_s": 100.0 if "baselines" in str(lib)
                                                                  else 60.0})
    rc, h, ev = check(b"v2")
    assert rc == 1 and h["verdict"] == "regression" and h["not_measured"] == ["learner"]
    assert ev[-1]["event"] == "speed-regression" and list(ev[-1]["not_measured"]) == ["learner"]
    assert "NOT MEASURED: learner" in capsys.readouterr().err
    assert _stored() == b"v1"
    assert check(b"v2", "--warn-only")[0] == 3


def test_busy_gpu_and_a_crash_count_as_not_measured(check, monkeypatch):
    assert check(b"v1")[0] == 0
    monkeypatch.setattr(sc, "other_running_jobs", lambda own: [{"id": "g", "resource": "mac-gpu", "cores": 1}])
    rc, h, ev = check(b"v2")
    assert rc == 3 and "in use" in ev[-1]["not_measured"]["learner"]
    monkeypatch.setattr(sc, "other_running_jobs", lambda own: [])

    def boom(*_a):
        raise ZeroDivisionError("x")
    monkeypatch.setattr(sc, "m_search", boom)
    rc, h, ev = check(b"v3")
    assert rc == 3 and h["not_measured"] == ["search"] and h["learner_new"] == 100.0


def test_too_few_paired_runs_is_not_a_verdict(check, monkeypatch):
    assert check(b"v1")[0] == 0
    n = iter(range(100))
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: {"games_per_s": 100.0} if next(n) < 2
                        else {"error": "rc=1"})
    rc, h, ev = check(b"v2")
    assert rc == 3 and "1 of 3 paired runs" in ev[-1]["not_measured"]["selfplay"]


def test_no_trainer_config_still_measures_and_warns(check, base, capsys):
    (base / "organic/runs/train/config.json").unlink()
    rc, h, _ = check(b"v1")
    assert rc == 0 and h["learner_new"] == 100.0
    assert "trainer settings can't be seen (used train_a4 defaults)" in capsys.readouterr().err


def test_mistyped_phase_is_refused(check):
    with pytest.raises(SystemExit) as e:
        check(b"v1", "--phases", "selfplay,learnr")
    assert e.value.code == 2


def test_a_partial_check_never_becomes_the_baseline(check):
    assert check(b"v1")[0] == 0
    assert check(b"v2", "--phases", "selfplay")[0] == 0
    assert _stored() == b"v1"


def test_learner_mode_uses_the_stored_baseline_library(check, monkeypatch):
    assert check(b"v1")[0] == 0
    seen = []
    monkeypatch.setattr(sc, "m_learner", lambda prof, lib, *a: seen.append(lib) or
                        {"rows_per_s": 100.0, "batch": "b", "device": "mps"})
    monkeypatch.setattr(sys, "argv", ["speed_check.py", "learner", "--cores", "2"])
    assert sc.main() == 0
    assert "baselines" in str(seen[0]) and seen[0].exists()


def test_a_learner_that_fell_back_to_the_cpu_is_flagged(check, monkeypatch):
    assert check(b"v1")[0] == 0
    monkeypatch.setattr(sc, "m_learner", lambda *a: {"rows_per_s": 10.0, "batch": "b", "device": "cpu"})
    rc, _, ev = check(b"v1")
    assert rc == 1 and ev[-1]["slower"]["learner_changed"]["device"] == ["mps", "cpu"]
    assert json.loads((sc.BASE / "learner_baseline.json").read_text())["rows_per_s"] == 100.0


def test_sync_depth_compares_whole_passes(base, monkeypatch):
    sc.BASE.mkdir(parents=True)
    (sc.BASE / "learner_baseline.json").write_text(json.dumps(
        {"rows_per_s": 100.0, "whole_rows_per_s": 80.0, "batch": "b", "device": "mps", "profile": {"settings": {}}}))
    monkeypatch.setattr(sc, "m_learner", lambda *a: {"rows_per_s": 90.0, "whole_rows_per_s": 81.0, "batch": "b",
                                                     "device": "mps"})
    assert sc.learner_check({"settings": {"sync_depth": 2}}, base, 4, 0.05, base, 9)["verdict"] == "same"
    assert sc.learner_check({"settings": {}}, base, 4, 0.05, base, 9)["verdict"] == "slower"


def test_partial_slowdown_is_named_when_later_pairs_fail(check, monkeypatch):
    assert check(b"v1")[0] == 0
    n = iter(range(100))
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: {"error": "rc=1"} if next(n) >= 4 else
                        {"games_per_s": 100.0 if "baselines" in str(lib) else 80.0})
    rc, _, ev = check(b"v2")
    assert rc == 3 and "median slowdown of those 20.0%" in ev[-1]["not_measured"]["selfplay"]


def test_same_library_in_both_arms_needs_no_baseline_and_stores_none(check, monkeypatch):
    libs = []
    monkeypatch.setattr(sc, "m_selfplay", lambda lib, c, g, out: libs.append(lib) or {"games_per_s": 100.0})
    rc, h, _ = check(b"v1", "--force-ab")
    assert rc == 0 and h["selfplay_new"] == 100.0 and h["search_new"] == 80.0 and len(set(libs)) == 1
    assert not (sc.BASE / "baselines").exists()

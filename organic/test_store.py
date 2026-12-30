"""Tests for the field-owned queue store and CLI (exp 171 phase 1): patch_runtime, add/edit/move/approve/reset/disable,
runner pid lock, drain/stop control file, legacy flags, concurrent interleavings and old-writer compatibility."""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq import scheduler, store  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402


def job(i, **kw):
    d = {"id": i, "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu", "command": ["true"],
         "wall_cap_h": 0.01}
    d.update(kw)
    return d


def running(i, attempt="a1", **kw):
    return job(i, status="running", attempt_id=attempt, started_utc="t0", **kw)


# ---------------------------------------------------------------------------------------------------------------------
# patch_runtime
# ---------------------------------------------------------------------------------------------------------------------
def test_patch_runtime_only_runtime_fields_and_attempt(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[running("a"), job("b", depends_on=["a"])])
    assert store.patch_runtime(env.queue, "a", "a1", {"pid": 7, "cpu_s": 1.5})
    assert env.job("a")["pid"] == 7
    with pytest.raises(ValueError):
        store.patch_runtime(env.queue, "a", "a1", {"command": ["rm"]})
    with pytest.raises(ValueError):
        store.patch_runtime(env.queue, "a", "a1", {"attempt_id": "zzz"})
    # mismatched attempt: nothing written, loud warning
    assert not store.patch_runtime(env.queue, "a", "stale", {"pid": 99})
    assert "WARNING" in capsys.readouterr().err and env.job("a")["pid"] == 7
    # None removes
    assert store.patch_runtime(env.queue, "a", "a1", {"pid": None})
    assert "pid" not in env.job("a")
    # terminal patch cascades
    assert store.patch_runtime(env.queue, "a", "a1", {"status": "failed", "fail_reason": "x"})
    assert env.job("b")["status"] == "skipped"
    # no longer running -> refused
    assert not store.patch_runtime(env.queue, "a", "a1", {"wall_s": 1})
    assert not store.patch_runtime(env.queue, "ghost", "a1", {"wall_s": 1})


def test_patch_keeps_concurrent_spec_edit(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[running("a", wall_cap_h=1)])
    store.edit_job(env.queue, "a", {"wall_cap_h": 5, "note": "hi"})
    store.patch_runtime(env.queue, "a", "a1", {"status": "done", "exit_code": 0})
    j = env.job("a")
    assert j["wall_cap_h"] == 5 and j["note"] == "hi" and j["status"] == "done"


# ---------------------------------------------------------------------------------------------------------------------
# spec writers
# ---------------------------------------------------------------------------------------------------------------------
def test_add_edit_move(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("a"), job("b"), job("c")])
    store.add_job(env.queue, job("n1"), after="a")
    store.add_job(env.queue, {"id": "n2", "command": ["true"]})
    assert [j["id"] for j in env.jobs()] == ["a", "n1", "b", "c", "n2"]
    assert env.job("n2")["status"] == "pending"
    with pytest.raises(ValueError):
        store.add_job(env.queue, job("a"))
    with pytest.raises(ValueError):
        store.add_job(env.queue, job("zz", status="done"))
    with pytest.raises(ValueError):
        store.add_job(env.queue, job("zz", pid=3))
    with pytest.raises(ValueError):
        store.add_job(env.queue, job("zz", approved_cost_usd=5))
    with pytest.raises(ValueError):
        store.add_job(env.queue, job("zz"), after="nope")
    store.move_job(env.queue, "c", after="a")
    assert [j["id"] for j in env.jobs()] == ["a", "c", "n1", "b", "n2"]
    store.move_job(env.queue, "b", before="a")
    store.move_job(env.queue, "n2", None)
    assert [j["id"] for j in env.jobs()] == ["n2", "b", "a", "c", "n1"]
    with pytest.raises(ValueError):
        store.move_job(env.queue, "a", after="a")
    with pytest.raises(ValueError):
        store.move_job(env.queue, "a", after="nope")
    # edit
    store.edit_job(env.queue, "a", {"cores": 2, "gate": None}, unset=("wall_cap_h",))
    assert env.job("a")["cores"] == 2 and env.job("a")["gate"] is None and "wall_cap_h" not in env.job("a")
    for bad in ({"status": "done"}, {"attempt_id": "x"}, {"approved_cost_usd": 3}, {"id": "q"}, {"shards_state": {}}):
        with pytest.raises(ValueError):
            store.edit_job(env.queue, "a", bad)
    store.edit_job(env.queue, "a", {}, approve_cost_usd=3)
    assert env.job("a")["approved_cost_usd"] == 3.0
    with pytest.raises(ValueError):
        store.edit_job(env.queue, "nope", {"x": 1})


def test_reset_disable_refuse_active(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[
        running("r"), job("f", status="failed", attempt_id="z", fail_reason="x", pid=1, cpu_s=2, exit_code=1),
        job("d", depends_on=["f"], status="pending"), job("foreign", status="running")])
    assert store.reset_job(env.queue, "r") == "Cannot reset an active job"
    assert store.reset_job(env.queue, "foreign") == "Cannot reset an active job"
    assert store.disable_job(env.queue, "r") == "Cannot disable an active job"
    assert env.job("r")["status"] == "running"
    assert store.reset_job(env.queue, "f") == "Reset"
    f = env.job("f")
    assert f["status"] == "pending" and not (set(f) & (store.RUNTIME_FIELDS - {"status"})) and f["command"]
    assert store.disable_job(env.queue, "f", "nope") == "Disabled"
    assert env.job("f")["status"] == "disabled" and env.job("d")["status"] == "skipped"
    assert store.reset_job(env.queue, "ghost") == "Unknown job"


# ---------------------------------------------------------------------------------------------------------------------
# pid lock, control file
# ---------------------------------------------------------------------------------------------------------------------
def _try_lock(path, out):
    try:
        with store.RunnerPidLock(Path(path)):
            out.put("got")
    except RuntimeError as exc:
        out.put(str(exc))


def test_runner_pid_lock(tmp_path):
    pf = tmp_path / "experiments" / ".queue-runner.pid"
    with store.RunnerPidLock(pf):
        assert store.RunnerPidLock.holder_pid(pf) == os.getpid()
        out = mp.Queue()
        p = mp.Process(target=_try_lock, args=(str(pf), out))
        p.start()
        msg = out.get(timeout=20)
        p.join()
        assert str(os.getpid()) in msg and "refusing" in msg
        assert store.RunnerPidLock.is_held(pf)
    assert not store.RunnerPidLock.is_held(pf)
    with store.RunnerPidLock(pf):
        pass


def test_cli_second_runner_refuses_and_status_does_not_need_lock(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[job("a")])
    with store.RunnerPidLock(store.pidfile_path(env.queue)):
        assert q.main(env.argv("--no-wait")) == 2
        assert "refusing" in capsys.readouterr().err
        assert q.main(env.argv("--only", "a", "--no-wait")) == 2
        assert q.main(env.argv("run", "--no-wait")) == 2
        assert q.main(env.argv("--status")) == 0
        assert q.main(env.argv("--dry-run")) == 0
        assert q.main(env.argv("--approve", "a")) == 0
        assert q.main(env.argv("add", str(_jobfile(tmp_path, [job("zz")])))) == 0
        assert q.main(env.argv("edit", "zz", "cores=2")) == 0
    assert env.job("a")["status"] == "pending"


def _jobfile(tmp_path, jobs, name="jobs.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"jobs": jobs}))
    return p


def test_drain_stop_control_file(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[])
    assert q.main(env.argv("drain")) == 0   # nothing running: no control file
    assert "nothing to drain" in capsys.readouterr().out and store.read_control(env.queue) is None
    with store.RunnerPidLock(store.pidfile_path(env.queue)):
        assert q.main(env.argv("drain")) == 0
        assert store.read_control(env.queue)["command"] == "drain"
        assert q.main(env.argv("stop", "--leave-running")) == 0
        c = store.read_control(env.queue)
        assert c["command"] == "stop" and c["leave_running"] is True
        assert store.control_path(env.queue).parent == env.queue.parent
    store.clear_control(env.queue)
    assert store.read_control(env.queue) is None


def test_run_clears_stale_control_and_uses_scheduler_run(tmp_path, monkeypatch):
    env = QueueEnv.create(tmp_path, jobs=[])
    store.write_control(env.queue, "stop")
    seen = {}

    def fake_run(queue, locks, audit, root, poll_s, **kw):
        seen["control"] = store.read_control(queue)
        seen["held"] = store.RunnerPidLock.is_held(store.pidfile_path(queue))
        seen["kw"] = kw
        return 0

    monkeypatch.setattr(scheduler, "run", fake_run, raising=False)
    assert q.main(env.argv("run", "--once", "--only", "a,b", "--poll-s", "1")) == 0
    assert seen["control"] is None and seen["held"] and seen["kw"]["once"] and seen["kw"]["only"] == ("a", "b")
    assert not store.RunnerPidLock.is_held(store.pidfile_path(env.queue))


# ---------------------------------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------------------------------
def test_cli_subcommands(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[job("a"), job("b")])
    jf = _jobfile(tmp_path, [job("n1"), job("n2")])
    assert q.main(env.argv("add", str(jf), "--after", "a")) == 0
    assert [j["id"] for j in env.jobs()] == ["a", "n1", "n2", "b"]
    assert q.main(env.argv("add", str(jf))) == 2              # duplicates refused
    assert q.main(env.argv("add", str(jf), "--skip-existing")) == 0
    assert q.main(env.argv("edit", "a", "cores=2", 'tags=["x"]', "note=plain")) == 0
    assert env.job("a")["cores"] == 2 and env.job("a")["tags"] == ["x"] and env.job("a")["note"] == "plain"
    assert q.main(env.argv("edit", "a", "approved_cost_usd=5")) == 2
    assert q.main(env.argv("edit", "a", "status=done")) == 2
    assert "approved_cost_usd" not in env.job("a")
    assert q.main(env.argv("edit", "a", "--approve-cost", "4")) == 0 and env.job("a")["approved_cost_usd"] == 4.0
    assert q.main(env.argv("edit", "a", "--unset", "note")) == 0 and "note" not in env.job("a")
    assert q.main(env.argv("move", "b", "--before", "a")) == 0
    assert q.main(env.argv("move", "a", "--after", "n2")) == 0
    assert [j["id"] for j in env.jobs()] == ["b", "n1", "n2", "a"]
    assert q.main(["move", "b", "--after", "a", *env.argv()]) == 0     # path flags allowed after the subcommand
    assert env.jobs()[-1]["id"] == "b"
    assert q.main(env.argv("disable", "n1", "--reason", "stale")) == 0
    assert env.job("n1")["status"] == "disabled" and env.job("n1")["skip_reason"] == "stale"
    assert q.main(env.argv("reset", "n1")) == 0 and env.job("n1")["status"] == "pending"
    store.edit_job(env.queue, "n2", {"approved": False})
    assert q.main(env.argv("approve", "n2")) == 0 and env.job("n2")["approved"] is True
    assert q.main(env.argv("approve", "ghost")) == 2


def test_legacy_flags_unchanged(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[job("a", approved=False), job("b", status="failed", fail_reason="x", pid=3),
                                          running("c")])
    assert q.main(env.argv("--approve", "a")) == 0 and env.job("a")["approved"]
    assert q.main(env.argv("--reset", "b")) == 0 and env.job("b")["status"] == "pending" and "pid" not in env.job("b")
    assert q.main(env.argv("--reset", "c")) == 2
    assert q.main(env.argv("--approve", "ghost")) == 2
    assert q.main(env.argv("--status")) == 0
    assert "Queue " in capsys.readouterr().out
    assert q.main(env.argv("--dry-run", "--only", "b")) == 0
    # bare invocation runs the legacy serial loop to completion
    env2 = QueueEnv.create(tmp_path / "e2", jobs=[job("j1")])
    assert q.main(env2.argv("--no-wait", "--poll-s", "0.05")) == 0
    assert env2.job("j1")["status"] == "done"
    assert not store.RunnerPidLock.is_held(store.pidfile_path(env2.queue))
    env3 = QueueEnv.create(tmp_path / "e3", jobs=[job("j1"), job("j2")])
    assert q.main(env3.argv("--once", "--no-wait", "--poll-s", "0.05")) == 0
    assert [j["status"] for j in env3.jobs()] == ["done", "pending"]


def test_cli_live_guard_for_subcommands(tmp_path, monkeypatch):
    fake_live = tmp_path / "live"
    (fake_live / "experiments").mkdir(parents=True)
    monkeypatch.setattr(store, "LIVE_ROOT", fake_live)
    lq = fake_live / "experiments" / "QUEUE.json"
    for sub in (["add", str(tmp_path / "x.json")], ["edit", "a", "x=1"], ["drain"], ["run"], ["move", "a"]):
        with pytest.raises(store.LivePathError):
            q.main(["--queue", str(lq), *sub])
    with pytest.raises(store.LivePathError):
        with store.RunnerPidLock(fake_live / "experiments" / ".queue-runner.pid"):
            pass


def test_no_whole_file_save_outside_mutate_queue():
    """Every save_queue caller outside store.py/testing.py is gone (they use mutate_queue)."""
    import re
    here = Path(__file__).resolve().parent
    offenders = []
    for f in list(here.glob("*.py")) + list(here.glob("expq/*.py")) + list((here.parent / "tools").glob("**/*.py")):
        if f.name in ("store.py", "testing.py", "exp_queue.py", "test_store.py", "test_queue.py", "test_expq.py"):
            continue
        if re.search(r"\bsave_queue\(", f.read_text()):
            offenders.append(str(f))
    assert not offenders, offenders


# ---------------------------------------------------------------------------------------------------------------------
# Concurrency: seeded interleavings across processes
# ---------------------------------------------------------------------------------------------------------------------
N_JOBS = 6


def _worker(qpath, wid, seed, nops, outdir):
    rng = random.Random(seed * 1000 + wid)
    qp = Path(qpath)
    log = {"claims": [], "edits": {}, "patches": {}, "adds": []}
    for k in range(nops):
        op = rng.choice(["claim", "patch", "add", "edit", "approve", "finish", "claim"])
        if op == "claim":
            cur = next((j for j in store.load_queue(qp)["jobs"] if j.get("status", "pending") == "pending"
                        and j["id"].startswith("p")), None)
            if cur is not None:
                got = store.claim_job(qp, cur, run_unapproved=True)
                if got:
                    log["claims"].append((got["id"], got["attempt_id"]))
        elif op == "patch":
            if log["claims"]:
                jid, att = rng.choice(log["claims"])
                if store.patch_runtime(qp, jid, att, {"cpu_s": float(k), "pid": wid * 1000 + k}):
                    log["patches"].setdefault(jid, []).append((att, wid * 1000 + k))
        elif op == "add":
            jid = f"n{wid}_{k}"
            store.add_job(qp, {"id": jid, "command": ["true"], "approved": True})
            log["adds"].append(jid)
        elif op == "edit":
            jid = f"p{rng.randrange(N_JOBS)}"
            key = f"note_{wid}"
            store.edit_job(qp, jid, {key: k})
            log["edits"][f"{jid}/{key}"] = k      # this worker is the only writer of its own key: last value wins
        elif op == "approve":
            store.approve_job(qp, f"p{rng.randrange(N_JOBS)}")
        elif log["claims"]:                        # finish the latest claimed job
            jid, att = log["claims"][-1]
            if store.patch_runtime(qp, jid, att, {"status": "done", "exit_code": 0}):
                log["patches"].setdefault(jid, []).append((att, "done"))
    (Path(outdir) / f"w{wid}.json").write_text(json.dumps(log))


def _worker_loop(wid, seeds, dirs, barrier, nops):
    # one process per worker for all seeds; the barrier starts every seed's three workers together (a late worker
    # may still be on the previous seed, which only adds interleavings)
    for n, seed in enumerate(seeds):
        d = Path(dirs[seed])
        if n % 10 == 0:    # re-align every ten seeds (a barrier per seed costs seconds on a loaded machine)
            barrier.wait(timeout=120)
        _worker(str(d / "experiments" / "QUEUE.json"), wid, seed, nops, str(d))


def test_100_seeded_interleavings_lose_nothing(tmp_path):
    """100 seeded interleavings (seeds 21710..21809), three processes each doing claim / patch_runtime / add / edit /
    approve against one queue: zero lost edits, zero duplicate claims."""
    ctx = mp.get_context("fork")
    seeds = list(range(21710, 21810))
    dirs = {}
    for seed in seeds:
        d = tmp_path / f"s{seed}"
        d.mkdir()
        QueueEnv.create(d, jobs=[job(f"p{i}", approved=False) for i in range(N_JOBS)])
        dirs[seed] = str(d)
    barrier = ctx.Barrier(3)
    procs = [ctx.Process(target=_worker_loop, args=(w, seeds, dirs, barrier, 12)) for w in range(3)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=300)
        assert p.exitcode == 0
    totals = {"claims": 0, "adds": 0, "edits": 0}
    for seed in seeds:
        d = Path(dirs[seed])
        jobs = {j["id"]: j for j in store.load_queue(d / "experiments" / "QUEUE.json")["jobs"]}
        logs = [json.loads((d / f"w{w}.json").read_text()) for w in range(3)]
        claimed = [c for lg in logs for c in lg["claims"]]
        ids = [c[0] for c in claimed]
        assert len(ids) == len(set(ids)), f"seed {seed}: duplicate claim {ids}"
        for jid, att in claimed:
            assert jobs[jid]["attempt_id"] == att and jobs[jid]["status"] in ("running", "done")
        assert all(a in jobs for lg in logs for a in lg["adds"]), f"seed {seed}: lost add"
        assert len(jobs) == N_JOBS + sum(len(lg["adds"]) for lg in logs)
        for lg in logs:
            for path, v in lg["edits"].items():
                jid, key = path.split("/")
                assert jobs[jid][key] == v, f"seed {seed}: lost edit {path}"
                totals["edits"] += 1
        for lg in logs:
            for jid, plist in lg["patches"].items():
                last = plist[-1]
                if last[1] == "done":
                    assert jobs[jid]["status"] == "done"
                else:
                    assert jobs[jid]["pid"] == last[1] or jobs[jid]["status"] == "done"
        assert all(jobs[f"p{i}"]["command"] == ["true"] for i in range(N_JOBS))
        totals["claims"] += len(ids)
        totals["adds"] += len(jobs) - N_JOBS
    assert totals["claims"] > 100 and totals["adds"] > 100 and totals["edits"] > 100   # the runs did real work


# ---------------------------------------------------------------------------------------------------------------------
# Old-writer compatibility (main-branch save_job: whole-job replace + cascade on all jobs, same lock path)
# ---------------------------------------------------------------------------------------------------------------------
def old_save_job(path: Path, jb: dict) -> list:
    with store.file_lock(path.with_name(path.name + ".lock")):
        data = store.load_queue(path)
        for k, j in enumerate(data["jobs"]):
            if j.get("id") == jb["id"]:
                data["jobs"][k] = jb
                break
        else:
            data["jobs"].append(jb)
        skipped = store.cascade_skips(data["jobs"])
        store.save_queue(path, data)
    return skipped


def test_old_writer_compatible_with_new_files(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("old1"), job("dep", depends_on=["old1"]), job("other", approved=False),
                                          running("rt", attempt="r1")])
    # old runner (claims through the unchanged claim_job) takes old1 and holds its in-memory copy
    snap = next(j for j in env.jobs() if j["id"] == "old1")
    held = store.claim_job(env.queue, snap)
    assert held and held["status"] == "running"
    # meanwhile the new code edits other jobs, adds, moves, patches runtime of its own job
    store.edit_job(env.queue, "other", {"cores": 4, "note": "new"})
    store.add_job(env.queue, job("added"), after="old1")
    store.move_job(env.queue, "other", after="added")
    store.patch_runtime(env.queue, "rt", "r1", {"pid": 42, "cpu_s": 3.0, "shards_state": {"0": "pushing"}})
    store.approve_job(env.queue, "other", cost_usd=2.5)
    # the old runner finishes: whole-job replace + cascade on all jobs
    held.update(status="failed", exit_code=1, fail_reason="exit_1", finished_utc="t1", wall_s=1.0)
    skipped = old_save_job(env.queue, held)
    assert skipped == ["dep"]
    jobs = {j["id"]: j for j in env.jobs()}
    assert [j["id"] for j in env.jobs()] == ["old1", "added", "other", "dep", "rt"]
    assert jobs["old1"]["status"] == "failed" and jobs["old1"]["command"] == ["true"]
    assert jobs["other"]["cores"] == 4 and jobs["other"]["note"] == "new" and jobs["other"]["approved_cost_usd"] == 2.5
    assert jobs["rt"]["pid"] == 42 and jobs["rt"]["shards_state"] == {"0": "pushing"} and jobs["rt"]["cpu_s"] == 3.0
    assert jobs["added"]["status"] == "pending" and jobs["dep"]["status"] == "skipped"
    # and the new code keeps working on the file the old writer wrote
    assert store.patch_runtime(env.queue, "rt", "r1", {"status": "done"})
    assert store.reset_job(env.queue, "old1") == "Reset"
    # the file format is what the old reader expects
    text = env.queue.read_text()
    assert text.endswith("}\n") and json.loads(text)["jobs"][0]["id"] == "old1"


def test_new_save_job_keeps_spec_edits(tmp_path):
    """The current save_job (patches only its runtime fields) keeps edits made while the job ran."""
    env = QueueEnv.create(tmp_path, jobs=[job("a")])
    held = store.claim_job(env.queue, env.job("a"))
    store.edit_job(env.queue, "a", {"wall_cap_h": 9})
    held.update(status="done", exit_code=0)
    store.save_job(env.queue, held)
    assert env.job("a")["wall_cap_h"] == 9 and env.job("a")["status"] == "done"


def test_display_path_keeps_home_paths_out_of_repo_files(tmp_path):
    root = tmp_path / "repo"
    assert store.display_path(root / "organic/runs/x", root) == "organic/runs/x"
    assert store.display_path("organic/runs/x", root) == "organic/runs/x"
    assert store.display_path(Path.home() / "elsewhere/y", root) == "~/elsewhere/y"
    assert store.display_path("/opt/z", root) == "/opt/z"

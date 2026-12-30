"""Tests for expq.local.LocalAdapter, host guard, needs-writeup flagging and expq.locks packing helpers (exp 171).

Stand-in jobs are short sleeps; the one CPU-burning test uses one core for about a second.
"""
from __future__ import annotations

import dataclasses
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expq import local, locks  # noqa: E402
from expq.interfaces import Allocation, HostState  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

PY = sys.executable


def mkjob(tmp: Path, jid: str, command, **kw) -> dict:
    job = {"id": jid, "exp_id": "2026-12-14_901_test", "attempt_id": f"att-{jid}", "status": "running",
           "command": command, "log_path": str(tmp / "logs" / f"{jid}.log"), "wall_cap_h": 0.1, "stall_min": 5}
    job.update(kw)
    return job


def adapter(env: QueueEnv, **kw) -> local.LocalAdapter:
    sampler = kw.pop("host_sampler", local.HostSampler(lambda: "normal", lambda: 0, lambda: ("nominal", False), 0))
    return local.LocalAdapter(root=env.root, locks_path=env.locks, audit_lock=env.audit_lock, host_sampler=sampler,
                              kill_grace_s=kw.pop("kill_grace_s", 2.0), ps_cache_s=0.0, **kw)


def run_to_exit(ad, job, timeout=15.0, poll_s=0.05, on_poll=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        pr = ad.poll(job)
        if on_poll:
            on_poll(pr)
        if pr.state != "running":
            return pr
        time.sleep(poll_s)
    raise AssertionError(f"{job['id']} did not exit within {timeout}s")


def apply(job, patch):
    for k, v in patch.items():
        if v is None:
            job.pop(k, None)
        else:
            job[k] = v
    return job


def test_concurrent_jobs_and_lock_rows(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    jobs = [
        mkjob(tmp_path, "cpu2", [PY, "-c", "import time; time.sleep(0.8); print('a')"], resource="mac-cpu", cores=2),
        mkjob(tmp_path, "cpu3", "sleep 0.8; echo b", resource="mac-cpu"),
        mkjob(tmp_path, "light", [PY, "-c", "import time; time.sleep(0.8)"], resource="local-light"),
        mkjob(tmp_path, "fail", "sleep 0.3; exit 3", resource="local-light"),
    ]
    t0 = time.time()
    allocs = {"cpu2": Allocation("cpu2", "mac-cpu", cores=2), "cpu3": {"cores": 3},
              "light": Allocation("light", "local-light", slots=1), "fail": None}
    for j in jobs:
        res = ad.start(j, allocs[j["id"]])
        assert res.ok, res.reason
        assert res.runtime["pid"] == res.runtime["pgid"] and res.runtime["proc_start"]
        apply(j, res.runtime)
    assert sorted(ad.tracked()) == sorted(j["id"] for j in jobs)
    rows = {r[0]: r for r in env.lock_rows()}
    assert set(rows) == {"queue-cpu2", "queue-cpu3"}  # light jobs take no row
    assert rows["queue-cpu2"][8] == "mac-cpu 2/10 (exp_queue)"
    assert rows["queue-cpu3"][8] == "mac-cpu 3/10 (exp_queue)"
    assert jobs[0]["lock_started_utc"] == rows["queue-cpu2"][5]
    results = {}
    for j in jobs:
        assert run_to_exit(ad, j).state == "exited"
        results[j["id"]] = ad.collect(j)
    assert time.time() - t0 < 3.0  # ran side by side, not 4 x 0.8 s in turn
    assert results["cpu2"].rc == 0 and results["cpu2"].runtime["status"] == "done"
    assert results["fail"].rc == 3 and results["fail"].runtime["status"] == "failed"
    assert results["fail"].runtime["fail_reason"] == "exit_3"
    assert all(r[2] == "RELEASED" for r in env.lock_rows())
    assert "queue.py start cpu3: bash -c sleep 0.8; echo b" in Path(jobs[1]["log_path"]).read_text()
    assert Path(jobs[3]["log_path"] + ".rc").read_text().split() == ["3", "att-fail"]
    assert ad.tracked() == []


def test_timing_sensitive_claims_whole_mac_and_external_claim_blocks(tmp_path):
    ext = ["other-agent", "Neon", "ACTIVE", "2026-12-14_900_x", "-", "2026-12-14T10:00:00Z", "2026-12-14T10:00:00Z",
           "gym/", "full Mac", "manual run"]
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    ts = mkjob(tmp_path, "ts", "sleep 0.2", resource="mac-cpu", timing_sensitive=True)
    assert ad.start(ts, None).ok
    assert {r[0]: r[8] for r in env.lock_rows()}["queue-ts"] == "mac-cpu 10/10 (exp_queue)"
    # A second queue job is not blocked by our own row (identified by identity, not by its cpu_claim) ...
    other = mkjob(tmp_path, "pack", "sleep 0.2", resource="mac-cpu", cores=1)
    assert ad.start(other, None).ok
    for j in (ts, other):
        run_to_exit(ad, j)
        ad.collect(j)
    # ... but an external row that claims CPU blocks Mac CPU jobs (old behaviour), not light jobs.
    env2 = QueueEnv.create(tmp_path / "b", locks_rows=[ext])
    ad2 = adapter(env2)
    blocked = mkjob(tmp_path / "b", "blocked", "true", resource="mac-cpu", cores=1)
    res = ad2.start(blocked, None)
    assert not res.ok and "holds CPU" in res.reason
    assert not Path(blocked["log_path"]).exists() or "queue.py start" not in Path(blocked["log_path"]).read_text()
    lightj = mkjob(tmp_path / "b", "light", "true", resource="local-light")
    assert ad2.start(lightj, None).ok
    run_to_exit(ad2, lightj)
    ad2.collect(lightj)


def test_locks_helpers(tmp_path):
    rows = [
        ["queue-a", "queue", "ACTIVE", "e1", "-", "2026-12-14T10:00:00Z", "x", "organic/runs", "mac-cpu 2/10 (exp_queue)", "n"],
        ["legacy", "queue", "ACTIVE", "e2", "-", "2026-12-14T09:00:00Z", "x", "organic/runs/q", "mac-cpu (exp_queue.py)", "n"],
        ["notes", "Opus", "ACTIVE", "e3", "-", "2026-12-14T08:00:00Z", "x", "experiments/x.md", "none", "n"],
        ["old", "Opus", "RELEASED", "e4", "-", "2026-12-14T07:00:00Z", "x", "gym/", "all", "n"],
    ]
    env = QueueEnv.create(tmp_path, locks_rows=rows)
    jobs = [{"id": "a", "status": "running", "attempt_id": "x", "lock_track": "queue-a",
             "lock_started_utc": "2026-12-14T10:00:00Z"},
            {"id": "f", "status": "running", "lock_track": "legacy", "lock_started_utc": "2026-12-14T09:00:00Z"}]
    own = locks.own_lock_ids(jobs)
    assert own == {("queue-a", "2026-12-14T10:00:00Z")}  # the foreign job's row is not ours
    claims = locks.external_cpu_claims(env.locks, own)
    assert [d["track"] for d in claims] == ["legacy"]
    assert locks.external_conflicts(env.locks, own, mac_cpu=False, scope_paths="experiments/x.md") == [
        "ACTIVE lock 'notes' (e3) overlaps scope_paths"]
    assert len(locks.external_conflicts(env.locks, own, mac_cpu=True)) == 1
    assert locks.claim_text("mac-cpu", 2.5) == "mac-cpu 2.5/10 (exp_queue)"
    h = locks.LockHandle.attach(env.locks, env.audit_lock, "queue-a", "2026-12-14T10:00:00Z")
    h.heartbeat("running 1m")
    assert env.lock_rows()[0][9] == "n | running 1m"
    h.release("done")
    assert env.lock_rows()[0][2] == "RELEASED"


def test_adopt_after_scheduler_crash_reads_rc_file(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    job = mkjob(tmp_path, "crash", "sleep 0.6; exit 4", resource="mac-cpu", cores=1)
    apply(job, ad.start(job, None).runtime)
    popen = ad._procs["crash"].popen
    ad.stop(job, "scheduler exit", leave_running=True)  # the scheduler goes away; the job keeps running
    assert ad.tracked() == [] and popen.poll() is None
    # A new scheduler adopts it while it still runs ...
    ad2 = adapter(env)
    res = ad2.adopt(job)
    assert res.adopted and "re-attached" in res.reason
    assert run_to_exit(ad2, job).state == "exited"
    out = ad2.collect(job)
    assert out.rc == 4 and out.reason == "exit_4" and out.runtime["status"] == "failed"
    assert env.lock_rows()[0][2] == "RELEASED"
    popen.wait()

    # ... or after it already exited (the leader is gone; the rc file names the attempt).
    job2 = mkjob(tmp_path, "crash2", "exit 0", resource="local-light")
    apply(job2, ad.start(job2, None).runtime)
    p2 = ad._procs["crash2"].popen
    ad.stop(job2, "scheduler exit", leave_running=True)
    p2.wait()
    ad3 = adapter(env)
    res = ad3.adopt(job2)
    assert res.adopted and "rc 0" in res.reason
    assert ad3.poll(job2).state == "exited"
    assert ad3.collect(job2).runtime["status"] == "done"


def test_adopt_detects_pid_reuse_and_orphans(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    stranger = subprocess.Popen(["sleep", "30"])  # stands in for an unrelated process that reused the pid
    try:
        job = mkjob(tmp_path, "reused", "true", pid=stranger.pid, pgid=stranger.pid,
                    proc_start="Mon Jan  1 00:00:00 2001")
        Path(job["log_path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(job["log_path"]).write_text("line one\nTraceback: boom\n")
        res = ad.adopt(job)
        assert not res.adopted
        assert res.runtime["status"] == "failed" and res.runtime["fail_reason"].startswith("orphaned: ")
        assert "Traceback: boom" in res.runtime["fail_reason"]
        ad.stop(job, "x")  # not tracked: must not signal the stranger
        time.sleep(0.2)
        assert stranger.poll() is None
        # A stale rc file from another attempt is ignored too.
        Path(job["log_path"] + ".rc").write_text("0 some-other-attempt\n")
        assert not ad.adopt(job).adopted
    finally:
        stranger.kill()
        stranger.wait()
    assert not ad.adopt({"id": "foreign", "status": "running", "command": "true"}).adopted


def test_wall_cap_stall_and_accept_cap_exit(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env, kill_grace_s=1.0)
    wall = mkjob(tmp_path, "wall", "sleep 30", resource="local-light", wall_cap_h=0.5 / 3600)
    capok = mkjob(tmp_path, "capok", "sleep 30", resource="local-light", wall_cap_h=0.5 / 3600, accept_cap_exit=True)
    stall = mkjob(tmp_path, "stall", "sleep 30", resource="local-light", stall_min=0.8 / 60)
    stubborn = mkjob(tmp_path, "stubborn", [PY, "-c", "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"],
                     resource="local-light", wall_cap_h=0.3 / 3600)
    t0 = time.time()
    for j in (wall, capok, stall, stubborn):
        apply(j, ad.start(j, None).runtime)
    out = {}
    for j in (wall, capok, stall, stubborn):
        run_to_exit(ad, j, timeout=10)
        out[j["id"]] = ad.collect(j)
    assert time.time() - t0 < 6
    assert (out["wall"].rc, out["wall"].reason, out["wall"].runtime["status"]) == (124, "wall_cap", "failed")
    assert out["capok"].runtime["status"] == "done"
    assert (out["stall"].rc, out["stall"].reason) == (125, "stalled")
    assert out["stubborn"].reason == "wall_cap"  # SIGTERM ignored: SIGKILL after the grace
    assert "wall_cap" in Path(wall["log_path"]).read_text()
    assert "stall watchdog" in Path(stall["log_path"]).read_text()


def test_cpu_cap_over_process_group(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    # The CPU burner is a grandchild (wrapper -> bash -> python): the cap sums the whole process group.
    burn = mkjob(tmp_path, "burn", f"{PY} -c 'while True: pass'; echo never", resource="local-light",
                 cpu_cap_h=0.4 / 3600)
    apply(burn, ad.start(burn, None).runtime)
    run_to_exit(ad, burn, timeout=15, poll_s=0.1)
    out = ad.collect(burn)
    assert (out.rc, out.reason, out.runtime["status"]) == (126, "cpu_cap", "failed")
    assert out.runtime["cpu_s"] >= 0.4


def test_straggler_counts(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    cmd = "sleep 1.2 & sleep 2.4 & sleep 3.6 & wait"
    chain = mkjob(tmp_path, "chain", cmd, resource="local-light")
    matched = mkjob(tmp_path, "matched", cmd, resource="local-light", proc_match=r"^sleep ")
    for j in (chain, matched):
        apply(j, ad.start(j, None).runtime)
    seen = {"chain": [], "matched": []}
    t0 = time.time()
    while time.time() - t0 < 10 and ad.tracked():
        for j in (chain, matched):
            if j["id"] not in ad.tracked():
                continue
            pr = ad.poll(j)
            if pr.state == "running":
                seen[j["id"]].append(pr.live_procs)
            else:
                ad.collect(j)
        time.sleep(0.05)
    for name in ("chain", "matched"):
        counts = [c for c in seen[name] if c]
        assert max(counts) == 3, (name, seen[name])
        assert 2 in counts and 1 in counts, (name, seen[name])
        assert counts.index(3) < len(counts) - 1 - counts[::-1].index(1)  # falls after the peak
    assert ad.procs(chain) == (None, 0)  # collected


class FakeHost:
    def __init__(self):
        self.pressure, self.swap, self.thermal = "normal", 100, "nominal"

    def sampler(self):
        return local.HostSampler(lambda: self.pressure, lambda: self.swap, lambda: (self.thermal, False), 0)


@pytest.mark.parametrize("trip", ["thermal", "swap", "warn5"])
def test_side_guard(tmp_path, trip):
    env = QueueEnv.create(tmp_path)
    host = FakeHost()
    offset = [0.0]
    ad = adapter(env, host_sampler=host.sampler(), clock=lambda: time.time() + offset[0])
    side = mkjob(tmp_path, "side", "sleep 30", resource="mac-npu", stall_min=60)
    cpu = mkjob(tmp_path, "cpu", "sleep 30", resource="mac-cpu", cores=1, stall_min=60)
    for j in (side, cpu):
        apply(j, ad.start(j, None).runtime)
    assert ad.poll(side).state == "running"
    if trip == "thermal":
        host.thermal = "serious"
    elif trip == "swap":
        host.swap += 5
    else:
        host.pressure = "warn"
        assert ad.poll(side).note == ""  # warn just began: not yet
        offset[0] = 301.0
    run_to_exit(ad, side, timeout=8)
    out = ad.collect(side)
    assert (out.reason, out.runtime["fail_reason"], out.rc) == ("side_guard", "side_guard", 127)
    assert ad.poll(cpu).state == "running"  # the guard stops side jobs only
    ad.stop(cpu, "test over")
    run_to_exit(ad, cpu, timeout=8)
    assert ad.collect(cpu).reason == "test over"


def test_host_sampler_and_parsers():
    host = FakeHost()
    s = host.sampler()
    s.min_interval_s = 10
    st = s.sample(now=0)
    assert st == HostState()
    host.pressure, host.swap = "warn", 200
    assert s.sample(now=5) == st  # cached
    st = s.sample(now=20)
    assert st.mem_pressure == "warn" and st.mem_pressure_warn_since == 20 and st.swapouts_rising
    st = s.sample(now=40)
    assert st.mem_pressure_warn_since == 20 and not st.swapouts_rising
    assert local.side_guard_reason(st, 319) is None and "warn" in local.side_guard_reason(st, 321)
    assert local.parse_pmset_therm("Note: No thermal warning level has been recorded") == ("nominal", False)
    assert local.parse_pmset_therm("Thermal Warning Level = 5\nCPU_Speed_Limit = 70") == ("serious", True)
    assert local.parse_cpu_time("188:12.83") == pytest.approx(11292.83)
    assert local.parse_cpu_time("1-01:00:00.00") == 90000
    rows = local.parse_ps(" 12  1 12 Ss  0:01.50 Mon Dec 14 20:05:01 2026     bash -c x y\n 13 12 12 Z 0:00.00 "
                          "Mon Dec 14 20:05:02 2026     (sleep)\n")
    assert rows[0].lstart == "Mon Dec 14 20:05:01 2026" and rows[0].command == "bash -c x y" and rows[1].zombie
    assert local.proc_start_time(os.getpid())


def test_maybe_flag_writeup(tmp_path):
    env = QueueEnv.create(tmp_path)
    exp = "2026-12-14_901_test"
    index = env.root / "experiments" / "INDEX.tsv"
    index.write_text(f"exp_id\tstatus\tnotes\n{exp}\trunning\tx\n2026-12-14_902_y\tplanned\ty\n")
    report = env.root / "experiments" / f"{exp}.md"
    report.write_text("# report\n")
    done = {"id": "a", "exp_id": exp, "status": "failed"}
    later = {"id": "b", "exp_id": exp, "status": "pending", "depends_on": ["c"]}
    other = {"id": "c", "exp_id": exp, "status": "running", "attempt_id": "z"}
    assert not local.maybe_flag_writeup(exp, [done, later, other], env.root)  # c still running
    other["status"] = "done"
    assert not local.maybe_flag_writeup(exp, [done, later, other], env.root)  # b still to run
    later["depends_on"] = ["a"]  # b will be skipped because a failed: doesn't count
    arms = env.root / "experiments" / ".arms"
    arms.mkdir()
    (arms / f"{exp}.{os.getpid()}").write_text("manual\n")  # a live run_logged.sh arm
    assert not local.maybe_flag_writeup(exp, [done, later, other], env.root)
    (arms / f"{exp}.{os.getpid()}").unlink()
    (arms / f"{exp}.999999").write_text("dead\n")
    assert local.maybe_flag_writeup(exp, [done, later, other], env.root)
    assert index.read_text().splitlines()[1] == f"{exp}\tneeds-writeup\tx"
    assert "## Auto run log" in report.read_text() and "needs-writeup" in report.read_text()
    assert not local.maybe_flag_writeup(exp, [done], env.root)  # only from running
    assert not local.maybe_flag_writeup("", [], env.root)


def test_start_refuses_unclaimed_and_live_root(tmp_path, monkeypatch):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    job = mkjob(tmp_path, "x", "true")
    job.pop("attempt_id")
    assert not ad.start(job, None).ok
    monkeypatch.setattr(local, "is_live_path", lambda p: True)
    assert "live root" in ad.start(mkjob(tmp_path, "y", "true"), None).reason


def test_job_cores_env():
    from expq.local import job_cores_env
    assert job_cores_env({"resource": "mac-cpu", "cores": 3}, None) == {"CORES": "3"}
    assert job_cores_env({"resource": "mac-cpu", "cores": 2.5}, {"cores": 2.5}) == {"CORES": "2"}
    assert job_cores_env({"resource": "mac-cpu", "cpu_claim": "mac-cpu (4 cheap-search processes, nice 5)"},
                         {"cores": 4}) == {"CORES": "4"}
    assert job_cores_env({"resource": "mac-cpu"}, {"cores": 2}) == {"CORES": "2"}  # planner's allocation
    assert job_cores_env({"resource": "mac-cpu", "cpu_claim": "mac-cpu (exp_queue.py)"}, None) == {}
    assert job_cores_env({"resource": "mac-cpu", "timing_sensitive": True, "cores": 4}, None) == {}
    assert job_cores_env({"resource": "mac-cpu", "exclusive": True, "cores": 2}, None) == {}
    assert job_cores_env({"resource": "local-light"}, {"cores": 0.5}) == {"CORES": "1"}
    assert job_cores_env({"resource": "kaggle-cpu", "cores": 2}, None) == {}


def test_stall_counts_output_files_not_just_the_log(tmp_path):
    """168-control was a false stall: games went to a file beside the log, the log stayed silent (exp 171)."""
    env = QueueEnv.create(tmp_path)
    ad = adapter(env, kill_grace_s=1.0)
    d = tmp_path / "run168"
    d.mkdir()
    writer = f"import time\nfor i in range(12):\n    open({str(d / 'games.jsonl')!r}, 'a').write('x\\n'); time.sleep(0.2)\n"
    beside = mkjob(tmp_path, "beside", [PY, "-c", writer], resource="local-light", stall_min=0.8 / 60,
                   log_path=str(d / "beside.log"))
    flagged = mkjob(tmp_path, "flagged", [PY, "-c", writer.replace(str(d), str(tmp_path / "o2")), "--out",
                                         str(tmp_path / "o2")], resource="local-light", stall_min=0.8 / 60)
    (tmp_path / "o2").mkdir()
    silent = mkjob(tmp_path, "silent", "sleep 30", resource="local-light", stall_min=0.8 / 60)
    for j in (beside, flagged, silent):
        apply(j, ad.start(j, None).runtime)
    out = {}
    for j in (beside, flagged, silent):
        run_to_exit(ad, j, timeout=10)
        out[j["id"]] = ad.collect(j)
    assert out["beside"].reason == "ok" and out["flagged"].reason == "ok"
    assert out["silent"].reason == "stalled"   # other jobs' logs in the shared logs dir don't count


def test_stall_counts_cpu_use_as_activity(tmp_path, monkeypatch):
    """16 Dec: 167-s0raw and 176-main were killed as stalled while working (progress went to files in a subfolder).
    A silent job that burns CPU is alive; a silent idle one still stalls; stall_cpu_cores 0 turns the check off.
    The jobs sleep and the process table says that they burn a core: Linux's ps counts CPU in whole seconds, and on a
    busy machine a real one took longer than this test's stall limit."""
    env = QueueEnv.create(tmp_path)
    ad = adapter(env, kill_grace_s=1.0)
    t_busy, table = time.time(), ad._table

    def burning():
        return [dataclasses.replace(r, cpu_s=time.time() - t_busy) if "busy" in r.command else r for r in table()]
    monkeypatch.setattr(ad, "_table", burning)
    working = mkjob(tmp_path, "working", [PY, "-c", "import time; time.sleep(3)  # busy"], resource="local-light", stall_min=1.2 / 60)
    off = mkjob(tmp_path, "off", [PY, "-c", "import time; time.sleep(30)  # busy"], resource="local-light", stall_min=1.2 / 60, stall_cpu_cores=0)
    idle = mkjob(tmp_path, "idle", "sleep 30", resource="local-light", stall_min=1.2 / 60)
    for j in (working, off, idle):
        apply(j, ad.start(j, None).runtime)
    out, t0 = {}, time.time()
    while len(out) < 3 and time.time() - t0 < 15:   # poll all three side by side
        for j in (working, off, idle):
            if j["id"] not in out and ad.poll(j).state != "running":
                out[j["id"]] = ad.collect(j)
        time.sleep(0.05)
    assert out["working"].reason == "ok"
    assert out["off"].reason == "stalled" and out["idle"].reason == "stalled"


def test_output_watch_paths():
    job = {"command": ["x", "--out", "organic/runs/a.jsonl", "--run=organic/runs/r"], "watch_paths": ["w"],
           "outputs": ["o"]}
    names = [p.name for p in local.output_watch_paths(job, Path("/root"))]
    assert names == ["w", "o", "a.jsonl", "r"]


def test_lock_row_scope_path_is_repo_relative(tmp_path):
    env = QueueEnv.create(tmp_path)
    ad = adapter(env)
    j = mkjob(tmp_path, "rel", "sleep 0.1", resource="mac-cpu", cores=1)
    assert ad.start(j, None).ok
    assert {r[0]: r[7] for r in env.lock_rows()}["queue-rel"] == "logs"
    run_to_exit(ad, j)
    ad.collect(j)

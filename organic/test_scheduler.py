"""Integration tests for the packing scheduler (exp 171 phase 2). Sleep-based stand-in jobs, stub push.sh, temp queues;
nothing reaches the live queue, Kaggle or Modal. Light on CPU: every job only sleeps."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq import kaggle as kg  # noqa: E402
from expq import legacy, local, locks, scheduler, store  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

HERE = Path(__file__).resolve().parent
STUBS = HERE / "expq" / "stubs"
EXP_QUEUE = HERE / "exp_queue.py"
LIVE = Path.home() / "Projects/mtg-rl"


def quiet_host():
    return local.HostSampler(pressure_fn=lambda: "normal", swapouts_fn=lambda: None,
                             thermal_fn=lambda: ("nominal", False), min_interval_s=0.0)


@pytest.fixture
def fk(tmp_path, monkeypatch):
    d = tmp_path / "fakek"
    d.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_DIR", str(d))
    monkeypatch.setenv("QUEUE_PUSH_SH", str(STUBS / "fake_push.sh"))
    return d


def make_sched(env: QueueEnv, legacy_ps: str = "", **kw) -> scheduler.Scheduler:
    ad = local.LocalAdapter(root=env.root, locks_path=env.locks, audit_lock=env.audit_lock, host_sampler=quiet_host(),
                            kill_grace_s=1.0)
    kad = kg.KaggleAdapter(root=env.root, push_script=str(STUBS / "fake_push.sh"), status_poll_s=0.0,
                           stale_grace_s=0.0)
    return scheduler.Scheduler(env.queue, env.locks, env.audit_lock, env.root, poll_s=0.05, local=ad, kaggle=kad,
                               legacy_ps_fn=lambda: legacy_ps, out=lambda m: None, **kw)


def mac(jid, secs, **kw):
    j = {"id": jid, "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu",
         "command": ["sleep", str(secs)], "wall_cap_h": 0.01, "cores": 2, "mem_gb": 2}
    j.update(kw)
    return j


def kjob(tmp_path, jid="k1", prefix="t-k", shards=2, **kw):
    j = {"id": jid, "exp_id": "x", "approved": True, "status": "pending", "resource": "kaggle-cpu", "wall_cap_h": 1.0,
         "kaggle": {"mode": "eval", "slug_prefix": prefix, "shards": shards, "total_pairs": 10 * shards, "hours": 0.5,
                    "seed": 1, "out_dir": str(tmp_path / "kout")}}
    j.update(kw)
    return j


def statuses(env):
    return {j["id"]: j.get("status", "pending") for j in env.jobs()}


def drive(s, cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        s.tick()
        if s._kaggle is not None:
            s._kaggle.wait_idle(5)
        if cond():
            return True
        time.sleep(0.05)
    return False


def pushes(fk):
    p = fk / "pushes.log"
    return p.read_text().splitlines() if p.exists() else []


def ps_line(pid, cmd):
    return f"{pid} 1 {pid} S 0:00.01 Mon Dec 14 10:00:00 2026 {cmd}\n"


# ---------------------------------------------------------------------------------------------------------------------
def test_mixed_jobs_pack_and_timing_job_runs_alone(tmp_path, fk):
    jobs = [mac("a", 1), mac("b", 1),
            {"id": "l", "exp_id": "x", "approved": True, "resource": "local-light", "command": ["sleep", "1"],
             "wall_cap_h": 0.01},
            {"id": "n", "exp_id": "x", "approved": True, "resource": "mac-npu", "command": ["sleep", "1"],
             "wall_cap_h": 0.01},
            {"id": "c", "exp_id": "x", "approved": True, "kind": "code", "resource": "agent", "wall_cap_h": 1},
            kjob(tmp_path),
            mac("t", 0.5, timing_sensitive=True, cores=None, mem_gb=None)]
    env = QueueEnv.create(tmp_path, jobs=jobs)
    s = make_sched(env)
    plan = s.tick()
    st = statuses(env)
    assert {k for k, v in st.items() if v == "running"} == {"a", "b", "l", "n", "k1"}, st
    assert st["t"] == "pending" and st["c"] == "pending"
    assert any(n.startswith("c: code job") for n in plan.notes)
    s._kaggle.wait_idle(5)
    seen_t_alone = False
    for i in range(400):
        s.tick()
        s._kaggle.wait_idle(5)
        for slug in ("t-k-0", "t-k-1"):
            if (fk / f"{slug}.status").exists() and i > 3:
                (fk / f"{slug}.status").write_text("complete\n")
        st = statuses(env)
        if st["t"] == "running":
            others = [k for k in ("a", "b", "l", "n") if st[k] == "running"]
            assert not others, f"timing job ran beside {others}"
            seen_t_alone = True
        if all(st[k] == "done" for k in ("a", "b", "l", "n", "t", "k1")):
            break
        time.sleep(0.05)
    st = statuses(env)
    assert seen_t_alone and all(st[k] == "done" for k in ("a", "b", "l", "n", "t", "k1")), st
    assert st["c"] == "pending"
    assert sorted(p.split()[0] for p in pushes(fk)) == ["t-k-0", "t-k-1"]
    # one LOCKS.tsv row per Mac job, all released
    rows = env.lock_rows()
    assert {r[2] for r in rows} == {"RELEASED"} and len(rows) == 3


def test_legacy_runner_detection_reserves_and_refuses(tmp_path):
    jobs = [mac("128-gen", 0.2), mac("128-train", 0.2, depends_on=["128-gen"]), mac("k162-a3", 0.2),
            mac("other", 0.2)]
    ids = [j["id"] for j in jobs]
    ps = (ps_line(501, "/usr/bin/python3 organic/hand_chain.py 128-gen 128-train 128-check")
          + ps_line(502, "/usr/bin/python3 organic/exp_queue.py --only k --run-unapproved")
          + ps_line(503, "/usr/bin/python3 organic/exp_queue.py --status")
          + ps_line(504, "python3 organic/exp_queue.py run --plan-only"))
    lr = legacy.detect(ids, [], ps_fn=lambda: ps)
    assert lr.reserved_ids == {"128-gen": 501, "128-train": 501} and lr.reserved_prefixes == {"k": 502}
    assert not lr.bare_pids
    env = QueueEnv.create(tmp_path, jobs=jobs)
    s = make_sched(env, legacy_ps=ps, no_wait=True)
    plan = s.tick()
    assert [x.job_id for x in plan.starts] == ["other"]
    assert any("reserved by legacy runner pid 501" in n for n in plan.notes)
    assert any("reserved by legacy runner pid 502" in n for n in plan.notes)
    # a bare legacy runner: the scheduler refuses to start at all
    env2 = QueueEnv.create(tmp_path / "b", jobs=[mac("x1", 0.1)])
    s2 = make_sched(env2, legacy_ps=ps_line(600, "/usr/bin/python3 organic/exp_queue.py"), no_wait=True)
    assert s2.run() == 3
    assert statuses(env2)["x1"] == "pending"


def test_ps_failure_fails_closed(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[mac("a", 0.2), mac("b", 0.2)])
    calls = {"n": 0}

    def ps():
        calls["n"] += 1
        if calls["n"] > 1:
            raise subprocess.TimeoutExpired("ps", 20)
        return ps_line(700, "/usr/bin/python3 organic/hand_chain.py b")
    s = make_sched(env)
    s.legacy_ps_fn = ps
    s.legacy = s.detect_legacy(env.jobs())
    assert s.legacy.reserved_ids == {"b": 700}
    plan = s.tick()                                  # ps fails: nothing starts, b stays reserved
    assert plan.starts == () and statuses(env) == {"a": "pending", "b": "pending"}
    assert s.legacy.ps_failed and s.legacy.reserved_ids == {"b": 700}
    s2 = make_sched(env)
    s2.legacy_ps_fn = lambda: (_ for _ in ()).throw(OSError("no ps"))
    assert s2.run() == 3                             # refuses to start blind


def test_legacy_attempt_ids_are_foreign_and_none_claims_ignored(tmp_path):
    job = {"id": "h", "status": "running", "attempt_id": store.new_attempt_id(legacy=True)}
    assert store.is_foreign(job)
    assert not store.is_foreign({"id": "h", "status": "running", "attempt_id": store.new_attempt_id()})
    assert not locks.has_cpu_claim("none (side job, Neural Engine)")
    assert not locks.has_cpu_claim("none")
    assert locks.has_cpu_claim("mac-cpu (exp_queue.py)")


def test_foreign_running_job_is_never_touched(tmp_path):
    jobs = [mac("f", 1, status="running", started_utc=store.utc_now(), cores=None, mem_gb=None, exclusive=True),
            mac("p", 0.2)]
    env = QueueEnv.create(tmp_path, jobs=jobs)
    s = make_sched(env, no_wait=True)
    assert s.run() == 0
    st = statuses(env)
    assert st == {"f": "running", "p": "pending"}       # whole Mac held by the exclusive foreign job
    assert "attempt_id" not in env.job("f")
    # a foreign job is sized from its spec (cpu_claim's 8 processes): an 8-core job doesn't fit beside it, 2 do
    jobs = [mac("g", 1, status="running", started_utc=store.utc_now(), cores=None, mem_gb=None,
                cpu_claim="mac-cpu (8 cheap-search processes)", match_procs=0),
            mac("big", 0.2, cores=4), mac("small", 0.2, cores=2)]
    env = QueueEnv.create(tmp_path / "b", jobs=jobs)
    plan = make_sched(env).tick()
    assert [x.job_id for x in plan.starts] == ["small"]
    assert "attempt_id" not in env.job("g")


def test_legacy_kaggle_adoption_by_slug(tmp_path, fk):
    job = kjob(tmp_path, jid="158-L", prefix="mtg-158", shards=4, status="running", started_utc=store.utc_now(),
               approved=False)
    env = QueueEnv.create(tmp_path, jobs=[job])
    for i, stt in enumerate(["complete", "complete", "running", "running"]):
        (fk / f"mtg-158-{i}.status").write_text(stt + "\n")
    # refused while the old Kaggle runner lives
    s = make_sched(env, legacy_ps=ps_line(13476, "/usr/bin/python3 organic/exp_queue.py --only 158- --run-unapproved"),
                   run_unapproved=True)
    errs = s.adopt_legacy_kaggle(["158-L"])
    assert errs and "reserved by legacy runner pid 13476" in errs[0]
    assert "attempt_id" not in env.job("158-L")
    s = make_sched(env, run_unapproved=True)
    assert s.adopt_legacy_kaggle(["158-L"]) == []
    assert env.job("158-L")["attempt_id"]
    assert drive(s, lambda: len((fk / "outputs.log").read_text().split()) == 2 if (fk / "outputs.log").exists()
                 else False)
    for i in (2, 3):
        (fk / f"mtg-158-{i}.status").write_text("complete\n")
    assert drive(s, lambda: statuses(env)["158-L"] == "done")
    assert pushes(fk) == []                       # never re-pushed
    assert sorted((fk / "outputs.log").read_text().split()) == [f"mtg-158-{i}" for i in range(4)]


# ---------------------------------------------------------------------------------------------------------------------
# Subprocess tests: the real CLI, kill -9, drain, stop --leave-running
# ---------------------------------------------------------------------------------------------------------------------
SPAWNED: list = []


@pytest.fixture(autouse=True)
def _kill_leftover_schedulers():
    """Never leave a scheduler this test started running after a failure (only ours: by Popen handle)."""
    yield
    while SPAWNED:
        p = SPAWNED.pop()
        if p.poll() is None:
            os.kill(p.pid, signal.SIGKILL)
            p.wait()


def spawn(env, *args, fk=None):
    e = dict(os.environ, QUEUE_TEST="1", QUEUE_PUSH_SH=str(STUBS / "fake_push.sh"),
             QUEUE_TEST_KAGGLE_STATUS_POLL_S="0", QUEUE_TEST_KAGGLE_STALE_GRACE_S="0", QUEUE_TEST_HOST="quiet")
    if fk is not None:
        e["FAKE_KAGGLE_DIR"] = str(fk)
    log = (env.root / "sched.log").open("a")
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, str(EXP_QUEUE), "run", *env.argv("--poll-s", "0.1"),
                          *args], stdout=log, stderr=subprocess.STDOUT, env=e, start_new_session=True)
    SPAWNED.append(p)
    return p


def wait_for(cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def test_kill9_then_restart_adopts_and_finishes_once(tmp_path, fk):
    env = QueueEnv.create(tmp_path, jobs=[mac("m", 3), kjob(tmp_path, shards=2)])
    p = spawn(env, fk=fk)
    try:
        assert wait_for(lambda: statuses(env)["m"] == "running" and env.job("m").get("pid")
                        and len(pushes(fk)) == 2
                        and {e["state"] for e in env.job("k1").get("shards_state", {}).values()} == {"running"})
    finally:
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
    pid = env.job("m")["pid"]
    os.kill(pid, 0)                                # the job outlived its scheduler
    p2 = spawn(env, "--until-empty", fk=fk)
    try:
        assert wait_for(lambda: "k1: adopted" in (env.root / "sched.log").read_text())
        time.sleep(1.0)
        assert len(pushes(fk)) == 2                # adopted kernels are polled, never pushed again
        for i in (0, 1):
            (fk / f"t-k-{i}.status").write_text("complete\n")
        assert p2.wait(timeout=30) == 0, (env.root / "sched.log").read_text()
    finally:
        if p2.poll() is None:
            os.kill(p2.pid, signal.SIGKILL)
    st = statuses(env)
    assert st == {"m": "done", "k1": "done"}, (env.root / "sched.log").read_text()
    log = (tmp_path / "organic/runs/queue/m.log").read_text()
    assert log.count("queue.py start m") == 1
    assert sorted(x.split()[0] for x in pushes(fk)) == ["t-k-0", "t-k-1"]     # no double push
    assert "adopted" in (env.root / "sched.log").read_text()


def test_drain_and_stop_leave_running(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[mac("d1", 1.5), mac("d2", 0.2, depends_on=["d1"])])
    p = spawn(env)
    assert wait_for(lambda: statuses(env)["d1"] == "running")
    assert q.main(["drain", "--queue", str(env.queue)]) == 0
    assert p.wait(timeout=30) == 0
    assert statuses(env) == {"d1": "done", "d2": "pending"}          # drained: nothing new started

    env2 = QueueEnv.create(tmp_path / "s", jobs=[mac("s1", 3)])
    p = spawn(env2)
    assert wait_for(lambda: statuses(env2)["s1"] == "running" and env2.job("s1").get("pid"))
    assert q.main(["stop", "--leave-running", "--queue", str(env2.queue)]) == 0
    assert p.wait(timeout=15) == 0
    j = env2.job("s1")
    assert j["status"] == "running"
    os.kill(j["pid"], 0)                                              # still running
    p = spawn(env2, "--until-empty")
    assert p.wait(timeout=30) == 0
    assert statuses(env2) == {"s1": "done"}
    assert (tmp_path / "s/organic/runs/queue/s1.log").read_text().count("queue.py start s1") == 1


# ---------------------------------------------------------------------------------------------------------------------
# Compatibility both ways
# ---------------------------------------------------------------------------------------------------------------------
# The last single-file runner: the parent of d23ac22157 (exp 171), which moved the code into organic/expq/. Since then
# organic/exp_queue.py on main is only a front for the package and cannot run on its own, so the old runner is pinned
# here. It is standard library only, so one file is the whole program.
OLD_RUNNER_REV = "d23ac22157^"


def _old_runner(tmp_path) -> Path:
    d = tmp_path / "oldcode" / "organic"
    d.mkdir(parents=True)
    src = subprocess.run(["git", "-C", str(HERE.parent), "show", f"{OLD_RUNNER_REV}:organic/exp_queue.py"],
                         capture_output=True, text=True, check=True).stdout
    assert "from expq" not in src and "import expq" not in src     # really the self-contained pre-split runner
    (d / "exp_queue.py").write_text(src)
    return d / "exp_queue.py"


def test_old_runner_reads_and_saves_a_file_the_new_scheduler_wrote(tmp_path, fk):
    env = QueueEnv.create(tmp_path, jobs=[mac("a", 0.2), kjob(tmp_path, shards=1), mac("z", 0.1, approved=False)])
    s = make_sched(env)
    assert drive(s, lambda: statuses(env)["a"] == "done" and statuses(env)["k1"] == "running")
    (fk / "t-k.status").write_text("complete\n")
    assert drive(s, lambda: statuses(env)["k1"] == "done")
    old = _old_runner(tmp_path)
    e = dict(os.environ, QUEUE_TEST="1")
    for args in (["--status"], ["--dry-run"], ["--dry-run", "--run-unapproved"]):
        r = subprocess.run([sys.executable, str(old), "--queue", str(env.queue), "--locks-file", str(env.locks), *args],
                           capture_output=True, text=True, env=e)
        assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, str(old), "--queue", str(env.queue), "--locks-file", str(env.locks),
                        "--dry-run", "--run-unapproved"], capture_output=True, text=True, env=e)
    assert "DRY-RUN next job: z" in r.stdout
    # the old save_job writes one job under the lock; the new code still reads the file and keeps runtime fields
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import exp_queue as o; from pathlib import Path; "
            "p = Path(sys.argv[2]); d = o.load_queue(p); j = [x for x in d['jobs'] if x['id']=='z'][0]; "
            "j['status'] = 'done'; o.save_job(p, j)")
    subprocess.run([sys.executable, "-c", code, str(old.parent), str(env.queue)], check=True, env=e)
    st = statuses(env)
    assert st == {"a": "done", "k1": "done", "z": "done"}
    assert env.job("k1")["shards_state"]


@pytest.mark.skipif(not (LIVE / "experiments" / "QUEUE.json").exists(), reason="no live checkout on this machine")
def test_new_code_on_a_copy_of_the_live_queue(tmp_path, capsys):
    """Read-only copies of the live QUEUE.json / LOCKS.tsv: --status, --dry-run, and a plan-only tick that leaves
    foreign running jobs (no attempt id) untouched and counted busy."""
    import shutil
    qd = tmp_path / "experiments"
    qd.mkdir()
    shutil.copy(LIVE / "experiments" / "QUEUE.json", qd / "QUEUE.json")
    shutil.copy(LIVE / "experiments" / "LOCKS.tsv", qd / "LOCKS.tsv")
    before = (qd / "QUEUE.json").read_bytes()
    base = ["--queue", str(qd / "QUEUE.json"), "--locks-file", str(qd / "LOCKS.tsv")]
    assert q.main(base + ["--status"]) == 0
    assert q.main(base + ["--dry-run"]) == 0
    capsys.readouterr()
    assert q.main(["run", *base, "--audit-lock", str(qd / ".audit.lock"), "--root", str(tmp_path), "--plan-only",
                   "--once"]) == 0
    out = capsys.readouterr().out
    running_foreign = [j["id"] for j in json.loads(before)["jobs"] if store.is_foreign(j)]
    for jid in running_foreign:
        assert f"foreign (untouched, counted busy): {jid}" in out
    assert (qd / "QUEUE.json").read_bytes() == before            # plan-only wrote nothing
    assert not (qd / ".queue-runner.pid").exists()


def test_capacity_overrides_from_queue_defaults():
    from expq.scheduler import Scheduler  # noqa: F401
    import expq.scheduler as sch
    from expq.interfaces import Capacities

    class S:
        caps = Capacities()
    s = S()
    sch.Scheduler.apply_capacity_overrides(s, {"defaults": {"capacities": {"mac_cores": 8, "mac_mem_gb": 11, "bogus": 1}}})
    assert s.caps.mac_cores == 8 and s.caps.mac_mem_gb == 11 and s.caps.match_procs == 4
    sch.Scheduler.apply_capacity_overrides(s, {"defaults": {}})
    assert s.caps.mac_cores == 10


def test_events_on_failure_and_needs_writeup(tmp_path):
    """A failed job and an experiment reaching needs-writeup each append a line to experiments/queue_events.jsonl
    and run defaults.notify_cmd with the event in $QUEUE_EVENT (coordinator ask, 2026-12-14)."""
    hook_out = tmp_path / "hook.txt"
    env = QueueEnv.create(tmp_path, jobs=[mac("bad", 0, command=["false"]), mac("good", 0.1, exp_id="y")],
                          defaults={"notify_cmd": ["sh", "-c", f'echo "$QUEUE_EVENT" >> {hook_out}']})
    (env.root / "experiments" / "INDEX.tsv").write_text("exp_id\tstatus\nx\trunning\ny\trunning\n")
    (env.root / "organic" / "runs" / "queue-v2").mkdir(parents=True, exist_ok=True)
    s = make_sched(env)
    drive(s, lambda: all(j["status"] in ("done", "failed") for j in store.load_queue(env.queue)["jobs"]))
    evs = [json.loads(x) for x in (env.root / "experiments" / "queue_events.jsonl").read_text().splitlines()]
    kinds = {(e["event"], e["job"]) for e in evs}
    assert ("job-failed", "bad") in kinds
    assert ("needs-writeup", "good") in kinds and ("needs-writeup", "bad") in kinds
    t0 = time.time()
    while time.time() - t0 < 5 and (not hook_out.exists() or len(hook_out.read_text().splitlines()) < len(evs)):
        time.sleep(0.05)
    assert len(hook_out.read_text().splitlines()) == len(evs)


def test_kill_subcommand_stops_one_job(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[mac("victim", 30, wall_cap_h=1, cores=1), mac("other", 1.5, cores=1)])
    s = make_sched(env)
    drive(s, lambda: {j["id"]: j["status"] for j in store.load_queue(env.queue)["jobs"]}.get("victim") == "running")
    assert store.kill_job(env.queue, "victim", "leak") == "Kill requested"
    assert store.kill_job(env.queue, "nope") == "Unknown job"
    drive(s, lambda: all(j["status"] in ("done", "failed") for j in store.load_queue(env.queue)["jobs"]))
    jobs = {j["id"]: j for j in store.load_queue(env.queue)["jobs"]}
    assert (jobs["victim"]["status"], jobs["victim"]["fail_reason"], jobs["victim"]["exit_code"]) == ("failed", "killed", 137)
    assert jobs["other"]["status"] == "done"
    assert store.kill_job(env.queue, "victim") == "Not running"
    assert store.reset_job(env.queue, "victim") == "Reset"
    assert "kill_requested" not in {j["id"]: j for j in store.load_queue(env.queue)["jobs"]}["victim"]


def test_kill_requeue_keeps_its_place(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[mac("first", 30, wall_cap_h=1, cores=None),
                                          mac("later", 30, wall_cap_h=1, cores=None)])
    s = make_sched(env)
    jobs = lambda: {j["id"]: j for j in store.load_queue(env.queue)["jobs"]}
    drive(s, lambda: jobs()["first"]["status"] == "running")
    att = jobs()["first"]["attempt_id"]
    assert store.kill_job(env.queue, "first", "new settings", requeue=True) == "Kill requested"
    drive(s, lambda: jobs()["first"]["status"] == "running" and jobs()["first"]["attempt_id"] != att)
    assert jobs()["later"]["status"] == "pending"   # the whole-Mac job behind it never slipped in
    assert "kill_requested" not in jobs()["first"]
    store.kill_job(env.queue, "first")


def test_memguard_second_kill_holds_the_job_and_skips_nothing(tmp_path):
    """16 Dec: 181-profile was killed for memory, requeued, and its new run grew to 41.8 GB. First memory kill: requeue
    (memguard_kills survives the reset); second: held for a new approval. 25 Dec: a kill of 334-score skipped the job behind it."""
    env = QueueEnv.create(tmp_path, jobs=[mac("hog", 30, wall_cap_h=1, cores=1), mac("behind", 30, wall_cap_h=1, cores=1, depends_on=["hog"])])
    s = make_sched(env)
    jobs = lambda: {j["id"]: j for j in store.load_queue(env.queue)["jobs"]}
    drive(s, lambda: jobs()["hog"]["status"] == "running")
    att = jobs()["hog"]["attempt_id"]
    s._memguard_kill("hog", "memguard: test 1")
    seen = set()
    drive(s, lambda: seen.add(jobs()["behind"]["status"]) or (jobs()["hog"]["status"] == "running" and jobs()["hog"]["attempt_id"] != att))
    assert jobs()["hog"]["memguard_kills"] == 1 and jobs()["hog"]["approved"]
    s._memguard_kill("hog", "memguard: test 2")
    drive(s, lambda: seen.add(jobs()["behind"]["status"]) or jobs()["hog"]["status"] == "pending")
    hog = jobs()["hog"]
    assert hog["status"] == "pending" and hog["memguard_kills"] == 2 and not hog["approved"] and "2 times" in hog["needs_approval"][0]
    assert "kill_requested" not in hog and seen == {"pending"}


def test_scheduler_records_observed_peaks(tmp_path):
    """17 Dec: three under-booked Mac jobs were killed in one night. The scheduler writes a running job's measured
    footprint to observed_peak_gb (rises of 0.25 GB or more only) and logs once when it goes over its mem_gb."""
    from expq import hostmem
    env = QueueEnv.create(tmp_path, jobs=[mac("hog", 30, wall_cap_h=1, cores=1, mem_gb=3)])
    s = make_sched(env)
    jobs = lambda: {j["id"]: j for j in store.load_queue(env.queue)["jobs"]}
    drive(s, lambda: jobs()["hog"]["status"] == "running")
    s.memguard.cfg = hostmem.replace(s.memguard.cfg, enabled=True)
    said = []
    s.out = said.append

    def at(*gbs):
        procs = tuple(hostmem.Proc(100 + i, 1, 100, 501, gb, "python x.py", registered=True, job_id="hog")
                      for i, gb in enumerate(gbs))
        s.memguard.snapshot = hostmem.Snapshot(t=0, ram_gb=16, pressure="normal", swap_used_gb=0, disk_free_gb=100,
                                               disk_free_frac=0.5, procs=procs)
        s._record_peaks(store.load_queue(env.queue)["jobs"])
    at(1.5, 1.0)
    assert jobs()["hog"]["observed_peak_gb"] == 2.5 and not said
    at(2.6)
    assert jobs()["hog"]["observed_peak_gb"] == 2.5           # below the 0.25 GB step
    at(2.0, 1.9)
    assert jobs()["hog"]["observed_peak_gb"] == 3.9 and len(said) == 1 and "over its mem_gb 3" in said[0]
    at(4.5)
    assert jobs()["hog"]["observed_peak_gb"] == 4.5 and len(said) == 1   # logged once
    store.kill_job(env.queue, "hog")
    drive(s, lambda: jobs()["hog"]["status"] == "failed")
    assert store.reset_job(env.queue, "hog") == "Reset" and jobs()["hog"]["observed_peak_gb"] == 4.5


@pytest.mark.parametrize("own", [None, "/elsewhere"])
def test_jobs_keep_gos_build_cache_in_the_project(tmp_path, monkeypatch, own):
    monkeypatch.delenv("GOCACHE", raising=False)
    env = QueueEnv.create(tmp_path, jobs=[mac("a", 0, command=["bash", "-c", "echo $GOCACHE > said.txt"], **({"env": {"GOCACHE": own}} if own else {}))])
    drive(make_sched(env), lambda: statuses(env)["a"] in ("done", "failed"))
    assert (env.root / "said.txt").read_text().strip() == (own or str(env.root / "queue-src/.go-build"))


def test_a_starting_job_gets_its_files_out_of_the_clean_ups_bin(tmp_path):
    from expq import sweep
    env = QueueEnv.create(tmp_path, jobs=[mac("a", 0, command=["cat", "organic/liborganic-201.dylib"])])
    held = env.root / sweep.OWN / "bin/20261225T000000-0"
    (held / "files/organic").mkdir(parents=True)
    (held / "files/organic/liborganic-201.dylib").write_text("x")
    (held / "item.json").write_text(json.dumps({"kind": "dylib", "exp_id": "", "path": "organic/liborganic-201.dylib", "paths": ["organic/liborganic-201.dylib"]}))
    s = make_sched(env)
    drive(s, lambda: statuses(env)["a"] in ("done", "failed"))
    assert statuses(env)["a"] == "done" and not held.exists()


@pytest.mark.parametrize("age_s,starts", [(3600, True), (30, False)])
def test_battlesphere_blocks_whole_mac_jobs_only_while_a_game_is_live(tmp_path, age_s, starts):
    from expq import hostmem
    from expq import planner as P
    from expq.interfaces import HostState, JobView
    env = QueueEnv.create(tmp_path, jobs=[])
    s = make_sched(env)
    now = time.time()
    server = (f"{s.root}/play/bin/playaline -root {s.root} -addr 127.0.0.1:8081 -dir {s.root}/play/data-aline")
    events = s.root / "play" / "data-aline" / "g1" / "1.events"
    events.parent.mkdir(parents=True)
    events.write_text("x")
    os.utime(events, (now - age_s, now - age_s))

    def job(jid, **spec):
        return JobView(id=jid, order=0, spec=dict(spec, id=jid, approved=True), runtime={}, blocked=())
    s.memguard = hostmem.MemGuard(root=s.root, cfg=hostmem.GuardConfig(), ram_gb=16.0, swap_fn=lambda: (1.0, 0.1), pressure_fn=lambda: "normal",
                            swapouts_fn=lambda: None, disk_fn=lambda _p: (100.0, 0.5),
                            procs_fn=lambda *_: [hostmem.Proc(77, 1, 77, 501, 2.4, server)])
    s.memguard.sample({}, force=True)
    state = s.build_state([], now)
    assert [a.mem_gb for a in state.foreign] == [2.4]
    for spec in ({"timing_sensitive": True}, {"exclusive": True}, {"cores": 10}):
        jobs = (job("whole", resource="mac-cpu", **spec),)
        plan = P.plan(hostmem.replace(state, jobs=jobs, host=HostState()), now)
        assert [x.job_id for x in plan.starts] == (["whole"] if starts else []), spec
    # its memory still counts against what packed jobs may book
    big = (job("big", resource="mac-cpu", cores=2, mem_gb=state.capacities.mac_mem_gb - 1),)
    assert P.plan(hostmem.replace(state, jobs=big, host=HostState()), now).starts == ()
    # ... and against a timing job that says what it needs
    for need, ok in ((10.0, starts), (12.0, False)):
        jobs = (job("timed", resource="mac-cpu", timing_sensitive=True, mem_gb=need),)
        plan = P.plan(hostmem.replace(state, jobs=jobs, host=HostState()), now)
        assert [x.job_id for x in plan.starts] == (["timed"] if ok else []), need

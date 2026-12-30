"""exp 171 cutover tooling: dry runs write nothing; --apply writes under the lock; locks row add/release."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expq import cutover  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402


def _env(tmp_path):
    jobs = [
        {"id": "159-bench4", "status": "pending", "resource": "mac-cpu", "exclusive": True, "command": ["x"]},
        {"id": "eq", "status": "pending", "resource": "mac-cpu", "command": ["gate_v2.sh", "--equal-time"]},
        {"id": "m", "status": "pending", "resource": "mac-cpu", "exclusive": True,
         "cpu_claim": "mac-cpu (4 cheap-search processes, nice 5)", "command": ["x"]},
        {"id": "g", "status": "pending", "resource": "mac-gpu", "command": ["x"]},
        {"id": "r", "status": "running", "resource": "mac-cpu", "command": ["x"]},
        {"id": "k1", "status": "pending", "resource": "kaggle-cpu", "approved": False, "description": "OK 2026-12-14"},
        {"id": "k2", "status": "pending", "resource": "kaggle-cpu", "approved": False, "description": "no record"},
    ]
    env = QueueEnv.create(tmp_path, jobs=jobs)
    return env, ["--queue", str(env.queue), "--locks-file", str(env.locks), "--audit-lock", str(env.audit_lock),
                 "--root", str(env.root)]


def test_annotate_dry_run_then_apply(tmp_path, capsys):
    env, args = _env(tmp_path)
    before = env.queue.read_bytes()
    assert cutover.main(["annotate", *args]) == 0
    assert env.queue.read_bytes() == before
    assert not env.queue.with_name("QUEUE.json.lock").exists()
    assert cutover.main(["annotate", "--apply", *args]) == 0
    j = {x["id"]: x for x in env.jobs()}
    assert j["159-bench4"]["timing_sensitive"] is True and j["eq"]["timing_sensitive"] is True
    assert (j["m"]["timing_sensitive"], j["m"]["exclusive"], j["m"]["cores"], j["m"]["match_procs"], j["m"]["mem_gb"]) \
        == (False, False, 4, 4, 12.0)
    assert j["g"]["cores"] == 1
    assert "timing_sensitive" not in j["r"]                      # running jobs untouched
    assert j["k1"]["approved"] is True and j["k2"]["approved"] is False


def test_snapshot_and_cutover_lock(tmp_path):
    env, args = _env(tmp_path)
    assert cutover.main(["snapshot", *args]) == 0
    assert not (env.root / "organic").exists()
    assert cutover.main(["snapshot", "--apply", *args]) == 0
    snaps = list((env.root / "organic/runs/171-queue-v2/cutover").iterdir())
    assert len(snaps) == 1 and (snaps[0] / "QUEUE.json").read_bytes() == env.queue.read_bytes()
    assert cutover.main(["lock", *args]) == 0 and env.lock_rows() == []
    assert cutover.main(["lock", "--apply", *args]) == 0
    assert [(r[0], r[2]) for r in env.lock_rows()] == [("queue-v2-cutover", "ACTIVE")]
    assert cutover.main(["unlock", "--apply", *args]) == 0
    assert [(r[0], r[2]) for r in env.lock_rows()] == [("queue-v2-cutover", "RELEASED")]


def _dead_env(tmp_path, monkeypatch, ps_text=""):
    exp = "2026-12-14_161_x"
    jobs = [{"id": "161-main", "exp_id": exp, "stage": "main", "status": "running", "resource": "mac-cpu",
             "exclusive": True, "track": "queue-161", "log_path": "organic/runs/161/queue_main.log",
             "started_utc": "2026-12-14T16:29:09Z", "command": ["x"]},
            {"id": "161-after", "exp_id": exp, "status": "pending", "depends_on": ["161-main"], "command": ["x"]},
            {"id": "ours", "exp_id": "y", "status": "running", "attempt_id": "abc", "command": ["x"]}]
    row = ["queue-161", "queue", "ACTIVE", exp, "-", "2026-12-14T16:29:09Z", "2026-12-14T16:29:09Z",
           "organic/runs/161/", "mac-cpu (4 procs)", "-"]
    row158 = ["queue-158", "queue", "ACTIVE", "158", "-", "2026-12-14T18:52:01Z", "2026-12-14T18:52:01Z",
              "organic/runs/158/", "none", "-"]
    env = QueueEnv.create(tmp_path, jobs=jobs, locks_rows=[row, row158])
    (env.root / "experiments" / "INDEX.tsv").write_text(f"exp_id\tstatus\n{exp}\trunning\n")
    arms = env.root / "experiments" / ".arms"
    arms.mkdir(parents=True, exist_ok=True)
    (arms / f"{exp}.999999").write_text("x")           # dead pid
    ps = tmp_path / "ps.txt"
    ps.write_text(ps_text)
    monkeypatch.setenv("QUEUE_TEST_PS", str(ps))
    return env, exp, ["--queue", str(env.queue), "--locks-file", str(env.locks), "--audit-lock",
                      str(env.audit_lock), "--root", str(env.root)]


PS = "  {pid}     1   {pid} S    0:01.00 Mon Dec 14 16:29:09 2026     {cmd}\n"


def test_resolve_dead_done_cascades_releases_and_flags(tmp_path, monkeypatch):
    env, exp, args = _dead_env(tmp_path, monkeypatch)
    before = env.queue.read_bytes()
    assert cutover.main(["resolve-dead", "161-main", "--reason", "runner died at 975/1000; result valid",
                         "--status", "done", *args]) == 0
    assert env.queue.read_bytes() == before                         # dry run
    assert cutover.main(["resolve-dead", "161-main", "--reason", "runner died at 975/1000; result valid",
                         "--status", "done", "--apply", *args]) == 0
    j = env.job("161-main")
    assert j["status"] == "done" and j["finished_utc"] and "975/1000" in j["fail_reason"]
    assert "gate_result" not in j
    assert env.job("161-after")["status"] == "pending"            # done dependency: dependants may run
    st = {r[0]: r[2] for r in env.lock_rows()}
    assert st == {"queue-161": "RELEASED", "queue-158": "ACTIVE"}
    assert not list((env.root / "experiments" / ".arms").iterdir())
    # 161-after still pending: not flagged yet
    assert "running" in (env.root / "experiments" / "INDEX.tsv").read_text()
    # refuses ours and non-running jobs
    assert cutover.main(["resolve-dead", "ours", "--reason", "r", "--apply", *args]) == 2
    assert cutover.main(["resolve-dead", "161-main", "--reason", "r", "--apply", *args]) == 2


def test_resolve_dead_failed_flags_writeup_and_refuses_live(tmp_path, monkeypatch):
    env, exp, args = _dead_env(tmp_path, monkeypatch,
                               PS.format(pid=4242, cmd="bash experiments/run_logged.sh 2026-12-14_161_x main -- x"))
    assert cutover.main(["resolve-dead", "161-main", "--reason", "died", "--apply", *args]) == 3
    assert env.job("161-main")["status"] == "running"
    (tmp_path / "ps.txt").write_text("")
    assert cutover.main(["resolve-dead", "161-main", "--reason", "died", "--apply", *args]) == 0
    assert env.job("161-main")["status"] == "failed"
    assert env.job("161-after")["status"] == "skipped"
    assert "needs-writeup" in (env.root / "experiments" / "INDEX.tsv").read_text()


def test_release_lock(tmp_path, monkeypatch):
    env, exp, args = _dead_env(tmp_path, monkeypatch, PS.format(pid=4243, cmd="python3 x.py organic/runs/158/out"))
    assert cutover.main(["release-lock", "queue-158", "--apply", *args]) == 3
    (tmp_path / "ps.txt").write_text("")
    assert cutover.main(["release-lock", "queue-158", *args]) == 0
    assert {r[0]: r[2] for r in env.lock_rows()}["queue-158"] == "ACTIVE"
    assert cutover.main(["release-lock", "queue-158", "--apply", *args]) == 0
    assert {r[0]: r[2] for r in env.lock_rows()} == {"queue-161": "ACTIVE", "queue-158": "RELEASED"}


def test_timing_words():
    t = lambda **k: cutover.is_timing_job(dict(id="x", command=["x"], **k))[0]  # noqa: E731
    assert t(cpu_claim="mac-cpu (timed benchmark, 1 core; needs a quiet Mac)")
    assert t(cpu_claim="exclusive diagnostic CPU sample")
    assert t(description="needs a quiet Mac")
    assert not t(description="a6 vs a5 raw, plain + luck-corrected scores. Not timing-sensitive.")
    assert not t(cpu_claim="mac-cpu (4 cheap-search processes, nice 5)")


def test_rollback_spec_restores_annotation_and_releases_ended_rows(tmp_path):
    env, args = _env(tmp_path)
    snap = tmp_path / "snap"
    assert cutover.main(["snapshot", "--apply", *args]) == 0
    snap = next((env.root / "organic/runs/171-queue-v2/cutover").iterdir())
    before = {j["id"]: j for j in env.jobs()}
    assert cutover.main(["annotate", "--apply", *args]) == 0
    from expq import store
    # a job the scheduler ran and finished, whose row is still ACTIVE, and one still running
    store.mutate_queue(env.queue, lambda d: [j.update(status="done", attempt_id="a1", lock_track="queue-m",
                                                      lock_started_utc="T1") for j in d["jobs"] if j["id"] == "m"])
    store.mutate_queue(env.queue, lambda d: [j.update(attempt_id="a2", lock_track="queue-r", lock_started_utc="T2")
                                             for j in d["jobs"] if j["id"] == "r"])
    lk = env.locks.read_text()
    env.locks.write_text(lk + "queue-m\tq\tACTIVE\tx\t-\tT1\tT1\t-\tmac-cpu 4/10 (exp_queue)\t-\n"
                         "queue-r\tq\tACTIVE\tx\t-\tT2\tT2\t-\tmac-cpu 2/10 (exp_queue)\t-\n")
    assert cutover.main(["rollback-spec", str(snap), "--apply", *args]) == 0
    after = {j["id"]: j for j in env.jobs()}
    for jid in ("159-bench4", "eq", "m", "g", "k1"):
        for f in cutover.ANNOTATED_FIELDS:
            assert after[jid].get(f, "-") == before[jid].get(f, "-"), (jid, f)
    st = {r[0]: r[2] for r in env.lock_rows()}
    assert st["queue-m"] == "RELEASED" and st["queue-r"] == "ACTIVE"

"""Experiment administration on isolated queue and registry copies."""
import importlib.util
from pathlib import Path

from expq.archive import archive_jobs, restore_job
from expq.reporting import write_evidence_report, mark_running
from expq.store import add_job, archived_jobs, load_history, load_queue, reset_job
from expq.testing import QueueEnv


def job(jid, exp, status="done", **kwargs):
    return dict(id=jid, exp_id=exp, status=status, finished_utc="2020-01-02T00:00:00Z", **kwargs)


def registry(env, rows):
    path = env.root / "experiments"
    (path / "INDEX.tsv").write_text("exp_id\tstatus\treport_file\tpredicted\tobserved\n" + "".join(
        f"{exp}\t{status}\t{exp}.md\t+0.02\t\n" for exp, status in rows))
    for exp, _ in rows:
        (path / f"{exp}.md").write_text("# Experiment\n\n## Verdict\nPending review.\n")


def test_archive_restores_history_and_dependencies(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("old", "closed"), job("ancestor", "closed"),
        job("required", "closed-dep"), job("pending", "open", "pending", depends_on=["required"]),
        job("child", "closed", depends_on=["ancestor"]), job("open-done", "open")])
    registry(env, [("closed", "keep"), ("closed-dep", "diagnostic"), ("open", "running")])
    before = env.jobs()
    assert "Would archive 3 jobs" in archive_jobs(env.queue, env.root)
    assert env.jobs() == before and not archived_jobs(env.queue)
    assert "Archived 3 jobs" in archive_jobs(env.queue, env.root, apply=True)
    assert [j["id"] for j in env.jobs()] == ["required", "pending", "open-done"]
    assert {j["id"]: j for j in load_history(env.queue)["jobs"]} == {j["id"]: j for j in before}
    assert restore_job(env.queue, "child") == 2
    assert {j["id"] for j in env.jobs()} >= {"child", "ancestor"}
    assert reset_job(env.queue, "old") == "Reset"
    assert env.job("old")["status"] == "pending"
    assert next(j for j in load_history(env.queue)["jobs"] if j["id"] == "old")["status"] == "pending"


def test_add_can_reference_archived_job(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("old", "closed")])
    registry(env, [("closed", "keep")])
    archive_jobs(env.queue, env.root, apply=True)
    add_job(env.queue, {"id": "new", "exp_id": "next", "depends_on": ["old"]})
    assert [j["id"] for j in env.jobs()] == ["old", "new"]


def test_result_writeup_is_idempotent_and_preserves_verdict(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[job("match", "e", cpu_s=3600, wall_s=1800, cores=2,
        gate_result={"passed": True, "observed": .55, "op": ">", "threshold": .5,
                     "details": {"pairs": 200, "score": .55, "ci95": .04}})])
    registry(env, [("e", "needs-writeup")])
    report = env.root / "experiments/e.md"
    assert write_evidence_report("e", env.queue, env.root)
    assert "pairs=200 score=0.55 ci95=0.04" in report.read_text()
    assert "CPU h=1.000" in report.read_text() and "Pending review." in report.read_text()
    assert not write_evidence_report("e", env.queue, env.root)
    mark_running("e", env.root)
    assert "e\trunning\t" in (env.root / "experiments/INDEX.tsv").read_text()
    assert not write_evidence_report("e", env.queue, env.root)


def test_queue_status_does_not_replace_verdict_or_mistake_remote_job_for_orphan():
    path = Path(__file__).resolve().parents[1] / "experiments/audit.py"
    spec = importlib.util.spec_from_file_location("experiment_audit", path)
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    assert audit.queue_status("planned", [{"status": "running", "resource": "kaggle-cpu"}]) == "running"
    assert audit.queue_status("planned", [{"status": "pending"}]) == "queued"
    assert audit.queue_status("running", [{"status": "done"}]) == "needs-writeup"
    assert audit.queue_status("running", [{"status": "done"}], live_process=True) == "running"
    assert audit.queue_status("keep", [{"status": "pending"}]) == "keep"


def test_old_locks_move_to_the_archive(tmp_path):
    from expq.locks import read_locks, rotate_locks
    locks, guard = tmp_path / "LOCKS.tsv", tmp_path / ".audit.lock"
    head = "track\towner\tstatus\tactive_exp\tqueued_exps\tstarted_utc\tupdated_utc\tscope_paths\tcpu_claim\tnotes\n"
    old, new = "2026-12-01T00:00:00Z", "2099-01-01T00:00:00Z"
    rows = [f"{t}\tq\t{s}\tx\t-\t{old}\t{u}\t-\tnone\tn\n" for t, s, u in
            (("gone", "RELEASED", old), ("held", "ACTIVE", old), ("fresh", "RELEASED", new), ("odd", "RELEASED", "?"))]
    locks.write_text(head + "".join(rows))
    assert rotate_locks(locks, guard) == 1 and locks.read_text() == head + "".join(rows)
    assert rotate_locks(locks, guard, apply=True) == 1
    assert locks.read_text() == head + "".join(rows[1:])
    archive = tmp_path / "LOCKS_ARCHIVE.tsv"
    assert archive.read_text() == head + rows[0]
    locks.write_text(head + "".join(rows))              # cut off before the second file was written
    rotate_locks(locks, guard, apply=True)
    assert archive.read_text() == head + rows[0] and [r[0] for r in read_locks(locks)[1]] == ["held", "fresh", "odd"]

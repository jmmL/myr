"""Unit tests for organic/exp_queue.py (exp 137)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as qmod  # noqa: E402


LOCKS_HEADER = (
    "track\towner\tstatus\tactive_exp\tqueued_exps\tstarted_utc\tupdated_utc\t"
    "scope_paths\tcpu_claim\tnotes\n"
)


def _setup_env(tmp_path: Path, jobs: list[dict], extra_locks: str = "") -> tuple[Path, Path, Path]:
    qpath = tmp_path / "QUEUE.json"
    lpath = tmp_path / "LOCKS.tsv"
    alock = tmp_path / ".audit.lock"
    qpath.write_text(json.dumps({"version": 1, "defaults": {"poll_s": 0.05, "heartbeat_s": 0.2, "stall_min": 5}, "jobs": jobs}, indent=2))
    lpath.write_text(LOCKS_HEADER + extra_locks)
    return qpath, lpath, alock


def test_sequence_handoff_and_locks(tmp_path: Path):
    jobs = [
        {
            "id": "step1",
            "exp_id": "2026-12-13_901_test",
            "resource": "mac-cpu",
            "approved": True,
            "wall_cap_h": 0.1,
            "log_path": str(tmp_path / "step1.log"),
            "command": [sys.executable, "-c", "print('hello step1')"],
        },
        {
            "id": "step2",
            "exp_id": "2026-12-13_902_test",
            "resource": "mac-cpu",
            "approved": True,
            "depends_on": ["step1"],
            "wall_cap_h": 0.1,
            "log_path": str(tmp_path / "step2.log"),
            "command": [sys.executable, "-c", "print('hello step2')"],
        },
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    rc = qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--no-wait"])
    assert rc == 0

    out = json.loads(qpath.read_text())["jobs"]
    assert [j["status"] for j in out] == ["done", "done"]
    assert out[1]["handoff_s"] < 2.0

    # Both locks should have been acquired and cleanly released
    _, lock_rows = qmod.read_locks(lpath)
    assert len(lock_rows) == 2
    assert all(r[2] == "RELEASED" for r in lock_rows)


def test_approval_gate_and_cli_approve(tmp_path: Path):
    jobs = [
        {
            "id": "unapproved_job",
            "exp_id": "2026-12-13_903_test",
            "resource": "light",
            "approved": False,
            "log_path": str(tmp_path / "u.log"),
            "command": [sys.executable, "-c", "print('ran')"],
        }
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    # Without --run-unapproved, job stays pending
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--no-wait"]) == 0
    assert json.loads(qpath.read_text())["jobs"][0].get("status", "pending") == "pending"

    # Approve via CLI then run
    assert qmod.main(["--queue", str(qpath), "--approve", "unapproved_job"]) == 0
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--no-wait"]) == 0
    assert json.loads(qpath.read_text())["jobs"][0]["status"] == "done"


def test_three_stage_gate_fail_cascades_skips(tmp_path: Path):
    out_json = tmp_path / "stage1.json"
    jobs = [
        {
            "id": "stage1_screen",
            "exp_id": "2026-12-13_904_test",
            "resource": "light",
            "approved": True,
            "log_path": str(tmp_path / "s1.log"),
            "command": [sys.executable, "-c", f"import json, pathlib; pathlib.Path({str(out_json)!r}).write_text(json.dumps({{'summary': {{'score': 0.485}}}}))"],
            "gate": {"source": "json", "path": str(out_json), "metric": "summary.score", "op": ">=", "threshold": 0.505},
        },
        {
            "id": "stage2_search",
            "exp_id": "2026-12-13_904_test",
            "resource": "mac-cpu",
            "approved": True,
            "depends_on": ["stage1_screen"],
            "log_path": str(tmp_path / "s2.log"),
            "command": [sys.executable, "-c", "raise SystemExit(99)"],
        },
        {
            "id": "stage3_confirm",
            "exp_id": "2026-12-13_904_test",
            "resource": "mac-cpu",
            "approved": True,
            "depends_on": ["stage2_search"],
            "log_path": str(tmp_path / "s3.log"),
            "command": [sys.executable, "-c", "raise SystemExit(99)"],
        },
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--no-wait"]) == 0
    res = {j["id"]: j for j in json.loads(qpath.read_text())["jobs"]}
    assert res["stage1_screen"]["status"] == "done"
    assert res["stage1_screen"]["gate_result"]["passed"] is False
    assert res["stage2_search"]["status"] == "skipped"
    assert "gate failed" in res["stage2_search"]["skip_reason"]
    assert res["stage3_confirm"]["status"] == "skipped"


def test_jsonl_agg_deduplication_and_ci(tmp_path: Path):
    # Two shards + one duplicate chunk range
    (tmp_path / "eval_a_s1.jsonl").write_text(
        json.dumps({"pairs_from": 0, "pairs": 25, "sweep_split_loss": [5, 18, 2]}) + "\n"
        + json.dumps({"pairs_from": 25, "pairs": 25, "sweep_split_loss": [4, 20, 1]}) + "\n"
    )
    (tmp_path / "eval_b_s1.jsonl").write_text(
        json.dumps({"pairs_from": 25, "pairs": 25, "sweep_split_loss": [4, 20, 1]}) + "\n"  # duplicate range
        + json.dumps({"pairs_from": 50, "pairs": 50, "sweep_split_loss": [11, 35, 4]}) + "\n"
    )
    agg = qmod.aggregate_playout_jsonl(str(tmp_path / "eval_*_s1.jsonl"), root=tmp_path)
    # 100 unique pairs: 20 sweeps, 73 splits, 7 losses -> score = (20 + 36.5) / 100 = 0.565
    assert agg["pairs"] == 100
    assert agg["sweep"] == 20 and agg["split"] == 73 and agg["loss"] == 7
    assert pytest.approx(agg["score"], abs=1e-6) == 0.565
    assert agg["lower_ci95"] > 0.50

    gr = qmod.evaluate_gate(
        {"source": "jsonl_agg", "path": str(tmp_path / "eval_*_s1.jsonl"), "metric": "lower_ci95", "op": ">", "threshold": 0.50, "min_pairs": 100},
        log_path=None,
        root=tmp_path,
    )
    assert gr["passed"] is True


def test_lock_conflict_blocks_exclusive_allows_light(tmp_path: Path):
    active_row = "a-line-099\tClaude\tACTIVE\t2026-12-12_099_own-decklist\t-\t2026-12-13T20:00:00Z\t2026-12-13T23:00:00Z\torganic/runs/099-own-decklist/\tmachine (2 trainers)\tbusy\n"
    jobs = [
        {
            "id": "heavy_mac",
            "exp_id": "2026-12-13_905_test",
            "resource": "mac-cpu",
            "approved": True,
            "scope_paths": "organic/runs/905/",
            "log_path": str(tmp_path / "heavy.log"),
            "command": [sys.executable, "-c", "print('should not run')"],
        },
        {
            "id": "light_bg",
            "exp_id": "2026-12-13_906_test",
            "resource": "light",
            "exclusive": False,
            "approved": True,
            "scope_paths": "organic/runs/906/",
            "log_path": str(tmp_path / "light.log"),
            "command": [sys.executable, "-c", "print('light ok')"],
        },
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs, extra_locks=active_row)
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--no-wait"]) == 0
    res = {j["id"]: j for j in json.loads(qpath.read_text())["jobs"]}
    assert res["heavy_mac"].get("status", "pending") == "pending"
    assert res["light_bg"]["status"] == "done"


def test_wall_cap_and_stall_watchdog(tmp_path: Path):
    jobs = [
        {
            "id": "wall_cap_job",
            "exp_id": "2026-12-13_907_test",
            "resource": "light",
            "approved": True,
            "wall_cap_h": 0.00015,  # ~0.54 s
            "stall_min": 5,
            "log_path": str(tmp_path / "cap.log"),
            "command": [sys.executable, "-c", "import time; time.sleep(10)"],
        },
        {
            "id": "stall_job",
            "exp_id": "2026-12-13_908_test",
            "resource": "light",
            "approved": True,
            "wall_cap_h": 0.1,
            "stall_min": 0.008,  # ~0.48 s
            "log_path": str(tmp_path / "stall.log"),
            "command": [sys.executable, "-c", "import time; time.sleep(10)"],
        },
        {
            "id": "cap_ok_job",
            "exp_id": "2026-12-13_909_test",
            "resource": "light",
            "approved": True,
            "wall_cap_h": 0.00015,
            "accept_cap_exit": True,
            "stall_min": 5,
            "log_path": str(tmp_path / "cap_ok.log"),
            "command": [sys.executable, "-c", "import time; time.sleep(10)"],
        },
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--no-wait"]) == 0
    res = {j["id"]: j for j in json.loads(qpath.read_text())["jobs"]}
    assert res["wall_cap_job"]["status"] == "failed"
    assert res["wall_cap_job"]["exit_code"] == 124
    assert res["wall_cap_job"]["fail_reason"] == "wall_cap"
    assert res["stall_job"]["status"] == "failed"
    assert res["stall_job"]["exit_code"] == 125
    assert res["stall_job"]["fail_reason"] == "stalled"
    assert res["cap_ok_job"]["status"] == "done"
    assert res["cap_ok_job"]["exit_code"] == 124


def test_stdout_regex_gate(tmp_path: Path):
    jobs = [
        {
            "id": "regex_pass",
            "exp_id": "2026-12-13_910_test",
            "resource": "light",
            "approved": True,
            "log_path": str(tmp_path / "rx.log"),
            "command": [sys.executable, "-c", "print('diff_rate=0.042')"],
            "gate": {"source": "stdout_regex", "pattern": r"diff_rate=([0-9.]+)", "op": ">=", "threshold": 0.03},
        }
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--no-wait"]) == 0
    j = json.loads(qpath.read_text())["jobs"][0]
    assert j["status"] == "done"
    assert j["gate_result"]["passed"] is True
    assert pytest.approx(j["gate_result"]["observed"], abs=1e-6) == 0.042


def test_reset_and_heartbeat_and_dry_run(tmp_path: Path):
    jobs = [
        {
            "id": "hb_job",
            "exp_id": "2026-12-13_911_test",
            "resource": "mac-cpu",
            "approved": True,
            "heartbeat_s": 0.1,
            "wall_cap_h": 0.1,
            "log_path": str(tmp_path / "hb.log"),
            "command": [sys.executable, "-c", "import time; time.sleep(0.35); print('ok')"],
        }
    ]
    qpath, lpath, alock = _setup_env(tmp_path, jobs)
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--dry-run"]) == 0
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--status"]) == 0
    assert qmod.main(["--queue", str(qpath), "--locks-file", str(lpath), "--audit-lock", str(alock), "--root", str(tmp_path), "--poll-s", "0.05", "--once", "--no-wait"]) == 0
    assert json.loads(qpath.read_text())["jobs"][0]["status"] == "done"
    assert qmod.main(["--queue", str(qpath), "--reset", "hb_job"]) == 0
    assert json.loads(qpath.read_text())["jobs"][0]["status"] == "pending"


def test_kaggle_pools_strip_heldout_eval(tmp_path: Path, monkeypatch):
    """Verify training/check pools on Kaggle never leak real held-out eval decks when INCLUDE_EVAL=1."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_kaggle_mod",
        Path(__file__).resolve().parent / "cloud" / "kaggle" / "run_kaggle.py",
    )
    rk = importlib.util.module_from_spec(spec)
    # Redirect OUT before module top-level mkdir runs
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **kw: None)
    spec.loader.exec_module(rk)
    monkeypatch.undo()

    work = tmp_path / "mtg-rl"
    pool_dir = work / "draft-zero" / "data" / "gorge"
    pool_dir.mkdir(parents=True)
    lines = ["deck_id\tsplit\tcolors"]
    for i in range(10):
        lines.append(f"train_{i}\ttrain\tWU")
    for i in range(5):
        lines.append(f"REAL_EVAL_{i}\teval\tBR")
    (pool_dir / "pool.tsv").write_text("\n".join(lines) + "\n")
    monkeypatch.setattr(rk, "WORK", work)

    chk = rk.make_check_pool(every=5)
    chk_text = chk.read_text()
    assert "REAL_EVAL_" not in chk_text
    assert "train_0\teval\tWU" in chk_text

    dum = rk.make_dummy_eval_pool()
    dum_text = dum.read_text()
    assert "REAL_EVAL_" not in dum_text
    assert "train_0\teval\tWU" in dum_text


def test_save_job_keeps_jobs_added_meanwhile(tmp_path):
    """A job's end-of-run save must not drop jobs added to the file while it ran (exp 134/144 hit this)."""
    import exp_queue as q
    path = tmp_path / "QUEUE.json"
    q.save_queue(path, {"version": 1, "jobs": [{"id": "a", "status": "pending"}]})
    stale = q.load_queue(path)
    job = stale["jobs"][0]
    job["status"] = "running"
    q.save_job(path, job)
    fresh = q.load_queue(path)
    fresh["jobs"].append({"id": "b", "status": "pending", "depends_on": ["a"]})
    q.save_queue(path, fresh)
    job["status"] = "failed"
    skipped = q.save_job(path, job)
    after = {j["id"]: j for j in q.load_queue(path)["jobs"]}
    assert set(after) == {"a", "b"}
    assert after["a"]["status"] == "failed" and after["b"]["status"] == "skipped" and skipped == ["b"]


def test_only_filter_skips_other_jobs(tmp_path: Path):
    jobs = [{"id": "a-mac", "status": "pending", "approved": True, "resource": "mac-cpu"},
            {"id": "b-kag", "status": "pending", "approved": True, "resource": "kaggle-cpu"}]
    locks = tmp_path / "LOCKS.tsv"
    locks.write_text("track\towner\tstatus\tactive_exp\tqueued_exps\tstarted_utc\tupdated_utc\tscope_paths\tcpu_claim\tnotes\n")
    nxt, _ = qmod.select_next_job(jobs, locks)
    assert nxt["id"] == "a-mac"
    nxt, _ = qmod.select_next_job(jobs, locks, only=("b-",))
    assert nxt["id"] == "b-kag"


def test_attempt_transactions(tmp_path):
    import exp_queue as q

    path = tmp_path / "queue.json"
    initial = {"id": "a", "status": "pending", "approved": True}
    q.save_queue(path, {"jobs": [initial, {"id": "b", "status": "pending", "approved": False}]})
    first = q.claim_job(path, initial)
    assert first["attempt_id"]
    assert q.claim_job(path, initial) is None
    assert q.main(["--queue", str(path), "--reset", "a"]) == 2
    assert q.main(["--queue", str(path), "--approve", "b"]) == 0
    q.save_job(path, dict(first, status="failed"))
    assert q.main(["--queue", str(path), "--reset", "a"]) == 0
    second = q.claim_job(path, q.load_queue(path)["jobs"][0])
    q.save_job(path, dict(first, status="done"))
    current, independent = q.load_queue(path)["jobs"]
    assert current["attempt_id"] == second["attempt_id"] and current["status"] == "running"
    assert independent["approved"] is True


def test_exact_pair_gate_requires_complete_coverage(tmp_path):
    import exp_queue as q

    path = tmp_path / "pairs.jsonl"
    manifest = "a" * 64
    pair = {"manifest": manifest, "pair_id": 0,
            "games": [{"score_twice": 2, "end_code": 1}, {"score_twice": 1, "end_code": 2}]}
    gate = {"source": "pair_jsonl", "manifest": manifest, "path": str(path),
            "pair_count": 2, "op": ">=", "threshold": 0.7}
    path.write_text(json.dumps(pair) + "\n")
    result = q.evaluate_gate(gate, None)
    assert not result["passed"] and result["observed"] == .75
    with path.open("a") as stream:
        stream.write(json.dumps(dict(pair, pair_id=1)) + "\n")
    result = q.evaluate_gate(gate, None)
    assert result["passed"] and result["observed"] == .75


def test_aggregate_lenient_by_default_strict_opt_in(tmp_path: Path):
    """exp 171: a smoke file mixed into the glob keeps today's lenient result; strict (opt-in) raises."""
    def row(start, sl, **args):
        return json.dumps({"pairs_from": start, "pairs": sum(sl), "sweep_split_loss": sl,
                           "score": (sl[0] + 0.5 * sl[1]) / sum(sl), "args": {"seed": 1, **args}}) + "\n"
    (tmp_path / "main_s1.jsonl").write_text(row(0, [2, 2, 1], playout=144) + row(5, [1, 3, 1], playout=144))
    (tmp_path / "smoke_s1.jsonl").write_text(row(0, [1, 0, 1], playout=16))
    agg = qmod.aggregate_playout_jsonl(str(tmp_path / "*_s1.jsonl"), root=tmp_path)
    assert agg["pairs"] == 12  # as before: ranges (0,5) and (5,5) from main plus (0,2) from the smoke file
    with pytest.raises(ValueError):
        qmod.aggregate_playout_jsonl(str(tmp_path / "*_s1.jsonl"), root=tmp_path, strict=True)
    assert not agg["ok"] and len(agg["overlapping_ranges"]) == 1  # exp 196: the counts stay, the problem is reported
    gate = {"source": "jsonl_agg", "path": str(tmp_path / "*_s1.jsonl"), "op": ">=", "threshold": 0.0}
    # exp 196: a gate that names no amount of evidence, or whose files overlap, fails closed with the reason
    assert "min_pairs" in qmod.evaluate_gate(gate, None, root=tmp_path)["reason"]
    r = qmod.evaluate_gate(dict(gate, min_pairs=10), None, root=tmp_path)
    assert not r["passed"] and "overlapping" in r["reason"]
    with pytest.raises(ValueError):
        qmod.evaluate_gate(dict(gate, strict=True, min_pairs=10), None, root=tmp_path)

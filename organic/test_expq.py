"""Tests for the organic/expq/ split (exp 171 phase 0): facade surface, test-mode guard, harness, frozen stubs."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq import interfaces, store  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

LEGACY_NAMES = {
    "AUDIT_PY", "DEFAULT_AUDIT_LOCK", "DEFAULT_LOCKS", "DEFAULT_QUEUE", "EXCLUSIVE_RESOURCES", "KAGGLE_PUSH",
    "LockHandle", "OPS", "ROOT", "RUN_LOGGED", "TERMINAL_STATUSES", "_get_dotted", "_scopes_overlap", "_split_scopes",
    "active_lock_conflicts", "aggregate_playout_jsonl", "atomic_write", "cascade_skips", "claim_job",
    "deps_satisfied", "evaluate_gate", "execute_job", "file_lock", "load_queue", "main", "mutate_queue",
    "newest_mtime", "print_status", "read_locks", "record_audit_note", "resolve_path", "run_kaggle_job", "save_job",
    "save_queue", "select_next_job", "terminate_process_group", "utc_now", "write_locks",
}


def test_facade_exports_every_legacy_name():
    missing = sorted(n for n in LEGACY_NAMES if not hasattr(q, n))
    assert not missing
    assert q.ROOT == Path(__file__).resolve().parent.parent
    assert q.DEFAULT_QUEUE == q.ROOT / "experiments" / "QUEUE.json"


def test_test_mode_refuses_live_paths(tmp_path, monkeypatch):
    fake_live = tmp_path / "live"
    (fake_live / "experiments").mkdir(parents=True)
    monkeypatch.setattr(store, "LIVE_ROOT", fake_live)
    live_queue = fake_live / "experiments" / "QUEUE.json"
    store.save_queue(tmp_path / "QUEUE.json", {"jobs": []})  # temp paths are fine
    with pytest.raises(store.LivePathError):
        store.save_queue(live_queue, {"jobs": []})
    with pytest.raises(store.LivePathError):
        with store.file_lock(fake_live / "experiments" / ".audit.lock"):
            pass
    with pytest.raises(store.LivePathError):
        q.main(["--queue", str(live_queue), "--status"])
    env = QueueEnv.create(tmp_path / "env", jobs=[])
    with pytest.raises(store.LivePathError):
        q.main(["--queue", str(env.queue), "--locks-file", str(fake_live / "experiments" / "LOCKS.tsv"), "--status"])
    with pytest.raises(store.LivePathError):
        q.main(env.argv("--no-wait")[:-3] + ["--root", str(fake_live), "--no-wait"])
    assert not live_queue.exists()
    # the real checkout is recognised as live (pure path check, no I/O on it)
    monkeypatch.setattr(store, "LIVE_ROOT", Path.home() / "Projects/mtg-rl")
    assert store.is_live_path(str(Path.home() / "Projects/mtg-rl/experiments/QUEUE.json"))
    assert not store.is_live_path(tmp_path / "QUEUE.json")


def test_guard_off_outside_test_mode(tmp_path, monkeypatch):
    fake_live = tmp_path / "live"
    monkeypatch.setattr(store, "LIVE_ROOT", fake_live)
    monkeypatch.delenv("QUEUE_TEST", raising=False)
    store.save_queue(fake_live / "experiments" / "QUEUE.json", {"jobs": []})  # allowed: not in test mode
    assert os.environ.get("QUEUE_TEST") is None


def test_harness_runs_a_job_end_to_end(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[{"id": "j1", "exp_id": "x", "approved": True, "status": "pending",
                                            "resource": "mac-cpu", "command": ["true"], "wall_cap_h": 0.01}])
    assert os.environ["QUEUE_TEST"] == "1"
    assert q.main(env.argv("--no-wait", "--poll-s", "0.05")) == 0
    j = env.job("j1")
    assert j["status"] == "done" and j["attempt_id"] and j["exit_code"] == 0
    assert env.lock_rows()[-1][2] == "RELEASED"


def test_field_ownership_partition():
    assert store.LEGACY_RUNTIME_FIELDS <= store.RUNTIME_FIELDS
    assert not (store.PROTECTED_SPEC_FIELDS & store.RUNTIME_FIELDS)
    assert {"status", "attempt_id", "pid", "pgid", "shards_state"} <= store.RUNTIME_FIELDS
    for spec in ("command", "approved", "depends_on", "cores", "mem_gb", "approved_cost_usd"):
        assert spec not in store.RUNTIME_FIELDS
    assert store.STATUSES == ("pending", "running", "done", "failed", "skipped", "disabled")


def test_foreign_job_rule():
    assert store.is_foreign({"id": "158-L", "status": "running"})
    assert not store.is_foreign({"id": "a", "status": "running", "attempt_id": "x"})
    assert not store.is_foreign({"id": "b", "status": "pending"})


def test_frozen_interfaces_construct():
    caps = interfaces.Capacities()
    assert (caps.mac_cores, caps.mac_mem_gb, caps.match_procs, caps.light_slots, caps.npu_slots,
            caps.gpu_side_slots, caps.kaggle_cpu_sessions, caps.kaggle_gpu_sessions, caps.modal_enabled) == \
        (10.0, 13.0, 4, 2, 1, 1, 5, 1, False)
    job = interfaces.JobView(id="a", order=0, spec={"command": ["true"]}, runtime={"status": "pending"})
    state = interfaces.QueueState(jobs=(job,), capacities=caps, running=(), foreign=())
    assert state.jobs[0].status == "pending"
    from expq import kaggle, local, modal, planner
    assert isinstance(planner.plan(state, 0.0), interfaces.Plan)  # implemented in phase 1 (planner builder)
    for cls in (local.LocalAdapter, kaggle.KaggleAdapter, modal.ModalAdapter):
        assert issubclass(cls, interfaces.Adapter)
        cls()  # all abstract methods are defined
    assert not modal.ModalAdapter().start({}, None).ok

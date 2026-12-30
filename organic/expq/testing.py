"""Test harness for the queue (exp 171 §3). Builds an isolated queue, locks file, audit lock and root in a temp
directory and turns on test mode (QUEUE_TEST=1), in which the store and CLI refuse any path in the live checkout.

    from expq.testing import QueueEnv
    env = QueueEnv.create(tmp_path, jobs=[{...}], locks_rows=[...])
    assert qmod.main(env.argv("--no-wait", "--poll-s", "0.05")) == 0
    env.jobs()  # current job list

organic/conftest.py sets QUEUE_TEST=1 for every test under organic/; QueueEnv.create sets it too, for use outside
pytest (shadow runs, stand-in jobs).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .store import guard_test_path, load_queue, save_queue

LOCKS_HEADER = ("track", "owner", "status", "active_exp", "queued_exps", "started_utc", "updated_utc", "scope_paths",
                "cpu_claim", "notes")


def enable_test_mode() -> None:
    os.environ["QUEUE_TEST"] = "1"


@dataclass
class QueueEnv:
    root: Path
    queue: Path
    locks: Path
    audit_lock: Path

    @classmethod
    def create(cls, base: Path, jobs: Iterable[dict[str, Any]] = (), defaults: dict[str, Any] | None = None,
               locks_rows: Iterable[Iterable[str]] = ()) -> "QueueEnv":
        """Make base/{experiments/QUEUE.json, experiments/LOCKS.tsv, experiments/.audit.lock} with the given jobs and
        extra LOCKS.tsv rows; base is the root (run_logged.sh / audit.py are absent unless the test adds them)."""
        enable_test_mode()
        base = Path(base)
        env = cls(root=base, queue=base / "experiments" / "QUEUE.json", locks=base / "experiments" / "LOCKS.tsv",
                  audit_lock=base / "experiments" / ".audit.lock")
        for p in (env.root, env.queue, env.locks, env.audit_lock):
            guard_test_path(p, "test path")
        env.queue.parent.mkdir(parents=True, exist_ok=True)
        save_queue(env.queue, {"defaults": dict(defaults or {}), "jobs": [dict(j) for j in jobs]})
        rows = ["\t".join(LOCKS_HEADER)] + ["\t".join(r) for r in locks_rows]
        env.locks.write_text("".join(r + "\n" for r in rows))
        return env

    def argv(self, *extra: str) -> list[str]:
        """CLI arguments with every path pointed at this environment."""
        return ["--queue", str(self.queue), "--locks-file", str(self.locks), "--audit-lock", str(self.audit_lock),
                "--root", str(self.root), *extra]

    def jobs(self) -> list[dict[str, Any]]:
        return load_queue(self.queue)["jobs"]

    def job(self, job_id: str) -> dict[str, Any]:
        return next(j for j in self.jobs() if j["id"] == job_id)

    def lock_rows(self) -> list[list[str]]:
        return [ln.split("\t") for ln in self.locks.read_text().splitlines()[1:] if ln.strip()]

    def dump(self) -> str:
        return json.dumps(load_queue(self.queue), indent=2)

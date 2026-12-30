"""Archive closed experiment jobs without changing any live dependency or job order."""
from __future__ import annotations

import csv
import datetime as dt
from collections import Counter
from pathlib import Path

from .store import (TERMINAL_STATUSES, archived_jobs, file_lock,
                    load_queue, mutate_queue, restore_dependencies, save_archive)

VERDICTS = {"keep", "discard", "diagnostic", "inconclusive", "aborted", "crash", "done"}


def registry_rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def older_than_day(value, now):
    try:
        timestamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=dt.timezone.utc)
        return now - timestamp >= dt.timedelta(days=1)
    except (AttributeError, ValueError):
        return False


def archive_candidates(jobs, closed, now):
    """Keep all jobs of unfinished experiments, recent results and their ancestors."""
    retain_exp = {j.get("exp_id") for j in jobs if (
        j.get("exp_id") not in closed or j.get("status") not in TERMINAL_STATUSES or
        not older_than_day(j.get("finished_utc") or j.get("exp_id", "")[:10], now))}
    by_id = {j["id"]: j for j in jobs}
    retained = {j["id"] for j in jobs if j.get("exp_id") in retain_exp}
    pending = list(retained)
    while pending:
        for dep in by_id[pending.pop()].get("depends_on", []):
            if dep in by_id and dep not in retained:
                retained.add(dep)
                pending.append(dep)
    return [j for j in jobs if j["id"] not in retained]


def archive_jobs(queue: Path, root: Path, apply=False):
    exp_dir = root / "experiments"
    now = dt.datetime.now(dt.timezone.utc)
    # Match the queue writer's lock, then the report/registry writer's lock.
    def change(data):
        with file_lock(exp_dir / ".audit.lock"):
            locked = {row.get("active_exp") for row in registry_rows(exp_dir / "LOCKS.tsv")
                      if row.get("status") == "ACTIVE"}
            closed = set()
            for row in registry_rows(exp_dir / "INDEX.tsv"):
                exp_id = row["exp_id"]
                report = row.get("report_file", "")
                if (row["status"] in VERDICTS and exp_id not in locked and
                        any(p.is_file() for p in (exp_dir / f"{exp_id}.md", root / report, exp_dir / report))
                        and report not in ("", "-")):
                    closed.add(exp_id)
            jobs = data["jobs"]
            selected = archive_candidates(jobs, closed, now)
            counts = Counter(j["status"] for j in selected)
            if apply and selected:
                archived = {j["id"]: j for j in archived_jobs(queue)}
                archived.update((j["id"], j) for j in selected)
                # Preserve full records before removing any live copy. If interrupted,
                # both copies are valid, and live takes precedence in load_history.
                save_archive(queue, list(archived.values()))
                ids = {j["id"] for j in selected}
                data["jobs"] = [j for j in jobs if j["id"] not in ids]
            action = "Archived" if apply else "Would archive"
            return (f"{action} {len(selected)} jobs ({dict(counts)}); "
                    f"retain {len(jobs) - len(selected)} live records.")
    if apply:
        return mutate_queue(queue, change)
    with file_lock(queue.with_name(queue.name + ".lock")):
        return change(load_queue(queue))


def restore_job(queue: Path, job_id: str) -> int:
    def change(data):
        if job_id not in {j["id"] for j in data["jobs"] + archived_jobs(queue)}:
            raise ValueError(f"unknown job {job_id}")
        return restore_dependencies(queue, data, [job_id])
    return mutate_queue(queue, change)

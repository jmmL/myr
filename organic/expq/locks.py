"""LOCKS.tsv handling: conflict checks and one LockHandle per running queue job (exp 137, AGENTS.md LOTO).

Owner in phase 1: the local-executor builder (with local.py). Lock rows of our own jobs are identified by identity
(track + started_utc, later attempt_id), never by parsing cpu_claim (exp 171 §8).
"""
from __future__ import annotations

import calendar
import csv
import re
import time
from pathlib import Path
from typing import Any, Iterable

from .store import atomic_write, file_lock, utc_now


ARCHIVE_NAME = "LOCKS_ARCHIVE.tsv"


def read_locks(locks_path: Path) -> tuple[list[str], list[list[str]]]:
    if not locks_path.exists():
        header = [
            "track", "owner", "status", "active_exp", "queued_exps",
            "started_utc", "updated_utc", "scope_paths", "cpu_claim", "notes",
        ]
        return header, []
    with locks_path.open() as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    return rows[0], rows[1:]


def write_locks(locks_path: Path, header: list[str], rows: list[list[str]]) -> None:
    text = "".join("\t".join(r) + "\n" for r in [header] + rows)
    atomic_write(locks_path, text)


def _split_scopes(scope_str: str) -> set[str]:
    return {tok.strip().rstrip("/") for tok in re.split(r"[;,\s]+", scope_str or "") if tok.strip() and tok.strip() != "-"}


def _scopes_overlap(a: set[str], b: set[str]) -> bool:
    for sa in a:
        for sb in b:
            if sa == sb or sa.startswith(sb + "/") or sb.startswith(sa + "/"):
                return True
    return False


def active_lock_conflicts(
    locks_path: Path,
    exclusive: bool,
    scope_paths: str,
    ignore_track: str | None = None,
) -> list[str]:
    """Return human-readable reasons why a job cannot start given LOCKS.tsv."""
    header, rows = read_locks(locks_path)
    col = {h: i for i, h in enumerate(header)}
    my_scopes = _split_scopes(scope_paths)
    conflicts: list[str] = []
    for r in rows:
        if len(r) < len(header) - 1:
            continue
        if r[col["status"]] != "ACTIVE":
            continue
        track = r[col["track"]]
        if ignore_track and track == ignore_track:
            continue
        cpu_claim = (r[col["cpu_claim"]] if col["cpu_claim"] < len(r) else "").strip()
        other_scopes = _split_scopes(r[col["scope_paths"]] if col["scope_paths"] < len(r) else "")
        if exclusive and has_cpu_claim(cpu_claim):
            conflicts.append(f"ACTIVE lock '{track}' ({r[col['active_exp']]}) holds CPU: {cpu_claim}")
            continue
        if my_scopes and other_scopes and _scopes_overlap(my_scopes, other_scopes):
            conflicts.append(f"ACTIVE lock '{track}' ({r[col['active_exp']]}) overlaps scope_paths")
    return conflicts


def rotate_locks(locks_path: Path, audit_lock: Path, keep_h: float = 24.0, apply: bool = False) -> int:
    """Move rows that aren't ACTIVE and weren't touched for keep_h hours to LOCKS_ARCHIVE.tsv beside it; how many. The archive is written
    first: cut off in between, a row is in both files, and the next run doesn't add it twice."""
    with file_lock(audit_lock):
        header, rows = read_locks(locks_path)
        col = {h: i for i, h in enumerate(header)}
        before = time.time() - keep_h * 3600

        def old(r: list[str]) -> bool:
            try:
                return r[col["status"]] != "ACTIVE" and calendar.timegm(time.strptime(r[col["updated_utc"]], "%Y-%m-%dT%H:%M:%SZ")) < before
            except (IndexError, ValueError):
                return False                    # a row that can't be read stays where people look
        go = [r for r in rows if old(r)]
        if apply and go:
            archive = locks_path.with_name(ARCHIVE_NAME)
            ahead, there = read_locks(archive)
            if ahead != header:
                raise ValueError(f"{ARCHIVE_NAME} has other columns than {locks_path.name}")
            known = {tuple(r) for r in there}
            write_locks(archive, header, there + [r for r in go if tuple(r) not in known])
            write_locks(locks_path, header, [r for r in rows if not old(r)])
        return len(go)


class LockHandle:
    """Manages one LOCKS.tsv row for a running queue job."""

    def __init__(
        self,
        locks_path: Path,
        audit_lock: Path,
        track: str,
        owner: str,
        exp_id: str,
        queued_exps: str,
        scope_paths: str,
        cpu_claim: str,
        notes: str,
    ):
        self.locks_path = locks_path
        self.audit_lock = audit_lock
        self.track = track
        self.owner = owner
        self.exp_id = exp_id
        self.queued_exps = queued_exps
        self.scope_paths = scope_paths
        self.cpu_claim = cpu_claim
        self.notes = notes
        self.started_utc = utc_now()
        self.row_index: int | None = None

    @property
    def identity(self) -> tuple[str, str]:
        """The persisted identity of this row: (track, started_utc). Own rows are found by it, never by cpu_claim."""
        return (self.track, self.started_utc)

    @classmethod
    def attach(cls, locks_path: Path, audit_lock: Path, track: str, started_utc: str, notes: str = "") -> "LockHandle":
        """Re-attach to an existing ACTIVE row by identity (after a scheduler restart). row_index stays None if the row
        is gone or no longer ACTIVE; heartbeat/release are then no-ops."""
        h = cls(locks_path, audit_lock, track, owner="", exp_id="", queued_exps="", scope_paths="", cpu_claim="",
                notes=notes)
        h.started_utc = started_utc
        header, rows = read_locks(locks_path)
        col = {name: i for i, name in enumerate(header)}
        idx = h._find_row(rows, col)
        if idx is not None and not notes:
            h.notes = rows[idx][col["notes"]].split(" | ")[0]
        return h

    def acquire(self, exclusive: bool, own_ids: Iterable[tuple[str, str]] | None = None,
                mac_cpu: bool | None = None) -> list[str]:
        """Append our ACTIVE row under the audit lock, unless LOCKS.tsv conflicts. Legacy call (own_ids None): today's
        check against every ACTIVE row. Packing call (own_ids given): only rows not owned by the queue count
        (`external_conflicts`), so the queue's own concurrent jobs don't block each other (the planner packs them)."""
        with file_lock(self.audit_lock):
            if own_ids is None:
                conflicts = active_lock_conflicts(self.locks_path, exclusive, self.scope_paths)
            else:
                conflicts = external_conflicts(self.locks_path, own_ids,
                                               mac_cpu=exclusive if mac_cpu is None else mac_cpu,
                                               scope_paths=self.scope_paths)
            if conflicts:
                return conflicts
            header, rows = read_locks(self.locks_path)
            now = utc_now()
            self.started_utc = now
            row = [
                self.track,
                self.owner,
                "ACTIVE",
                self.exp_id,
                self.queued_exps or "-",
                now,
                now,
                self.scope_paths or "-",
                self.cpu_claim or "none",
                self.notes or "queue.py",
            ]
            rows.append(row)
            self.row_index = len(rows) - 1
            write_locks(self.locks_path, header, rows)
            return []

    def heartbeat(self, note_suffix: str = "") -> None:
        if self.row_index is None:
            return
        with file_lock(self.audit_lock):
            header, rows = read_locks(self.locks_path)
            col = {h: i for i, h in enumerate(header)}
            idx = self._find_row(rows, col)
            if idx is None:
                return
            rows[idx][col["updated_utc"]] = utc_now()
            if note_suffix:
                rows[idx][col["notes"]] = f"{self.notes} | {note_suffix}"
            write_locks(self.locks_path, header, rows)

    def release(self, final_note: str) -> None:
        if self.row_index is None:
            return
        with file_lock(self.audit_lock):
            header, rows = read_locks(self.locks_path)
            col = {h: i for i, h in enumerate(header)}
            idx = self._find_row(rows, col)
            if idx is None:
                return
            rows[idx][col["status"]] = "RELEASED"
            rows[idx][col["updated_utc"]] = utc_now()
            rows[idx][col["notes"]] = f"{self.notes} | {final_note}"
            write_locks(self.locks_path, header, rows)
            self.row_index = None

    def _find_row(self, rows: list[list[str]], col: dict[str, int]) -> int | None:
        if (
            self.row_index is not None
            and self.row_index < len(rows)
            and rows[self.row_index][col["track"]] == self.track
            and rows[self.row_index][col["started_utc"]] == self.started_utc
        ):
            return self.row_index
        for i in range(len(rows) - 1, -1, -1):
            r = rows[i]
            if (
                len(r) > col["started_utc"]
                and r[col["track"]] == self.track
                and r[col["started_utc"]] == self.started_utc
                and r[col["status"]] == "ACTIVE"
            ):
                self.row_index = i
                return i
        return None


# ---------------------------------------------------------------------------------------------------------------------
# Packing scheduler (exp 171): core-aware claims, own rows by persisted identity
# ---------------------------------------------------------------------------------------------------------------------
QUEUE_CLAIM_TAG = "(exp_queue)"
_NO_CLAIM = ("", "none", "-")


def claim_text(resource: str, cores: float | None, mac_cores: float = 10.0) -> str:
    """cpu_claim for a queue job's row: 'mac-cpu 2/10 (exp_queue)'; a whole-Mac job claims all cores. For people
    reading LOCKS.tsv; the queue never parses it back (own rows are found by identity)."""
    c = mac_cores if cores is None else cores
    num = f"{c:g}"
    return f"{resource} {num}/{mac_cores:g} {QUEUE_CLAIM_TAG}"


def has_cpu_claim(cpu_claim: str) -> bool:
    """False for an empty, '-' or 'none...' claim ('none (side job)', 'none: Kaggle', ...)."""
    c = (cpu_claim or "").strip().lower()
    return c not in _NO_CLAIM and not c.startswith("none")


def own_lock_ids(jobs: Iterable[dict[str, Any]]) -> set[tuple[str, str]]:
    """Identities (track, started_utc) of LOCKS.tsv rows owned by our own running jobs (status running with an
    attempt_id), from the runtime fields lock_track / lock_started_utc the LocalAdapter persists."""
    out: set[tuple[str, str]] = set()
    for j in jobs:
        if j.get("status") == "running" and j.get("attempt_id") and j.get("lock_track") and j.get("lock_started_utc"):
            out.add((str(j["lock_track"]), str(j["lock_started_utc"])))
    return out


def active_rows(locks_path: Path) -> list[dict[str, str]]:
    """ACTIVE rows as dicts (column name -> value), short rows padded."""
    header, rows = read_locks(locks_path)
    out = []
    for r in rows:
        if len(r) < len(header) - 1:
            continue
        d = {h: (r[i] if i < len(r) else "") for i, h in enumerate(header)}
        if d.get("status") == "ACTIVE":
            out.append(d)
    return out


def external_rows(locks_path: Path, own_ids: Iterable[tuple[str, str]]) -> list[dict[str, str]]:
    """ACTIVE rows not owned by this queue (by identity). Legacy-runner rows count as external."""
    own = set(own_ids)
    return [d for d in active_rows(locks_path) if (d.get("track", ""), d.get("started_utc", "")) not in own]


def external_cpu_claims(locks_path: Path, own_ids: Iterable[tuple[str, str]]) -> list[dict[str, str]]:
    """For the planner: external ACTIVE rows that claim CPU. Each blocks every Mac CPU job (old behaviour: any
    non-queue row with a cpu_claim takes the whole Mac); the scheduler turns them into exclusive foreign
    Allocations."""
    return [d for d in external_rows(locks_path, own_ids) if has_cpu_claim(d.get("cpu_claim", ""))]


def external_conflicts(locks_path: Path, own_ids: Iterable[tuple[str, str]], mac_cpu: bool,
                       scope_paths: str = "") -> list[str]:
    """Reasons a job can't start because of rows the queue doesn't own: a CPU claim (blocks Mac CPU jobs only; side
    and light jobs pass, as today) or overlapping scope_paths (blocks any job)."""
    mine = _split_scopes(scope_paths)
    out: list[str] = []
    for d in external_rows(locks_path, own_ids):
        track, exp = d.get("track", ""), d.get("active_exp", "")
        if mac_cpu and has_cpu_claim(d.get("cpu_claim", "")):
            out.append(f"ACTIVE lock '{track}' ({exp}) holds CPU: {d.get('cpu_claim', '').strip()}")
            continue
        other = _split_scopes(d.get("scope_paths", ""))
        if mine and other and _scopes_overlap(mine, other):
            out.append(f"ACTIVE lock '{track}' ({exp}) overlaps scope_paths")
    return out

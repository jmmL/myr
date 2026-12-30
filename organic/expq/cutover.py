#!/usr/bin/env python3
"""Cutover tooling for the packing scheduler (exp 171; runbook: experiments/171-CUTOVER-RUNBOOK.md).

Every subcommand prints what it would do. Only `--apply` changes anything, and every change goes through the queue
lock (QUEUE.json.lock) or LOCKS.tsv's .audit.lock. Without --apply nothing is written and no lock file is touched.

  python3 organic/expq/cutover.py preflight            # read-only: legacy runners, running/foreign jobs, locks
  python3 organic/expq/cutover.py snapshot [--apply]   # copy QUEUE.json + LOCKS.tsv to organic/runs/171-queue-v2/cutover/<ts>/
  python3 organic/expq/cutover.py annotate [--apply]   # pending jobs: timing_sensitive / exclusive / cores / mem_gb; approve k*
  python3 organic/expq/cutover.py lock [--apply]       # ACTIVE LOCKS.tsv row queue-v2-cutover claiming the whole Mac
  python3 organic/expq/cutover.py unlock [--apply]     # release that row
  python3 organic/expq/cutover.py resolve-dead JOB --reason TEXT [--status failed|done] [--apply]
        # a foreign job whose runner died: status + fail_reason + finished_utc, its LOCKS rows released, stale
        # experiments/.arms markers removed, dependants cascaded, INDEX flagged needs-writeup when nothing is left
  python3 organic/expq/cutover.py release-lock TRACK [--apply]   # release a dead runner's ACTIVE LOCKS rows
  python3 organic/expq/cutover.py rollback-spec SNAPSHOT_DIR [--apply]
        # rollback: annotated fields back to the snapshot's values; the scheduler's lock rows of ended jobs released
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from expq import legacy as _legacy  # noqa: E402
    from expq.local import _pid_alive, maybe_flag_writeup, parse_ps, run_ps  # noqa: E402
    from expq.scheduler import _default_legacy_ps, record_audit_note  # noqa: E402
    from expq.locks import read_locks, write_locks  # noqa: E402
    from expq.planner import parse_cpu_claim  # noqa: E402
    from expq.store import (DEFAULT_AUDIT_LOCK, DEFAULT_LOCKS, DEFAULT_QUEUE, ROOT, TERMINAL_STATUSES,  # noqa: E402
                            cascade_skips, file_lock, guard_test_path, is_foreign, load_queue, mutate_queue,
                            utc_now)
else:
    from . import legacy as _legacy
    from .local import _pid_alive, maybe_flag_writeup, parse_ps, run_ps
    from .scheduler import _default_legacy_ps, record_audit_note
    from .locks import read_locks, write_locks
    from .planner import parse_cpu_claim
    from .store import (DEFAULT_AUDIT_LOCK, DEFAULT_LOCKS, DEFAULT_QUEUE, ROOT, TERMINAL_STATUSES, cascade_skips,
                        file_lock, guard_test_path, is_foreign, load_queue, mutate_queue, utc_now)

CUTOVER_TRACK = "queue-v2-cutover"
MAC = ("mac-cpu", "mac-gpu")
MEM_PER_MATCH_PROC_GB = 3.0     # 133: about 4 play-out match processes fit the Mac
DEFAULT_CORES, DEFAULT_MEM_GB, GPU_CORES = 2, 3.0, 1
# Words that mark a job whose speed or wall time is the measurement (2026-12-14; Fable review): conservative,
# a false match only makes the job run alone.
TIMING_RE = re.compile(r"\btimed\b|\btiming\b|benchmark|quiet Mac|exclusive diagnostic|--equal-time|\bbench", re.I)
NOT_TIMING_RE = re.compile(r"\bnot\s+timing[- ]sensitive", re.I)
OK_RE = re.compile(r"\bOK\b|approved by the user|user's OK|user OK", re.I)


# ---------------------------------------------------------------------------------------------------------------------
# annotate
# ---------------------------------------------------------------------------------------------------------------------
def is_timing_job(job: dict[str, Any]) -> tuple[bool, str]:
    """Speed benchmarks and matches under a per-move time budget run alone; nothing else does (2026-12-14)."""
    cmd = job.get("command")
    text = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd or "")
    if str(job.get("id", "")).startswith("159-bench"):
        return True, "speed benchmark (159-bench*)"
    if "--equal-time" in text:
        return True, "match under a per-move time budget (--equal-time)"
    if job.get("timing_sensitive") is True:
        return True, "already timing_sensitive"
    for field_ in ("cpu_claim", "description"):
        m = NOT_TIMING_RE.search(str(job.get(field_) or ""))
        if m:
            return False, ""          # the job says so itself ("Not timing-sensitive.")
    for field_ in ("cpu_claim", "description"):
        m = TIMING_RE.search(str(job.get(field_) or ""))
        if m:
            return True, f"its {field_} says {m.group(0)!r}"
    m = TIMING_RE.search(text)
    if m:
        return True, f"its command says {m.group(0)!r}"
    return False, ""


def annotation(job: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Spec changes for one pending job, and the reasons."""
    ch: dict[str, Any] = {}
    why: list[str] = []
    res = job.get("resource", "mac-cpu")
    if job.get("kind") == "code" or res not in MAC:
        if job.get("exclusive") is True and res not in MAC:
            ch["exclusive"] = False
            why.append(f"{res} job: exclusive has no meaning off the Mac CPU")
    else:
        timing, reason = is_timing_job(job)
        if timing:
            if job.get("timing_sensitive") is not True:
                ch["timing_sensitive"] = True
            why.append(f"runs alone: {reason}")
        else:
            if job.get("timing_sensitive") is not False:
                ch["timing_sensitive"] = False
            if job.get("exclusive") is not False:
                ch["exclusive"] = False
            parsed = parse_cpu_claim(job.get("cpu_claim"))
            if job.get("cores") is None:
                ch["cores"] = parsed[0] if parsed else (GPU_CORES if res == "mac-gpu" else DEFAULT_CORES)
            if job.get("mem_gb") is None:
                if parsed and parsed[1]:
                    ch["mem_gb"] = min(13.0, MEM_PER_MATCH_PROC_GB * parsed[0])
                else:
                    ch["mem_gb"] = DEFAULT_MEM_GB
            if parsed and parsed[1] and job.get("match_procs") is None:
                ch["match_procs"] = parsed[0]
            why.append("packs: " + (f"cpu_claim {job.get('cpu_claim')!r} -> {parsed[0]} processes"
                                    + (" (match)" if parsed[1] else "") if parsed else "no process count in cpu_claim: defaults"))
    if str(job.get("id", "")).startswith("k") and not job.get("approved", False):
        desc = str(job.get("description", ""))
        m = OK_RE.search(desc)
        if m:
            ch["approved"] = True
            why.append(f"approve: description records approval: ...{desc[max(0, m.start() - 60):m.end() + 40]}...")
        else:
            why.append("k* job NOT approved: no record of approval in its description")
    return ch, why


def annotate_plan(data: dict[str, Any]) -> dict[str, tuple[dict[str, Any], list[str]]]:
    out = {}
    for j in data["jobs"]:
        if j.get("status", "pending") != "pending":
            continue
        ch, why = annotation(j)
        out[j["id"]] = (ch, why)
    return out


def print_annotate(data: dict[str, Any], plan: dict[str, tuple[dict[str, Any], list[str]]]) -> None:
    by_id = {j["id"]: j for j in data["jobs"]}
    n = 0
    for jid, (ch, why) in plan.items():
        print(f"{jid}:")
        for w in why:
            print(f"    # {w}")
        for k, v in ch.items():
            print(f"    {k}: {json.dumps(by_id[jid].get(k))} -> {json.dumps(v)}")
            n += 1
        if not ch:
            print("    (no change)")
    print(f"\n{n} field change(s) on {sum(1 for c, _ in plan.values() if c)} pending job(s); running and finished jobs "
          f"are not touched")


def cmd_annotate(a) -> int:
    data = load_queue(a.queue)
    plan = annotate_plan(data)
    print_annotate(data, plan)
    if not a.apply:
        print("\n(dry run: nothing written; add --apply to write these changes under the queue lock)")
        return 0

    def change(latest):
        again = annotate_plan(latest)
        if {k: v[0] for k, v in again.items()} != {k: v[0] for k, v in plan.items()}:
            return "the queue changed since the diff was printed; nothing written, run annotate again"
        for j in latest["jobs"]:
            if j["id"] in plan:
                j.update(plan[j["id"]][0])
        return None
    err = mutate_queue(a.queue, change)
    if err:
        print(f"ABORTED: {err}", file=sys.stderr)
        return 2
    print("written under the queue lock")
    return 0


# ---------------------------------------------------------------------------------------------------------------------
# snapshot, lock, unlock, preflight
# ---------------------------------------------------------------------------------------------------------------------
def cmd_snapshot(a) -> int:
    ts = utc_now().replace(":", "").replace("-", "")
    dest = a.root / "organic" / "runs" / "171-queue-v2" / "cutover" / ts
    print(f"would copy {a.queue} and {a.locks_file} to {dest}/" if not a.apply else f"copying to {dest}/")
    if not a.apply:
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    with file_lock(a.queue.with_name(a.queue.name + ".lock")):
        shutil.copy2(a.queue, dest / "QUEUE.json")
    with file_lock(a.audit_lock):
        shutil.copy2(a.locks_file, dest / "LOCKS.tsv")
    print(f"snapshot: {dest}")
    return 0


def _cutover_row() -> list[str]:
    now = utc_now()
    return [CUTOVER_TRACK, "claude-171", "ACTIVE", "2026-12-14_171_queue-packing-rewrite", "-", now, now, "-",
            "mac-cpu (whole Mac: queue cutover, see experiments/171-CUTOVER-RUNBOOK.md)",
            "queue cutover: old main runner waits here between jobs; do not reclaim (COORDINATION.md)"]


def cmd_lock(a) -> int:
    row = _cutover_row()
    print("would append ACTIVE row:" if not a.apply else "appending ACTIVE row:", "\t".join(row))
    if not a.apply:
        return 0
    with file_lock(a.audit_lock):
        header, rows = read_locks(a.locks_file)
        if any(r and r[0] == CUTOVER_TRACK and len(r) > 2 and r[2] == "ACTIVE" for r in rows):
            print("already ACTIVE; nothing written")
            return 0
        rows.append(row[: len(header)])
        write_locks(a.locks_file, header, rows)
    return 0


def cmd_unlock(a) -> int:
    print("would release" if not a.apply else "releasing", f"ACTIVE {CUTOVER_TRACK} rows")
    if not a.apply:
        return 0
    with file_lock(a.audit_lock):
        header, rows = read_locks(a.locks_file)
        col = {h: i for i, h in enumerate(header)}
        n = 0
        for r in rows:
            if r and r[0] == CUTOVER_TRACK and r[col["status"]] == "ACTIVE":
                r[col["status"]] = "RELEASED"
                r[col["updated_utc"]] = utc_now()
                n += 1
        write_locks(a.locks_file, header, rows)
    print(f"released {n}")
    return 0


def cmd_preflight(a) -> int:
    """Read-only. Never takes a lock and never writes."""
    data = load_queue(a.queue)
    jobs = data["jobs"]
    ids = [j["id"] for j in jobs]
    term = [j["id"] for j in jobs if j.get("status", "pending") in TERMINAL_STATUSES]
    lr = _legacy.detect(ids, term, root=a.root)
    ok = True
    print("== legacy runners (ps) ==")
    for d in lr.described or ["none"]:
        print("  " + d)
    if lr.bare_pids:
        ok = False
        print(f"  BLOCKER: bare legacy exp_queue.py alive (pids {lr.bare_pids}): `run` refuses to start")
    print("== running jobs ==")
    for j in jobs:
        if j.get("status") == "running":
            kind = "FOREIGN (untouched, counted busy)" if is_foreign(j) else f"ours, attempt {str(j['attempt_id'])[:8]}"
            extra = " [Kaggle: adopt with run --adopt-legacy-kaggle after its runner stops]" \
                if is_foreign(j) and "kaggle" in j else ""
            print(f"  {j['id']} {j.get('resource', 'mac-cpu')} since {j.get('started_utc')}: {kind}{extra}")
    print("== ACTIVE LOCKS.tsv rows ==")
    header, rows = read_locks(a.locks_file)
    col = {h: i for i, h in enumerate(header)}
    for r in rows:
        if len(r) > col["status"] and r[col["status"]] == "ACTIVE":
            print(f"  {r[col['track']]}  {r[col['active_exp']]}  cpu_claim={r[col['cpu_claim']] if col['cpu_claim'] < len(r) else ''}")
    unannotated = [j["id"] for j in jobs if j.get("status", "pending") == "pending"
                   and j.get("resource", "mac-cpu") in MAC and "timing_sensitive" not in j]
    print("== pending Mac jobs without timing_sensitive (run annotate) ==")
    print("  " + (", ".join(unannotated) or "none"))
    if lr.ps_failed:
        ok = False
        print(f"  BLOCKER: process table unreadable ({lr.ps_failed}): `run` refuses to start")
    print("== memory pressure (start the scheduler only at normal) ==")
    try:
        from .local import probe_memory_pressure
    except ImportError:
        from expq.local import probe_memory_pressure
    mp = probe_memory_pressure()
    print(f"  {mp}" + ("" if mp == "normal" else "  <- the scheduler starts no Mac job until it is normal again"))
    if mp == "critical":
        ok = False
    strict = [j["id"] for j in jobs if j.get("status", "pending") == "pending"
              and isinstance(j.get("gate"), dict) and j["gate"].get("strict")]
    print("== result aggregation ==")
    print("  lenient by default (same results as the old runner on all 71 existing globs); strict only where a gate "
          "says \"strict\": true: " + (", ".join(strict) or "none"))
    print("\nPREFLIGHT", "OK" if ok else "NOT READY")
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------------------------------
# dead foreign jobs and dead runners' lock rows
# ---------------------------------------------------------------------------------------------------------------------
def _release_tracks(a, tracks: set[str], why: str) -> list[str]:
    """ACTIVE rows of these tracks: printed; set RELEASED under .audit.lock with --apply. Returns the rows' starts."""
    header, rows = read_locks(a.locks_file)
    col = {h: i for i, h in enumerate(header)}
    hits = [r for r in rows if r and r[0] in tracks and len(r) > col["status"] and r[col["status"]] == "ACTIVE"]
    for r in hits:
        print(f"  {'releasing' if a.apply else 'would release'} LOCKS row {r[0]} started {r[col['started_utc']]}")
    if not hits:
        print(f"  no ACTIVE LOCKS row for {', '.join(sorted(tracks))}")
    if not a.apply or not hits:
        return []
    with file_lock(a.audit_lock):
        header, rows = read_locks(a.locks_file)
        done = []
        for r in rows:
            if r and r[0] in tracks and len(r) > col["status"] and r[col["status"]] == "ACTIVE":
                r[col["status"]] = "RELEASED"
                r[col["updated_utc"]] = utc_now()
                if "notes" in col and col["notes"] < len(r):
                    r[col["notes"]] = (r[col["notes"]] + "; " if r[col["notes"]] not in ("", "-") else "") + why
                done.append(r[col["started_utc"]])
        write_locks(a.locks_file, header, rows)
    return done


def _ps_rows(a):
    return parse_ps(_default_legacy_ps(run_ps)())


def _live_refs(needles: list[str], rows) -> list[str]:
    me = {os.getpid(), os.getppid()}
    out = []
    for r in rows:
        if r.pid in me or r.zombie or "cutover.py" in r.command:
            continue
        for n in needles:
            if n and re.search(r"(?<![\w.-])" + re.escape(n) + r"(?![\w-])", r.command):
                out.append(f"pid {r.pid}: {r.command[:160]} (mentions {n!r})")
                break
    return out


def cmd_resolve_dead(a) -> int:
    """A foreign running job (old runner or hand_chain) whose process died: record how it ended. Refuses if the job
    is ours (the scheduler polls it) or if any live process still mentions the job id, its log or its run_logged.sh
    arm. Dependants cascade like any finished job; the experiment's INDEX row goes to needs-writeup when nothing of
    it is left (maybe_flag_writeup), and the audit log gets a note."""
    data = load_queue(a.queue)
    job = next((j for j in data["jobs"] if j["id"] == a.job), None)
    if job is None:
        print(f"unknown job {a.job}", file=sys.stderr)
        return 2
    if job.get("status") != "running":
        print(f"{a.job} is {job.get('status')}, not running: nothing to resolve", file=sys.stderr)
        return 2
    if not is_foreign(job):
        print(f"{a.job} belongs to the scheduler (attempt {job.get('attempt_id')}): stop it with the scheduler",
              file=sys.stderr)
        return 2
    exp, stage = job.get("exp_id", ""), str(job.get("stage", ""))
    needles = [a.job, str(job.get("log_path") or "")]
    rows = _ps_rows(a)
    live = _live_refs(needles, rows)
    live += [f"pid {r.pid}: {r.command[:160]} (its run_logged.sh arm)" for r in rows
             if "run_logged.sh" in r.command and exp and exp in r.command and (not stage or stage in r.command.split())]
    if live:
        print(f"REFUSED: {a.job} still has live processes:\n  " + "\n  ".join(live), file=sys.stderr)
        return 3
    now = utc_now()
    patch = {"status": a.status, "fail_reason": f"resolved by hand: {a.reason}", "finished_utc": now}
    print(f"{a.job}: running -> {a.status}; fail_reason {patch['fail_reason']!r}; finished_utc {now}; gate_result cleared")
    tracks = {job.get("track") or f"queue-{a.job}"}
    if job.get("lock_track"):
        tracks.add(job["lock_track"])
    arms = a.root / "experiments" / ".arms"
    stale = [f for f in (arms.glob(f"{exp}.*") if exp and arms.is_dir() else [])
             if f.name.rsplit(".", 1)[-1].isdigit() and not _pid_alive(int(f.name.rsplit(".", 1)[-1]))]
    for f in stale:
        print(f"  {'removing' if a.apply else 'would remove'} stale arm marker {f.name} (pid dead)")
    if not a.apply:
        _release_tracks(a, tracks, "")
        print("\n(dry run: nothing written; add --apply)")
        return 0

    def change(latest):
        cur = next((j for j in latest["jobs"] if j["id"] == a.job), None)
        if cur is None or cur.get("status") != "running" or not is_foreign(cur):
            return None
        cur.update(patch)
        cur.pop("gate_result", None)
        skipped = cascade_skips(latest["jobs"])
        return [dict(j) for j in latest["jobs"]], skipped
    res = mutate_queue(a.queue, change)
    if res is None:
        print("ABORTED: the job changed under us; nothing written", file=sys.stderr)
        return 2
    jobs, skipped = res
    if skipped:
        print(f"  dependants skipped: {', '.join(skipped)}")
    _release_tracks(a, tracks, f"runner died; {a.job} resolved {a.status} by hand {now}")
    for f in stale:
        guard_test_path(f, "arm marker")
        f.unlink(missing_ok=True)
    flagged = maybe_flag_writeup(exp, jobs, root=a.root)
    record_audit_note(exp, f"{a.job} resolved {a.status} by hand after its runner died: {a.reason}", root=a.root)
    print(f"written; INDEX {exp} -> needs-writeup" if flagged else "written")
    return 0


def cmd_release_lock(a) -> int:
    """Release a dead runner's ACTIVE rows of one track (e.g. queue-158). Refuses while a live process mentions the
    track or its rows' scope paths."""
    header, rows = read_locks(a.locks_file)
    col = {h: i for i, h in enumerate(header)}
    scopes = [s for r in rows if r and r[0] == a.job and len(r) > col["status"] and r[col["status"]] == "ACTIVE"
              for s in re.split(r"[;,\s]+", r[col["scope_paths"]] if col["scope_paths"] < len(r) else "")
              if s and s != "-"]
    live = _live_refs([a.job] + [s.rstrip("/") for s in scopes], _ps_rows(a))
    if live:
        print(f"REFUSED: live processes still use {a.job}:\n  " + "\n  ".join(live), file=sys.stderr)
        return 3
    _release_tracks(a, {a.job}, f"released by hand {utc_now()}: its runner died")
    if not a.apply:
        print("\n(dry run: nothing written; add --apply)")
    return 0


ANNOTATED_FIELDS = ("timing_sensitive", "exclusive", "cores", "mem_gb", "match_procs", "approved")


def cmd_rollback_spec(a) -> int:
    """Rollback: put the fields annotate wrote back to their snapshot values (absent in the snapshot -> removed), for
    every job present in both, and release the scheduler's LOCKS rows (identity lock_track + lock_started_utc) of jobs
    that are no longer running. Rows of jobs still running are listed: release them when those jobs end."""
    snap = load_queue(Path(a.job) / "QUEUE.json")
    old = {j["id"]: j for j in snap["jobs"]}

    def diff(jobs):
        out = {}
        for j in jobs:
            o = old.get(j["id"])
            if o is None:
                continue
            ch = {f: (j.get(f, "<absent>"), o.get(f, "<absent>")) for f in ANNOTATED_FIELDS if j.get(f, "<absent>") != o.get(f, "<absent>")}
            if ch:
                out[j["id"]] = ch
        return out
    cur = load_queue(a.queue)
    d = diff(cur["jobs"])
    for jid, ch in d.items():
        print(f"{jid}: " + "; ".join(f"{f} {v[0]} -> {v[1]}" for f, v in ch.items()))
    print(f"{len(d)} job(s) to restore")
    ended = {(j.get("lock_track"), j.get("lock_started_utc")) for j in cur["jobs"]
             if j.get("lock_track") and j.get("attempt_id") and not is_foreign(j) and j.get("status") != "running"}
    still = sorted(j.get("lock_track") for j in cur["jobs"]
                   if j.get("lock_track") and j.get("attempt_id") and not is_foreign(j) and j.get("status") == "running")
    header, rows = read_locks(a.locks_file)
    col = {h: i for i, h in enumerate(header)}
    hits = [r for r in rows if len(r) > col["status"] and r[col["status"]] == "ACTIVE"
            and (r[0], r[col["started_utc"]]) in ended]
    for r in hits:
        print(f"  {'releasing' if a.apply else 'would release'} scheduler LOCKS row {r[0]} started {r[col['started_utc']]}")
    if still:
        print("  still running under the scheduler (release with release-lock after they end): " + ", ".join(still))
    if not a.apply:
        print("\n(dry run: nothing written; add --apply)")
        return 0

    def change(latest):
        for j in latest["jobs"]:
            if j["id"] in d:
                o = old[j["id"]]
                for f in ANNOTATED_FIELDS:
                    if f in o:
                        j[f] = o[f]
                    else:
                        j.pop(f, None)
    mutate_queue(a.queue, change)
    if hits:
        with file_lock(a.audit_lock):
            header, rows = read_locks(a.locks_file)
            for r in rows:
                if len(r) > col["status"] and r[col["status"]] == "ACTIVE" and (r[0], r[col["started_utc"]]) in ended:
                    r[col["status"]] = "RELEASED"
                    r[col["updated_utc"]] = utc_now()
            write_locks(a.locks_file, header, rows)
    print("written")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["preflight", "snapshot", "annotate", "lock", "unlock", "resolve-dead",
                                    "release-lock", "rollback-spec"])
    ap.add_argument("job", nargs="?", help="resolve-dead: the job id; release-lock: the LOCKS.tsv track; "
                    "rollback-spec: the snapshot directory")
    ap.add_argument("--reason", default="", help="resolve-dead: why (recorded in fail_reason)")
    ap.add_argument("--status", choices=["failed", "done"], default="failed", help="resolve-dead: how it ended")
    ap.add_argument("--apply", action="store_true", help="Actually write (default: print only)")
    ap.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    ap.add_argument("--locks-file", type=Path, default=DEFAULT_LOCKS)
    ap.add_argument("--audit-lock", type=Path, default=DEFAULT_AUDIT_LOCK)
    ap.add_argument("--root", type=Path, default=ROOT)
    a = ap.parse_args(argv)
    if a.cmd in ("resolve-dead", "release-lock", "rollback-spec") and not a.job:
        ap.error(f"{a.cmd} needs a {'job id' if a.cmd == 'resolve-dead' else 'track'}")
    if a.cmd == "resolve-dead" and not a.reason:
        ap.error("resolve-dead needs --reason")
    return {"resolve-dead": cmd_resolve_dead, "release-lock": cmd_release_lock, "rollback-spec": cmd_rollback_spec,"preflight": cmd_preflight, "snapshot": cmd_snapshot, "annotate": cmd_annotate, "lock": cmd_lock,
            "unlock": cmd_unlock}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

"""Command line (exp 137 flags; locked --approve/--reset from Codex's 3c5f2b8).

`python3 organic/exp_queue.py ...` lands here through the facade. Phase 1 (store + CLI builder) adds subcommands
(`run`, `add`, `edit`, `move`, `approve`, `reset`, `disable`, `drain`, `stop`, `--plan-only`) and the runner pid lock,
keeping every legacy flag working.

Test mode (QUEUE_TEST=1): refuses any queue / locks / audit-lock / root path that resolves into the live checkout
(store.guard_test_path), checked for the paths each action uses.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from . import budget, writeup
from . import scheduler as _scheduler
from .detach import claude_ancestor
from .planner import select_next_job
from .store import (load_history, DEFAULT_AUDIT_LOCK, DEFAULT_LOCKS, DEFAULT_QUEUE, ROOT, RunnerPidLock, add_job, approve_job, kill_job,
                    clear_control, disable_job, edit_job, guard_test_path, in_test_mode, load_queue, move_job, pidfile_path,
                    reset_job, retry_job, set_capacity, write_control)

SUBCOMMANDS = ("run", "add", "edit", "move", "approve", "reset", "retry", "limit", "disable", "drain", "stop", "status")


def tell_cloud(data: dict[str, Any], job: dict[str, Any], root: Path) -> None:
    """With Kaggle shared with the hourly cloud check, write the kill into the shared record now."""
    cfg = (data.get("defaults") or {}).get("kaggle_share")
    if not isinstance(cfg, dict):
        return
    try:
        from .kshare import BRANCH, Share
        Share("mac", root=root, remote=cfg.get("remote", "private"), branch=cfg.get("branch", BRANCH)).record_kill(job["id"], str(job.get("attempt_id") or ""))
        print("The hourly cloud check has been told.")
    except Exception as exc:  # noqa: BLE001
        print(f"warning: the hourly cloud check could NOT be told ({exc}). If this Mac stops or sleeps before the queue "
              f"publishes the kill, the check can still push parts", file=sys.stderr)


def print_status(data: dict[str, Any], locks_path: Path, run_unapproved: bool) -> None:
    jobs = data["jobs"]
    print(f"{'ID':24s} {'STATUS':10s} {'APPR':5s} {'RES':11s} {'WALL_S':8s} {'GATE / NOTE'}")
    print("-" * 88)
    for j in jobs:
        note = ""
        if j.get("gate_result"):
            gr = j["gate_result"]
            tag = "PASS" if gr["passed"] else "FAIL"
            note = f"gate {tag}: {gr['observed']} {gr['op']} {gr['threshold']}"
        elif j.get("kill_requested") and j.get("status") == "running" and j.get("kaggle"):
            live = [e.get("slug") for e in (j.get("shards_state") or {}).values() if e.get("state") in ("pushing", "running")]
            note = f"KILLED, stop by hand on kaggle.com: {', '.join(live) or 'nothing left'}"
        elif j.get("skip_reason"):
            note = j["skip_reason"]
        elif j.get("fail_reason"):
            note = j["fail_reason"]
        elif j.get("depends_on"):
            note = f"after {','.join(j['depends_on'])}"
        ws = f"{j['wall_s']:.1f}" if "wall_s" in j else "-"
        appr = "yes" if j.get("approved") else "no"
        print(f"{j['id']:24s} {j.get('status', 'pending'):10s} {appr:5s} {j.get('resource', 'mac-cpu'):11s} {ws:8s} {note}")

    nxt, conflicts = select_next_job(jobs, locks_path, run_unapproved=run_unapproved)
    print()
    if nxt:
        print(f"Next eligible job: {nxt['id']} ({nxt.get('exp_id', '')})")
    else:
        print("Next eligible job: none")
    for c in conflicts:
        print(f"  Blocked by lock: {c}")



def guard_args(args: argparse.Namespace) -> None:
    """QUEUE_TEST=1: refuse live paths among those this invocation will use."""
    guard_test_path(args.queue, "queue")
    cmd = getattr(args, "cmd", None)
    if cmd in ("add", "edit", "move", "approve", "reset", "retry", "limit", "disable", "drain", "stop"):
        guard_test_path(pidfile_path(args.queue), "pid file")
        return
    if args.approve or args.reset:
        return
    guard_test_path(args.locks_file, "locks file")
    if args.status or args.dry_run or cmd in ("status", "archive"):
        if cmd == "archive":
            guard_test_path(args.root, "root")
        return
    guard_test_path(args.audit_lock, "audit lock")
    guard_test_path(args.root, "root")
    guard_test_path(pidfile_path(args.queue), "pid file")


def _common(ap: argparse.ArgumentParser, suppress: bool) -> None:
    """Path options, valid before or after the subcommand (the subparser copies default to SUPPRESS so they never
    overwrite a value given before it)."""
    d = (lambda v: argparse.SUPPRESS) if suppress else (lambda v: v)
    ap.add_argument("--queue", type=Path, default=d(DEFAULT_QUEUE))
    ap.add_argument("--locks-file", type=Path, default=d(DEFAULT_LOCKS))
    ap.add_argument("--audit-lock", type=Path, default=d(DEFAULT_AUDIT_LOCK))
    ap.add_argument("--root", type=Path, default=d(ROOT))


def _run_flags(ap: argparse.ArgumentParser, suppress: bool) -> None:
    d = (lambda v: argparse.SUPPRESS) if suppress else (lambda v: v)
    ap.add_argument("--once", action="store_true", default=d(False), help="Run at most one eligible job and exit")
    ap.add_argument("--no-wait", action="store_true", default=d(False),
                    help="Exit immediately if blocked by external locks")
    ap.add_argument("--run-unapproved", action="store_true", default=d(False),
                    help="Allow running jobs with approved=false")
    ap.add_argument("--only", default=d(""), help="Comma-separated job id prefixes: run only those jobs (e.g. a "
                    "second runner for one experiment's Kaggle jobs while the main runner holds the Mac)")
    ap.add_argument("--max-jobs", type=int, default=d(0), help="Stop after running N jobs (0 = unlimited)")
    ap.add_argument("--poll-s", type=float, default=d(None), help="Polling interval in seconds")


def _approve_when_cmd(args: argparse.Namespace) -> int:
    """approve ID with conditions: the scheduler approves the job itself once they all hold (autopilot.py)."""
    when: dict[str, Any] = {}
    if args.cost is not None:
        return _err("a paid job can't be approved for later")
    if args.not_before:
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", args.not_before):
            return _err("--not-before must look like 2026-12-26T00:00:00Z")
        when["not_before"] = args.not_before
    if args.after_file:
        path = Path(args.after_file)
        if path.is_absolute() or ".." in path.parts or path.parts[:2] != ("organic", "runs"):
            return _err("--after-file requires a relative path under organic/runs")
        when["after_file"] = args.after_file
    data = load_history(args.queue)
    ids = {j["id"] for j in data["jobs"]}
    pairs = dict(x.split("=", 1) if "=" in x else (x, "") for x in args.if_verdict)
    if args.job_id not in ids or set(args.after_job) - ids or set(pairs) - ids or not all(pairs.values()):
        return _err("unknown job id, or --if-verdict without a verdict")
    if not isinstance((data.get("defaults") or {}).get("autopilot"), dict):
        return _err("conditions need the autopilot (QUEUE.json defaults.autopilot), which is off")
    if args.after_job:
        when["after_job"] = args.after_job
    if pairs:
        when["if_verdict"] = pairs
    try:
        approve_job(args.queue, args.job_id, retry_no_machine=args.retry_no_machine, when=when)
    except ValueError as exc:
        return _err(f"approve refused: {exc}")
    print(f"{args.job_id} will be approved when {json.dumps(when)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Declarative mtg-rl experiment queue runner (exp 137, 171). With no "
                                 "subcommand it behaves as the legacy serial runner.")
    _common(ap, suppress=False)
    ap.add_argument("--status", action="store_true", help="Print the brief queue summary (use status --full for the full table)")
    ap.add_argument("--brief", action="store_true", help="With --status: ~20-line summary (running, next per machine, "
                    "failures in 24h)")
    ap.add_argument("--dry-run", action="store_true", help="Show the next eligible job without running it")
    _run_flags(ap, suppress=False)
    ap.add_argument("--approve", metavar="JOB_ID", help="Mark a job approved=true in the queue file")
    ap.add_argument("--reset", metavar="JOB_ID", help="Reset a job back to status=pending")
    sub = ap.add_subparsers(dest="cmd")

    def mk(name: str, help_: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_)
        _common(sp, suppress=True)
        return sp

    sp = mk("run", "The scheduler (packing loop); holds the runner pid lock")
    _run_flags(sp, suppress=True)
    sp.add_argument("--until-empty", action="store_true", help="Exit once nothing is pending or running")
    sp.add_argument("--plan-only", action="store_true", help="Print what each tick would start; no launches, no "
                    "writes, no pid lock (shadow run). With --once or --no-wait: one tick")
    sp.add_argument("--allow-attached", action="store_true", help="Start even when launched from a Claude session "
                    "(archiving the session would kill the scheduler; use organic/expq/start_detached.sh instead)")
    sp.add_argument("--adopt-legacy-kaggle", default="", metavar="ID[,ID]", help="Cutover: give these running "
                    "legacy Kaggle jobs an attempt id and adopt them by slug (never re-pushed)")
    sp = mk("add", "Add job(s) from a JSON file (one job, a list, or {\"jobs\": [...]})")
    sp.add_argument("jobfile", type=Path)
    sp.add_argument("--after", metavar="ID", help="Insert right after this job (default: append)")
    sp.add_argument("--skip-existing", action="store_true", help="Skip ids already in the queue (queue_add.py style)")
    sp.add_argument("--approve-cost", type=float, metavar="USD", help="Set approved_cost_usd on the added job(s)")
    sp = mk("edit", "Change spec fields: edit ID key=json-value ...")
    sp.add_argument("job_id", metavar="ID")
    sp.add_argument("pairs", nargs="*", metavar="key=json-value")
    sp.add_argument("--unset", action="append", default=[], metavar="KEY", help="Remove a spec field")
    sp.add_argument("--approve-cost", type=float, metavar="USD",
                    help="The only way to set approved_cost_usd (explicit approval of a paid job)")
    sp = mk("move", "Change a job's place in the order")
    sp.add_argument("job_id", metavar="ID")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--after", metavar="ID")
    g.add_argument("--before", metavar="ID")
    sp = mk("approve", "approved=true")
    sp.add_argument("job_id", metavar="ID")
    sp.add_argument("--cost", type=float, metavar="USD", help="Also set approved_cost_usd")
    sp.add_argument("--not-before", metavar="UTC", help="Approve later, by itself: from this time (2026-12-26T00:00:00Z)")
    sp.add_argument("--after-file", help="Approve when this result file exists under organic/runs")
    sp.add_argument("--after-job", metavar="ID", action="append", default=[], help="... once this job is done")
    sp.add_argument("--if-verdict", metavar="ID=VERDICT", action="append", default=[], help="... if this look gives exactly this verdict")
    sp.add_argument("--retry-no-machine", type=int, metavar="N", default=0, help="A Colab job may start again up to N times "
                    "if it ends because no machine was free, within the same unit cap")
    sp = mk("budget", "Approve an experiment's jobs up to a number of hours, after explicit approval: budget 319 --kaggle-cpu 380 --mac 0 "
            "--bot c1 --by 'approver, 27 Dec'. Without anything: list the budgets")
    sp.add_argument("exp", nargs="?", help="the experiment's number")
    for p in budget.POOLS:
        sp.add_argument(f"--{p}", type=float, metavar="HOURS", help=f"hours of {p} in all; 0 keeps the experiment off it")
    sp.add_argument("--bot", help="the bot its jobs are about; they are held when it goes out of use")
    sp.add_argument("--by", default="", help="who said yes, and when")
    sp.add_argument("--yes", action="store_true", help="do it; without this it only says which waiting jobs it would approve")
    sp.add_argument("--remove", action="store_true")
    sp = mk("limit", "Override one capacity, optionally until a time: limit kaggle_cpu_sessions 4 --until 2026-12-26T00:00:00Z")
    sp.add_argument("key")
    sp.add_argument("value", help="a number, or 'default' to remove the override")
    sp.add_argument("--until", metavar="UTC", default="", help="The override ends by itself at this time")
    sp = mk("retry", "Reset a failed job together with the jobs that were skipped only because of it")
    sp.add_argument("job_id", metavar="ID")
    sp = mk("reset", "Back to pending, runtime fields cleared (refuses active jobs)")
    sp.add_argument("job_id", metavar="ID")
    sp = mk("disable", "status=disabled; dependants are skipped (refuses active jobs)")
    sp.add_argument("job_id", metavar="ID")
    sp.add_argument("--reason", default="")
    sp.add_argument("--replaced-by", metavar="ID", default="", help="The job that took its place; it can't be reset by mistake then")
    sp = mk("kill", "Stop one running job now (the scheduler kills its process group; it ends failed: killed)")
    sp.add_argument("job_id", metavar="ID")
    sp.add_argument("--reason", default="")
    sp.add_argument("--requeue", action="store_true", help="Put it back to pending as it ends, keeping its place "
                    "(e.g. restart with new settings); otherwise it ends failed: killed")
    sp = mk("cleanup", "Files nobody needs any more: lists what may go and what is doubtful (sweep.py; it runs by itself "
            "every 12 hours and after jobs that wrote a lot)")
    sp.add_argument("--long", action="store_true", help="Every item, not only the 40 biggest")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--now", action="store_true", help="Sweep now: deletes the kinds QUEUE.json defaults.cleanup.kinds names")
    sp.add_argument("--restore", metavar="ID", help="Put one thing back from the bin (IDs: organic/runs/queue-v2/cleanup_log.jsonl)")
    sp = mk("peaks", "Memory guard peaks per job (memguard.jsonl) against each job's mem_gb; --apply records "
            "observed_peak_gb (only raises it), which holds a pending job until mem_gb covers it")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--all", action="store_true", help="List finished jobs too (default: pending/running/disabled)")
    sp = mk("status", "Brief queue summary by default; --full for all live jobs")
    sp.add_argument("--full", action="store_true", help="Full live queue and lock status")
    sp.add_argument("--job", metavar="ID", help="Inspect one job, including archived jobs")
    sp.add_argument("--log-lines", type=int, default=0, help="Include up to 40 recent log lines with --job")
    sp = mk("archive", "Archive written-up terminal jobs safely; dry run unless --apply")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--restore", metavar="ID", help="Restore one archived job and its dependencies")
    sp = sub.choices["status"]
    sp.add_argument("--brief", action="store_true", default=argparse.SUPPRESS,
                    help="Running jobs, next pending per machine, failures in the last 24 h")
    mk("drain", "Scheduler: start nothing new, exit when nothing is running")
    sp = mk("stop", "Scheduler: stop running jobs and exit")
    sp.add_argument("--leave-running", action="store_true", help="Exit leaving jobs running for the next scheduler")
    return ap


def _err(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 2


def _parse_pairs(pairs: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in pairs:
        if "=" not in p:
            raise ValueError(f"expected key=json-value, got {p!r}")
        k, v = p.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v   # bare word: a plain string
    return out


def _load_jobfile(path: Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict) and "jobs" in data:
        data = data["jobs"]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(j, dict) for j in data):
        raise ValueError(f"{path}: expected a job object, a list of jobs, or {{'jobs': [...]}}")
    return data


def _edit_cmd(args: argparse.Namespace) -> int:
    try:
        changes = _parse_pairs(args.pairs)
        edit_job(args.queue, args.job_id, changes, unset=tuple(args.unset), approve_cost_usd=args.approve_cost)
    except ValueError as exc:
        return _err(f"edit refused: {exc}")
    print(f"Edited {args.job_id}: {', '.join(sorted(list(changes) + args.unset)) or 'nothing'}")
    return 0


def _add_cmd(args: argparse.Namespace) -> int:
    try:
        jobs = _load_jobfile(args.jobfile)
        have = {j["id"] for j in load_history(args.queue)["jobs"]}
        if args.skip_existing:
            jobs = [j for j in jobs if j.get("id") not in have]
        dup = [j.get("id") for j in jobs if j.get("id") in have]
        if dup:
            return _err(f"add refused: ids already in the queue: {dup}")
        if (Path(args.root) / writeup.NAMES).is_file():
            known = writeup.names_in(args.root)
            nameless = sorted({n for j in jobs if (n := writeup.number(str(j.get("exp_id", ""))))[:3].isdigit() and n not in known})
            if nameless:
                return _err(f"add refused: experiment {', '.join(nameless)} has no plain name and one-line description in {writeup.NAMES}")
        anchor = args.after
        for j in jobs:
            add_job(args.queue, j, after=anchor, approve_cost_usd=args.approve_cost)
            if anchor is not None:
                anchor = j["id"]
    except (ValueError, OSError) as exc:
        return _err(f"add refused: {exc}")
    print(f"Added {[j['id'] for j in jobs] or 'nothing'}")
    return 0


def _budget_cmd(args: argparse.Namespace) -> int:
    from .store import archived_jobs, mutate_queue
    if args.exp:
        caps = {p: h for p in budget.POOLS if (h := getattr(args, p.replace("-", "_"))) is not None}
        if not re.fullmatch(r"\d{3}[a-z]?", args.exp):
            return _err("give the experiment's number, like 319")
        if args.remove:
            mutate_queue(args.queue, lambda d: (d.get("experiments") or {}).pop(args.exp, None))
        elif not args.by or not (caps or args.bot) or any(not 0 <= h < 1e5 for h in caps.values()):
            return _err("a budget needs hours for at least one of " + ", ".join(budget.POOLS) + " (or --bot), and --by: who said yes, and when")
        elif args.bot and args.bot not in budget.bots_now(args.root):
            return _err(f"{args.bot} is not in {budget.BOTS}; in use: {', '.join(sorted(budget.bots_now(args.root))) or 'none'}")
        elif not args.yes:
            trial = load_queue(args.queue)
            budget.set_budget(trial, args.exp, caps | ({"bot": args.bot} if args.bot else {}), args.by)
            print(f"this would approve now: {', '.join(budget.cover(trial, archived_jobs(args.queue))) or 'no waiting job'}\n"
                  "Nothing is changed. Hold one with: edit ID approved=false. Then add --yes")
            return 0
        else:
            mutate_queue(args.queue, lambda d: budget.set_budget(d, args.exp, caps | ({"bot": args.bot} if args.bot else {}), args.by))
    print("\n".join(budget.lines(load_queue(args.queue), archived_jobs(args.queue))))
    return 0


def _peaks_cmd(args: argparse.Namespace) -> int:
    from .hostmem import log_peaks
    from .planner import DEFAULT_MEM_GB
    from .store import mutate_queue
    peaks = log_peaks(args.root / "organic" / "runs" / "queue-v2" / "memguard.jsonl")
    live = ("pending", "running", "disabled", "running-external")
    rows, flagged = [], 0

    def change(data):
        n = 0
        for j in data.get("jobs", []):
            if j.get("id") not in peaks:
                continue
            gb, utc = peaks[j["id"]]
            try:
                rec = float(j.get("observed_peak_gb") or 0)
                booked = float(j["mem_gb"]) if j.get("mem_gb") is not None else DEFAULT_MEM_GB
            except (TypeError, ValueError):
                rec, booked = 0.0, DEFAULT_MEM_GB
            peak = max(gb, rec)
            status = j.get("status", "pending")
            if args.all or status in live:
                rows.append((j["id"], status, booked, peak, "UNDER-BOOKED" if peak > booked else ""))
            if args.apply and gb > rec:
                j["observed_peak_gb"], j["observed_peak_utc"] = gb, utc
                n += 1
        return n
    n = mutate_queue(args.queue, change) if args.apply else change(load_queue(args.queue))
    for jid, status, booked, peak, flag in rows:
        flagged += bool(flag)
        print(f"{jid:28s} {status:10s} mem_gb {booked:5g}  peak {peak:5.2f}  {flag}")
    print(f"{flagged} under-booked" + (f"; recorded {n} peak(s)" if args.apply else " (dry run: --apply records)"))
    return 0


def _control_cmd(args: argparse.Namespace) -> int:
    pid_path = pidfile_path(args.queue)
    if not RunnerPidLock.is_held(pid_path):
        print(f"No scheduler holds {pid_path}; nothing to {args.cmd}.")
        return 0
    write_control(args.queue, args.cmd, leave_running=getattr(args, "leave_running", False))
    print(f"Requested {args.cmd}" + (" (leave running)" if getattr(args, "leave_running", False) else ""))
    return 0


def _run_loop(args: argparse.Namespace, poll_s: float, only: tuple[str, ...], scheduler_mode: bool) -> int:
    """Hold the runner pid lock, then run the scheduler (when it exists) or the legacy serial loop."""
    if scheduler_mode and getattr(args, "plan_only", False):
        return _scheduler.run(args.queue, args.locks_file, args.audit_lock, args.root, poll_s,
                              run_unapproved=args.run_unapproved, only=only, once=args.once, max_jobs=args.max_jobs,
                              no_wait=args.no_wait, plan_only=True)
    if scheduler_mode and not getattr(args, "allow_attached", False) and \
            (not in_test_mode() or os.environ.get("QUEUE_TEST_ATTACHED_CHECK") == "1"):
        try:
            anc = claude_ancestor()
        except Exception as exc:     # can't tell: say so, but don't block a detached start on a ps hiccup
            anc = None
            print(f"[queue] could not check for a Claude ancestor ({exc})", file=sys.stderr)
        if anc:
            print(f"[queue] refusing to start: launched from a Claude session ({anc}); archiving or closing that "
                  f"session would kill the scheduler. Start it detached instead:\n"
                  f"  organic/expq/start_detached.sh organic/runs/queue-v2/supervisor.out\n"
                  f"(or pass --allow-attached to override)", file=sys.stderr)
            return 4
    try:
        lock = RunnerPidLock(pidfile_path(args.queue))
        lock.__enter__()
    except RuntimeError as exc:
        return _err(f"[queue] {exc}")
    try:
        kwargs = dict(run_unapproved=args.run_unapproved, only=only, once=args.once, max_jobs=args.max_jobs,
                      no_wait=args.no_wait)
        entry = getattr(_scheduler, "run", None) if scheduler_mode else None
        if entry is not None:
            clear_control(args.queue)   # a stale drain/stop from an earlier scheduler must not stop this one
            adopt = tuple(x for x in getattr(args, "adopt_legacy_kaggle", "").split(",") if x)
            return entry(args.queue, args.locks_file, args.audit_lock, args.root, poll_s,
                         until_empty=getattr(args, "until_empty", False), adopt_legacy_kaggle=adopt, **kwargs)
        return _scheduler.run_serial(args.queue, args.locks_file, args.audit_lock, args.root, poll_s, **kwargs)
    finally:
        lock.__exit__(None, None, None)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    guard_args(args)
    cmd = args.cmd

    if cmd == "archive":
        from .archive import archive_jobs, restore_job
        from .locks import rotate_locks
        try:
            if args.restore:
                print(f"Restored {restore_job(args.queue, args.restore)} job(s)")
            else:
                print(archive_jobs(args.queue, args.root, apply=args.apply))
                n = rotate_locks(args.locks_file, args.locks_file.with_name(".audit.lock"), apply=args.apply)
                print(f"{'Archived' if args.apply else 'Would archive'} {n} old rows of {args.locks_file.name}.")
        except (ValueError, OSError) as exc:
            return _err(f"archive refused: {exc}")
        return 0
    if cmd == "add":
        return _add_cmd(args)
    if cmd == "edit":
        return _edit_cmd(args)
    if cmd == "move":
        try:
            move_job(args.queue, args.job_id, after=args.after, before=args.before)
        except ValueError as exc:
            return _err(f"move refused: {exc}")
        print(f"Moved {args.job_id}")
        return 0
    if cmd in ("drain", "stop"):
        return _control_cmd(args)
    if cmd == "cleanup":
        from . import sweep
        where = ["--root", str(args.root), "--queue", str(args.queue)]
        if args.restore:
            try:
                return sweep.main(["restore", args.restore, *where])
            except ValueError as exc:
                return _err(f"restore refused: {exc}")
        return sweep.main([*(["run"] if args.now else ["list"]), *where, *(["--long"] if args.long else []), *(["--json"] if args.json else [])])
    if cmd == "peaks":
        return _peaks_cmd(args)
    if cmd == "retry":
        try:
            print(f"Back to pending: {', '.join(retry_job(args.queue, args.job_id))}")
        except ValueError as exc:
            return _err(f"retry refused: {exc}")
        return 0
    if cmd == "budget":
        return _budget_cmd(args)
    if cmd == "limit":
        try:
            set_capacity(args.queue, args.key, None if args.value == "default" else json.loads(args.value), args.until)
        except ValueError as exc:
            return _err(f"limit refused: {exc}")
        print(f"{args.key}: {args.value}{' until ' + args.until if args.until else ''}")
        return 0
    if cmd == "approve" and (args.not_before or args.after_job or args.if_verdict or args.after_file):
        return _approve_when_cmd(args)
    if cmd == "kill":
        action = kill_job(args.queue, args.job_id, args.reason, requeue=args.requeue)
        ok = action == "Kill requested"
        if ok and not RunnerPidLock.is_held(pidfile_path(args.queue)):
            print("warning: no scheduler is running; the kill happens when one starts", file=sys.stderr)
        print(f"{action}: {args.job_id}", file=sys.stdout if ok else sys.stderr)
        job = next((j for j in load_queue(args.queue)["jobs"] if j["id"] == args.job_id), {}) if ok else {}
        if job.get("kaggle"):
            live = [e.get("slug") for e in (job.get("shards_state") or {}).values() if e.get("state") in ("pushing", "running")]
            print("This run pushes no further parts. Kaggle has no working cancel call: stop these by hand on kaggle.com "
                  f"(the job stays running until they end): {', '.join(live) or 'none handed out here'}")
            if args.requeue:
                print("--requeue: once they end, a new run pushes every part again, over any saved results")
            tell_cloud(load_queue(args.queue), job, args.root)
        return 0 if ok else 2

    data = load_queue(args.queue)
    defaults = data.get("defaults", {})
    only = tuple(x for x in args.only.split(",") if x)
    poll_s = float(args.poll_s if args.poll_s is not None else defaults.get("poll_s", 15.0))

    if cmd in ("approve", "reset", "disable") or args.approve or args.reset:
        job_id = getattr(args, "job_id", None) or args.approve or args.reset
        if cmd == "disable":
            action = disable_job(args.queue, job_id, args.reason)
            if args.replaced_by and action == "Disabled":
                edit_job(args.queue, job_id, {"replaced_by": args.replaced_by})
        elif cmd == "reset" or (cmd is None and args.reset):
            action = reset_job(args.queue, job_id)
        else:
            try:
                ok = approve_job(args.queue, job_id, getattr(args, "cost", None), getattr(args, "retry_no_machine", 0) if cmd else 0)
            except ValueError as exc:
                return _err(f"approve refused: {exc}")
            action = "Approved" if ok else "Unknown job"
        success = action in {"Approved", "Reset", "Disabled"}
        print(f"{action} {job_id}", file=sys.stdout if success else sys.stderr)
        return 0 if success else 2

    if cmd == "run":
        return _run_loop(args, poll_s, only, scheduler_mode=True)

    if args.status or cmd == "status":
        if getattr(args, "job", None):
            from .reporting import inspect_job
            return inspect_job(args.queue, args.root, args.job, args.log_lines)
        if not getattr(args, "full", False):
            from .brief import print_brief
            print_brief(data)
            return 0
        print_status(data, args.locks_file, run_unapproved=args.run_unapproved)
        return 0

    if args.dry_run:
        nxt, conflicts = select_next_job(data["jobs"], args.locks_file, run_unapproved=args.run_unapproved, only=only)
        if nxt:
            print(f"DRY-RUN next job: {nxt['id']} (exp={nxt.get('exp_id')}, resource={nxt.get('resource')})")
            print("  command:", nxt.get("command") or nxt.get("kaggle"))
        else:
            print("DRY-RUN: no eligible job right now.")
        for c in conflicts:
            print("  lock conflict:", c)
        return 0

    return _run_loop(args, poll_s, only, scheduler_mode=False)

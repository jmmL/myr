"""Bounded job inspection and evidence summaries for experiment write-ups."""
from __future__ import annotations

import json
from pathlib import Path

from . import writeup
from .store import load_history, resolve_path

EVIDENCE_FIELDS = ("pairs", "score", "ci95", "lower_ci95", "upper_ci95", "sweep", "split", "loss",
                   "seeds", "complete", "ok", "missing_pairs", "conflicting_ranges")
JOB_FIELDS = ("status", "resource", "approved", "description", "depends_on", "started_utc", "finished_utc",
              "exit_code", "wall_s", "cpu_s", "cores", "mem_gb", "fail_reason", "skip_reason", "log_path")


def short(value, limit=250):
    value = " ".join(str(value).split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def gate_lines(job):
    gate = job.get("gate_result") or {}
    if not gate:
        return []
    details = gate.get("details") or {}
    lines = [f"Gate {'PASS' if gate.get('passed') else 'FAIL'}: {gate.get('observed')} "
             f"{gate.get('op', '')} {gate.get('threshold')}"]
    if gate.get("reason"):
        lines.append(short(gate["reason"]))
    fields = [f"{key}={short(details[key], 100)}" for key in EVIDENCE_FIELDS if key in details]
    if fields:
        lines.append(" ".join(fields))
    if details.get("problems"):
        lines.append("Evidence problems: " + short(details["problems"]))
    return lines


def tail(path, count):
    if not path.is_file():
        return []
    with path.open("rb") as stream:
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(max(0, size - 32768))
        lines = stream.read().decode(errors="replace").splitlines()
    return [short(line, 180) for line in lines[-count:]]


def inspect_job(queue, root, job_id, log_lines=0):
    jobs = {j["id"]: j for j in load_history(queue)["jobs"]}
    job = jobs.get(job_id)
    if job is None:
        print(f"Unknown job {job_id}")
        return 1
    print(f"{job_id} ({job.get('exp_id')})")
    for key in JOB_FIELDS:
        if key in job:
            print(f"{key}: {short(job[key])}")
    print("command: " + short(job.get("command") or "", 600))
    for line in gate_lines(job):
        print(line)
    if log_lines > 0 and job.get("log_path"):
        log = resolve_path(job["log_path"], root)
        print(f"Recent log ({log.name}):")
        print("\n".join(tail(log, min(40, log_lines))) or "(no local log)")
    return 0


def job_summary(job, root):
    fields = [f"{job.get('id')} ({job.get('status')}, {job.get('resource')})"]
    for key, label in (("wall_s", "wall h"), ("cpu_s", "CPU h")):
        if isinstance(job.get(key), (int, float)):
            fields.append(f"{label}={job[key]/3600:.3f}")
    if isinstance(job.get("cpu_s"), (int, float)) and job.get("wall_s") and job.get("cores"):
        fields.append(f"mean cores={job['cpu_s']/job['wall_s']:.2f}/{job['cores']}")
    if job.get("exit_code") is not None:
        fields.append(f"exit={job['exit_code']}")
    reason = job.get("fail_reason") or job.get("skip_reason")
    if reason:
        fields.append(short(reason, 160))
    lines = ["- " + " · ".join(fields)]
    lines.extend("  - " + line for line in gate_lines(job))
    if job.get("log_path"):
        path = resolve_path(job["log_path"], root)
        progress = [line for line in tail(path, 40) if "PROGRESS" in line]
        if progress:
            lines.append("  - Last local log progress (may represent one shard): " + progress[-1])
        lines.append("  - Log: `" + str(job["log_path"]) + "`")
    return lines


def evidence_report(row, jobs, root):
    """Facts available without re-running experiments; missing measurements stay explicit."""
    lines = ["## Automated queue evidence", "", "Generated from queue records and existing gate evidence. "
             "Job totals are recorded resource time, which can overlap and may omit remote measurements. "
             "A gate outcome alone does not determine the experiment verdict.", "",
             f"- Experiment: `{row['exp_id']}`", f"- Registry status: `{row['status']}`",
             "- Forecast: " + (row.get("predicted") or "(missing)"),
             "- Recorded outcome: " + (row.get("observed") or "(not yet recorded)"), ""]
    for job in jobs:
        lines.extend(job_summary(job, root))
    lines += ["", "Confirm model, build, opponent, evaluation split, seed, pair counts, hidden-information check, "
              "and decision/record counts against the experiment artifacts before deciding the verdict."]
    return "\n".join(lines) + "\n"


def registry_rows(root):
    import csv
    with (root / "experiments/INDEX.tsv").open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_evidence_report(exp_id, queue, root):
    """Replace only the generated evidence section of a report awaiting write-up."""
    from .store import atomic_write, file_lock
    import re
    directory = root / "experiments"
    if not (directory / "INDEX.tsv").is_file():
        return False
    with file_lock(directory / ".audit.lock"):
        row = next((row for row in registry_rows(root) if row["exp_id"] == exp_id), None)
        if not row or row["status"] != "needs-writeup":
            return False
        jobs = [j for j in load_history(queue)["jobs"] if j.get("exp_id") == exp_id]
        if not jobs or any(j.get("status", "pending") in ("pending", "running", "running-external") for j in jobs):
            return False
        report = writeup.report(row, root)
        if report is None:
            # a draft in a folder git ignores, so that it can't get in the way of the report a thread writes and merges
            drafts = root / writeup.DRAFTS
            drafts.mkdir(exist_ok=True)
            atomic_write(drafts / f"{exp_id}.md", writeup.draft(row, jobs, root))
            return True
        generated = evidence_report(row, jobs, root).replace(str(Path.home()), "~")
        old = report.read_text()
        match = re.search(r"(?m)^## Automated queue evidence\s*\n", old)
        if match:
            following = re.search(r"(?m)^#{1,2} ", old[match.end():])
            end = match.end() + following.start() if following else len(old)
            new = old[:match.start()] + generated.rstrip() + "\n\n" + old[end:]
        else:
            new = old.rstrip() + "\n\n" + generated
        if old.rstrip() != new.rstrip():
            atomic_write(report, new)
            return True
    return False


def mark_running(exp_id, root):
    """Mark a successfully launched queue stage, including remote jobs."""
    import csv
    from .store import atomic_write, file_lock
    directory = root / "experiments"
    index = directory / "INDEX.tsv"
    if not exp_id or not index.is_file():
        return
    with file_lock(directory / ".audit.lock"):
        with index.open(newline="") as stream:
            rows = list(csv.reader(stream, delimiter="\t"))
        if not rows or "exp_id" not in rows[0] or "status" not in rows[0]:
            return
        exp_col, status_col = rows[0].index("exp_id"), rows[0].index("status")
        for row in rows[1:]:
            if len(row) > max(exp_col, status_col) and row[exp_col] == exp_id:
                if row[status_col] in {"planned", "queued", "needs-writeup"}:
                    row[status_col] = "running"
                    atomic_write(index, "".join("\t".join(r) + "\n" for r in rows))
                return

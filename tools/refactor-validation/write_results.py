#!/usr/bin/env python3
"""Inspect or record terminal results for the two queued refactor validations."""
import argparse
import json
from pathlib import Path
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENTS = ROOT / "experiments"
sys.path.insert(0, str(EXPERIMENTS))
import audit

JOBS = {
    "146-encoder-validation": ("146-encoder-visibility", "queued-validation"),
    "152-go-evaluator-pilot": ("152-go-match-runner", "queued-pilot"),
}
TERMINAL = {"done", "failed", "skipped", "disabled"}
MARKER = "## Queued validation result"


def read_json(path, default):
    return json.loads(path.read_text()) if path.is_file() else default


def read_jsonl(path):
    rows = []
    if path.is_file():
        for line in path.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue  # a watchdog can interrupt the very last write
    return rows


def hours(value):
    return f"{value / 3600:.4f} h" if value is not None else "unavailable"


def queue_evidence(job):
    return (
        f"Queue status **{job['status']}**. Started {job.get('started_utc', 'unavailable')}. "
        f"Finished {job.get('finished_utc', 'unavailable')}. "
        f"Wall time {hours(job.get('wall_s'))}.\n\n"
    )


def encoder(job, out, summary):
    events = read_jsonl(out / "go-test.jsonl")
    passes = sorted({e["Test"] for e in events if e.get("Test") and e["Action"] == "pass" and "/" not in e["Test"]})
    failures = sorted({e["Test"] for e in events if e.get("Test") and e["Action"] == "fail"})
    skips = sorted({e["Test"] for e in events if e.get("Test") and e["Action"] == "skip"})
    swap = re.search(r"opponent hidden-card swaps: (\d+), own library redeals: (\d+)",
                     "\n".join(e.get("Output", "") for e in events))
    ok = bool(summary.get("pass") == 1 and job.get("gate_result", {}).get("passed"))
    reason = job.get("fail_reason") or job.get("skip_reason") or ""
    observed = ("Passed all " + str(len(summary["tests"])) + " required tests") if ok else (
        "Queue ended " + job["status"] + (f" ({reason})" if reason else ""))
    if swap:
        observed += f". {swap[1]} opponent swaps and {swap[2]} own-library redeals"
    verdict = "keep" if ok else "discard" if failures else "aborted" if job["status"] in {"skipped", "disabled"} else "inconclusive"
    body = f"**{observed}.** CPU time {hours(summary.get('cpu_s'))}. Learner decisions 0.\n\n"
    if passes:
        body += "Passing tests included " + ", ".join(f"`{name}`" for name in passes) + ".\n\n"
    if failures or skips:
        body += "Failed or skipped tests included " + ", ".join(f"`{name}`" for name in failures + skips) + ".\n\n"
    if failures:
        for event in events:
            output = event.get("Output", "").strip()
            if event.get("Test") in failures and re.search(r"\.go:\d+: ", output):
                body += f"First test failure. `{output.replace(chr(96), '')[:360]}`\n\n"
                break
    body += ("This is a visibility conformance result. There is no competitive gameplay comparison. "
             "The Go evaluator pilot requires this gate.\n")
    return verdict, observed, None, body


def paired_outcomes(rows):
    scores = []
    counts = [0] * 5
    for row in rows:
        for pair in row["games"]:
            points = sum(game["score_twice"] for game in pair)
            counts[points] += 1
            scores.append(points / 4)
    mean = statistics.mean(scores)
    half_width = 1.96 * statistics.stdev(scores) / len(scores)**.5 if len(scores) > 1 else None
    interval = f" ± {half_width:.3f}" if half_width is not None else ""
    return f"{mean:.3f}{interval} over {len(scores)} seat-swapped pairs, five outcome counts {counts}"


def evaluator(job, out, summary):
    rows = summary.get("blocks") or read_json(out / "partial.json", [])
    games = 2 * sum(r["pairs"] for r in rows)
    total_cpu = sum(r["cpu_s"] for r in rows) if rows else None
    go = summary.get("performance", {}).get("go")
    full = summary.get("performance", {}).get("python-full")
    ok = bool(summary.get("pass") == 1 and job.get("gate_result", {}).get("passed"))
    reason = job.get("fail_reason") or job.get("skip_reason") or ""
    if ok and go and full:
        mem = (1 - go["median_peak_rss_mib"] / full["median_peak_rss_mib"]) * 100
        speed = (go["pairs_per_h"] / full["pairs_per_h"] - 1) * 100
        verdict = "diagnostic"
        observed = (f"Matched endings, {mem:+.1f}% memory saving and {speed:+.1f}% throughput change. "
                    f"Pilot target {'met' if summary['met_pilot_target'] else 'missed'}")
    else:
        verdict = "aborted" if job["status"] in {"skipped", "disabled"} else "inconclusive"
        observed = f"Queue ended {job['status']}" + (f" ({reason})" if reason else "")
    body = f"**{observed}.** Accounted CPU time {hours(total_cpu)}. Completed games in saved block summaries {games}. Learner decisions 0.\n\n"
    performance = summary.get("performance")
    if performance:
        body += "| Driver | Peak RSS, median MiB | Pairs/hour | CPU seconds/pair |\n|---|---:|---:|---:|\n"
        for name, value in performance.items():
            body += (f"| {name} | {value['median_peak_rss_mib']:.1f} | "
                     f"{value['pairs_per_h']:.1f} | {value['cpu_s_per_pair']:.1f} |\n")
        body += "\n"
    if ok:
        blocks = [r for r in rows if r["variant"] == "go"]
        body += ("a6 vs a6, cheap search, training decks, seed 21520. "
                 + paired_outcomes(blocks)
                 + ". This engineering pilot compares driver endings. Its sample cannot establish strength or full move parity.\n")
    else:
        partial = sum(len(read_jsonl(path)) for path in out.glob("block-*.jsonl"))
        body += f"Raw output files contain {partial} pair records across all drivers, including repetitions on common deals.\n"
        if job["status"] == "skipped":
            body += "\nThe benchmark did not start. Its encoder prerequisite did not pass.\n"
    return verdict, observed, games, body


def write_result(job, root):
    slug, directory = JOBS[job["id"]]
    exp = job["exp_id"]
    relative = Path("organic/runs") / slug / directory
    out = root / relative
    summary = read_json(out / "summary.json", {})
    evaluate = encoder if job["id"].startswith("146") else evaluator
    verdict, observed, games, body = evaluate(job, out, summary)
    report = root / "experiments" / f"{exp}.md"
    new_section = (f"{MARKER}\n\n" + queue_evidence(job) + body
                   + f"\n[Validation artifacts](../{relative}/) · [Queue log](../{job['log_path']}).\n\n")
    with audit.registry_lock():
        header, rows = audit.read_tsv(root / "experiments/INDEX.tsv")
        row = next(r for r in rows if r[0] == exp)
        cols = {name: i for i, name in enumerate(header)}
        old_text = report.read_text()
        main, sep, tail = old_text.partition("## Auto run log")
        had_writeup = MARKER in main
        if had_writeup:
            main = main.partition(MARKER)[0]
        before_meta, first, rest = main.partition("---\n")
        meta, second, report_body = rest.partition("\n---")
        if first and second:
            meta = re.sub(r"(?m)^status: .+$", f"status: {verdict}", meta, count=1)
            main = before_meta + first + meta + second + report_body
        text = main.rstrip() + "\n\n" + new_section + sep + tail
        if text != old_text:
            temp = report.with_suffix(".results.tmp")
            temp.write_text(text)
            temp.replace(report)
        before = row.copy()
        if row[cols["status"]] in {"planned", "running", "needs-writeup"} or had_writeup:
            row[cols["status"]] = verdict
            row[cols["observed"]] = observed.replace("\t", " ").replace("\n", " ")
            if games is not None:
                row[cols["games"]] = str(games)
            if row != before:
                audit.write_tsv(root / "experiments/INDEX.tsv", header, rows)
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--require-both-terminal", action="store_true")
    args = ap.parse_args()
    queue = read_json(ROOT / "experiments/QUEUE.json", {})
    jobs = {j["id"]: j for j in queue["jobs"]}
    if args.require_both_terminal and any(jobs[job_id]["status"] not in TERMINAL for job_id in JOBS):
        raise SystemExit("Validation jobs are still active or pending")
    for job_id in JOBS:
        job = jobs[job_id]
        status = job.get("status", "pending")
        print(f"{job_id} {status}", flush=True)
        if args.apply and status in TERMINAL:
            print(f"Recorded {write_result(job, ROOT)} for {job['exp_id']}", flush=True)


if __name__ == "__main__":
    main()

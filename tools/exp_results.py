#!/usr/bin/env python3
"""Inspect measured experiment results or prepare factual write-up sections."""
import argparse
import collections
import csv
import re
import statistics
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "organic"))
from expq.reporting import evidence_report, registry_rows, write_evidence_report
from expq.store import load_history
from expq.gates import aggregate_playout_jsonl


def calibration():
    # Historical comparisons were checked by the 21 Dec audit. New forecasts use
    # explicit, identical measurement labels rather than guessing from prose.
    history = ROOT / "experiments/analysis/meta_review_2026-12-21/forecast_table.csv"
    groups = collections.defaultdict(list)
    historical = set()
    if history.exists():
        with history.open(newline="") as stream:
            for row in csv.DictReader(stream):
                if row["metric"] == "paired" and row["valid"] == row["strict"] == row["primary"] == "1" and row["err"]:
                    groups["historical paired " + row["aim"]].append(float(row["err"]))
                    historical.add(row["exp_id"])
    structured = re.compile(r"^metric=([^;]+); value=([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:;|$)")
    skipped = 0
    for row in registry_rows(ROOT):
        if row["exp_id"] in historical or row["status"] not in ("keep", "discard", "diagnostic", "inconclusive"):
            continue
        forecast = structured.match(row.get("predicted", ""))
        observed = structured.match(row.get("observed", ""))
        if forecast and observed and forecast[1] == observed[1]:
            groups[forecast[1]].append(float(observed[2]) - float(forecast[2]))
        else:
            skipped += 1
    print("Calibration (observed minus forecast; negative means below forecast)")
    for label, errors in sorted(groups.items()):
        print(f"  {label}: n={len(errors)}, mean={statistics.mean(errors):+.4f}, "
              f"median={statistics.median(errors):+.4f}")
    print(f"{skipped} completed rows lack a matching structured forecast or audited primary paired comparison.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", nargs="?", help="experiment number or exact id")
    parser.add_argument("--calibration", action="store_true", help="compare audited historical and structured forecasts")
    parser.add_argument("--ready", action="store_true", help="list experiments awaiting write-up")
    parser.add_argument("--write", action="store_true", help="update the generated evidence section for ready experiments")
    parser.add_argument("--match", metavar="GLOB", help="aggregate one comparison's standard match JSONL files")
    parser.add_argument("--first-pair", type=int, default=0)
    parser.add_argument("--pair-count", type=int)
    parser.add_argument("--full", action="store_true", help="print all job evidence rather than the bounded view")
    args = parser.parse_args()
    if args.calibration:
        return calibration()
    if args.match:
        try:
            result = aggregate_playout_jsonl(args.match, ROOT, strict=True,
                                            first_pair=args.first_pair if args.pair_count is not None else None,
                                            pair_count=args.pair_count)
        except (OSError, ValueError) as exc:
            print(f"Invalid match evidence: {exc}", file=sys.stderr)
            return 1
        keys = ("pairs", "score", "ci95", "lower_ci95", "upper_ci95", "sweep", "split", "loss", "seeds", "ok", "problems")
        print(json.dumps({k: result[k] for k in keys if k in result}, indent=2))
        return 0 if result.get("ok") else 1
    queue = ROOT / "experiments/QUEUE.json"
    rows = registry_rows(ROOT)
    if args.ready:
        selected = [r for r in rows if r["status"] == "needs-writeup"]
    elif args.id:
        selected = [r for r in rows if r["exp_id"] == args.id or
                    (args.id.isdigit() and r["exp_id"].split("_")[1] == args.id.zfill(3))]
    else:
        parser.error("give an experiment id, --ready or --match")
    if args.ready or len(selected) != 1:
        print(f"{len(selected)} experiment(s)")
        for row in selected if args.full else selected[:20]:
            print(f"  {row['exp_id']} ({row['status']})")
        if len(selected) > 20 and not args.full:
            print("  … use --full for the complete list")
    if args.write:
        written = sum(write_evidence_report(row["exp_id"], queue, ROOT) for row in selected)
        print(f"Updated {written} generated report section(s)")
    elif not args.ready and len(selected) == 1:
        row = selected[0]
        jobs = [j for j in load_history(queue)["jobs"] if j.get("exp_id") == row["exp_id"]]
        shown = jobs if args.full else jobs[-12:]
        result = evidence_report(row, shown, ROOT)
        if len(result) > 7000 and not args.full:
            result = result[:7000] + "\n… output limited; use --full or inspect a specific job.\n"
        print(result)
        if len(jobs) > len(shown):
            print(f"{len(jobs) - len(shown)} earlier jobs omitted; use --full")
    return 0 if selected or args.ready else 1


if __name__ == "__main__":
    sys.exit(main())

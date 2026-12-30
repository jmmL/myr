#!/usr/bin/env python3
"""Look up one experiment without reading experiments/INDEX.tsv or a whole report (token saving, 21 Dec trial).

  tools/exp_info 237                  INDEX row + report outline (headings, verdict lines) + queue jobs
  tools/exp_info 237 --section result print one report section (heading match, case-insensitive)
  tools/exp_info 237 --fields status,observed
  tools/exp_info --find mulligan a7   rows whose fields contain every word (max 20)
  tools/exp_info --recent 10          the last 10 INDEX rows, one line each

An id is the 3-digit number (237), the full id (2026-12-21_237_...) or part of the slug. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "experiments" / "INDEX.tsv"
LINE_W = 110
FIND_MAX = 20
DEFAULT_OUTPUT_CHARS = 7000


def print_bounded(text: str, full: bool = False) -> None:
    if not full and len(text) > DEFAULT_OUTPUT_CHARS:
        print(text[:DEFAULT_OUTPUT_CHARS] + "\n… truncated; narrow with --fields/--section or use --full")
    else:
        print(text)


def read_index(path: Path = INDEX) -> list[dict[str, str]]:
    csv.field_size_limit(10_000_000)
    with open(path, newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def exp_num(exp_id: str) -> str:
    parts = exp_id.split("_")
    return parts[1] if len(parts) > 2 else ""


def match_rows(rows: list[dict[str, str]], key: str) -> list[dict[str, str]]:
    key = key.strip()
    exact = [r for r in rows if r.get("exp_id") == key]
    if exact:
        return exact
    if key.isdigit():
        return [r for r in rows if exp_num(r.get("exp_id", "")) == f"{int(key):03d}"]
    k = key.lower()
    return [r for r in rows if k in r.get("exp_id", "").lower()]


def one_line(r: dict[str, str], width: int = LINE_W) -> str:
    s = f"{r.get('exp_id', '')}  [{r.get('status', '')}]  {r.get('hypothesis', '')}"
    s = " ".join(s.split())
    return s if len(s) <= width else s[: width - 1] + "…"


def outline(report: Path) -> list[str]:
    """Headings with line numbers, plus up to 3 lines that state a verdict."""
    lines = report.read_text(errors="replace").splitlines()
    out = [f"report: {report.relative_to(ROOT) if report.is_relative_to(ROOT) else report} ({len(lines)} lines)"]
    in_code = False
    for i, ln in enumerate(lines, 1):
        if ln.startswith("```"):
            in_code = not in_code
        elif not in_code and re.match(r"#{1,4} ", ln):
            out.append(f"  {i:5d}  {ln.strip()[:LINE_W]}")
    verdicts = [(i, ln) for i, ln in enumerate(lines, 1) if re.search(r"\bverdict\b", ln, re.I)][:3]
    for i, ln in verdicts:
        out.append(f"  verdict@{i}: {' '.join(ln.split())[:LINE_W]}")
    return out


def section(report: Path, name: str) -> str | None:
    lines = report.read_text(errors="replace").splitlines()
    start: int | None = None
    level = 0
    in_code = False
    for i, ln in enumerate(lines):
        if ln.startswith("```"):
            in_code = not in_code
            continue
        m = None if in_code else re.match(r"(#{1,6}) (.*)", ln)
        if not m:
            continue
        if start is None and name.lower() in m.group(2).lower():
            start, level = i, len(m.group(1))
        elif start is not None and len(m.group(1)) <= level:
            return "\n".join(lines[start:i]).rstrip()
    return "\n".join(lines[start:]).rstrip() if start is not None else None


def report_path(r: dict[str, str]) -> Path | None:
    cand = [r.get("report_file", ""), f"experiments/{r.get('exp_id', '')}.md"]
    for c in cand:
        c = c.strip()
        if c and c != "-" and (ROOT / c).is_file():
            return ROOT / c
    return None


def queue_jobs(exp_id: str, full=False) -> list[str]:
    for name in ("QUEUE.json", "QUEUE.snapshot.json"):
        p = ROOT / "experiments" / name
        if not p.is_file():
            continue
        try:
            jobs = json.loads(p.read_text()).get("jobs", [])
        except ValueError:
            continue
        archive = ROOT / "experiments" / "QUEUE.archive.json"
        if name == "QUEUE.json" and archive.is_file():
            live = {j["id"] for j in jobs}
            historical = json.loads(archive.read_text()).get("jobs", [])
            jobs = [j for j in historical if j["id"] not in live] + jobs
        hits = [j for j in jobs if j.get("exp_id") == exp_id]
        if not hits:
            return []
        out = [f"queue ({name}):"]
        for j in hits if full else hits[:25]:
            note = j.get("fail_reason") or j.get("skip_reason") or ""
            out.append(f"  {j.get('id', ''):26s} {j.get('status', 'pending'):9s} {j.get('resource', 'mac-cpu'):11s} "
                       f"{' '.join(str(note).split())[:50]}")
        if len(hits) > 25 and not full:
            out.append(f"  … {len(hits) - 25} more jobs; inspect a job with exp_queue.py status --job ID")
        return out
    return []


def show(r: dict[str, str], fields: list[str] | None) -> list[str]:
    out = []
    for k, v in r.items():
        if k is None or (fields and k not in fields):
            continue
        v = (v or "").strip()
        if v and v != "-":
            out.append(f"{k}: {v}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("id", nargs="?", help="3-digit number, full exp id, or part of the slug")
    ap.add_argument("--section", metavar="TEXT", help="print the report section whose heading contains TEXT")
    ap.add_argument("--fields", metavar="A,B", help="only these INDEX columns")
    ap.add_argument("--find", nargs="+", metavar="WORD", help="rows containing every word (any column)")
    ap.add_argument("--recent", type=int, metavar="N", help="last N rows, one line each")
    ap.add_argument("--full", action="store_true", help="allow longer report and registry output")
    ap.add_argument("--index", type=Path, default=INDEX, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    rows = read_index(a.index)

    if a.recent:
        print_bounded("\n".join(one_line(r) for r in rows[-a.recent:]), a.full)
        return 0
    if a.find:
        words = [w.lower() for w in a.find]
        hits = [r for r in rows if all(w in "\t".join(v or "" for v in r.values() if isinstance(v, str)).lower()
                                       for w in words)]
        print("\n".join(one_line(r) for r in hits[:FIND_MAX]) or "no match")
        if len(hits) > FIND_MAX:
            print(f"… {len(hits) - FIND_MAX} more; add words to narrow")
        return 0 if hits else 1
    if not a.id:
        ap.print_usage()
        return 2

    hits = match_rows(rows, a.id)
    if not hits:
        print(f"no INDEX row matches {a.id!r}", file=sys.stderr)
        return 1
    if len(hits) > 1 and not a.id.isdigit():
        print(f"{len(hits)} rows match {a.id!r}; give the number or full id:")
        print("\n".join(one_line(r) for r in hits[:FIND_MAX]))
        return 1
    fields = [f.strip() for f in a.fields.split(",")] if a.fields else None
    blocks = []
    for r in hits:
        rep = report_path(r)
        if a.section:
            body = section(rep, a.section) if rep else None
            if body is None:
                print(f"{r['exp_id']}: no section matching {a.section!r}" + ("" if rep else " (no report file)"),
                      file=sys.stderr)
                return 1
            blocks.append(body)
            continue
        block = show(r, fields)
        if not fields:
            block += outline(rep) if rep else ["report: none found"]
            block += queue_jobs(r["exp_id"], a.full)
        blocks.append("\n".join(block))
    print_bounded("\n\n".join(blocks), a.full)
    return 0


if __name__ == "__main__":
    sys.exit(main())

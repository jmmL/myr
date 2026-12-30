#!/usr/bin/env python3
"""Eval daemon for manabot checkpoints (meta review 2026-12-05 §5.8).

Rates every new manabot policy checkpoint under ~/.etude/track with the managym lane's standard screen:
eval_fdn vs the heuristic (= managym's native Heuristic, mheur), seed 29, 100 pairs.
- Every 029-041 report uses these same deals, so a new checkpoint is comparable with all of them by pair.
- Results go to tools/evald/ratings.tsv. Each row is keyed by the checkpoint's sha256 and points at the per-game
  file, so reports can pair against it.

  python3 tools/evald/evald.py import            # adopt existing eval_fdn summaries (no games played)
  python3 tools/evald/evald.py pending           # list checkpoints with no rating
  python3 tools/evald/evald.py run [--max N]     # rate pending checkpoints now (nice 19), then exit
  python3 tools/evald/evald.py watch [--every S] # loop: rate whatever appears, when the machine is free
  python3 tools/evald/evald.py show [PATTERN]    # ratings table, optionally filtered by experiment substring

CPU rules (AGENTS.md LOTO):
- It never plays while an ACTIVE lock in experiments/LOCKS.tsv claims the CPU exclusively.
- It also waits while the 1-minute load average is above 0.75 x cores.
- Games run at nice 19 with 2 workers, about 80 s per checkpoint when the machine is idle.
Skipped: experiments named smoke*, runs whose last checkpoint is before update 5 (throughput benchmarks), update 0,
ema/learner files (raw policies only).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import fcntl
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACK = Path.home() / ".etude" / "track"
TSV = Path(__file__).resolve().parent / "ratings.tsv"
OUT = ROOT / "runs" / "evald"
HEADER = ["sha256", "experiment", "run", "update", "opponent", "seed", "pairs", "score", "ci95", "games_file",
          "source", "utc"]
OPPONENT, SEED, PAIRS = "heuristic", 29, 100
MIN_LAST_UPDATE = 5  # runs whose last checkpoint is earlier are benchmarks
POLICY = re.compile(r"(\d{8})-raw\.safetensors$")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def identify(path: Path) -> tuple[str, str, int] | None:
    """(experiment, run, update) for a raw policy file under ~/.etude/track, else None."""
    m = POLICY.search(path.name)
    if not m:
        return None
    try:
        rel = path.resolve().relative_to(TRACK.resolve())
    except ValueError:
        return None
    parts = rel.parts  # exp/[run/]out/policies/file
    i = parts.index("out")
    exp, run = parts[0], "/".join(parts[1:i]) or "-"
    return exp, run, int(m.group(1))


def checkpoints() -> list[Path]:
    found = glob.glob(str(TRACK / "*" / "out" / "policies" / "*-raw.safetensors")) + \
        glob.glob(str(TRACK / "*" / "*" / "out" / "policies" / "*-raw.safetensors"))
    runs: dict[tuple[str, str], list[tuple[int, Path]]] = {}
    for p in map(Path, found):
        ident = identify(p)
        if ident and not ident[0].startswith("smoke"):
            runs.setdefault(ident[:2], []).append((ident[2], p))
    keep = []
    for (exp, run), items in sorted(runs.items()):
        if max(u for u, _ in items) < MIN_LAST_UPDATE:
            continue  # throughput benchmarks (fdn-w64l2-idle-*, mlx-*, ...), not training runs
        keep += [p for u, p in sorted(items) if u > 0]
    return keep


class Ratings:
    """ratings.tsv under an exclusive flock, so the daemon and `import` never interleave writes."""

    def __enter__(self):
        TSV.parent.mkdir(parents=True, exist_ok=True)
        self.lock = open(TSV.with_suffix(".lock"), "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.rows = []
        if TSV.exists():
            with TSV.open() as f:
                self.rows = list(csv.DictReader(f, delimiter="\t"))
        return self

    def rated(self) -> set[str]:
        return {r["sha256"] for r in self.rows}

    def add(self, row: dict) -> None:
        self.rows.append(row)
        tmp = TSV.with_name(f".{TSV.name}.{os.getpid()}.tmp")
        with tmp.open("w", newline="") as f:
            w = csv.DictWriter(f, HEADER, delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(self.rows)
        tmp.replace(TSV)

    def __exit__(self, *exc):
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        self.lock.close()


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cmd_import(_a) -> int:
    added = 0
    with Ratings() as r:
        have = r.rated()
        for s in sorted(glob.glob(str(ROOT / "runs" / "**" / "summary.json"), recursive=True)):
            try:
                d = json.loads(Path(s).read_text())
            except (OSError, ValueError):
                continue
            if (d.get("opponent"), d.get("seed"), d.get("pairs")) != (OPPONENT, SEED, PAIRS):
                continue
            ck = Path(str(d.get("checkpoint", "")))
            if str(ck).startswith("greedy:") or not ck.exists() or identify(ck) is None:
                continue  # greedy evals are a different mode; moved or deleted checkpoints cannot be keyed
            digest = sha256(ck)
            if digest in have:
                continue
            exp, run, update = identify(ck)
            r.add({"sha256": digest, "experiment": exp, "run": run, "update": update, "opponent": OPPONENT,
                   "seed": SEED, "pairs": PAIRS, "score": d["score"], "ci95": round(d["ci95"], 4),
                   "games_file": str(Path(s).parent.relative_to(ROOT) / "games.jsonl"), "source": "import",
                   "utc": now()})
            have.add(digest)
            added += 1
    print(f"imported {added} ratings")
    return 0


def pending() -> list[Path]:
    with Ratings() as r:
        have = r.rated()
    return [p for p in checkpoints() if sha256(p) not in have]


def cmd_pending(_a) -> int:
    for p in pending():
        print(*identify(p), p, sep="\t")
    return 0


def cpu_free() -> tuple[bool, str]:
    locks = ROOT / "experiments" / "LOCKS.tsv"
    if locks.exists():
        with locks.open() as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if row.get("status") == "ACTIVE" and "exclusive" in (row.get("cpu_claim") or "").lower():
                    return False, f"exclusive CPU lock {row.get('track')} ({row.get('owner')})"
    load, cores = os.getloadavg()[0], os.cpu_count() or 1
    if load > 0.75 * cores:
        return False, f"load {load:.1f} > 0.75 x {cores} cores"
    return True, ""


def rate(path: Path) -> dict:
    exp, run, update = identify(path)
    digest = sha256(path)
    out = OUT / exp / run.replace("/", "_") / f"u{update:05d}-{digest[:8]}"
    if out.exists():  # a previous attempt died part-way: keep it for inspection, use a fresh directory
        out = out.with_name(out.name + f"-{int(time.time())}")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["nice", "-n", "19", "uv", "run", "python", str(ROOT / "managym-pilot" / "eval_fdn.py"), "--out", str(out),
           "--checkpoint", str(path), "--opponent", OPPONENT, "--pairs", str(PAIRS), "--seed", str(SEED),
           "--workers", "2"]
    log = out.with_name(out.name + ".log")
    with log.open("w") as f:
        subprocess.run(cmd, cwd=ROOT / "manabot", stdout=f, stderr=subprocess.STDOUT, check=True)
    d = json.loads((out / "summary.json").read_text())
    return {"sha256": digest, "experiment": exp, "run": run, "update": update, "opponent": OPPONENT, "seed": SEED,
            "pairs": PAIRS, "score": d["score"], "ci95": round(d["ci95"], 4),
            "games_file": str((out / "games.jsonl").relative_to(ROOT)), "source": "evald", "utc": now()}


def cmd_run(a) -> int:
    done = 0
    for p in pending():
        if a.max is not None and done >= a.max:
            break
        ok, why = cpu_free()
        if not ok:
            print(f"paused: {why}")
            return 0
        try:
            row = rate(p)
        except subprocess.CalledProcessError as e:
            print(f"FAILED {p}: exit {e.returncode}", file=sys.stderr)
            continue
        with Ratings() as r:
            if row["sha256"] not in r.rated():
                r.add(row)
        print(f"{row['experiment']}\t{row['run']}\tu{row['update']}\t{row['score']:.3f} ± {row['ci95']:.3f}", flush=True)
        done += 1
    return 0


def cmd_watch(a) -> int:
    while True:
        cmd_run(argparse.Namespace(max=None))
        time.sleep(a.every)


def cmd_show(a) -> int:
    with Ratings() as r:
        rows = [x for x in r.rows if not a.pattern or a.pattern in x["experiment"]]
    rows.sort(key=lambda x: (x["experiment"], x["run"], int(x["update"])))
    print(f"{'experiment':34} {'run':14} {'upd':>4}  score ± ci95   source")
    for x in rows:
        print(f"{x['experiment']:34} {x['run']:14} {int(x['update']):4}  {float(x['score']):.3f} ± {float(x['ci95']):.3f}  {x['source']}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import").set_defaults(f=cmd_import)
    sub.add_parser("pending").set_defaults(f=cmd_pending)
    r = sub.add_parser("run")
    r.add_argument("--max", type=int)
    r.set_defaults(f=cmd_run)
    w = sub.add_parser("watch")
    w.add_argument("--every", type=int, default=600)
    w.set_defaults(f=cmd_watch)
    s = sub.add_parser("show")
    s.add_argument("pattern", nargs="?")
    s.set_defaults(f=cmd_show)
    a = p.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())

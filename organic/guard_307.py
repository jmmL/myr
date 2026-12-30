"""Exp 307's joint strength test: the stop rules beside 301's record, and the match's verdict (report section 5).

  python organic/guard_307.py RUN REF.json [--window 50]    # beside train_a4.py --run RUN; stops it on a rule -> RUN/STOPPED
  python organic/guard_307.py --verdict DIR half [more]     # exit 0 decided (DIR/verdict.json), 10 undecided after the first part

Stop rules, over the last 50 updates against 301's own updates of the same number: rows an update or move entropy more
than 5% off, or value error more than 5% higher. At once: a number that is not finite, row picking not on, or either
set's rows left out much more often than the other's (its kept share more than 0.05 from a half).
Pass: both sets' low ends above 0.49 and the low end of their average above 0.495.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

LOW_SET, LOW_MEAN = 0.49, 0.495
SETS = ("mh3", "fdn")


def updates(run: Path):
    """The updates of 206's kind of run (seg*/log.jsonl) in order, with the games of the whole run after each (a segment's own count starts at 0)."""
    out, before = [], 0
    for f in sorted(run.glob("seg*/log.jsonl")):
        g = 0
        for r in rows(f):
            g = r["games"]
            out.append({**r, "at": before + g})
        before += g
    return out


def rows(log: Path):
    out = []
    for x in log.read_text().splitlines() if log.exists() else []:
        if x.startswith('{"update"'):
            try:
                out.append(json.loads(x))
            except ValueError:   # still being written
                pass
    return out


def check(new, ref, before=0, window=50):
    """Why the run must stop, or None. new: this session's updates; before: updates of earlier sessions.
    ref: [[update, rows, entropy, v_loss], ...], one entry an update of 301's, counted from J2."""
    for r in new:
        bad = [k for k in ("v_loss", "entropy", "kl", "pi_loss") if not math.isfinite(r[k])]
        if bad:
            return f"update {r['update']}: not finite {bad}"
        by = r.get("pick", {}).get("by_pool")
        if not by:
            return "an update learned from every row, or from one set: --pick-rows and both pools must be on"
        if max(abs(x - 0.5) for x in by) > 0.05:
            return f"update {r['update']}: kept shares {by} (MH3, Foundations) are not both near a half"
    if len(new) < window:
        return None
    w = new[-window:]
    lo, hi = before + w[0]["update"], before + w[-1]["update"]
    b = [x for x in ref if lo <= x[0] <= hi]
    if len(b) < window // 2:   # past 301's part of the record
        return None
    for i, (k, both) in enumerate((("rows", True), ("entropy", True), ("v_loss", False)), 1):
        q = (sum(r[k] for r in w) / len(w)) / (sum(x[i] for x in b) / len(b)) - 1
        if q > 0.05 or (both and q < -0.05):
            return f"{k} is {100 * q:+.1f}% from 301's over updates {lo} to {hi}"
    return None


def verdict(parts):
    """parts: [{"mh3": raw_match result, "fdn": ...}, ...] in order. pass / fail / undecided, by section 5's rule."""
    z, r = (1.96 if len(parts) == 1 else 2.24), {}
    for s in SETS:
        n = sum(p[s]["pairs"] for p in parts)
        r[s] = (sum(p[s]["score"] * p[s]["pairs"] for p in parts) / n,
                math.sqrt(sum((p[s]["ci95"] / 1.96 * p[s]["pairs"]) ** 2 for p in parts)) / n, n)
    r["mean"] = (sum(r[s][0] for s in SETS) / 2, math.hypot(*(r[s][1] for s in SETS)) / 2, sum(r[s][2] for s in SETS))
    out = {k: {"score": round(m, 5), "low": round(m - z * e, 5), "high": round(m + z * e, 5), "pairs": n} for k, (m, e, n) in r.items()}
    mark = {**dict.fromkeys(SETS, LOW_SET), "mean": LOW_MEAN}
    v = "pass" if all(out[k]["low"] > mark[k] for k in mark) else \
        "fail" if len(parts) > 1 or any(out[k]["high"] < mark[k] for k in mark) else "undecided"
    return {"verdict": v, "z": z, "marks (low end above)": mark, **out}


def main():
    if sys.argv[1:2] == ["--verdict"]:
        d = Path(sys.argv[2])
        one = lambda s, part: json.loads(next(d.glob(f"{part}_{s}_s*.json")).read_text())   # noqa: E731
        r = verdict([{s: one(s, part) for s in SETS} for part in sys.argv[3:]])
        (d / "verdict.json").write_text(json.dumps(r, indent=1))
        print("[307] strength:", json.dumps(r), flush=True)
        return 10 if r["verdict"] == "undecided" else 0
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("ref")
    ap.add_argument("--window", type=int, default=50)
    ap.add_argument("--poll", type=float, default=20)
    a = ap.parse_args()
    run, ref, parent = Path(a.run), json.loads(Path(a.ref).read_text())["updates"], os.getppid()
    before = json.loads((run / "resume.json").read_text())["before"]
    while os.getppid() == parent:
        why = check(rows(run / "log.jsonl"), ref, before, a.window)
        if why:
            (run / "STOPPED").write_text(why + "\n")
            (run / "STOP").touch()   # train_a4.py saves and stops after its current update
            print("[307] STOP:", why, flush=True)
            return 0
        time.sleep(a.poll)
    return 0


if __name__ == "__main__":
    sys.exit(main())

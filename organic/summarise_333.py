#!/usr/bin/env python3
"""python organic/summarise_333.py DIR: exp 333's Mac trace, from `xctrace export` tables in DIR, as one JSON object.
cpu: seconds of processor samples per thread (Time Profiler). gpu: busy and idle of the Metal state intervals with the
idle gaps by length, and graphics card seconds per encoder label (several can overlap, so they may add to more than busy)."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

BINS = [(5e3, "under 5 us"), (2e4, "5 to 20 us"), (1e5, "20 to 100 us"), (1e6, "0.1 to 1 ms"), (float("inf"), "over 1 ms")]


def rows(path: Path):
    """Each row as {tag: value}: the number where the element has one, else its label. xctrace writes a value once with
    id="N" and later ref="N"."""
    seen = {}
    for _, el in ET.iterparse(str(path), events=("end",)):
        if el.tag != "row":
            continue
        for sub in el.iter():   # document order, so a ref always follows its id
            if sub.get("id"):
                text = (sub.text or "").strip()
                seen[sub.get("id")] = text if text.isdigit() else sub.get("fmt") or text
        row = {}
        for ch in el:
            v = seen.get(ch.get("ref"), "") if ch.get("ref") else seen.get(ch.get("id"), (ch.text or "").strip())
            row.setdefault(ch.tag, v)
        el.clear()
        yield row


def cpu(path: Path):
    by = defaultdict(float)
    for r in rows(path):
        if r.get("thread") and r.get("weight", "").isdigit():
            by[re.sub(r"\s*0x[0-9a-f]+", "", r["thread"])] += int(r["weight"]) / 1e9
    return {k: round(v, 3) for k, v in sorted(by.items(), key=lambda x: -x[1])[:15]}


def states(path: Path):
    tot, gaps = defaultdict(float), {n: [0, 0.0] for _, n in BINS}
    for r in rows(path):
        d, st = r.get("duration", ""), r.get("gpu-state", "")
        if not d.isdigit():
            continue
        tot[st] += int(d) / 1e9
        if st == "Idle":
            name = next(n for top, n in BINS if int(d) < top)
            gaps[name][0] += 1
            gaps[name][1] += int(d) / 1e9
    return {"seconds": {k: round(v, 3) for k, v in tot.items()}, "idle_gaps_count_seconds": {k: [n, round(s, 3)] for k, (n, s) in gaps.items()}}


def labels(path: Path):
    by, n = defaultdict(float), defaultdict(int)
    for r in rows(path):
        d = r.get("duration", "")
        if d.isdigit():
            key = " | ".join(re.sub(r"0x[0-9a-f]+|\d{3,}", "#", r[k]) for k in ("process", "gpu-channel-name", "metal-nesting-level", "formatted-label", "metal-object-label") if r.get(k))[:160]
            by[key] += int(d) / 1e9
            n[key] += 1
    return [{"what": k, "seconds": round(v, 3), "count": n[k]} for k, v in sorted(by.items(), key=lambda x: -x[1])[:40]]


def main(d: Path):
    out = {}
    for key, name, f in (("cpu_seconds_by_thread", "cpu.time-profile.xml", cpu), ("gpu_states", "gpu.metal-gpu-state-intervals.xml", states),
                         ("gpu_seconds_by_label", "gpu.metal-gpu-intervals.xml", labels)):
        try:
            out[key] = f(d / name)
        except Exception as ex:   # noqa: BLE001 - one missing table must not lose the others
            out[key] = {"error": f"{type(ex).__name__}: {ex}"}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

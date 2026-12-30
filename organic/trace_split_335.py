#!/usr/bin/env python3
"""python organic/trace_split_335.py TIMELINE.sqlite[.xz]: one update's Nsight timeline (exps 325, 333, 335) split by cause, as JSON.
stages: each stage's length, how long the card worked in it and how long it had nothing. learn: the card's kernel time by kind of
work, copies, and the main and backward threads' time inside calls to the card, by call. Waiting calls are those whose length is
waiting for the card (cudaEventSynchronize and the like); whether a wait spins has to come from the threads' processor time."""
import json
import lzma
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict

import numpy as np

KINDS = [("attention", r"fmha|attention"), ("matrix multiplication", r"gemm|gemv|^Kernel2$|bmm"), ("other compiled steps", r"triton")]


def kind(name):
    return next((k for k, r in KINDS if re.search(r, name, re.I)), "the rest")


def union(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    return np.array(out, np.int64).reshape(-1, 2)


def inside(u, a, b):
    return int(np.clip(np.minimum(u[:, 1], b) - np.maximum(u[:, 0], a), 0, None).sum())


def split(db):
    c = sqlite3.connect(db)
    q = lambda s: c.execute(s).fetchall()   # noqa: E731
    tables = {x for x, in q("SELECT name FROM sqlite_master")}
    text = "COALESCE(e.text, (SELECT value FROM StringIds WHERE id = e.textId))"
    marks = q(f"SELECT {text}, e.start, e.end, e.globalTid FROM NVTX_EVENTS e WHERE e.eventType = 59 AND e.end IS NOT NULL")
    kern = q("SELECT s.value, k.start, k.end FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds s ON s.id = k.shortName")
    copies = [x for t in ("MEMCPY", "MEMSET") if f"CUPTI_ACTIVITY_KIND_{t}" in tables for x in q(f"SELECT start, end FROM CUPTI_ACTIVITY_KIND_{t}")]
    busy = union([k[1:] for k in kern] + copies)
    sec = lambda ns: round(ns / 1e9, 3)   # noqa: E731
    out = {"stages": {}}
    for name in ("copy", "targets", "upload", "learn", "export"):
        for _, a, b, tid in [m for m in marks if m[0] == name]:
            on = inside(busy, a, b)
            out["stages"][name] = {"seconds": sec(b - a), "card_busy": sec(on), "card_idle": sec(b - a - on)}
            if name == "learn":
                main, lo, hi = tid, a, b
    by, n = defaultdict(int), defaultdict(int)
    for name, a, b in kern:
        if lo <= a < hi:
            by[kind(name)] += b - a
            n[kind(name)] += 1
    total = sum(by.values())
    out["learn"] = {"kernel_s": {k: [sec(v), n[k], round(v / total, 3)] for k, v in sorted(by.items(), key=lambda x: -x[1])},
                    "copies_s": sec(sum(b - a for a, b in copies if lo <= a < hi))}
    calls = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for name, a, b, tid in q("SELECT s.value, r.start, r.end, r.globalTid FROM CUPTI_ACTIVITY_KIND_RUNTIME r JOIN StringIds s ON s.id = r.nameId"):
        if lo <= a < hi:
            x = calls["main" if tid == main else "backward or other"][re.sub(r"_v\d+$", "", name)]
            x[0] += b - a
            x[1] += 1
    out["learn"]["calls_s"] = {t: {k: [sec(v[0]), v[1]] for k, v in sorted(d.items(), key=lambda x: -x[1][0])[:8]} for t, d in calls.items()}
    out["learn"]["waiting_calls_s"] = {t: sec(sum(v[0] for k, v in d.items() if "Synchronize" in k)) for t, d in calls.items()}
    top = defaultdict(lambda: [0, 0])
    for name, a, b in kern:
        if lo <= a < hi:
            top[name][0] += b - a
            top[name][1] += 1
    out["learn"]["longest_kernels_ms"] = {k: [round(v[0] / 1e6, 1), v[1]] for k, v in sorted(top.items(), key=lambda x: -x[1][0])[:15]}
    return out


def main(path):
    if not path.endswith(".xz"):
        return split(path)
    with tempfile.NamedTemporaryFile(suffix=".sqlite") as t:
        with lzma.open(path) as f:
            shutil.copyfileobj(f, t)
        t.flush()
        return split(t.name)


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1]), indent=1))

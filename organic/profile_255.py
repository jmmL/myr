"""Exp 255: summarise trace_255.sh's Instruments traces: which PyTorch ops make the learner's GPU work, on complete
post-warm-up steps, and 257's calibration of ioreg "Device Utilization %" against the trace's GPU active share.

  python organic/profile_255.py summary DIR      one JSON object for every <arm>.marks.jsonl in DIR (trace_255.sh)

Inputs per arm (written by trace_255.sh / bench_train.py --mps-signposts --marks):
  <arm>.marks.jsonl                          step boundaries (unix + perf_counter ns), chunk shapes, the result line
  <arm>.<schema>.xml[.gz]                    xctrace exports: metal-gpu-state-intervals, command buffers, signposts
  ioreg_255.jsonl                            profile_250.py sysmon: 1 s samples of ioreg gpu_dev and whole-Mac CPU

Steps: the bench marks each minibatch boundary with a [7, 4099] op (its signpost is found by that shape) followed by
a device sync; step k runs from marker k's end to marker k+1's end. The first WARM steps (Metal shader compiles) and
any step the time limit cut are left out. Op time: signpost intervals overlap (many ops share one command buffer), so
per op type the summary gives the union of its intervals and an "attributed" time that splits every overlap equally
between the intervals in flight (attributed times add up to the union of all intervals); never a plain sum.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_250 import _xctrace_rows  # noqa: E402

WARM = 2             # minibatches left out at the start (shader compiles, allocator growth)
MIN_STEPS = 10       # fewer complete marked steps than this: "insufficient coverage"
CLOCK_MS = 2.0       # p90 marker-vs-boundary clock residual above this: the alignment failed (an error)
MARKER = "[7, 4099]"  # bench_train's marker tensor shape
WIN_S, STRIDE_S = 6.0, 3.0    # 257 calibration windows (overlapping; 6 s since the 21 Dec size caps: ~15 s arms)
MIN_WIN = 3          # windows per arm needed for the calibration
GATE_PTS = 10.0      # median |ioreg - Metal| in percentage points to pass, and the ordering threshold


# ---- xctrace tables -------------------------------------------------------------------------------------------------
def _open(path: Path):
    import gzip
    return gzip.open(path, "rb") if str(path).endswith(".gz") else open(path, "rb")


def iter_rows(path: Path, want=None):
    """Stream (mnemonics, row) from one `xctrace export --xpath ...table[...]` file (.xml or .xml.gz; an export can
    hold several tables, each with its own schema). Values are mapped to columns by position (several columns can
    share an element type, e.g. three <string>s), id/ref values are resolved, and a value is the element's text or,
    for structured values (threads, processes, log metadata), its fmt attribute. `want`: resolve only these columns
    (the others are left out of the row), which keeps memory flat on exports of millions of rows."""
    import xml.etree.ElementTree as ET
    cols: list[str] = []
    tags: list[str] = []
    keep_tags: set[str] = set()
    seen: dict[str, str] = {}
    node = None

    def val(el, deep):
        ref = el.get("ref")
        if ref:
            return seen.get(ref, "")
        t = (el.text or "").strip()
        v = t if t else (el.get("fmt") or "")
        if el.get("id"):
            seen[el.get("id")] = v
        if deep:
            for sub in el.iter():
                if sub is not el and sub.get("id"):
                    st = (sub.text or "").strip()
                    seen[sub.get("id")] = st if st else (sub.get("fmt") or "")
        return v
    with _open(path) as fh:
        for ev, el in ET.iterparse(fh, events=("start", "end")):
            if ev == "start":
                if el.tag == "schema":
                    cols, tags = [], []
                elif el.tag == "node":
                    node = el
                continue
            if el.tag == "col":
                m, e = el.find("mnemonic"), el.find("engineering-type")
                cols.append(m.text if m is not None and m.text else f"c{len(cols)}")
                tags.append(e.text if e is not None and e.text else "")
            elif el.tag == "schema":
                # with `want`, remember ids only of the element types the wanted columns hold
                keep_tags = {t for c, t in zip(cols, tags) if want is None or c in want}
            elif el.tag == "row":
                row = {}
                for c, ch in zip(cols, el):
                    if want is None:
                        row[c] = val(ch, True)
                    elif c in want or ch.tag in keep_tags:
                        v = val(ch, False)
                        if c in want:
                            row[c] = v
                yield cols, row
                el.clear()
                if node is not None:
                    node.remove(el)   # keep the parsed tree from growing with the rows


def table(path: Path):
    """(mnemonics, rows) of one export, all columns resolved (small tables and debugging)."""
    cols: list[str] = []
    rows: list[dict] = []
    for cols, r in iter_rows(path):
        rows.append(r)
    return cols, rows


def _pick(cols, *names, contains=None):
    for n in names:
        if n in cols:
            return n
    if contains:
        for c in cols:
            if contains in c:
                return c
    return None


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


SIGNPOST_COLS = {"time", "start", "start-time", "timestamp", "duration", "name", "signpost-name", "subsystem",
                 "event-type", "identifier", "signpost-id", "message", "start-message"}


def signposts(stem: Path) -> tuple[list[tuple[int, int, str]], dict]:
    """PyTorchMPS signpost intervals (start_ns, end_ns, op key; MARKER for step markers) from the arm's exported
    os-signpost table(s), streamed. Uses a table with durations when there is one, else pairs Begin/End points by
    (name, identifier). Op keys are interned: millions of intervals stay a few hundred MB."""
    debug: dict = {}
    files = sorted(f for f in stem.parent.glob(f"{stem.name}.*signpost*.xml*") if "signpost-arg" not in f.name)
    ivs: list[tuple[int, int, str]] = []
    for f in files:
        if ivs:
            break
        info: dict = {"rows": 0, "sample": [], "mine": 0}
        debug[f.name] = info
        open_: dict = {}
        unpaired_end = 0
        cols: list[str] = []
        c = {}
        for cols, r in iter_rows(f, want=SIGNPOST_COLS):
            if not c:
                c = {"dur": _pick(cols, "duration"), "t": _pick(cols, "start", "start-time", "time", "timestamp"),
                     "name": _pick(cols, "name", "signpost-name"), "sub": _pick(cols, "subsystem"),
                     "msg": _pick(cols, "start-message", "message", contains="message"),
                     "ev": _pick(cols, "event-type", contains="type"),
                     "id": _pick(cols, "identifier", "signpost-id", contains="ident")}
                info["cols"] = cols
                info["used"] = "intervals" if c["dur"] else "paired points"
            info["rows"] += 1
            if len(info["sample"]) < 3:
                info["sample"].append({k: v[:200] for k, v in r.items()})
            name = r.get(c["name"], "") if c["name"] else ""
            if not ((c["sub"] and r.get(c["sub"]) == "PyTorchMPS") or name.startswith("PyTorch")):
                continue
            info["mine"] += 1
            t = _int(r.get(c["t"])) if c["t"] else None
            if t is None:
                continue
            msg = r.get(c["msg"], "") if c["msg"] else ""
            if c["dur"]:
                d = _int(r.get(c["dur"]))
                if d is not None:
                    ivs.append((t, t + d, MARKER if MARKER in msg else sys.intern(op_key(name, msg))))
                continue
            if not (c["ev"] and c["id"]):
                continue
            ev = (r.get(c["ev"]) or "").lower()
            key = (name, r.get(c["id"]))
            if ev.startswith("begin"):
                open_[key] = (t, MARKER if MARKER in msg else sys.intern(op_key(name, msg)))
            elif ev.startswith("end"):
                if key in open_:
                    t0, k = open_.pop(key)
                    ivs.append((t0, t, k))
                else:
                    unpaired_end += 1
        info.update({"unpaired_begin": len(open_), "unpaired_end": unpaired_end, "intervals": len(ivs)})
        if ivs:
            info["first_ns"], info["last_ns"] = min(a for a, _b, _k in ivs), max(b for _a, b, _k in ivs)
    ivs.sort()
    return ivs, debug


def op_key(name: str, msg: str) -> str:
    """aten::<kernel>:<tensors> (id=..) -> the kernel name; copies -> copy:<src>-><dst>[:sync]."""
    if "Copy" in name or re.match(r"(Blit|Mem)Copy", msg):
        m = re.match(r"(Blit|Mem)Copy(Sync)?: (\w+)[:\(].*?--> (\w+)[:\(]", msg)
        if m:
            return f"copy:{m.group(3)}->{m.group(4)}" + (":sync" if m.group(2) else "")
        return "copy:?"
    if "Fallback" in name:
        m = re.match(r"CPU Fallback::([^:( ]+)", msg)
        return "fallback:" + (m.group(1) if m else "?")
    m = re.match(r"aten::([^:( ]+)", msg)
    return m.group(1) if m else (msg[:40] or name or "?")


def gpu_active(stem: Path) -> list[tuple[int, int]]:
    f = Path(f"{stem}.metal-gpu-state-intervals.xml")
    if not f.exists():
        return []
    return sorted((int(r["start-time"]), int(r["start-time"]) + int(r["duration"]))
                  for r in _xctrace_rows(f, ("start-time", "duration", "gpu-state"))
                  if r.get("gpu-state") == "Active" and r.get("start-time") and r.get("duration"))


def overlap(ivs, lo, hi) -> int:
    return sum(max(0, min(b, hi) - max(a, lo)) for a, b in ivs if b > lo and a < hi)


def union(ivs) -> int:
    tot, cur_a, cur_b = 0, None, None
    for a, b in sorted(ivs):
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                tot += cur_b - cur_a
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        tot += cur_b - cur_a
    return tot


def attribute(ivs: list[tuple[int, int, str]]) -> dict[str, float]:
    """Sweep line: each moment's time is split equally between the intervals in flight; returns ns per key."""
    ev = []
    for i, (a, b, k) in enumerate(ivs):
        if b > a:
            ev.append((a, 1, i))
            ev.append((b, -1, i))
    ev.sort()
    out: dict[str, float] = defaultdict(float)
    live: set[int] = set()
    last = None
    for t, kind, i in ev:
        if live and last is not None and t > last:
            share = (t - last) / len(live)
            for j in live:
                out[ivs[j][2]] += share
        last = t
        if kind == 1:
            live.add(i)
        else:
            live.discard(i)
    return out


# ---- one arm --------------------------------------------------------------------------------------------------------
def arm_summary(d: Path, arm: str, ioreg: list[dict]) -> dict:
    stem = d / arm
    out: dict = {"arm": arm}
    marks = [json.loads(x) for x in (d / f"{arm}.marks.jsonl").read_text().splitlines() if x.strip()]
    bounds = [m for m in marks if m["type"] in ("bound", "end")]
    chunks = [m for m in marks if m["type"] == "chunk"]
    res = next((m for m in marks if m["type"] == "result"), None)
    if res:
        out["result"] = {k: res.get(k) for k in ("tag", "torch", "len_chunks", "minibatch", "rows", "wall_s",
                                                  "steady_rows_per_s", "mb_median_s", "chunk_backward", "sdpa")}
    out["bounds_logged"] = len(bounds)
    sp, dbg = signposts(stem)
    out["signpost_tables"] = {k: {x: v.get(x) for x in ("cols", "rows", "mine", "used", "unpaired_begin",
                                                         "unpaired_end")} for k, v in dbg.items()}
    (d / f"{arm}.signpost_debug.json").write_text(json.dumps(dbg, indent=1, default=str)[:200000])
    markers = [(a, b) for a, b, k in sp if k == MARKER]
    ops = [(a, b, k) for a, b, k in sp if k != MARKER]
    out["signposts"], out["markers"] = len(sp), len(markers)
    del sp
    act = gpu_active(stem)
    if not act:
        out["error"] = "no metal-gpu-state-intervals export"
    if len(markers) < WARM + 2 or not bounds:
        out["error"] = out.get("error") or f"too few step markers in the trace ({len(markers)})"
        if act:
            t0, t1 = act[0][0], act[-1][1]
            out["whole_gpu_active_frac"] = round(overlap(act, t0, t1) / max(t1 - t0, 1), 4)
        return out
    # Marker i is boundary i + shift: the trace can miss the first seconds of signposts (25 s smoke, 21 Dec: the
    # first 6 of 35 markers at 17k signposts/s) and the time limit can cut the last ones. The shift whose trace-minus-
    # unix offsets agree best wins; trace clock = unix + offset (a marker ends just before its host timestamp).
    m_end = [b for _a, b in markers]
    n = len(m_end)            # every traced marker has its boundary line (written right after the marker op)
    best = None
    for sh in range(0, len(bounds) - n + 1):
        offs = [m_end[i] - bounds[i + sh]["unix_ns"] for i in range(n)]
        off = statistics.median(offs)
        resid = sorted(abs(o - off) for o in offs)[int(0.9 * (n - 1))]
        if best is None or resid < best[0]:
            best = (resid, sh, n, off)
    if best is None:
        out["error"] = out.get("error") or f"more markers ({n}) than logged boundaries ({len(bounds)})"
        return out
    resid, sh, n, off = best
    out["clock"] = {"pairs": n, "shift": sh, "resid_ms_p90": round(resid / 1e6, 3)}
    if resid / 1e6 > CLOCK_MS:
        out["error"] = out.get("error") or f"markers do not line up with the step boundaries (p90 {resid / 1e6:.1f} ms)"
    i0 = max(WARM - sh, 0)            # first marker of the window (boundary i0 + sh >= WARM)
    if n - 1 - i0 < 1:
        out["error"] = out.get("error") or "no complete steps after warm-up in the trace"
        return out
    lo, hi = m_end[i0], m_end[n - 1]
    steps = n - 1 - i0
    span = hi - lo
    out["steps"] = steps
    out["window_s"] = round(span / 1e9, 2)
    out["coverage"] = "ok" if steps >= MIN_STEPS else "insufficient"
    out["gpu_active_frac"] = round(overlap(act, lo, hi) / span, 4) if span > 0 else None
    sub = Path(f"{stem}.metal-application-command-buffer-submissions.xml")
    if sub.exists():
        ts = [int(r["start-time"]) for r in _xctrace_rows(sub, ("start-time",)) if r.get("start-time")]
        out["command_buffers_per_s"] = round(sum(lo <= t < hi for t in ts) / (span / 1e9), 1)
    # ops inside the window, clipped to it
    w = [(max(a, lo), min(b, hi), k) for a, b, k in ops if b > lo and a < hi]
    out["op_intervals"] = len(w)
    out["op_intervals_per_s"] = round(len(w) / (span / 1e9), 1)
    out["op_union_frac"] = round(union([(a, b) for a, b, _ in w]) / span, 4)
    att = attribute(w)
    per: dict[str, dict] = defaultdict(lambda: {"n": 0, "iv": []})
    for a, b, k in w:
        per[k]["n"] += 1
        per[k]["iv"].append((a, b))
    rows = []
    for k, v in per.items():
        rows.append({"op": k, "n": v["n"], "count_share": round(v["n"] / max(len(w), 1), 4),
                     "union_ms": round(union(v["iv"]) / 1e6, 2), "attributed_ms": round(att.get(k, 0) / 1e6, 2),
                     "attributed_share_of_window": round(att.get(k, 0) / span, 4)})
    rows.sort(key=lambda r: -r["attributed_ms"])
    out["ops_by_time"] = rows[:25]
    by_n = sorted(rows, key=lambda r: -r["n"])
    out["top10_count_share"] = round(sum(r["n"] for r in by_n[:10]) / max(len(w), 1), 4)
    out["top10_by_count"] = [r["op"] for r in by_n[:10]]
    out["top10_time_share"] = round(sum(r["attributed_ms"] for r in rows[:10]) / max(sum(r["attributed_ms"] for r in rows), 1e-9), 4)
    cp = [r for r in rows if r["op"].startswith("copy:")]
    h2d = [r for r in cp if r["op"].startswith("copy:CPU->MPS")]
    out["copies"] = {"count_share": round(sum(r["n"] for r in cp) / max(len(w), 1), 4),
                     "host_to_mps_count_share": round(sum(r["n"] for r in h2d) / max(len(w), 1), 4),
                     "attributed_share_of_window": round(sum(r["attributed_ms"] for r in cp) * 1e6 / span, 4),
                     "sync_n": sum(r["n"] for r in cp if r["op"].endswith(":sync"))}
    # ops started per step: a step with far fewer than the median means the trace dropped signposts mid-run
    per_step = [0] * steps
    j = 0
    starts = sorted(a for a, _b, _k in w)
    for i in range(steps):
        a_, b_ = m_end[i0 + i], m_end[i0 + i + 1]
        while j < len(starts) and starts[j] < a_:
            j += 1
        j0 = j
        while j < len(starts) and starts[j] < b_:
            j += 1
        per_step[i] = j - j0
    med = statistics.median(per_step) if per_step else 0
    out["ops_per_step"] = {"min": min(per_step), "median": med, "max": max(per_step),
                           "short_steps": sum(x < 0.8 * med for x in per_step)}
    # batch shape and host preparation over the window's steps (step k = after boundary k)
    ks = set(range(i0 + sh, n - 1 + sh))   # boundary indices of the window's steps
    ch = [c for c in chunks if c["k"] in ks]
    if ch:
        s = {k: sum(c[k] for c in ch) for k in ("rows", "tok", "tok_pad", "att", "att_pad", "opt", "opt_pad",
                                                 "oatt", "oatt_pad")}
        out["shape"] = {**s, "chunks": len(ch), "tok_pad_ratio": round(s["tok_pad"] / max(s["tok"], 1), 3),
                        "att_pad_ratio": round(s["att_pad"] / max(s["att"], 1), 3),
                        "opt_pad_ratio": round(s["opt_pad"] / max(s["opt"], 1), 3),
                        "oatt_pad_ratio": round(s["oatt_pad"] / max(s["oatt"], 1), 3),
                        "signposted_rows_per_s": round(s["rows"] / (span / 1e9), 1)}
        pl, ph = bounds[i0 + sh]["perf_ns"], bounds[n - 1 + sh]["perf_ns"]
        out["host_prep_frac"] = round(sum(c["t1_perf_ns"] - c["t0_perf_ns"] for c in ch) / max(ph - pl, 1), 4)
    # 257: ioreg vs the trace's active share in overlapping windows (both on the trace clock)
    smp = [(int(r["t"] * 1e9) + off, r["gpu_dev"]) for r in ioreg if "gpu_dev" in r]
    wins = []
    s0 = lo
    while s0 + WIN_S * 1e9 <= hi:
        s1 = s0 + WIN_S * 1e9
        g = [v for t, v in smp if s0 <= t < s1]
        if len(g) >= 0.66 * WIN_S:
            wins.append({"t_s": round((s0 - lo) / 1e9, 1), "metal_pct": round(100 * overlap(act, s0, s1) / (s1 - s0), 1),
                         "ioreg_pct": round(statistics.mean(g), 1), "samples": len(g)})
        s0 += STRIDE_S * 1e9
    out["calibration_windows"] = wins
    return out


def calibration(arms: dict) -> dict:
    """257's gate: median |ioreg - Metal| <= GATE_PTS over all windows, at least MIN_WIN windows in at least two arms,
    and arms whose Metal shares differ by more than GATE_PTS ordered the same way by ioreg."""
    use = {a: v["calibration_windows"] for a, v in arms.items() if len(v.get("calibration_windows", [])) >= MIN_WIN}
    allw = [w for ws in use.values() for w in ws]
    out: dict = {"arms_used": sorted(use), "windows": len(allw)}
    if len(use) < 2:
        return {**out, "verdict": "insufficient", "why": f"need >= {MIN_WIN} windows in >= 2 arms"}
    dis = [abs(w["ioreg_pct"] - w["metal_pct"]) for w in allw]
    med = statistics.median(dis)
    means = {a: (statistics.mean(w["metal_pct"] for w in ws), statistics.mean(w["ioreg_pct"] for w in ws))
             for a, ws in use.items()}
    bad = []
    names = sorted(means)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            (ma, ia), (mb, ib) = means[a], means[b]
            if abs(ma - mb) > GATE_PTS and (ma - mb) * (ia - ib) <= 0:
                bad.append([a, b])
    out.update({"median_abs_disagreement_pts": round(med, 1), "arm_means_metal_ioreg": {a: [round(x, 1) for x in v]
                for a, v in means.items()}, "ordering_violations": bad,
                "verdict": "pass" if med <= GATE_PTS and not bad else "fail"})
    return out


def summary(d: Path) -> dict:
    ioreg = []
    f = d / "ioreg_255.jsonl"
    if f.exists():
        for x in f.read_text().splitlines():
            try:
                ioreg.append(json.loads(x))
            except json.JSONDecodeError:
                pass
    arms = {}
    for m in sorted(d.glob("*.marks.jsonl")):
        arm = m.name[: -len(".marks.jsonl")]
        try:
            arms[arm] = arm_summary(d, arm, ioreg)
        except Exception as e:  # noqa: BLE001 - one broken arm must not hide the others
            arms[arm] = {"arm": arm, "error": f"{type(e).__name__}: {e}"}
    ok = [v for v in arms.values() if v.get("coverage") == "ok"]
    pred = {}
    if ok:
        pred["top10_count_share_min"] = min(v["top10_count_share"] for v in ok)  # prediction: >= 0.60
        b32 = arms.get("b32", {})
        if b32.get("coverage") == "ok":
            pred["b32_host_to_mps_copy_count_share"] = b32["copies"]["host_to_mps_count_share"]  # prediction: >= 0.10
    skipped = []
    if (d / "steps.jsonl").exists():
        for ln in (d / "steps.jsonl").read_text().splitlines():
            try:
                st = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if st.get("skipped"):
                skipped.append({"arm": st.get("step"), "why": st["skipped"]})
    return {"arms": arms, "skipped_arms": skipped, "calibration_257": calibration(arms), "predictions": pred,
            "notes": "signposted runs are diagnostic: rows/s here are not comparable with 250-profile's timings"}


def capped(watch: str, max_mb: float, cmd: list[str], hard_s: float = 900.0, every: float = 2.0) -> int:
    """Run cmd (an xctrace recording); send it one Ctrl-C (SIGINT: xctrace stops and saves the trace up to there)
    once the trace bundle at `watch`, or the fall in free disk since the start, passes max_mb, and SIGTERM after
    hard_s. 21 Dec: one 90 s full-size arm wrote an 11 GB trace. The child gets the default SIGINT action even when
    this job was started with SIGINT ignored (a background job), so the Ctrl-C reaches it."""
    import os
    import shutil
    import signal
    import subprocess
    import time

    def du_mb(p: Path) -> float:
        if not p.exists():
            return 0.0
        tot = 0
        for root, _dirs, files in os.walk(p):
            for f in files:
                try:
                    tot += os.lstat(os.path.join(root, f)).st_blocks * 512
                except OSError:
                    pass
        return tot / 2**20

    def free_mb() -> float:
        return shutil.disk_usage(".").free / 2**20
    f0, t0 = free_mb(), time.time()
    proc = subprocess.Popen(cmd, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    sent = None
    while proc.poll() is None:
        time.sleep(every)
        sz, fell = du_mb(Path(watch)), f0 - free_mb()
        if sent is None and max(sz, fell) > max_mb:
            print(f"[255] size cap: trace {sz:.0f} MB, free disk down {fell:.0f} MB (cap {max_mb:.0f} MB): "
                  "stopping the recording", flush=True)
            proc.send_signal(signal.SIGINT)
            sent = time.time()
        elif time.time() - t0 > hard_s and sent != "term":
            print(f"[255] recording still running after {hard_s:.0f} s: SIGTERM", flush=True)
            proc.terminate()
            sent = "term"
    return proc.returncode


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("summary")
    s.add_argument("dir")
    s.add_argument("--strict", action="store_true", help="exit 1 unless every arm has markers, GPU intervals and "
                   "enough complete steps")
    c = sub.add_parser("capped", help="run an xctrace recording under a size cap (trace_255.sh)")
    c.add_argument("--watch", required=True)
    c.add_argument("--max-mb", type=float, required=True)
    c.add_argument("--hard-s", type=float, default=900.0)
    c.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.mode == "capped":
        cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
        sys.exit(capped(a.watch, a.max_mb, cmd, a.hard_s))
    out = summary(Path(a.dir))
    print(json.dumps(out, indent=1))
    if a.strict and (not out["arms"] or any(v.get("error") or v.get("coverage") != "ok" for v in out["arms"].values())):
        sys.exit(1)


if __name__ == "__main__":
    main()

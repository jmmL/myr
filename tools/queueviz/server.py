#!/usr/bin/env python3
"""Read-only visualiser for the experiment queue (experiments/QUEUE.json, organic/exp_queue.py).

Serves one page (index.html) and /api/state, a JSON snapshot built from:
  - experiments/QUEUE.json      (jobs, their status, start/finish times)
  - experiments/LOCKS.tsv       (ACTIVE locks)
  - job logs and result files   (Kaggle PUSH/STATUS lines, play-out eval *_s<seed>.jsonl rows)
  - `ps`                        (which queue runners are live or waiting to start)

It never writes anything: it does not take QUEUE.json.lock, does not import exp_queue.py (frozen, and under
rewrite), and only opens files for reading. Standard library only; runs on the system python3 (3.9).

    python3 tools/queueviz/server.py            # http://127.0.0.1:8765
    python3 tools/queueviz/server.py --port 9000
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from waits import waits_for  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[2] / "organic" / "expq"))
import writeup  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
QUEUE = ROOT / "experiments" / "QUEUE.json"
LOCKS = ROOT / "experiments" / "LOCKS.tsv"

TERMINAL = {"done", "failed", "skipped", "disabled"}
EXCLUSIVE_RESOURCES = {"mac-gpu", "mac-cpu"}  # mirrors exp_queue.py
SUBCOMMANDS = {"run", "add", "edit", "move", "approve", "reset", "disable", "drain", "stop"}  # exp_queue.py (171)
KAGGLE_SLOTS = 5  # free Kaggle CPU sessions at once (exp 163)
KAGGLE_GPU_SLOTS = 1  # Kaggle GPU sessions at once (queue-v2 kaggle_gpu_sessions); separate quota from the CPU ones
KAGGLE_OVERHEAD_H = 0.2  # push + setup + download per shard
DEFAULT_KAGGLE_PAIRS_PER_H = 30.0
ARENA_EXP = "battlesphere-checks"
ONE_SESSION_MODES = ("build_libs", "probe_cap")  # every other Kaggle mode uses one session per shard
COLAB_DEAD_S = 6 * 3600  # a status file this old with a "running" session is left over, not a live session


# ---------------------------------------------------------------------------------------------- helpers

def parse_ts(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def rpath(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


def load_queue() -> Dict[str, Any]:
    # The runners replace QUEUE.json atomically (os.replace), so a plain read sees a whole file.
    for _ in range(5):
        try:
            data = json.loads(QUEUE.read_text())
            archive = QUEUE.with_name("QUEUE.archive.json")
            if archive.is_file():
                live = {j["id"] for j in data["jobs"]}
                history = json.loads(archive.read_text())["jobs"]
                data["jobs"] = [j for j in history if j["id"] not in live] + data["jobs"]
            # Battlesphere's update checks are queued under experiment 310 (long since finished): show them on their
            # own, so a finished experiment doesn't look live. Display only; the queue file is not touched.
            data["jobs"] = [dict(j, exp_id=ARENA_EXP) if j["id"].startswith("arena-") else j for j in data["jobs"]]
            return data
        except (json.JSONDecodeError, FileNotFoundError) as ex:
            last = ex
            time.sleep(0.2)
    raise RuntimeError(f"cannot read {QUEUE.name}: {last!r}")  # the page keeps the last good copy and says why


def read_locks() -> List[Dict[str, str]]:
    try:
        lines = LOCKS.read_text().splitlines()
    except FileNotFoundError:
        return []
    if not lines:
        return []
    header = lines[0].split("\t")
    rows = []
    for ln in lines[1:]:
        if not ln.strip():
            continue
        parts = ln.split("\t")
        rows.append({h: (parts[i] if i < len(parts) else "") for i, h in enumerate(header)})
    return rows


def tail_lines(path: Path, n: int = 5, max_bytes: int = 65536) -> List[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [ln for ln in data.splitlines() if ln.strip()][-n:]


def newest_mtime(paths: List[Path]) -> Optional[float]:
    best = None
    for p in paths:
        try:
            if p.is_file():
                m = p.stat().st_mtime
                best = m if best is None else max(best, m)
            elif p.is_dir():
                for q in p.iterdir():
                    try:
                        m = q.stat().st_mtime
                    except OSError:
                        continue
                    best = m if best is None else max(best, m)
        except OSError:
            continue
    return best


def score_from_ssl(sw: int, sp: int, lo: int) -> Tuple[float, float]:
    n = sw + sp + lo
    if n == 0:
        return float("nan"), float("nan")
    mean = (sw + 0.5 * sp) / n
    if n < 2:
        return mean, 0.0
    var = (sw * (1 - mean) ** 2 + sp * (0.5 - mean) ** 2 + lo * mean ** 2) / (n - 1)
    return mean, 1.96 * math.sqrt(var / n)


# ---------------------------------------------------------------------------------------------- runners

_PS_CACHE: Dict[str, Any] = {"t": 0.0, "out": None}


def ps_listing() -> Optional[str]:
    """`ps` of every process. Under heavy load ps can be slow or fail; then reuse the last good listing for up to
    3 minutes rather than report 'no runner' (a false 'queue stalled' banner), and return None after that."""
    for timeout in (15, 30):
        try:
            out = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True,
                                 timeout=timeout).stdout
            if out and out.count("\n") > 20:
                _PS_CACHE.update(t=time.time(), out=out)
                return out
        except Exception:
            pass
    if _PS_CACHE["out"] and time.time() - _PS_CACHE["t"] < 180:
        return _PS_CACHE["out"]
    return None


def detect_runners() -> List[Dict[str, Any]]:
    """Live queue runners (python exp_queue.py processes) and waiters (shell loops that start one when a pid exits)."""
    out = ps_listing()
    if out is None:
        raise RuntimeError("could not list processes (ps failed)")
    live, waiting = {}, {}
    hands: List[Dict[str, Any]] = []
    for line in out.splitlines():
        line = line.strip()
        m = re.match(r"(\d+)\s+(.*)", line)
        if not m:
            continue
        pid, cmd = int(m.group(1)), m.group(2)
        hm = re.search(r"hand_chain\.py((?:\s+[\w.-]+)+)\s*$", cmd)
        if hm and "python" in cmd.split()[0].lower() + os.path.basename(cmd.split()[0]).lower():
            ids = hm.group(1).split()
            hands.append({"pid": pid, "only": [], "run_unapproved": True, "state": "live", "hand": True,
                          "jobs": ids, "loop": False, "name": "Started by hand: " + " → ".join(ids)})
            continue
        loop = False
        sm = re.match(r"(?:\S*/)?(?:ba|z)?sh\s+(\S+\.sh)\b(.*)", cmd)
        if sm and "exp_queue.py" not in cmd:
            # A wrapper script (e.g. organic/kaggle_runner_loop.sh <pid>): read it to see which runner it starts.
            try:
                body = rpath(sm.group(1)).read_text()
            except OSError:
                continue
            body = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith("#"))
            if "exp_queue.py" not in body:
                continue
            argv = sm.group(2).split()
            loop = bool(re.search(r"while .*\n(?:.*\n){0,6}.*exp_queue\.py", body))
            if argv and argv[0].isdigit() and 'kill -0 "$1"' in body:
                body = body.replace('kill -0 "$1"', f"kill -0 {argv[0]}")
            cmd = body
        if "exp_queue.py" not in cmd or "queueviz" in cmd:
            continue
        for inv in re.finditer(r"exp_queue\.py([^;'\"&|>\n]*)", cmd):
            args = inv.group(1)
            if "--status" in args or "--dry-run" in args or "--approve" in args or "--reset" in args:
                continue
            words = args.split()
            sub = next((w for w in words if not w.startswith("-") and w in SUBCOMMANDS), None)
            if sub is not None and sub != "run":
                continue  # one-shot commands (add, edit, approve, drain, ...): not runners
            if sub == "run" and "--plan-only" in words:
                continue  # shadow run: starts nothing
            scheduler = sub == "run"
            om = re.search(r"--only[ =](\S+)", args)
            only = tuple(x for x in (om.group(1) if om else "").split(",") if x)
            key = (only, "--run-unapproved" in args)
            exe = cmd.split()[0]
            is_python = "python" in os.path.basename(exe).lower() or exe.endswith("Python")
            if not loop and is_python and cmd.lstrip().split()[1:2] and "exp_queue.py" in cmd.split()[1]:
                live[key] = dict(live.get(key, {}), pid=pid, only=list(only), run_unapproved=key[1], state="live",
                                 scheduler=scheduler,
                                 adopt=re.findall(r"--adopt-legacy-kaggle[ =](\S+)", args))
            else:
                km = re.search(r"kill -0 (\d+)", cmd)
                w = {"pid": pid, "only": list(only), "run_unapproved": key[1], "loop": loop,
                     "state": "waiting", "after_pid": int(km.group(1)) if km else None}
                if km or loop:
                    waiting.setdefault(key, w)
    runners = list(live.values())
    live_pids = {r["pid"] for r in runners}
    for key, w in waiting.items():
        if key in live:
            live[key]["loop"] = live[key].get("loop") or w.get("loop", False)  # a loop wraps the live runner
            continue
        if w["after_pid"] and w["after_pid"] in live_pids:
            runners.append(w)
        elif w.get("loop"):
            w["state"], w["after_pid"] = "live", None  # loop between restarts: idle, will retry
            runners.append(w)
    for r in runners:
        if r["only"]:
            r["name"] = "Runner --only " + ",".join(r["only"])
        else:
            r["name"] = "Main runner"
        if r["only"] and all(o.startswith("k") for o in r["only"]):
            r["name"] = "Kaggle runner"
        elif r["only"]:
            r["name"] = f"Runner for {','.join(r['only']).rstrip('-')} jobs"
        if r.get("scheduler"):
            # exp 171's packing scheduler (`exp_queue.py run`): starts every ready job that fits, side by side. The
            # forecast replays it with pack_scheduler(): pools, cores, memory and match processes as it counts them.
            r["name"] = "Queue scheduler (packs jobs" + (", also watching " + ", ".join(r["adopt"]) if r.get("adopt") else "") + ")" + (" --only " + ",".join(r["only"]) if r["only"] else "")
        r.setdefault("loop", False)
    runners.sort(key=lambda r: (r["state"] != "live", bool(r["only"]), r["pid"]))
    claimed = {jid for h in hands for jid in h["jobs"]}
    for r in runners:
        r["exclude"] = sorted(claimed)
    return runners + hands


def finished_ts(j: Dict[str, Any]) -> Optional[float]:
    """End time of a finished job. Jobs closed by hand or across the queue cutover can lack finished_utc: then use
    started + wall_s, else the last write to its outputs after it started (capped at its time limit)."""
    t = parse_ts(j.get("finished_utc"))
    if t or j.get("status") not in ("done", "failed"):
        return t
    st = parse_ts(j.get("started_utc"))
    if not st:
        return None
    if j.get("wall_s"):
        return st + float(j["wall_s"])
    paths = [rpath(p) for p in j.get("watch_paths", [])] + ([rpath(j["log_path"])] if j.get("log_path") else [])
    m = 0.0
    for p in paths:
        try:
            if p.is_dir():
                for f in p.iterdir():
                    if f.is_file():
                        m = max(m, f.stat().st_mtime)
            elif p.exists():
                m = max(m, p.stat().st_mtime)
        except OSError:
            pass
    cap = st + float(j.get("wall_cap_h") or 24) * 3600
    return min(m, cap) if m > st else None


def runner_takes(r: Dict[str, Any], job: Dict[str, Any]) -> bool:
    if job["id"] in r.get("adopt", ()):
        return True  # queue-v2 scheduler adopted this legacy Kaggle job (--adopt-legacy-kaggle) and polls it
    if r.get("scheduler") and job.get("status") == "running" and job.get("attempt_id"):
        return True  # the scheduler claimed it (attempt_id is written only by claim_job)
    if r.get("hand"):
        return job["id"] in r["jobs"]
    if job["id"] in r.get("exclude", ()):
        return False
    if r["only"] and not job["id"].startswith(tuple(r["only"])):
        return False
    if not r["run_unapproved"] and not job.get("approved", False):
        return False
    return True


# ---------------------------------------------------------------------------------------------- progress

EVAL_FILE_RE = re.compile(r"_s\d+\.jsonl$")


def eval_files(dirs: List[Path], t0: Optional[float], t1: Optional[float], recursive: bool = False) -> List[Path]:
    files = []
    for d in dirs:
        if not d.is_dir():
            continue
        pat = str(d / ("**/*.jsonl" if recursive else "*.jsonl"))
        for f in glob.glob(pat, recursive=recursive):
            if not EVAL_FILE_RE.search(f):
                continue
            try:
                m = os.stat(f).st_mtime
            except OSError:
                continue
            if t0 is not None and m < t0 + 1:
                continue
            if t1 is not None and m > t1 + 900:
                continue
            files.append(Path(f))
    return sorted(set(files))


def read_eval_rows(f: Path) -> List[Dict[str, Any]]:
    rows = []
    try:
        for ln in f.read_text().splitlines():
            ln = ln.strip()
            if ln.startswith("{"):
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return rows


def series_files(files: List[Path]) -> List[Path]:
    """A match split into pair ranges (--start-pair / --end-pair of one --pairs total, one file per range) is one
    series: same folder, same seed suffix, same --pairs. Files written before the job (re)started, or by an earlier
    job of the same match (e.g. its other half on Kaggle, copied back), belong to it too. Returns the given files plus
    every file of their series."""
    out = set(files)
    for f in files:
        rows = read_eval_rows(f)
        if not rows:
            continue
        a = rows[-1].get("args", {}) or {}
        m = EVAL_FILE_RE.search(f.name)
        if not m or not isinstance(a.get("start_pair"), int) or not a.get("pairs"):
            continue
        for g in f.parent.glob("*" + m.group(0)):
            if g in out:
                continue
            ga = (read_eval_rows(g)[-1:] or [{}])[0].get("args", {}) or {}
            if ga.get("pairs") == a.get("pairs") and ga.get("seed") == a.get("seed"):
                out.add(g)
    return sorted(out)


def eval_progress(files: List[Path], started: Optional[float], now: float) -> Optional[Dict[str, Any]]:
    """Pool play-out eval JSONL rows (one row per chunk of pairs) across files. A ranged match's target is its whole
    --pairs total (fix 2026-12-15: 134-main2 showed '175 of 175' from the ranges this job had started, not 1,700 of
    2,000), and ranges not started yet count towards the ETA."""
    seen: Dict[Tuple[str, int, int], Tuple[int, int, int]] = {}
    target = 0
    totals = set()
    per_file = []
    for f in files:
        rows = read_eval_rows(f)
        if not rows:
            continue
        a = rows[-1].get("args", {}) or {}
        sp, ep = a.get("start_pair"), a.get("end_pair")
        rng = (ep - sp) if isinstance(sp, int) and isinstance(ep, int) and ep > sp else None
        done = 0
        # Recent pace: the last three chunks (early chunks can be slow while other processes share the Mac).
        recent = [r for r in rows if r.get("sweep_split_loss") and r.get("wall_s")][-3:]
        rp = sum(sum(r["sweep_split_loss"]) for r in recent)
        wall = (sum(float(r["wall_s"]) for r in recent) / rp) if rp else 0.0  # seconds per pair
        for r in rows:
            sl = r.get("sweep_split_loss")
            if not sl:
                continue
            key = (str(f.parent), int(r.get("pairs_from", 0)), int(r.get("pairs", sum(sl))))
            seen[key] = (int(sl[0]), int(sl[1]), int(sl[2]))
            done += sum(sl)
        if rng:
            target += rng
            if a.get("pairs"):
                totals.add((str(f.parent), int(a.get("seed", 0)), int(a["pairs"])))
        per_file.append({"file": f.name, "done": done, "range": rng, "mtime": f.stat().st_mtime, "s_per_pair": wall})
    if not seen:
        return None
    sw = sum(v[0] for v in seen.values())
    spl = sum(v[1] for v in seen.values())
    lo = sum(v[2] for v in seen.values())
    score, ci = score_from_ssl(sw, spl, lo)
    whole = 0
    if totals and len({t[2] for t in totals}) == 1 and len({(t[0], t[1]) for t in totals}) == 1:
        whole = next(iter(totals))[2]   # one series: its --pairs total (ranges may overlap after re-splits)
        target = whole
    out = {"pairs_done": sw + spl + lo, "pairs_target": target or None, "sweep": sw, "split": spl, "loss": lo,
           "score": score, "ci95": ci, "files": per_file}
    # ETA: each file is one process working through its own pair range at its own pace (seconds per pair from
    # its own chunk timings, counted from its last write), so a process that started or restarted late is not
    # judged by the job's start time.
    if started and target:
        el = max(now - started, 60.0)
        etas = []
        for pf in per_file:
            if pf["range"] and pf["done"] < pf["range"]:
                if pf["done"] > 0:
                    left = pf["range"] - pf["done"]
                    if pf["s_per_pair"] > 0:
                        etas.append(pf["mtime"] + left * pf["s_per_pair"])
                    else:
                        etas.append(started + el * pf["range"] / pf["done"])
                else:
                    etas.append(None)
        known = [e for e in etas if e]
        if whole:
            # a ranged series: the pairs left (including ranges not started yet) at the running processes' pace
            # (chunks can be whole ranges, so in-flight ranges may have no file yet: pace = pairs saved in the
            # last 90 min, counted from the job's own start if that is later)
            win = min(5400.0, max(now - started, 600.0))
            recent = sum(pf["done"] for pf in per_file if now - pf["mtime"] < win)
            left = max(0, whole - out["pairs_done"])
            if recent and left:
                known = etas = [now + left * win / recent]
            elif not left:
                known = etas = [now]
        if known and len(known) == len(etas):
            out["eta"] = max(known)
        elif known:
            out["eta"] = max(known)
            out["eta_partial"] = True
        elif not etas:
            out["eta"] = now
    return out


SHARD_RUNNING = {"running", "pushed", "pushing", "queued", "starting", "unknown", "downloading", "collecting"}
SHARD_DONE = {"complete", "completed", "collected", "done"}
SHARD_ERR = {"error", "failed", "cancelled", "canceled", "lost"}


def kaggle_shards(job: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Per-session spans. Queue-v2 jobs carry shards_state (one entry per session it has handed out); legacy jobs
    are read from the runner's PUSH/STATUS log lines. Shards not handed out yet come back with state 'waiting'."""
    ss = job.get("shards_state")
    if isinstance(ss, dict):
        k = job.get("kaggle") or {}
        n = int(k.get("shards", len(ss) or 1))
        tot = int(k.get("total_pairs") or 0)
        out = []
        for i in range(n):
            p0, p1 = (tot * i // n, tot * (i + 1) // n) if tot else (0, 0)
            x = ss.get(str(i))
            slug = (x or {}).get("slug") or f"{k.get('slug_prefix', job['id'])}-{i}"
            if not x:
                out.append({"slug": slug, "push": None, "p0": p0, "p1": p1, "end": None, "state": "waiting",
                            "last_status": None})
                continue
            st = str(x.get("state", "")).lower()
            push = x.get("pushed_ts") or parse_ts(x.get("pushed_utc")) or x.get("handed_out_ts")
            state = "complete" if st in SHARD_DONE else "error" if st in SHARD_ERR else "running"
            end = parse_ts(x.get("collected_utc")) or (x.get("last_status_ts") if state != "running" else None)
            out.append({"slug": slug, "push": push, "p0": p0, "p1": p1, "end": end, "state": state,
                        "last_status": x.get("last_status_ts")})
        return out
    lp = job.get("log_path")
    if not lp:
        return []
    path = rpath(lp)
    shards: Dict[str, Dict[str, Any]] = {}
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    for ln in text.splitlines():
        m = re.match(r"\[(\S+)\] PUSH (\S+) pairs=\[(\d+),(\d+)\)", ln)
        if m:
            shards[m.group(2)] = {"slug": m.group(2), "push": parse_ts(m.group(1)), "p0": int(m.group(3)),
                                  "p1": int(m.group(4)), "end": None, "state": "running", "last_status": None}
            continue
        m = re.match(r"\[(\S+)\] STATUS (\S+): (.*)", ln)
        if m and m.group(2) in shards:
            s = shards[m.group(2)]
            st = m.group(3).lower()
            s["last_status"] = parse_ts(m.group(1))
            if s["end"] is None:
                if "complete" in st:
                    s["end"], s["state"] = parse_ts(m.group(1)), "complete"
                elif "error" in st or "cancel" in st:
                    s["end"], s["state"] = parse_ts(m.group(1)), "error"
    return sorted(shards.values(), key=lambda s: s["slug"])


def shard_pairs_done(k: Dict[str, Any], slug: str) -> Optional[int]:
    """Pairs a finished Kaggle session really played (a session can stop at its hour cap short of its range)."""
    for f in glob.glob(str(rpath(k.get("out_dir", ".")) / slug / "**" / "summary.json"), recursive=True):
        try:
            sl = json.loads(Path(f).read_text()).get("sweep_split_loss")
        except Exception:
            continue
        if sl:
            return int(sum(sl))
    return None


def kaggle_result(job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    k = job.get("kaggle") or {}
    if not k.get("out_dir") or not k.get("slug_prefix"):
        return None
    dirs = [Path(p) for p in glob.glob(str(rpath(k["out_dir"]) / (k["slug_prefix"] + "*")))]
    sw = sp = lo = 0
    n_sum = 0
    for d in dirs:
        for s in glob.glob(str(d / "**" / "summary.json"), recursive=True):
            try:
                js = json.loads(Path(s).read_text())
            except Exception:
                continue
            sl = js.get("sweep_split_loss")
            if sl:
                sw, sp, lo = sw + sl[0], sp + sl[1], lo + sl[2]
                n_sum += 1
    if n_sum:
        score, ci = score_from_ssl(sw, sp, lo)
        return {"pairs_done": sw + sp + lo, "pairs_target": k.get("total_pairs"), "sweep": sw, "split": sp,
                "loss": lo, "score": score, "ci95": ci, "sessions_reported": n_sum}
    files = eval_files(dirs, None, None, recursive=True)
    return eval_progress(files, None, time.time()) if files else None


# ---------------------------------------------------------------------------------------------- results

SKIP_DIRS = {"data", "ckpt", "ckpts", "checkpoints", "__pycache__", "libs", "box", "shards", "positions", "games"}
_RES_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
# Scan cache lifetimes (21 Dec speed fix): /api/state took > 2 min on a loaded Mac, mostly walking organic/runs for
# every INDEX experiment (~300) because the old 45 s cache had always expired by the next build. Experiments with
# nothing queued or running and no recent change are re-read at most hourly; live and recent ones on every build.
SCAN_TTL_LIVE = 60.0
SCAN_TTL_OLD = 3600.0
_RUNS_LIST: Dict[str, Any] = {"t": 0.0, "by_num": {}}


def run_dirs(num: str) -> List[str]:
    """organic/runs/<num>-* folders, from one listing of organic/runs per minute (the folder is large; ~600 globs over
    it per build were a large share of the build time under load)."""
    if time.time() - _RUNS_LIST["t"] > 60:
        by: Dict[str, List[str]] = {}
        try:
            with os.scandir(ROOT / "organic" / "runs") as it:
                for e in it:
                    m = re.match(r"(\d+)-", e.name)
                    if m and e.is_dir():
                        by.setdefault(m.group(1), []).append(e.path)
        except OSError:
            pass
        _RUNS_LIST.update(t=time.time(), by_num={k: sorted(v) for k, v in by.items()})
    return _RUNS_LIST["by_num"].get(num, [])


def walk_runs(top: str, max_depth: int = 4):
    """os.walk below a run folder, skipping bulky data folders (SKIP_DIRS) and anything deeper than max_depth."""
    topp = Path(top)
    for dp, dns, fns in os.walk(top):
        rel = Path(dp).relative_to(topp)
        dns[:] = [d for d in dns if d not in SKIP_DIRS and len(rel.parts) < max_depth]
        yield dp, rel, fns


SHARD_DIR = re.compile(r"^(?:[prs]\d+|[\w]+-p\d+|eval_search|kaggle)$")


def arm_key(rel: str, name: str) -> str:
    """One label per matchup: drop shard/process/chunk markers from the folder path and the file name."""
    st = re.sub(r"\.jsonl?$", "", name)
    st = re.sub(r"_s\d+$", "", st)
    for pat in (r"_p\d+_\d+$", r"-s\d+[rp]\d+$", r"(_p\d+|-\d+-\d+)$", r"_\d+$", r"(?<=\d)p\d+$"):
        st = re.sub(pat, "", st)
    parts = [x for x in Path(rel).parts if x != "." and not SHARD_DIR.match(x)]
    lab = "/".join(parts + ([] if SHARD_DIR.match(st) or (parts and st == parts[-1]) else [st]))
    return lab


def scan_results(num: str, ttl: float = SCAN_TTL_LIVE) -> List[Dict[str, Any]]:
    """Every match result we can find for an experiment, one entry per arm (matchup), read-only:
    play-out eval JSONL (pooled across the processes of one arm), head-to-head JSON (score/ci95/pairs),
    paired comparison JSON ("arms" with paired_diff_score), and Kaggle shard summaries grouped by job."""
    hit = _RES_CACHE.get(num)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    arms: List[Dict[str, Any]] = []
    jsonl: Dict[Tuple[str, str], List[Path]] = {}
    kag: Dict[str, Dict[str, Any]] = {}
    for top in run_dirs(num):
        for dp, rel, fns in walk_runs(top):
            if len(fns) > 400:
                continue
            km = re.search(r"kaggle/(mtg-rl-[\w-]+?)-(\d+)(/|$)", str(Path(dp).relative_to(ROOT)) + "/")
            for fn in fns:
                f = Path(dp) / fn
                if not f.exists():  # a link to a deleted file, or a file cleared out since the folder was listed
                    continue
                if km:
                    g = kag.setdefault(km.group(1), {"shards": {}, "mtime": 0.0})
                    sh = g["shards"].setdefault(km.group(2), {"summary": None, "files": []})
                    if fn == "summary.json":
                        try:
                            sh["summary"] = json.loads(f.read_text()).get("sweep_split_loss")
                        except Exception:
                            pass
                    elif EVAL_FILE_RE.search(fn):
                        sh["files"].append(f)
                    else:
                        continue
                    g["mtime"] = max(g["mtime"], f.stat().st_mtime)
                    continue
                if EVAL_FILE_RE.search(fn):
                    jsonl.setdefault(("", arm_key(str(rel), fn)), []).append(f)
                elif fn.endswith(".json") and f.stat().st_size < 300_000:
                    try:
                        js = json.loads(f.read_text())
                    except Exception:
                        continue
                    if not isinstance(js, dict):
                        continue
                    lab = (str(rel) + "/" if str(rel) != "." else "") + f.stem
                    mt = f.stat().st_mtime
                    if isinstance(js.get("score"), (int, float)) and isinstance(js.get("ci95"), (int, float)):
                        sl = [js.get("sweep"), js.get("split"), js.get("loss")]
                        arms.append({"label": lab, "score": js["score"], "ci95": js["ci95"],
                                     "pairs_done": js.get("pairs") or (sum(sl) if all(isinstance(x, int) for x in sl) else None),
                                     "pairs_target": js.get("pairs"), "ssl": sl if all(isinstance(x, int) for x in sl) else None,
                                     "kind": "head-to-head", "mtime": mt, "src": str(f.relative_to(ROOT))})
                    elif isinstance(js.get("arms"), dict):
                        for an, a in js["arms"].items():
                            if isinstance(a, dict) and isinstance(a.get("paired_diff_score"), (int, float)):
                                arms.append({"label": f"{an} (paired vs control)", "score": a["paired_diff_score"],
                                             "ci95": a.get("paired_diff_ci95"), "pairs_done": a.get("first_hands"),
                                             "pairs_target": a.get("first_hands"), "kind": "paired", "mtime": mt,
                                             "src": str(f.relative_to(ROOT))})
    for (_, key), files in jsonl.items():
        r = eval_progress(sorted(files), None, time.time())
        if not r:
            continue
        lab = key
        arms.append({"label": lab, "score": r["score"], "ci95": r["ci95"], "pairs_done": r["pairs_done"],
                     "pairs_target": r.get("pairs_target"), "ssl": [r["sweep"], r["split"], r["loss"]],
                     "kind": "play-out match", "mtime": max(f.stat().st_mtime for f in files), "processes": len(files),
                     "src": str(Path(files[0]).parent.relative_to(ROOT))})
    for slug, g in kag.items():
        sw = sp = lo = 0
        nrep = 0
        for sh in g["shards"].values():
            sl = sh["summary"]
            if not sl and sh["files"]:
                r = eval_progress(sh["files"], None, time.time())
                sl = [r["sweep"], r["split"], r["loss"]] if r else None
            if sl:
                sw, sp, lo, nrep = sw + sl[0], sp + sl[1], lo + sl[2], nrep + 1
        if nrep:
            sc, ci = score_from_ssl(sw, sp, lo)
            lab = re.sub(r"^mtg-rl-", "", slug).upper().replace("-", " ", 0)
            arms.append({"label": lab + " (Kaggle)", "score": sc, "ci95": ci, "pairs_done": sw + sp + lo,
                         "pairs_target": None, "ssl": [sw, sp, lo], "kind": "Kaggle match", "mtime": g["mtime"],
                         "sessions_reported": nrep, "sessions": len(g["shards"]),
                         "src": f"organic/runs/{num}-*/kaggle/{slug}-*"})
    for a in arms:
        a["smoke"] = bool(re.search(r"smoke|probe|bench", a["label"], re.I)) or (a.get("pairs_done") or 0) < 10
    arms.sort(key=lambda a: a["label"])
    _RES_CACHE[num] = (time.time(), arms)
    return arms


FINAL_VERDICTS = {"keep", "discard", "inconclusive", "diagnostic", "done", "aborted", "crash"}


def first_score(txt: str) -> Optional[float]:
    for m in re.finditer(r"(?<![\d.])(0\.[3-7]\d{1,3})(?!\d)", txt or ""):
        return float(m.group(1))
    return None


_TRAIN_CACHE: Dict[str, Any] = {}


def scan_training(num: str, ttl: float = SCAN_TTL_LIVE) -> List[Dict[str, Any]]:
    """In-training checks (the trainer's periodic match vs its starting model, `vs_ref` ± ci) from every log.jsonl
    under organic/runs/<num>-*: one curve per training arm, points by games played. Cached `ttl` seconds."""
    hit = _TRAIN_CACHE.get(num)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    curves: Dict[str, Dict[str, Any]] = {}
    for d in run_dirs(num):
        # pruned walk (was an unbounded recursive glob into checkpoint and shard folders)
        logs = [os.path.join(dp, "log.jsonl") for dp, _, fns in walk_runs(d, max_depth=5) if "log.jsonl" in fns]
        for f in logs[:60]:
            try:
                with open(f, errors="replace") as fh:
                    lines = [ln for ln in fh if ln.startswith(('{"update"', '{"args"'))]
            except OSError:
                continue
            c = _klive_one(lines)
            pts = [{"games": e.get("games"), "update": e.get("update"), "score": e["score"], "ci": e.get("ci")}
                   for e in c["evals"] if isinstance(e.get("score"), (int, float))]
            if not pts:
                continue
            label = Path(f).parent.name
            if label in curves and len(curves[label]["points"]) >= len(pts):
                continue
            curves[label] = {"label": label, "points": pts, "src": os.path.relpath(f, ROOT), "live": False,
                             "mtime": os.path.getmtime(f), "games": c.get("games"), "progress": c.get("progress")}
    out = sorted(curves.values(), key=lambda c: c["label"])
    _TRAIN_CACHE[num] = (time.time(), out)
    return out


_TXT_SCORE = re.compile(r"(?:(?<![\w.])([A-Za-z][\w.]{0,14})\s*[:=]?\s*(?:[-=]>\s*)?)?(0\.\d{2,4})\s*(?:±|\+-|\+/-)\s*(0\.\d{2,4})")


def text_scores(observed: str) -> List[Dict[str, Any]]:
    """Fallback when an experiment has no match files: 'score ± ci' figures written in INDEX's observed column."""
    out = []
    for m in _TXT_SCORE.finditer(observed or ""):
        sc, ci = float(m.group(2)), float(m.group(3))
        if not (0.05 < sc < 0.95 and 0 < ci < 0.2):
            continue
        label = m.group(1) or f"result {len(out) + 1}"
        out.append({"label": label + " (from write-up)", "score": sc, "ci95": ci, "pairs_done": None,
                    "pairs_target": None, "ssl": None, "kind": "as written in the experiment log", "mtime": 0,
                    "src": "experiments/INDEX.tsv", "smoke": False, "live": False, "from_text": True})
    return out[:8]


def thread_titles(jobs: List[Dict[str, Any]]) -> Dict[str, str]:
    """Experiment -> the title its thread gave the jobs it submitted (the queue records it on each job)."""
    return {j.get("exp_id"): j.get("exp_name") or j["thread_title"] for j in jobs if j.get("exp_name") or j.get("thread_title")}


def plain_names() -> Dict[str, Any]:
    try:
        return writeup.names((ROOT / "experiments/NAMES.json").read_text(), "")
    except OSError:
        return {}


_OWED: Dict[str, Any] = {"at": float("-inf"), "by": {}}


def owed_writeups(index: Dict[str, Dict[str, str]]) -> Dict[str, str]:
    """{experiment: why its write-up is still owed}, reread at most once a minute (it opens every finished report)."""
    if time.monotonic() - _OWED["at"] > 60:
        try:
            _OWED["by"] = {eid: why for eid, ir in index.items() if (why := writeup.owed(dict(ir, exp_id=eid), ROOT))}
        except (OSError, ValueError, KeyError) as exc:      # the page still builds
            print(f"owed write-ups: {exc!r}", file=sys.stderr)
        _OWED["at"] = time.monotonic()
    return _OWED["by"]


def exp_name(exp_id: Optional[str], ex: Dict[str, Any], titles: Dict[str, str]) -> str:
    """A readable name: explain.json's, else NAMES.json's, else the submitting thread's title, else the slug in words."""
    if exp_id == ARENA_EXP:
        return "Battlesphere update checks"
    named = ex.get("name") or plain_names().get(exp_num(exp_id or ""), {}).get("name")
    if named or titles.get(exp_id):
        return named or titles[exp_id]
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}_\d+_", "", exp_id or "").replace("-", " ")
    for word, proper in (("mh3", "MH3"), ("fdn", "Foundations"), ("gpu", "GPU")):
        slug = re.sub(rf"\b{word}\b", proper, slug)
    return slug[:1].upper() + slug[1:]


def safe_scan(scan, num: str, ttl: float, problems: Dict[str, str]) -> List[Dict[str, Any]]:
    """One experiment's unreadable result files must cost that experiment's plot, never the whole page."""
    try:
        return scan(num, ttl)
    except Exception as ex:
        problems[num] = f"Results of experiment {num} could not be read: {ex!r}"[:300]
        return []


def build_results(index: Dict[str, Dict[str, str]], explain: Dict[str, Any], out_jobs: List[Dict[str, Any]],
                  now: float, problems: Dict[str, str]) -> List[Dict[str, Any]]:
    running_exps = {j.get("exp_id") for j in out_jobs if j.get("status") == "running"}
    active_exps = {j.get("exp_id") for j in out_jobs if j.get("status") in ("running", "pending")}
    cutoff = time.strftime("%Y-%m-%d", time.localtime(now - 3 * 86400))
    out = []
    for eid, ir in index.items():
        st = ir.get("status", "")
        num = exp_num(eid)
        recent = (eid in running_exps or st in ("running", "needs-writeup")
                  or (st in FINAL_VERDICTS and ir.get("date", "") >= cutoff))
        active = recent or st in ("planned", "running") or eid in active_exps
        ttl = SCAN_TTL_LIVE if active else SCAN_TTL_OLD
        # older experiments are listed too when they have anything to plot (2026-12-15: CI plots everywhere)
        if not recent and not (safe_scan(scan_results, num, ttl, problems) or safe_scan(scan_training, num, ttl, problems)
                               or text_scores(ir.get("observed", ""))):
            continue
        ex = explain.get("experiments", {}).get(num, {})
        arms = [dict(a) for a in safe_scan(scan_results, num, ttl, problems)]   # copies: the cached entries outlive this build
        live = eid in running_exps
        curves = [dict(c) for c in safe_scan(scan_training, num, ttl, problems)]
        # running Kaggle training: newer checks straight from the live log
        for j in out_jobs:
            L = j.get("kaggle_live")
            if j.get("exp_id") != eid or j.get("status") != "running" or not L:
                continue
            src = L.get("arms") or ({j["id"]: L} if L.get("evals") else {})
            for lab, A in src.items():
                pts = [{"games": e.get("games"), "update": e.get("update"), "score": e["score"], "ci": e.get("ci")}
                       for e in A.get("evals") or [] if isinstance(e.get("score"), (int, float))]
                if not pts:
                    continue
                key = re.sub(r"^\d+-", "", lab)
                cur = next((c for c in curves if c["label"] in (lab, key)), None)
                if cur is None or len(cur["points"]) < len(pts):
                    if cur is not None:
                        curves.remove(cur)
                    curves.append({"label": key, "points": pts, "src": "live Kaggle log", "live": True,
                                   "games": A.get("games"), "progress": A.get("progress")})
        if not arms and not curves:
            arms = text_scores(ir.get("observed", ""))
        for a in arms:
            a["live"] = bool(live and now - a.get("mtime", 0) < 20 * 60)
            sc, ci = a.get("score"), a.get("ci95")
            if isinstance(sc, (int, float)) and isinstance(ci, (int, float)) and sc == sc and ci == ci:
                a["lo"], a["hi"] = sc - ci, sc + ci
                a["call"] = "ahead" if sc - ci > 0.5 else "behind" if sc + ci < 0.5 else "too close to call"
        if st in FINAL_VERDICTS:
            badge = st
        elif st == "needs-writeup":
            badge = "results in, write-up due"
        elif st == "running" and not live:
            pend = [j for j in out_jobs if j.get("exp_id") == eid and j.get("status") == "pending"]
            badge = "queued" if pend else "not running"
        elif live:
            main = max((a for a in arms if a.get("live") and not a["smoke"]), key=lambda a: a.get("pairs_done") or 0,
                       default=None)
            if main and main.get("call"):
                badge = "running: " + main["call"]
            elif any(not a["smoke"] for a in arms):
                badge = "running: earlier arms in"
            elif curves:
                badge = "running: in-training checks"
            else:
                badge = "running: no score yet"
        else:
            badge = st
        rep_ = ir.get("report_file", "")
        out.append({"exp_id": eid, "num": num, "name": exp_name(eid, ex, thread_titles(out_jobs)),
                    "status": st, "badge": badge, "live": live, "date": ir.get("date", ""), "agent": ir.get("agent", ""),
                    "predicted": ir.get("predicted", ""), "pred_score": first_score(ir.get("predicted", "")),
                    "observed": ir.get("observed", ""), "result_plain": ex.get("result_plain", ""),
                    "report": rep_ if rep_ and (ROOT / "experiments" / Path(rep_).name).exists() else "",
                    "arms": arms, "curves": curves})
    out.sort(key=lambda r: r["num"], reverse=True)
    out.sort(key=lambda r: (not r["live"], r["status"] != "needs-writeup"))
    return out


# ---------------------------------------------------------------------------------------------- estimates

def stage_key(job_id: str) -> str:
    return re.sub(r"^k?\d+-", "", job_id)


def build_history(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_stage: Dict[str, List[float]] = {}
    by_mode: Dict[str, List[float]] = {}
    rates: List[float] = []
    for j in jobs:
        if j.get("status") != "done" or not j.get("wall_s"):
            continue
        by_stage.setdefault(stage_key(j["id"]), []).append(float(j["wall_s"]))
        k = j.get("kaggle")
        if k:
            by_mode.setdefault(k.get("mode", ""), []).append(float(j["wall_s"]))
            if k.get("mode") == "eval_search":
                for s in kaggle_shards(j):
                    if s["state"] == "complete" and s["end"] and s["push"]:
                        h = (s["end"] - s["push"]) / 3600.0 - KAGGLE_OVERHEAD_H
                        done = shard_pairs_done(k, s["slug"])
                        if h > 0.2 and done:
                            rates.append(done / h)
    return {
        "stage": {k: statistics.median(v) for k, v in by_stage.items()},
        "mode": {k: statistics.median(v) for k, v in by_mode.items()},
        "kaggle_pairs_per_h": statistics.median(rates) if rates else DEFAULT_KAGGLE_PAIRS_PER_H,
        "kaggle_rate_n": len(rates),
    }


HINT_RE = re.compile(r"~\s*(\d+(?:\.\d+)?)\s*(min|minutes|h|hours?)\b", re.I)


def estimate_duration(job: Dict[str, Any], hist: Dict[str, Any]) -> Tuple[float, str]:
    """Seconds this job is expected to take, and where the number came from."""
    cap = float(job.get("wall_cap_h", 1.0)) * 3600.0
    k = job.get("kaggle")
    if k:
        if k.get("mode") == "eval_search" and k.get("total_pairs"):
            shards = max(1, int(k.get("shards", 1)))
            per = math.ceil(int(k["total_pairs"]) / shards)
            h = per / hist["kaggle_pairs_per_h"] + KAGGLE_OVERHEAD_H
            h = min(h, float(k.get("hours", h)) + KAGGLE_OVERHEAD_H)
            src = f"{per} pairs/session at {hist['kaggle_pairs_per_h']:.0f} pairs/h (past Kaggle runs)"
            return min(h * 3600.0, cap), src
        m = hist["mode"].get(k.get("mode", ""))
        if m:
            return min(m, cap), "past runs of this Kaggle mode"
    sk = stage_key(job["id"])
    if sk in hist["stage"] and sk != "colab":   # "<exp>-colab" runs have nothing in common: 26 minutes to 15 hours
        return min(hist["stage"][sk], cap), f"past '{sk}' jobs"
    m = HINT_RE.search(job.get("description", ""))
    if m:
        v = float(m.group(1)) * (60.0 if m.group(2).lower().startswith("m") else 3600.0)
        if 0 < v <= cap:
            return v, "description"
    return cap * 0.6, "60% of wall cap (no better guess)"


LANE_NAMES = {"colab": "a Colab GPU (paid compute units)", "mac-cpu": "the Mac CPU", "mac-gpu": "the Mac GPU", "mac-light": "almost no Mac CPU",
              "mac-side": "the Mac GPU/Neural Engine", "kaggle": "Kaggle", "code": "an agent writing code"}


def hhmm(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%H:%M")


def job_cores(job: Dict[str, Any], ncpu: int) -> float:
    """Rough Mac cores a job keeps busy (or Kaggle sessions for a Kaggle job)."""
    k = job.get("kaggle")
    if k:
        return float(k.get("shards", 1)) if k.get("mode") not in ONE_SESSION_MODES else 1.0
    res = job.get("resource", "mac-cpu")
    if res == "local-light":
        return 0.2
    try:  # what the job file books: the scheduler reads this before any words about the claim
        if job.get("cores") is not None:
            return min(float(job["cores"]), ncpu)
    except (TypeError, ValueError):
        pass
    claim = (job.get("cpu_claim") or "").lower()
    m = re.search(r"~\s*(\d+(?:\.\d+)?)\s*cores?", claim)
    if m:
        return min(float(m.group(1)), ncpu)
    m = re.search(r"(\d+)(?:-(\d+))?\s+(?:[a-z-]+\s+){0,2}process", claim)
    if m:
        n = float(m.group(2) or m.group(1))
        return min(n * 1.75, ncpu)  # a cheap-search match process keeps ~1.75 cores busy (161: 4 processes ~ 7)
    m = re.search(r"(\d+)\s+cores?", claim)
    if m:
        return min(float(m.group(1)), ncpu)
    if "exclusive" in claim or "quiet mac" in claim:
        return 1.0
    return 1.0


def load_explain() -> Dict[str, Any]:
    try:
        return json.loads((HERE / "explain.json").read_text())
    except Exception:
        return {"experiments": {}, "stages": {}, "jobs": {}}


def load_index() -> Dict[str, Dict[str, str]]:
    out = {}
    try:
        lines = (ROOT / "experiments" / "INDEX.tsv").read_text().splitlines()
    except OSError:
        return out
    header = lines[0].split("\t")
    for ln in lines[1:]:
        parts = ln.split("\t")
        row = {h: (parts[i] if i < len(parts) else "") for i, h in enumerate(header)}
        out[row.get("exp_id", "")] = row
    return out


def exp_num(exp_id: str) -> str:
    m = re.match(r"\d{4}-\d{2}-\d{2}_(\d+)_", exp_id or "")
    return m.group(1) if m else ""


# ---------------------------------------------------------------------------------------------- simulation

def is_colab_job(job: Dict[str, Any]) -> bool:
    """A queue job that runs its work on Colab (the Mac side only orchestrates): drawn in the Colab lane."""
    if str(job.get("resource", "")).startswith("colab"):
        return True
    cmd = job.get("command")
    cmd = " ".join(cmd) if isinstance(cmd, list) else str(cmd or "")
    return bool(re.search(r"organic/cloud/colab_\w+\.py(?!\S*--help)", cmd)) and "cli_help" not in cmd


def held_reasons(jobs: List[Dict[str, Any]], ids: List[str]) -> Dict[str, str]:
    """Unapproved jobs that are held on purpose rather than awaiting a decision: a job's own note, or a fallback for
    a Colab job of the same experiment that is queued or running."""
    by_id = {j["id"]: j for j in jobs}
    out: Dict[str, str] = {}
    for jid in ids:
        j = by_id.get(jid) or {}
        txt = " ".join(str(j.get(k) or "") for k in ("hold_reason", "note"))
        if j.get("hold_reason"):
            out[jid] = str(j["hold_reason"])[:160]
            continue
        cl = [o for o in jobs if o is not j and o.get("exp_id") == j.get("exp_id") and is_colab_job(o)
              and o.get("status") in ("pending", "running")]
        if cl:
            out[jid] = f"fallback for {cl[0]['id']}; starts only if Colab can't run it"
        elif re.search(r"\bhold|held|fallback\b", txt, re.I):
            out[jid] = txt.strip()[:160]
    return out


def lane_of(job: Dict[str, Any]) -> str:
    res = job.get("resource", "mac-cpu")
    if job.get("kind") == "code" or res == "agent":
        return "code"
    if is_colab_job(job):
        return "colab"
    if res.startswith("kaggle"):
        return "kaggle"
    if res == "mac-gpu":
        return "mac-gpu"
    if res in ("mac-npu", "mac-gpu-side"):
        return "mac-side"
    if res == "local-light":
        return "mac-light"
    return "mac-cpu"


def holds_cpu_lock(job: Dict[str, Any]) -> bool:
    if job.get("acquire_lock") is False:
        return False
    return (job.get("cpu_claim") or "").strip().lower() not in ("", "none", "-")


def is_exclusive(job: Dict[str, Any]) -> bool:
    if job.get("timing_sensitive") is True:
        return True
    return bool(job.get("exclusive", job.get("resource", "mac-cpu") in EXCLUSIVE_RESOURCES))


def is_timing(job: Dict[str, Any]) -> bool:
    """exp 171: timing-sensitive jobs (synonym exclusive: true) run alone; everything else packs."""
    return job.get("timing_sensitive") is True or job.get("exclusive") is True


POOL_NAMES = {"mac": "the Mac", "kcpu": "Kaggle CPU sessions", "kgpu": "the Kaggle GPU session"}


def pack_pool(j: Dict[str, Any]) -> Optional[str]:
    lane = lane_of(j)
    if lane == "code":
        return None
    if lane == "colab":
        return "mac"
    if lane == "kaggle":
        return "kgpu" if j.get("resource") == "kaggle-gpu" else "kcpu"
    return "mac"


def pack_need(j: Dict[str, Any], caps: Any) -> Tuple[float, float, int, bool]:
    """(cores or sessions, GB, match processes, runs alone) a job takes from its pool, sized by the scheduler's own
    resolve_allocation (organic/expq/planner.py, imported read-only) so the forecast counts what the scheduler counts."""
    pool = pack_pool(j)
    if pool == "kcpu":
        k = j.get("kaggle") or {}
        n = float(k.get("shards", 1)) if k.get("mode") not in ONE_SESSION_MODES else 1.0
        return min(n, float(KAGGLE_SLOTS)), 0.0, 0, False
    if pool == "kgpu":
        return 1.0, 0.0, 0, False
    try:
        from expq.planner import resolve_allocation
        a = resolve_allocation(j, caps)
        if not isinstance(a, str):
            return float(a.cores or 0.0), float(a.mem_gb or 0.0), int(a.match_procs or 0), bool(a.exclusive)
    except Exception:
        pass
    return (float(j.get("cores") or caps.mac_cores), float(j.get("mem_gb") or 3.0), 0, is_timing(j))


def mac_booked(jobs: List[Dict[str, Any]], ncpu: int) -> Tuple[float, List[str]]:
    """(cores the running Mac jobs have booked, as the scheduler sizes them; ids of those holding the GPU)."""
    if str(ROOT / "organic") not in sys.path:
        sys.path.insert(0, str(ROOT / "organic"))
    from expq.interfaces import Capacities
    caps = Capacities(mac_cores=float(ncpu))
    total, gpu = 0.0, []
    for j in jobs:
        if j.get("status") != "running" or pack_pool(j) != "mac" or lane_of(j) == "colab":
            continue
        cores, _, _, alone = pack_need(j, caps)
        total += ncpu if alone else cores
        if j.get("resource") in ("mac-gpu", "mac-gpu-side"):
            gpu.append(j["id"])
    return min(total, float(ncpu)), gpu


def pack_scheduler(x: Dict[str, Any], jobs: List[Dict[str, Any]], sim: Dict[str, Dict[str, Any]], claimed: set,
                   deps_done_by, now: float, hist: Dict[str, Any], notes: List[str]) -> None:
    """Replay exp 171's scheduler: separate pools (Mac cores + memory, Kaggle CPU sessions, Kaggle GPU session); in
    each pool, start every ready job that fits, in file order, without delaying the first ready job that doesn't fit
    (later jobs may fill the gap only if they end before it could start)."""
    defaults = load_queue().get("defaults") or {}
    capd = defaults.get("capacities") or {}
    if str(ROOT / "organic") not in sys.path:
        sys.path.insert(0, str(ROOT / "organic"))
    try:
        from expq.interfaces import Capacities
        from expq.store import live_capacities
        capd = live_capacities(defaults, now)          # without overrides whose end time has passed
        known = set(Capacities.__dataclass_fields__)
        caps = Capacities(**{k: v for k, v in capd.items() if k in known})
    except Exception:
        class _C:  # fallback if the queue package can't be imported
            mac_cores, mac_mem_gb, match_procs = float(capd.get("mac_cores", 10)), float(capd.get("mac_mem_gb", 13)), 4
        caps = _C()
    cap = {"mac": (float(caps.mac_cores), float(caps.mac_mem_gb), int(caps.match_procs)),
           "kcpu": (float(KAGGLE_SLOTS), 1e9, 10 ** 6), "kgpu": (float(KAGGLE_GPU_SLOTS), 1e9, 10 ** 6)}
    act: List[Dict[str, Any]] = []
    for j in jobs:
        e = sim[j["id"]]
        pool = pack_pool(j)
        if pool and e["status"] == "running" and e["end"] and e["end"] > now:
            c, m, pr, ex = pack_need(j, caps)
            act.append({"id": j["id"], "pool": pool, "c": c, "m": m, "p": pr, "end": e["end"], "timing": ex})
    pend = [j for j in jobs if sim[j["id"]]["status"] == "pending" and j["id"] not in claimed
            and pack_pool(j) and runner_takes(x["r"], j)]
    t = now
    for _ in range(3000):
        if not pend:
            break
        for pool in ("mac", "kcpu", "kgpu"):
            reserve = None  # (time the first blocked job could start)
            for j in [q for q in pend if pack_pool(q) == pool]:
                if not deps_done_by(j, t)[0]:
                    continue
                c, m, pr, ex = pack_need(j, caps)
                here = [a for a in act if a["pool"] == pool and a["end"] > t]
                uc, um, up = sum(a["c"] for a in here), sum(a["m"] for a in here), sum(a["p"] for a in here)
                timing_block = pool == "mac" and (any(a["timing"] for a in here) or (ex and here))
                short = [w for w, ok in (("cores" if pool == "mac" else "sessions", uc + c <= cap[pool][0] + 1e-6),
                                         ("memory", um + m <= cap[pool][1] + 1e-6),
                                         ("match processes", up + pr <= cap[pool][2])) if not ok]
                if timing_block:
                    short.append("it must run alone" if ex else "a job that must run alone is running")
                if pool == "kcpu" and uc < cap[pool][0] - 1e-6:
                    short = [w for w in short if w != "sessions"]  # one free session is enough to start: see below
                fits = not short
                dur, src = estimate_duration(j, hist)
                if fits and reserve is not None and t + dur > reserve:
                    fits = False
                if not fits:
                    sim[j["id"]]["short_on"] = short or ["room kept for an earlier job"]
                    if reserve is None:
                        fc, fm, fp, r_t = cap[pool][0] - uc, cap[pool][1] - um, cap[pool][2] - up, t
                        for a in sorted(here, key=lambda a: a["end"]):
                            if fc >= c - 1e-6 and fm >= m - 1e-6 and fp >= pr and not ex:
                                break
                            fc += a["c"]; fm += a["m"]; fp += a["p"]; r_t = a["end"]
                        reserve = r_t
                    continue
                deps = [(sim[d]["end"] or now, d) for d in j.get("depends_on", []) if sim.get(d)]
                ready, ready_dep = max([(now, None)] + deps, key=lambda p: p[0])
                if t - ready > 120:
                    busy = sorted({a["id"] for a in act if a["pool"] == pool and a["end"] > ready and a["end"] <= t + 1
                                   and (a["p"] > 0 or "match processes" not in sim[j["id"]].get("short_on", []))})
                    lack = sim[j["id"]].get("short_on") or []
                    why = (f"Ready at {hhmm(ready)} but waits for room on {POOL_NAMES[pool]}"
                           + (f" (short of {' and '.join(lack)}; it needs {c:g} {'cores' if pool == 'mac' else 'sessions'}"
                              + (f", {m:g} GB" + (f", {pr} match processes" if pr else "") if pool == "mac" else "") + ")")
                           + (f": " + ", ".join(busy[:4]) + " must finish first" if busy else "") + ".")
                elif ready_dep:
                    why = f"Starts when {ready_dep} finishes (it needs that job's output)."
                else:
                    why = f"Starts as soon as the scheduler next looks: room is free on {POOL_NAMES[pool]}."
                end = t + dur
                if pool == "kcpu":
                    # The scheduler hands a Kaggle job out one shard per free session, so a 5-shard job starts on
                    # whatever is free and the rest follow as sessions open. Shards still waiting count as busy, so
                    # later jobs queue behind them.
                    slots = sorted(a["end"] for a in here)
                    slots = [t] * max(0, int(cap[pool][0]) - len(slots)) + slots
                    shard_spans = []
                    for _n in range(int((j.get("kaggle") or {}).get("shards", 1)) if c > 1 else 1):
                        s0 = max(t, slots.pop(0))
                        shard_spans.append((s0, s0 + dur))
                        slots = sorted(slots + [s0 + dur])
                        act.append({"id": j["id"], "pool": pool, "c": 1.0, "m": 0.0, "p": 0, "end": s0 + dur,
                                    "timing": False})
                    end = max(e_ for _, e_ in shard_spans)
                    sim[j["id"]]["shard_spans"] = shard_spans
                else:
                    act.append({"id": j["id"], "pool": pool, "c": c, "m": m, "p": pr, "end": end, "timing": ex})
                sim[j["id"]].update({"status": "sim", "start": t, "end": end, "runner": x["i"], "est_src": src,
                                     "why": why, "ready": ready, "wait_s": max(0.0, t - ready), "held_other": False})
                claimed.add(j["id"])
                pend.remove(j)
        nxt = [a["end"] for a in act if a["end"] > t + 1]
        nxt += [sim[d]["end"] for j in pend for d in j.get("depends_on", [])
                if sim.get(d) and sim[d]["end"] and sim[d]["end"] > t + 1]
        if not nxt:
            break
        t = min(nxt)


COLAB_STATUS = Path(os.environ.get("QUEUEVIZ_COLAB_STATUS") or ROOT / "organic" / "runs" / "colab" / "status.json")
COLAB_STALE_S = 30 * 60


def read_colab(now: float, backed: Optional[set] = None) -> Dict[str, Any]:
    """The Colab monitor's status file. Missing file = no Colab in use; old file = say so (it may have stopped)."""
    out: Dict[str, Any] = {"present": False, "session": {}, "cu": {}, "jobs": [], "updated": None, "stale": False,
                           "last_sync": None, "error": None, "path": os.path.relpath(COLAB_STATUS, ROOT)}
    try:
        d = json.loads(COLAB_STATUS.read_text())
    except FileNotFoundError:
        return out
    except Exception as e:
        out.update(present=True, error=f"can't read the status file: {e}")
        return out
    num_to_exp = {exp_num(k): k for k in load_index()}
    sess = d.get("session") or {}
    out.update(present=True, session=sess, cu=d.get("compute_units") or {}, updated=parse_ts(d.get("updated_utc")),
               last_sync=parse_ts(d.get("last_sync_utc")), results_dir=d.get("results_dir"), notes=d.get("notes"))
    out["stale"] = bool(out["updated"] and now - out["updated"] > COLAB_STALE_S
                        and sess.get("state") not in ("stopped", "idle"))
    if out["stale"] and now - out["updated"] > COLAB_DEAD_S:
        sess = dict(sess, state="stopped")
        out["session"], out["left_over"] = sess, True
    if backed is not None and not backed and sess.get("state") not in ("stopped", "disconnected", "idle"):
        sess = dict(sess, state="stopped")   # "running" comes from the queue's records, never from this file alone
        out["session"], out["left_over"], out["unbacked"] = sess, True, True
    note = str(d.get("notes") or "")
    if re.search(r"allocat|waiting for .*capacity|packing bundle|uploading", note, re.I) and sess.get("state") != "stopped":
        out["phase"] = "allocating"
    elif sess.get("state") == "running":
        out["phase"] = "running"
    else:
        out["phase"] = sess.get("state") or "unknown"
    # a waiting-for-capacity loop sleeps 5 min between writes: only call it stale after 30 min anyway
    for j in d.get("jobs") or []:
        m = re.search(r"(\d{3})", str(j.get("exp") or j.get("id") or ""))
        num = m.group(1) if m else ""
        out["jobs"].append({
            "id": "colab:" + str(j.get("id")), "exp_id": num_to_exp.get(num, j.get("exp")), "state": j.get("state", "running"),
            "start": parse_ts(j.get("started_utc")), "end": parse_ts(j.get("finished_utc")), "eta": parse_ts(j.get("eta_utc")),
            "progress": j.get("progress"), "progress_text": j.get("progress_text"), "result": j.get("result"),
            "desc": j.get("description")})
    # Close jobs the monitor never stamped an end on (it wrote state "done" without finished_utc, or the session
    # stopped while a job still said running/queued): end at the next job's start, else when the session stopped.
    stopped = sess.get("state") in ("stopped", "disconnected")
    sess_end = out["updated"] if stopped else None
    starts = sorted(j["start"] for j in out["jobs"] if j["start"])
    for j in out["jobs"]:
        if stopped and j["state"] in ("running", "queued"):
            j["state"] = "ended with the session" if j["state"] == "running" else "not run"
        if j["end"] is None and j["start"] and j["state"] not in ("running", "queued"):
            later = [t for t in starts if t > j["start"] + 1]
            cands = [t for t in (later[:1] + ([sess_end] if sess_end else [])) if t]
            j["end"] = min(cands) if cands else j["start"] + 60
            j["end_guessed"] = True
    # the file's own rows: each needs a running queue job of the same name, or it is over
    for j in out["jobs"]:
        if backed is not None and j["id"][len("colab:"):] not in backed and j["state"] not in (
                "done", "failed", "ended with the session", "not run"):
            j["state"] = "ended with the session" if j["start"] else "not run"
            if j["start"] and j["end"] is None:
                j["end"], j["end_guessed"] = max(out["updated"] or 0, j["start"] + 60), True
    return out


COLAB_QUIET_S = 15 * 60


def colab_run(colab: Dict[str, Any], job: Dict[str, Any], now: float) -> Dict[str, Any]:
    """What the controller of a running Colab job says about it. A controller writes nothing while it waits for a
    machine, so a status file without this job, or from before this attempt started, means it has had none yet."""
    row = next((x for x in colab["jobs"] if x["id"] == "colab:" + job["id"]), None)
    at, started = colab.get("updated"), parse_ts(job.get("started_utc"))
    if row is None or not at or (started and at < started):
        return {"machine": False}
    quiet = now - at > COLAB_QUIET_S
    return {"machine": colab["session"].get("state") == "running" and not quiet, "progress": row.get("progress"),
            "progress_text": row.get("progress_text"), "eta": None if quiet else row.get("eta"), "as_of": at, "quiet": quiet}


def simulate(jobs: List[Dict[str, Any]], runners: List[Dict[str, Any]], locks: List[Dict[str, str]],
             now: float, hist: Dict[str, Any], running_eta: Dict[str, float]) -> Dict[str, Any]:
    """Replay the runners' rule (strictly serial, first eligible pending job in file order) into the future."""
    by_id = {j["id"]: j for j in jobs}
    sim: Dict[str, Dict[str, Any]] = {}
    for j in jobs:
        st = j.get("status", "pending")
        e = {"status": st, "start": parse_ts(j.get("started_utc")), "end": finished_ts(j),
             "runner": None}
        if st == "running":
            e["end"] = running_eta.get(j["id"], now + 600)
        sim[j["id"]] = e

    running_exps = {j["exp_id"] for j in jobs if j.get("status") == "running"}
    external_cpu_locks = [l for l in locks if l.get("status") == "ACTIVE"
                          and (l.get("cpu_claim", "").strip().lower() not in ("", "none", "-"))
                          and l.get("active_exp") not in running_exps]

    # Runner state: when it is next free, and whether it is active yet.
    rs = []
    for i, r in enumerate(runners):
        cur = None
        for j in jobs:
            if j.get("status") == "running" and runner_takes(r, j):
                cur = j["id"]
        rs.append({"i": i, "r": r, "free": sim[cur]["end"] if cur else now, "active": r["state"] == "live",
                   "exit": None, "current": cur, "last": cur})
        if cur:
            sim[cur]["runner"] = i
    pid_to_rs = {x["r"]["pid"]: x for x in rs}
    notes: List[str] = []
    claimed = {jid for jid, e in sim.items() if e["status"] == "running"}

    def deps_done_by(j: Dict[str, Any], t: float) -> Tuple[bool, bool]:
        """(all deps done by t, some dep can still finish later)."""
        later = False
        ok = True
        for d in j.get("depends_on", []):
            de = sim.get(d)
            dj = by_id.get(d)
            if de is None:
                return False, False
            if de["status"] in ("failed", "skipped", "disabled"):
                return False, False
            if dj and dj.get("gate_result") and not dj["gate_result"].get("passed", True):
                return False, False
            if de["status"] in ("done", "sim", "running") and (de["end"] is None or de["end"] <= t + 1):
                continue
            ok = False
            if de["status"] in ("pending", "running", "sim"):
                later = True
        return ok, later

    for x in rs:  # the packing scheduler is replayed by pack_scheduler() below, not as a serial runner
        x["packed"] = bool(x["r"].get("scheduler"))
    for _ in range(500):
        act = [x for x in rs if x["active"] and x["exit"] is None and not x["packed"]]
        if not act:
            break
        x = min(act, key=lambda y: y["free"])
        t = x["free"]
        pick = None
        lock_wait = None
        if x["r"].get("hand"):
            nxt = next((by_id[i] for i in x["r"]["jobs"] if i in by_id and sim[i]["status"] == "pending"
                        and i not in claimed), None)
            if nxt is not None and deps_done_by(nxt, t)[0]:
                pick = nxt
            else:
                x["exit"] = t  # hand_chain.py stops at the first job that is not ready
                continue
        for j in ([] if pick is not None else jobs):
            e = sim[j["id"]]
            if e["status"] != "pending" or j["id"] in claimed or not runner_takes(x["r"], j):
                continue
            ok, _ = deps_done_by(j, t)
            if not ok:
                continue
            if is_exclusive(j):
                # Locks held by jobs other runners are running (in the replay) at time t.
                busy = [sim[o["id"]]["end"] for o in jobs
                        if o["id"] != j["id"] and sim[o["id"]]["status"] in ("running", "sim")
                        and holds_cpu_lock(o) and sim[o["id"]]["runner"] != x["i"]
                        and (sim[o["id"]]["start"] or 0) <= t < (sim[o["id"]]["end"] or 0)]
                if external_cpu_locks:
                    notes.append(f"{j['id']} is blocked by lock '{external_cpu_locks[0].get('track')}', which no "
                                 "running job holds; the forecast assumes it clears now.")
                    external_cpu_locks = []
                if busy:
                    lock_wait = min(busy) if lock_wait is None else min(lock_wait, min(busy))
                    continue
            pick = j
            break
        if pick is not None:
            cross = [sim[d]["end"] for d in pick.get("depends_on", [])
                     if sim.get(d) and sim[d]["runner"] is not None and sim[d]["runner"] != x["i"]
                     and sim[d]["status"] in ("sim", "running")]
            if cross and t - max(cross) < 3600:
                notes.append(f"Close call: {pick['id']} waits on another runner's job that is forecast to finish only "
                             f"{max(0, int((t - max(cross)) / 60))} min before {x['r']['name']} would run out of work. "
                             "If that job runs late, this runner goes idle and exits, leaving "
                             f"{pick['id']} and what follows it unstarted.")
            dur, src = estimate_duration(pick, hist)
            e = sim[pick["id"]]
            dep_ends = [(sim[d]["end"] or now, d) for d in pick.get("depends_on", []) if sim.get(d)]
            ready, ready_dep = max([(now, None)] + dep_ends, key=lambda p: p[0])
            prev = x.get("last")
            if prev and t - ready > 120:
                lane_p, lane_j = lane_of(by_id[prev]), lane_of(pick)
                # Held back by other machines' work: while it waited, this runner ran nothing on its machine.
                same_lane_busy = any(sim[o["id"]].get("runner") == x["i"] and lane_of(o) == lane_j
                                     and (sim[o["id"]]["end"] or 0) > ready and (sim[o["id"]]["start"] or 0) < t
                                     for o in jobs if o["id"] != pick["id"])
                why = (f"Ready at {hhmm(ready)} but waits for {prev} to finish: the runner does one job at a time"
                       + (f", and {prev} uses {LANE_NAMES.get(lane_p, lane_p)}, not {LANE_NAMES.get(lane_j, lane_j)}"
                          if lane_p != lane_j else "")
                       + ". Earlier jobs in the file go first.")
                held_other = not same_lane_busy
            elif ready_dep:
                why, held_other = f"Starts when {ready_dep} finishes (it needs that job's output).", False
            elif prev:
                why, held_other = f"Next in file order after {prev} on this runner.", False
            else:
                why, held_other = "First job this runner can start.", False
            e.update({"status": "sim", "start": t, "end": t + dur, "runner": x["i"], "est_src": src, "why": why,
                      "ready": ready, "wait_s": max(0.0, t - ready), "held_other": held_other})
            claimed.add(pick["id"])
            x["free"] = t + dur
            x["last"] = pick["id"]
            continue
        if lock_wait is not None:
            x["free"] = lock_wait  # the runner sleeps and polls while a lock blocks it
            continue
        # Nothing eligible and nothing blocking: the real runner prints "Idle" and exits here. A restart loop
        # (kaggle_runner_loop.sh) starts it again every 2 min while any of its jobs is pending.
        if x["r"].get("loop"):
            future = [sim[d]["end"] for j in jobs if sim[j["id"]]["status"] == "pending" and runner_takes(x["r"], j)
                      and j["id"] not in claimed for d in j.get("depends_on", [])
                      if sim.get(d) and sim[d]["status"] in ("sim", "running") and (sim[d]["end"] or 0) > t]
            if future:
                x["free"] = min(future) + 120
                continue
        x["exit"] = t
        for w in rs:
            if not w["active"] and w["r"].get("after_pid") == x["r"]["pid"]:
                w["active"], w["free"] = True, t
    for x in rs:
        if x["packed"] and x["active"]:
            pack_scheduler(x, jobs, sim, claimed, deps_done_by, now, hist, notes)
    stranded = []
    for j in jobs:
        e = sim[j["id"]]
        if e["status"] != "pending":
            continue
        takers = [x for x in rs if runner_takes(x["r"], j)]
        if not takers:
            why = "no live or waiting runner takes this job" + ("" if j.get("approved") else " (approved=false)")
        else:
            ok, later = deps_done_by(j, float("inf"))
            if not ok and not later:
                why = "a dependency failed or is missing"
            else:
                ex = [x["exit"] for x in takers if x["exit"] is not None]
                why = ("its runner goes idle and exits before the dependencies finish" if ex
                       else "not reached within the forecast")
        e["stranded"] = why
        stranded.append({"id": j["id"], "why": why})
    return {"sim": sim, "runner_exit": {x["i"]: x["exit"] for x in rs}, "runners": [{"name": x["r"]["name"], "state": x["r"]["state"], "pid": x["r"]["pid"],
                                     "only": x["r"]["only"], "run_unapproved": x["r"]["run_unapproved"],
                                     "after_pid": x["r"].get("after_pid"), "current": x["current"], "loop": x["r"].get("loop"),
                                     "hand": x["r"].get("hand", False), "phantom": x["r"].get("phantom", False),
                                     "predicted_exit": x["exit"]} for x in rs],
            "stranded": stranded, "notes": notes}


# ---------------------------------------------------------------------------------------------- lanes

def assign_kaggle_slots(spans: List[Dict[str, Any]]) -> None:
    """Greedy: each session span goes to the lowest-numbered free Kaggle slot (1-5)."""
    slot_free = [0.0] * KAGGLE_SLOTS
    gpu_free = [0.0] * KAGGLE_GPU_SLOTS
    for s in sorted(spans, key=lambda s: (s["start"], s["job"])):
        if s.get("gpu"):  # GPU sessions come from Kaggle's separate GPU quota, not the 5 CPU sessions
            i = min(range(KAGGLE_GPU_SLOTS), key=lambda i: gpu_free[i])
            s["lane"] = f"kgpu-{i + 1}"
            if gpu_free[i] > s["start"] + 1:
                s["overbooked"] = True
            gpu_free[i] = max(gpu_free[i], s["end"])
            continue
        if s.get("kind") == "planned" and min(slot_free) > s["start"] + 1:
            late = min(slot_free) - s["start"]  # a forecast session can't start before one is free: move it back
            s["start"], s["end"] = s["start"] + late, s["end"] + late
        placed = False
        for i in range(KAGGLE_SLOTS):
            if slot_free[i] <= s["start"] + 1:
                s["lane"] = f"kaggle-{i + 1}"
                slot_free[i] = s["end"]
                placed = True
                break
        if not placed:  # Kaggle never runs more than 5 CPU sessions: an overlap is span timing slack (late
            # collection, recorded end times), so take the slot that frees first instead of an "over 5" lane
            i = min(range(KAGGLE_SLOTS), key=lambda i: slot_free[i])
            s["lane"] = f"kaggle-{i + 1}"
            slot_free[i] = max(slot_free[i], s["end"])


def read_cleanup() -> Dict[str, Any]:
    """The last clean-up (organic/expq/sweep.py): what it removed, what waits in the bin, and why one stopped or failed."""
    try:
        s = json.loads((ROOT / "organic/runs/queue-v2/sweep.json").read_text())
        last = s.get("last") or {}
        size = lambda kinds: sum(k["bytes"] for k in (kinds or {}).values())  # noqa: E731
        at = parse_ts(last.get("utc"))
        late = [x for x in (s.get("stopped"), s.get("error")) if x and (parse_ts(x.get("utc")) or 0) > (at or 0)]
        return {"at": at, "removed": last.get("removed_bytes", 0), "freed": last.get("freed_bytes", 0), "bin": last.get("bin_bytes", 0),
                "listed": size(last.get("could_go")), "doubtful": size(last.get("doubtful")), "free_gb": last.get("free_gb"), "go_cache": last.get("go_cache_bytes"),
                "note": late[-1]["why"] if late else "", "failed": bool(late and late[-1] is s.get("error"))}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def build_state() -> Dict[str, Any]:
    now = time.time()
    q = load_queue()
    jobs = q.get("jobs", [])
    locks = read_locks()
    try:
        runners = detect_runners()
        ps_ok = True
    except RuntimeError:
        runners, ps_ok = [], False
    hist = build_history(jobs)
    # Pending jobs that no live or waiting runner would ever take: the queue is stalled for them. Forecast them
    # with a stand-in runner ("if one were restarted now") so they still show, and flag it loudly.
    orphans = [j["id"] for j in jobs if j.get("status", "pending") == "pending"
               and not any(runner_takes(r, j) for r in runners)]
    real = [r for r in runners if r.get("state") == "live"]
    lost = [j["id"] for j in jobs if j.get("status") == "running" and not any(runner_takes(r, j) for r in real)]
    no_runner = {"jobs": [], "approved_jobs": [], "unapproved_jobs": [], "lost_running": lost} if lost else None
    if not ps_ok:  # can't tell who is running: say so instead of claiming a stall
        orphans, lost, no_runner = [], [], {"jobs": [], "approved_jobs": [], "unapproved_jobs": [], "lost_running": [],
                                            "unknown": True}
    if orphans:
        claimed = sorted({jid for r in runners if r.get("hand") for jid in r["jobs"]})
        stand_in = {"pid": -1, "only": [], "run_unapproved": False, "state": "live", "loop": False,
                    "phantom": True, "exclude": claimed, "name": "NO RUNNER (times assume one restarted now)"}
        took = [jid for jid in orphans if runner_takes(stand_in, next(j for j in jobs if j["id"] == jid))]
        no_runner = {"jobs": orphans, "approved_jobs": took, "lost_running": lost,
                     "unapproved_jobs": [x for x in orphans if x not in took]}
        no_runner["held"] = held_reasons(jobs, no_runner["unapproved_jobs"])
        if took:
            runners.append(stand_in)

    info: Dict[str, Dict[str, Any]] = {}
    running_eta: Dict[str, float] = {}
    colab_now = read_colab(now)
    for j in jobs:
        st = j.get("status", "pending")
        d: Dict[str, Any] = {}
        started = parse_ts(j.get("started_utc"))
        if st == "running":
            watch = [rpath(p) for p in j.get("watch_paths", [])]
            if j.get("log_path"):
                watch.append(rpath(j["log_path"]))
            lm = newest_mtime(watch)
            d["last_write"] = lm
            d["stall_min"] = j.get("stall_min")
            if j.get("log_path"):
                d["log_tail"] = [ln for ln in tail_lines(rpath(j["log_path"]), 40) if " STATUS " not in ln][-3:]
            if j.get("kaggle"):
                sh = kaggle_shards(j)
                for s_ in sh:
                    if KLIVE.get(s_["slug"]):
                        s_["live"] = KLIVE[s_["slug"]]
                d["shards"] = sh
                lv = [s_["live"] for s_ in sh if s_.get("live") and s_["live"].get("ok_at")]
                if lv:
                    d["kaggle_live"] = {
                        "checked": min(x["ok_at"] for x in lv),
                        "progress": (sum(x["progress"] for x in lv if x.get("progress") is not None) /
                                     max(1, sum(1 for x in lv if x.get("progress") is not None)))
                        if any(x.get("progress") is not None for x in lv) else None,
                        "evals": lv[0]["evals"] if len(lv) == 1 else [],
                        "update": lv[0].get("update") if len(lv) == 1 else None,
                        "games": sum(x.get("games") or 0 for x in lv) or None,
                        "last": lv[0].get("last") if len(lv) == 1 else None,
                        "match": lv[0].get("match") if len(lv) == 1 else None,
                        "arms": lv[0].get("arms") if len(lv) == 1 else None}
                dur, src = estimate_duration(j, hist)
                d["shard_dur"] = dur
                ends = []
                for s in sh:
                    if s["state"] == "waiting":
                        continue
                    if s["end"]:
                        ends.append(s["end"])
                    else:
                        e = (s["push"] or started or now) + dur
                        s["eta"] = max(e, now + 300)
                        s["overdue"] = e < now
                        ends.append(s["eta"])
                running_eta[j["id"]] = max(ends) if ends else (started or now) + dur
                if any(x["state"] == "waiting" for x in sh):
                    # sessions not handed out yet wait for a free slot; assume they start as this job's first
                    # running session ends (Kaggle's 5-session cap), so the job ends about one session later
                    running_eta[j["id"]] = (min(ends) if ends else now) + dur
                d["eta_src"] = src + "; Kaggle results arrive only when each session finishes"
            else:
                dirs = [p for p in watch if p.is_dir()]
                prog = eval_progress(series_files(eval_files(dirs, started, None)), started, now)
                if prog:
                    d["progress"] = prog
                if prog and prog.get("eta"):
                    running_eta[j["id"]] = max(prog["eta"], now + 60)
                    d["eta_src"] = "pace so far" + (" (some processes have no finished chunk yet)"
                                                    if prog.get("eta_partial") else "")
                else:
                    dur, src = estimate_duration(j, hist)
                    running_eta[j["id"]] = max((started or now) + dur, now + 120)
                    d["eta_src"] = src
                if is_colab_job(j):
                    d["colab_run"] = colab_run(colab_now, j, now)
                    if d["colab_run"].get("eta"):
                        running_eta[j["id"]] = max(d["colab_run"]["eta"], now + 60)
                        d["eta_src"] = "the controller's pace so far"
            cap_end = (started or now) + float(j.get("wall_cap_h", 1.0)) * 3600
            d["cap_end"] = cap_end
            running_eta[j["id"]] = min(running_eta[j["id"]], cap_end)
        info[j["id"]] = d

    res = simulate(jobs, runners, locks, now, hist, running_eta)
    sim = res["sim"]

    ncpu = os.cpu_count() or 1
    explain = load_explain()
    index = load_index()
    by_id = {j["id"]: j for j in jobs}

    # Cores each job keeps busy; a running match whose processes are partly finished uses fewer now.
    cores: Dict[str, float] = {}
    cores_now: Dict[str, float] = {}
    for j in jobs:
        c = job_cores(j, ncpu)
        cores[j["id"]] = c
        cores_now[j["id"]] = c
        prog = info[j["id"]].get("progress")
        if j.get("status") == "running" and prog and prog.get("files"):
            fs = [f for f in prog["files"] if f.get("range")]
            if fs:
                left = sum(1 for f in fs if f["done"] < f["range"])
                cores_now[j["id"]] = c * left / len(fs)
                info[j["id"]]["processes"] = {"left": left, "total": len(fs)}

    # Spans for the timeline.
    spans: List[Dict[str, Any]] = []
    kspans: List[Dict[str, Any]] = []
    waiting_k: List[Tuple[Dict[str, Any], float]] = []
    for j in jobs:
        e = sim[j["id"]]
        if e["start"] is None or e["end"] is None:
            continue
        kind = {"done": "done", "failed": "failed", "running": "running", "sim": "planned"}.get(e["status"])
        if kind is None:
            continue
        base = {"job": j["id"], "exp": j.get("exp_id"), "kind": kind, "start": e["start"], "end": e["end"],
                "gpu": j.get("resource") == "kaggle-gpu",
                "est_src": e.get("est_src") or info[j["id"]].get("eta_src"), "runner": e.get("runner"),
                "cores": cores[j["id"]] if lane_of(j) != "kaggle" else 1.0,
                "cores_now": cores_now[j["id"]] if lane_of(j) != "kaggle" else 1.0}
        lane = lane_of(j)
        if lane == "kaggle":
            k = j.get("kaggle") or {}
            shards = info[j["id"]].get("shards") if kind == "running" else (
                kaggle_shards(j) if kind in ("done", "failed") else None)
            if shards:
                if kind != "running":   # a finished job hands out no more sessions: never forecast the ones it skipped
                    shards = [sh for sh in shards if sh["state"] != "waiting"]
                for sh in shards:
                    if sh["state"] == "waiting":
                        waiting_k.append((dict(base, shard=sh["slug"], pairs=[sh["p0"], sh["p1"]], job_end=e["end"],
                                               kind="planned", waiting=True),
                                          info[j["id"]].get("shard_dur") or 3600.0))
                        continue
                    end = sh["end"] or sh.get("eta") or e["end"]
                    kspans.append(dict(base, start=sh["push"] or e["start"], end=end, shard=sh["slug"],
                                       pairs=[sh["p0"], sh["p1"]], job_end=e["end"],
                                       kind=("failed" if sh["state"] == "error" else
                                             "done" if sh["state"] == "complete" else kind),
                                       overdue=sh.get("overdue", False)))
            else:
                n = int(k.get("shards", 1)) if k.get("mode") not in ("build_libs",) else 1
                if kind == "failed" and k.get("mode") == "probe_cap":
                    n = 0  # the cap probe's sessions were refused; they never ran
                for i in range(n):
                    part = e.get("shard_spans") if kind == "planned" else None
                    when = {"start": part[i][0], "end": part[i][1]} if part and i < len(part) else {}
                    kspans.append(dict(base, shard=f"{k.get('slug_prefix', j['id'])}-{i}", job_end=e["end"], **when))
        else:
            spans.append(dict(base, lane=lane))
    # Sessions a queue-v2 job has not handed out yet start as free-session slots open up.
    if waiting_k:
        frees = sorted([sp["end"] for sp in kspans if sp["kind"] == "running" and sp["end"] > now])
        free_now = max(0, KAGGLE_SLOTS - sum(1 for sp in kspans if sp["kind"] == "running" and not sp.get("gpu")
                                             and sp["start"] <= now < sp["end"]))
        opens = [now] * free_now + frees
        for (sp, d_), i in zip(waiting_k, range(len(waiting_k))):
            st_ = opens[i] if i < len(opens) else (opens[-1] if opens else now)
            kspans.append(dict(sp, start=st_, end=st_ + d_))
            opens.append(st_ + d_)
            opens.sort()
    assign_kaggle_slots(kspans)
    # Modal: apps launched outside the queue (read from `modal app list` / `modal container list`).
    num_to_exp = {exp_num(k): k for k in index}
    modal_jobs: List[Dict[str, Any]] = []
    for app in MODAL.get("apps", []):
        t0_ = parse_modal_ts(app.get("created_at"))
        if not t0_ or t0_ < now - 48 * 3600:
            continue
        t1_ = parse_modal_ts(app.get("stopped_at"))
        m = re.search(r"(\d{3})", app.get("description", ""))
        num = m.group(1) if m else ""
        live_c = [c for c in MODAL.get("containers", []) if c.get("app_id") == app["app_id"]]
        n_c = max(len(live_c), 1)
        rate, rsrc = modal_rate(num)
        end = t1_ or now
        cost = rate * n_c * (end - t0_) / 3600.0
        jid = "modal:" + app["app_id"][-6:]
        unread = MODAL.get("error") and now - (MODAL.get("ok_at") or 0) > 600
        running = (not unread and t1_ is None and app.get("state") not in ("stopped", "stopping")
                   and (app.get("state") != "deployed" or bool(live_c)))
        modal_jobs.append({
            "id": jid, "exp_id": num_to_exp.get(num, app.get("description")), "status": "running" if running else "done",
            "lane": "modal", "resource": "modal-cpu", "started": t0_, "finished": t1_, "app": app, "containers": live_c,
            "cost": cost, "rate": rate * n_c, "rate_src": rsrc, "wall_s": (end - t0_)})
        spans.append({"job": jid, "exp": num_to_exp.get(num, app.get("description")), "kind": "running" if running else "done",
                      "start": t0_, "end": (now + 600) if running else end, "lane": "modal", "cores": 0, "cores_now": 0,
                      "runner": None, "est_src": "Modal (outside the queue); end not known"})
    # Colab: a paid GPU session run outside the queue; its monitor writes COLAB_STATUS (format in README.md).
    colab = read_colab(now, backed={j["id"] for j in jobs if j.get("status") == "running" and is_colab_job(j)})
    for cj in colab["jobs"]:
        if cj["start"] is None:
            continue
        end = cj["end"] or cj["eta"] or (now + 600)
        spans.append({"job": cj["id"], "exp": cj["exp_id"], "kind": "running" if cj["state"] == "running" else
                      ("failed" if cj["state"] == "failed" else "done" if cj["state"] in ("done", "ended with the session")
                       else "planned"),
                      "start": cj["start"], "end": max(end, cj["start"] + 60), "lane": "colab", "cores": 0, "cores_now": 0,
                      "runner": None, "est_src": "Colab monitor's estimate" if cj["eta"] else "Colab; end not known"})
    # Several Mac jobs can run at once (hand chains beside the runner): stack them in rows within their lane.
    for ln in {sp["lane"] for sp in spans}:
        ends: List[float] = []
        for sp in sorted((x for x in spans if x["lane"] == ln), key=lambda x: (x["start"], x["job"])):
            for ri, e_ in enumerate(ends):
                if e_ <= sp["start"] + 1:
                    sp["row"], ends[ri] = ri, sp["end"]
                    break
            else:
                sp["row"] = len(ends)
                ends.append(sp["end"])
    spans.extend(kspans)

    # ------------------------------------------------------------------ use of each resource over time
    t_lo, t_hi = now - 24 * 3600, now + 72 * 3600
    horizon = now + 24 * 3600

    def level(group: str, t: float) -> float:
        tot = 0.0
        for sp in spans:
            if not (sp["start"] <= t < sp["end"]):
                continue
            ln = sp.get("lane", "")
            if group == "mac" and ln in ("mac-cpu", "mac-gpu", "mac-light", "mac-side"):
                tot += sp["cores_now"] if (sp["kind"] == "running" and t >= now) else sp["cores"]
            elif group == "kaggle" and ln.startswith("kaggle-"):
                tot += 1
            elif group == "gpu" and ln == "mac-gpu":
                tot += 1
        return tot

    cuts = sorted({t_lo, now, t_hi} | {x for sp in spans for x in (sp["start"], sp["end"]) if t_lo < x < t_hi})
    util = {}
    for g in ("mac", "kaggle", "gpu"):
        pts = [[c, level(g, c + 0.5)] for c in cuts]
        util[g] = pts

    def avg_use(g: str, cap: float, t0: float, t1: float) -> float:
        pts = util[g]
        tot = 0.0
        for (a0, v), (a1, _) in zip(pts, pts[1:] + [[t_hi, 0]]):
            lo_, hi_ = max(a0, t0), min(a1, t1)
            if hi_ > lo_:
                tot += min(v, cap) * (hi_ - lo_)
        return tot / (cap * (t1 - t0))

    # ------------------------------------------------------------------ idle gaps (next 24 h) and their reasons
    rnames = res["runners"]
    main_i = next((i for i, r in enumerate(rnames) if not r["only"]), None)

    def runner_job_at(ri: Optional[int], t: float) -> Optional[Dict[str, Any]]:
        if ri is None:
            return None
        for j in jobs:
            e = sim[j["id"]]
            if e.get("runner") == ri and e["start"] is not None and e["end"] and e["start"] <= t < e["end"]:
                return j
        return None

    def next_pending(pred, t: float) -> Optional[Dict[str, Any]]:
        cands = [j for j in jobs if pred(j) and sim[j["id"]]["status"] == "sim" and sim[j["id"]]["start"] >= t - 1]
        return min(cands, key=lambda j: sim[j["id"]]["start"]) if cands else None

    def mac_reason(t: float) -> str:
        j = runner_job_at(main_i, t)
        if j is not None and lane_of(j) in ("mac-cpu", "mac-gpu"):
            c = cores[j["id"]]
            what = "the GPU and ~1 core" if lane_of(j) == "mac-gpu" else f"only ~{c:.0f} of {ncpu} cores"
            return (f"{j['id']} uses {what}; the runner does one job at a time, so nothing else fills the rest "
                    "of the Mac.")
        if j is not None and lane_of(j) not in ("mac-cpu", "mac-gpu"):
            return (f"The main runner is busy with {j['id']} ({LANE_NAMES.get(lane_of(j))}); it runs one job at a "
                    "time, so the Mac CPU waits.")
        nx = next_pending(lambda q: lane_of(q) in ("mac-cpu", "mac-gpu"), t)
        if nx is not None:
            e = sim[nx["id"]]
            if e.get("ready") and e["ready"] > t + 60:
                deps = [d for d in nx.get("depends_on", []) if (sim[d]["end"] or 0) >= e["ready"] - 1]
                return f"Next Mac job {nx['id']} needs {', '.join(deps) or 'earlier work'} first."
        if main_i is not None and res["runner_exit"].get(main_i) and res["runner_exit"][main_i] <= t + 60:
            return "No Mac work left in the queue."
        return "Nothing ready for the Mac."

    def kaggle_reason(t: float, used: int) -> str:
        for j in jobs:
            e = sim[j["id"]]
            if lane_of(j) != "kaggle" or e["start"] is None or not (e["start"] <= t < (e["end"] or 0)):
                continue
            mine = [sp for sp in spans if sp["job"] == j["id"] and sp.get("lane", "").startswith("kaggle-")]
            done_early = [sp for sp in mine if sp["end"] <= t]
            if done_early:
                return (f"{j['id']} waits for its slowest session; the {len(done_early)} that finished early sit "
                        "idle until the whole job ends (the runner does one job at a time).")
            return (f"{j['id']} uses {len(mine)} of {KAGGLE_SLOTS} sessions; the runner won't start another Kaggle "
                    "job beside it.")
        for ri, r in enumerate(rnames):
            j = runner_job_at(ri, t)
            if j is not None and lane_of(j) != "kaggle" and any(lane_of(q) == "kaggle" and runner_takes(
                    {"only": r["only"], "run_unapproved": r["run_unapproved"]}, q) for q in jobs
                    if sim[q["id"]]["status"] == "sim"):
                return f"{r['name']} is busy with {j['id']} on the Mac; Kaggle jobs behind it wait."
        nx = next_pending(lambda q: lane_of(q) == "kaggle", t)
        if nx is not None:
            e = sim[nx["id"]]
            if e.get("ready") and e["ready"] > t + 60:
                return f"Next Kaggle job {nx['id']} needs earlier steps first."
            return f"Next Kaggle job {nx['id']} starts at {hhmm(e['start'])}."
        orphans = [q["id"] for q in jobs if lane_of(q) == "kaggle" and sim[q["id"]].get("stranded")]
        if orphans:
            return (f"Kaggle jobs are queued ({', '.join(orphans[:3])}{'…' if len(orphans) > 3 else ''}) but no "
                    "runner will start them: " + sim[orphans[0]]["stranded"] + ".")
        return "No Kaggle work queued."

    def gaps_for(g: str, cap: float, reason_fn) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        pts = [p for p in util[g]]
        for (a0, v), (a1, _) in zip(pts, pts[1:] + [[t_hi, 0]]):
            lo_, hi_ = max(a0, now), min(a1, horizon)
            if hi_ - lo_ < 60:
                continue
            free = cap - min(v, cap)
            if free < (1 if g == "kaggle" else cap * 0.5):
                continue
            why = reason_fn(lo_ + 1, int(v)) if g == "kaggle" else reason_fn(lo_ + 1)
            if g == "mac" and v > 0:
                run = [sp for sp in spans if sp.get("lane") in ("mac-cpu",) and sp["start"] <= lo_ + 1 < sp["end"]
                       and sp["kind"] == "running"]
                if run and info[run[0]["job"]].get("processes"):
                    pr = info[run[0]["job"]]["processes"]
                    why = (f"{run[0]['job']} has only {pr['left']} of {pr['total']} match processes left; its other "
                           "processes finished their pairs and nothing replaces them until the job ends.")
            if out and out[-1]["why"] == why and abs(out[-1]["end"] - lo_) < 2 and out[-1]["free"] == free:
                out[-1]["end"] = hi_
            else:
                out.append({"start": lo_, "end": hi_, "free": free, "why": why})
        return [x for x in out if x["end"] - x["start"] >= 300]

    gaps = {"mac": gaps_for("mac", float(ncpu), mac_reason),
            "kaggle": gaps_for("kaggle", float(KAGGLE_SLOTS), kaggle_reason)}

    # ------------------------------------------------------------------ packing losses
    held = [(j["id"], sim[j["id"]]["wait_s"]) for j in jobs
            if sim[j["id"]]["status"] == "sim" and sim[j["id"]].get("held_other") and sim[j["id"]]["wait_s"] > 300]
    slowest = 0.0
    for sp in kspans:
        if sp.get("job_end") and sp["end"] < sp["job_end"] and sp["job_end"] > now - 24 * 3600:
            slowest += (sp["job_end"] - max(sp["end"], now - 24 * 3600)) / 3600.0
    tail = 0.0
    for j in jobs:
        if j.get("status") == "running" and info[j["id"]].get("processes"):
            tail += (cores[j["id"]] - cores_now[j["id"]]) * max(0.0, (sim[j["id"]]["end"] or now) - now) / 3600.0
    packing = {
        "use_next24": {"mac": avg_use("mac", float(ncpu), now, horizon),
                       "kaggle": avg_use("kaggle", float(KAGGLE_SLOTS), now, horizon)},
        "use_last24": {"mac": avg_use("mac", float(ncpu), now - 24 * 3600, now),
                       "kaggle": avg_use("kaggle", float(KAGGLE_SLOTS), now - 24 * 3600, now)},
        "held_jobs": [{"id": i, "h": w / 3600.0} for i, w in held],
        "kaggle_slowest_session_h": slowest,
        "mac_tail_core_h": tail,
    }

    # Idle capacity right now.
    mac_busy_now = any(j.get("status") == "running" and lane_of(j) in ("mac-cpu", "mac-gpu") for j in jobs)
    k_busy_now = sum(1 for sp in spans if sp.get("lane", "").startswith("kaggle-") and sp["start"] <= now < sp["end"]
                     and sp["kind"] == "running")
    try:
        load1, load5, _ = os.getloadavg()
    except OSError:
        load1 = load5 = float("nan")
    actual = [h for h in CPU_HIST if h[0] >= now - 24 * 3600]
    booked, gpu_jobs = mac_booked(jobs, ncpu)
    idle = {"actual": actual[-1] if actual else None, "now": {"mac_job_running": mac_busy_now, "load1": load1, "load5": load5, "ncpu": ncpu,
                    "kaggle_busy": k_busy_now, "kaggle_slots": KAGGLE_SLOTS,
                    "kaggle_gpu_busy": sum(1 for sp in spans if sp.get("lane", "").startswith("kgpu-") and sp["kind"] == "running"
                                           and sp["start"] <= now < sp["end"]), "kaggle_gpu_slots": KAGGLE_GPU_SLOTS,
                    "mac_cores_booked": booked, "mac_gpu_jobs": gpu_jobs}}

    # ------------------------------------------------------------------ plain-language rows
    children: Dict[str, List[str]] = {}
    for j in jobs:
        for d in j.get("depends_on", []):
            children.setdefault(d, []).append(j["id"])

    def downstream(jid: str) -> List[str]:
        seen, stack = [], list(children.get(jid, []))
        while stack:
            c = stack.pop(0)
            if c not in seen and by_id.get(c, {}).get("status") in ("pending", "running"):
                seen.append(c)
                stack.extend(children.get(c, []))
        return seen

    def plain_job(j: Dict[str, Any]) -> str:
        if j["id"] in explain.get("jobs", {}):
            return explain["jobs"][j["id"]]
        if j.get("description"):
            return ""
        sk = stage_key(j["id"])
        st_map = explain.get("stages", {})
        if sk in st_map:
            return st_map[sk]
        for key in sorted(st_map, key=len, reverse=True):
            if sk.endswith("-" + key) or sk.endswith(key):
                return st_map[key]
        return ""

    exps: Dict[str, Dict[str, Any]] = {}
    out_jobs = []
    titles = thread_titles(jobs)
    for idx, j in enumerate(jobs):
        e = sim[j["id"]]
        num = exp_num(j.get("exp_id", ""))
        ex = explain.get("experiments", {}).get(num, {})
        ir = index.get(j.get("exp_id", ""), {})
        st = j.get("status", "pending")
        if st == "running":
            length = (e["end"] or now) - (parse_ts(j.get("started_utc")) or now)
        elif st == "sim" or e["status"] == "sim":
            length = (e["end"] or 0) - (e["start"] or 0)
        else:
            length = float(j.get("wall_s") or 0.0)
            if st == "pending":
                length = estimate_duration(j, hist)[0]
            elif not length and parse_ts(j.get("started_utc")) and finished_ts(j):
                length = finished_ts(j) - parse_ts(j.get("started_utc"))
        lane = lane_of(j)
        if lane == "kaggle":
            k = j.get("kaggle") or {}
            n = cores[j["id"]]
            effort = {"wall_h": length / 3600.0, "amount": n * length / 3600.0, "unit": "Kaggle session-hours (free)",
                      "who": f"{int(n)} Kaggle session{'s' if n != 1 else ''}"}
        elif lane == "mac-light":
            effort = {"wall_h": length / 3600.0, "amount": None, "unit": "", "who": "a little Mac CPU"}
        elif lane == "mac-gpu":
            effort = {"wall_h": length / 3600.0, "amount": length / 3600.0, "unit": "Mac GPU-hours",
                      "who": "the Mac GPU"}
        else:
            c = cores[j["id"]]
            effort = {"wall_h": length / 3600.0, "amount": c * length / 3600.0, "unit": "Mac core-hours",
                      "who": f"~{c:.0f} of {ncpu} Mac cores"}
        row = {
            "order": idx, "id": j["id"], "exp_id": j.get("exp_id"), "exp_num": num, "stage": j.get("stage"),
            "status": st, "approved": j.get("approved", False),
            "resource": j.get("resource"), "lane": lane, "depends_on": j.get("depends_on", []),
            "description": j.get("description", ""), "wall_cap_h": j.get("wall_cap_h"),
            "started": parse_ts(j.get("started_utc")), "finished": finished_ts(j),
            "wall_s": j.get("wall_s") or (length if st in ("done", "failed") and length else None),
            "exit_code": j.get("exit_code"),
            "wait": waits_for(j, by_id, index, now) if st == "pending" else None,
            "fail_reason": j.get("fail_reason"), "skip_reason": j.get("skip_reason"),
            "gate_result": j.get("gate_result"), "note": j.get("note"),
            "pred_start": e["start"] if e["status"] == "sim" else None,
            "pred_end": e["end"] if e["status"] in ("sim", "running") else None,
            "est_src": e.get("est_src"), "stranded": e.get("stranded"), "why": e.get("why"),
            "wait_s": e.get("wait_s"), "held_other": e.get("held_other"),
            "runner": (res["runners"][e["runner"]]["name"] if e.get("runner") is not None else None),
            "kaggle": j.get("kaggle"), "plain": plain_job(j), "thread_title": j.get("thread_title"), "unblocks": downstream(j["id"]), "effort": effort,
            "timing_sensitive": is_timing(j), "kind": j.get("kind"), "branch": j.get("branch"),
            "waiting_on_code": [d for d in j.get("depends_on", []) if by_id.get(d, {}).get("kind") == "code"
                                and by_id.get(d, {}).get("status") != "done"],
        }
        row.update(info[j["id"]])
        if row["status"] in ("done", "failed") and row["finished"] and now - row["finished"] < 48 * 3600:
            r = None
            if j.get("kaggle", {}).get("mode") == "eval_search":
                r = kaggle_result(j)
            elif row["started"]:
                dirs = [rpath(p) for p in j.get("watch_paths", [])]
                r = eval_progress(eval_files([p for p in dirs if p.is_dir()], row["started"], row["finished"]),
                                  None, now)
            if r:
                r.pop("files", None)
                row["result"] = r
        out_jobs.append(row)
        x = exps.setdefault(j.get("exp_id", ""), {
            "exp_id": j.get("exp_id"), "num": num, "name": exp_name(j.get("exp_id"), ex, titles),
            "what": ex.get("what", ""), "value": ex.get("value", ""), "why": ex.get("why", ""),
            "expected": ex.get("expected", ""), "result_plain": ex.get("result_plain", ""),
            "predicted_raw": ir.get("predicted", ""), "observed_raw": ir.get("observed", ""),
            "index_status": ir.get("status", ""), "report": ir.get("report_file", ""),
            "budget_wall_h": ir.get("budget_wall_h", ""), "budget_cpu_h": ir.get("budget_cpu_h", ""),
            "jobs": [], "mac_core_h_left": 0.0, "kaggle_session_h_left": 0.0, "wall_h_left": 0.0,
            "first_order": idx, "end": None})
        x["jobs"].append(j["id"])
        if st in ("pending", "running"):
            left = max(0.0, (e["end"] or now) - max(now, e["start"] or now)) / 3600.0 if e["end"] else 0.0
            if lane == "kaggle":
                x["kaggle_session_h_left"] += cores[j["id"]] * left
            elif lane in ("mac-cpu", "mac-gpu"):
                x["mac_core_h_left"] += (cores_now[j["id"]] if st == "running" else cores[j["id"]]) * left
            if e["end"]:
                x["end"] = max(x["end"] or 0, e["end"])

    # Modal pseudo-jobs in the job list, so the page can open them like any job.
    for mj in modal_jobs:
        ex = explain.get("experiments", {}).get(exp_num(mj["exp_id"] or ""), {})
        out_jobs.append({
            "order": 9999, "id": mj["id"], "exp_id": mj["exp_id"], "exp_num": exp_num(mj["exp_id"] or ""),
            "status": mj["status"], "approved": True, "resource": "modal-cpu", "lane": "modal", "depends_on": [],
            "description": f"Modal app {mj['app']['app_id']} ({mj['app'].get('description')}), state {mj['app'].get('state')}, "
                           f"{len(mj['containers'])} live container(s). Launched outside the queue.",
            "wall_cap_h": None, "started": mj["started"], "finished": mj["finished"], "wall_s": mj["wall_s"],
            "pred_start": None, "pred_end": None, "unblocks": [], "plain": ex.get("what", ""),
            "runner": "Modal (outside the queue)", "modal": {"cost": mj["cost"], "rate": mj["rate"],
                                                             "rate_src": mj["rate_src"], "app": mj["app"],
                                                             "containers": mj["containers"]},
            "effort": {"wall_h": mj["wall_s"] / 3600.0, "amount": mj["cost"], "unit": "USD of Modal credit (estimate)",
                       "who": f"{max(1, len(mj['containers']))} Modal container(s)"}})
        e_ = exps.setdefault(mj["exp_id"], {"exp_id": mj["exp_id"], "num": exp_num(mj["exp_id"] or ""),
                                            "name": ex.get("name", mj["exp_id"]), "what": ex.get("what", ""),
                                            "value": ex.get("value", ""), "why": ex.get("why", ""),
                                            "expected": ex.get("expected", ""), "result_plain": "",
                                            "predicted_raw": index.get(mj["exp_id"], {}).get("predicted", ""),
                                            "observed_raw": "", "index_status": index.get(mj["exp_id"], {}).get("status", ""),
                                            "report": index.get(mj["exp_id"], {}).get("report_file", ""),
                                            "jobs": [], "mac_core_h_left": 0.0, "kaggle_session_h_left": 0.0,
                                            "first_order": 9999, "end": None})
        e_["jobs"].append(mj["id"])
    for cj in colab["jobs"]:
        ex = explain.get("experiments", {}).get(exp_num(cj["exp_id"] or ""), {})
        st_ = {"queued": "pending", "ended with the session": "done", "not run": "skipped"}.get(cj["state"], cj["state"])
        out_jobs.append({
            "order": 9998, "id": cj["id"], "exp_id": cj["exp_id"], "exp_num": exp_num(cj["exp_id"] or ""),
            "status": st_, "approved": True, "resource": "colab-gpu", "lane": "colab", "depends_on": [],
            "description": cj.get("desc") or f"Colab job on {colab['session'].get('gpu') or 'a GPU'}, outside the queue.",
            "wall_cap_h": None, "started": cj["start"], "finished": cj["end"],
            "wall_s": ((cj["end"] or now) - cj["start"]) if cj["start"] else 0, "pred_start": None,
            "pred_end": cj["eta"], "unblocks": [], "plain": ex.get("what", ""), "runner": "Colab (outside the queue)",
            "colab": cj, "effort": {"wall_h": (((cj["end"] or cj["eta"] or now) - cj["start"]) / 3600.0) if cj["start"] else 0,
                                     "amount": None, "unit": "Colab compute units", "who": colab["session"].get("gpu") or "Colab GPU"}})
        if cj["exp_id"]:
            e_ = exps.setdefault(cj["exp_id"], {"exp_id": cj["exp_id"], "num": exp_num(cj["exp_id"]),
                                                "name": ex.get("name", cj["exp_id"]), "what": ex.get("what", ""),
                                                "value": ex.get("value", ""), "why": ex.get("why", ""),
                                                "expected": ex.get("expected", ""), "result_plain": "",
                                                "predicted_raw": index.get(cj["exp_id"], {}).get("predicted", ""),
                                                "observed_raw": "", "index_status": index.get(cj["exp_id"], {}).get("status", ""),
                                                "report": index.get(cj["exp_id"], {}).get("report_file", ""),
                                                "jobs": [], "mac_core_h_left": 0.0, "kaggle_session_h_left": 0.0,
                                                "first_order": 9998, "end": None})
            e_["jobs"].append(cj["id"])
    modal_cost_24h = sum(mj["cost"] for mj in modal_jobs if (mj["finished"] or now) > now - 24 * 3600)

    # Every unfinished experiment in INDEX.tsv, scheduled or not, with what holds it.
    open_status = {"planned", "running", "needs-writeup"}
    queued_exps = {j.get("exp_id") for j in jobs if j.get("status") in ("pending", "running")}
    modal_exps = {mj["exp_id"] for mj in modal_jobs if mj["status"] == "running"}
    colab_exps = {cj["exp_id"] for cj in colab["jobs"] if cj["state"] in ("running", "queued")}
    owed = dict(owed_writeups(index))
    owed.update({e: writeup.DUE for e, ir in index.items() if ir.get("status") == "needs-writeup"})     # no minute's wait
    backlog = []
    for eid, ir in index.items():
        if ir.get("status") not in open_status and eid not in queued_exps and eid not in owed:
            continue
        num = exp_num(eid)
        ex = explain.get("experiments", {}).get(num, {})
        bl = explain.get("blockers", {}).get(num, {})
        if eid in queued_exps:
            mine = [j for j in jobs if j.get("exp_id") == eid and j.get("status") in ("pending", "running")]
            run = [j["id"] for j in mine if j.get("status") == "running"]
            cat, why = ("running" if run else "queued"), (
                f"Running {', '.join(run)}" if run else f"{len(mine)} step(s) queued") + (
                f"; {len(mine) - len(run)} more queued" if run and len(mine) > len(run) else "")
        elif eid in colab_exps:
            cat, why = "running-outside", "Running on Colab (paid GPU), outside the queue."
        elif eid in modal_exps:
            cat, why = "running-outside", "Running on Modal, outside the queue."
        elif any(j.get("exp_id") == eid and j.get("status") == "failed" for j in jobs) and \
                not any(j.get("exp_id") == eid and j.get("status") in ("done",) for j in jobs) or \
                (ir.get("status") == "running" and any(j.get("exp_id") == eid and j.get("status") == "failed" for j in jobs)):
            fl = [j for j in jobs if j.get("exp_id") == eid and j.get("status") == "failed"]
            cat = "failed"
            why = "Its queue job" + ("s" if len(fl) > 1 else "") + " failed: " + "; ".join(
                f"{j['id']} ({j.get('fail_reason') or 'exit ' + str(j.get('exit_code'))}"
                f"{', ' + j['finished_utc'][:16].replace('T', ' ') if j.get('finished_utc') else ''})" for j in fl) + \
                (". The experiment log still says running." if ir.get("status") == "running" else ".")
        elif bl and bl.get("cat") in ("running-outside", "running", "queued"):   # hand-written: never believed
            cat, why = "stopped", "Marked as running outside the queue, but nothing is running for it now (Modal shows no app)."
        elif bl:
            cat, why = bl.get("cat", "not-queued"), bl.get("why", "")
        elif eid in owed:
            cat, why = "write-up", owed[eid][:1].upper() + owed[eid][1:] + "."
        else:
            txt = (ir.get("hypothesis", "") + " " + ir.get("lane", "")).lower()
            if "gated on" in txt or "after exp" in txt:
                cat, why = "waiting", "Waits on another experiment's result."
            elif any(w in txt for w in ("gpu", "colab", "modal")):
                cat, why = "paid-compute", "Needs paid or GPU compute."
            else:
                cat, why = "not-queued", "Planned but not queued yet; no blocker recorded."
        backlog.append({"exp_id": eid, "num": num, "name": exp_name(eid, ex, titles),
                        "what": ex.get("what") or ir.get("hypothesis", "")[:240], "value": ex.get("value", ""),
                        "agent": ir.get("agent", ""), "index_status": ir.get("status", ""), "cat": cat, "why": why,
                        "code": bl.get("code", ""), "predicted": ir.get("predicted", ""),
                        "report": ir.get("report_file", ""), "date": ir.get("date", "")})

    for x in exps.values():  # titles come from whichever job of the experiment carries one
        ex = explain.get("experiments", {}).get(x["num"], {})
        x["name"] = exp_name(x["exp_id"], ex, titles) if x["exp_id"] != ARENA_EXP else "Battlesphere update checks"
        x["what"] = x["what"] or index.get(x["exp_id"], {}).get("hypothesis", "")[:300]
    problems: Dict[str, str] = {}
    results = build_results(index, explain, out_jobs, now, problems)
    return {
        "results": results,
        "problems": list(problems.values()),
        "backlog": backlog,
        "colab": {k: v for k, v in colab.items() if k != "jobs"},
        "modal": {"checked": MODAL.get("checked"), "error": MODAL.get("error"), "ok_at": MODAL.get("ok_at"), "cost_24h": modal_cost_24h,
                  "running": sum(1 for mj in modal_jobs if mj["status"] == "running"),
                  "containers": len(MODAL.get("containers", []))},
        "no_runner": no_runner,
        "cleanup": dict(read_cleanup(), on=((q.get("defaults") or {}).get("cleanup") or {}).get("enabled", True) is not False),
        "now": now, "jobs": out_jobs, "spans": spans, "runners": res["runners"], "stranded": res["stranded"],
        "notes": res["notes"], "idle": idle, "util": util, "cpu_actual": actual, "gaps": gaps, "packing": packing,
        "experiments": list(exps.values()),
        "locks": [l for l in locks if l.get("status") == "ACTIVE"],
        "history": {"kaggle_pairs_per_h": hist["kaggle_pairs_per_h"], "kaggle_rate_n": hist["kaggle_rate_n"]},
        "queue_mtime": QUEUE.stat().st_mtime if QUEUE.exists() else None,
    }


# ---------------------------------------------------------------------------------------------- http

CPU_HIST: List[List[float]] = []  # [t, cores busy (sum of ps %cpu / 100), load1]


def sample_cpu_forever(period: float = 20.0) -> None:
    while True:
        try:
            out = subprocess.run(["ps", "-A", "-o", "%cpu="], capture_output=True, text=True, timeout=5).stdout
            busy = sum(float(x) for x in out.split() if x.replace(".", "", 1).isdigit()) / 100.0
            CPU_HIST.append([time.time(), busy, os.getloadavg()[0]])
            del CPU_HIST[:-5000]
        except Exception:
            pass
        time.sleep(period)


MODAL: Dict[str, Any] = {"apps": [], "containers": [], "checked": None, "error": None}
MODAL_RATE_DEFAULT = 4 * 0.0473 + 8 * 0.008  # $/h per container at modal_135.py's default size (4 cores, 8 GiB)


def modal_rate(num: str) -> Tuple[float, str]:
    """$/h per container from the experiment's Modal script defaults, if it has the usual CORES/MEM lines."""
    f = ROOT / "organic" / "cloud" / f"modal_{num}.py"
    try:
        txt = f.read_text()
        c = float(re.search(r'CORES\s*=\s*float\(os\.environ\.get\("[^"]+",\s*"([\d.]+)"', txt).group(1))
        m = float(re.search(r'MEM\s*=\s*int\(os\.environ\.get\("[^"]+",\s*"(\d+)"', txt).group(1))
        return c * 0.0473 + m / 1024 * 0.008, f"{f.name} defaults ({c:g} cores, {m / 1024:g} GiB)"
    except Exception:
        return MODAL_RATE_DEFAULT, "default 4 cores / 8 GiB"


# ---------------------------------------------------------------- live Kaggle logs
# `kaggle kernels logs <owner>/<slug> --follow` streams a running session's log (it replays from the start), so the
# tracker can show progress and interim scores mid-run without touching the job. Polled every KLIVE_PERIOD s.
KLIVE: Dict[str, Dict[str, Any]] = {}
KLIVE_PERIOD = 600
KAGGLE_BIN = os.path.expanduser("~/.local/bin/kaggle")


def kaggle_user() -> Optional[str]:
    if os.environ.get("KAGGLE_USERNAME"):
        return os.environ["KAGGLE_USERNAME"]
    try:
        return json.load(open(os.path.expanduser("~/.kaggle/kaggle.json")))["username"]
    except Exception:
        pass
    try:  # ask the kaggle tool itself (token-based login); reads only the user name
        py = os.path.expanduser("~/.local/share/uv/tools/kaggle/bin/python")
        out = subprocess.run([py, "-c", "from kaggle.api.kaggle_api_extended import KaggleApi; a=KaggleApi(); "
                              "a.authenticate(); print(a.get_config_value('username'))"],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return out or None
    except Exception:
        return None


_ARM_RE = re.compile(r"^\[([A-Za-z0-9_.+-]{1,24})\]\s?(.*)$")
_PROG_RE = re.compile(r"PROGRESS\s+pairs=(\d+)/(\d+)\s+score=([0-9.]+)\s+ci95=([0-9.]+)(?:\s+ssl=(\d+)/(\d+)/(\d+))?"
                      r"(?:\s+range=\S+)?(?:\s+wall_h=([0-9.]+))?")


def _klive_one(lines: List[str]) -> Dict[str, Any]:
    """Progress and interim scores from one arm's log lines: train_a4-style JSON lines ({"args"...}, {"update"...})
    and playout_eval's `PROGRESS pairs=a/b score=x ci95=y ssl=s/s/l range=.. wall_h=h` match lines."""
    out: Dict[str, Any] = {"lines": 0, "update": None, "games": None, "wall_h": None, "hours": None,
                           "progress": None, "evals": [], "last": None, "match": None}
    games_at: Dict[Any, Any] = {}
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        out["lines"] += 1
        out["last"] = ln[:240]
        m = _PROG_RE.search(ln)
        if m:
            done, tot = int(m.group(1)), int(m.group(2))
            out["match"] = {"pairs": done, "of": tot, "score": float(m.group(3)), "ci": float(m.group(4)),
                            "ssl": [int(m.group(x)) for x in (5, 6, 7)] if m.group(5) else None,
                            "wall_h": float(m.group(8)) if m.group(8) else None}
            out["progress"] = done / tot if tot else None
            continue
        if ln.startswith('{"args"'):
            try:
                out["hours"] = json.loads(ln)["args"].get("hours")
            except Exception:
                pass
        elif ln.startswith('{"update"'):
            try:
                d = json.loads(ln)
            except Exception:
                continue
            out.update(update=d.get("update"), games=d.get("games"), wall_h=d.get("wall_h"))
            games_at[d.get("update")] = d.get("games")
            evs = [e for e in (d.get("evals") if isinstance(d.get("evals"), list) else []) if isinstance(e, dict)]
            if isinstance(d.get("vs_ref"), (int, float)):
                evs.append({"eval_update": d.get("vs_ref_update"), "vs_ref": d["vs_ref"], "vs_ref_ci": d.get("vs_ref_ci")})
            for ev in evs:
                if ev.get("vs_ref") is not None and not any(e["update"] == ev.get("eval_update") for e in out["evals"]):
                    out["evals"].append({"update": ev.get("eval_update"), "score": ev["vs_ref"], "ci": ev.get("vs_ref_ci")})
    for e in out["evals"]:
        e["games"] = games_at.get(e["update"])
    out["evals"].sort(key=lambda e: (e["update"] is None, e["update"] or 0))
    if out["match"] is None and out["hours"] and out["wall_h"] is not None:
        out["progress"] = min(1.0, float(out["wall_h"]) / float(out["hours"]))
    return out


def parse_klive(text: str) -> Dict[str, Any]:
    """A session's whole log. Multi-arm scripts prefix lines with `[ARM]` (organic/kaggle_tee.sh): each arm is parsed
    on its own into out["arms"]; the top level is the unprefixed lines, or the only arm when there is one."""
    plain: List[str] = []
    arms: Dict[str, List[str]] = {}
    for ln in text.splitlines():
        m = _ARM_RE.match(ln.strip())
        if m and m.group(1) not in ("cores",):
            arms.setdefault(m.group(1), []).append(m.group(2))
        else:
            plain.append(ln)
    out = _klive_one(plain)
    parsed = {a: _klive_one(ls) for a, ls in arms.items()}
    parsed = {a: v for a, v in parsed.items() if v["progress"] is not None or v["evals"] or v["match"]}
    if parsed:
        out["arms"] = parsed
        if out["progress"] is None:
            if len(parsed) == 1:
                out.update({k_: v for k_, v in next(iter(parsed.values())).items()})
                out["arms"] = parsed
            else:
                ps = [v["progress"] for v in parsed.values() if v["progress"] is not None]
                out["progress"] = sum(ps) / len(ps) if ps else None
    return out


def klive_fetch(user: str, slug: str) -> None:
    try:
        r = subprocess.run(["nice", "-n", "19", KAGGLE_BIN, "kernels", "logs", f"{user}/{slug}", "--follow"],
                           capture_output=True, text=True, timeout=120)
        text = r.stdout
    except subprocess.TimeoutExpired as e:  # the stream stays open while the session runs: a timeout is normal
        text = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
    except Exception as e:
        KLIVE[slug] = dict(KLIVE.get(slug, {}), error=str(e)[:200], checked=time.time())
        return
    if text.strip():
        KLIVE[slug] = dict(parse_klive(text), checked=time.time(), ok_at=time.time(), error=None)
    else:
        KLIVE[slug] = dict(KLIVE.get(slug, {}), checked=time.time(), error="no log yet")


def poll_kaggle_live_forever() -> None:
    user = None
    while True:
        try:
            user = user or kaggle_user()
            if user:
                slugs = set()
                for j in load_queue().get("jobs", []):
                    if j.get("status") == "running" and j.get("kaggle"):
                        for sh in kaggle_shards(j):
                            if sh["state"] not in ("waiting", "complete", "error"):
                                slugs.add(sh["slug"])
                ths = [threading.Thread(target=klive_fetch, args=(user, sl), daemon=True) for sl in sorted(slugs)]
                for t in ths:
                    t.start()
                for t in ths:
                    t.join(150)
        except Exception:
            pass
        wait_for_viewer(KLIVE_PERIOD)


def poll_modal_forever(period: float = 120.0) -> None:
    exe = os.path.expanduser("~/.local/bin/modal")
    exe = exe if os.path.exists(exe) else "modal"
    while True:
        try:
            a = subprocess.run([exe, "app", "list", "--json"], capture_output=True, text=True, timeout=120)
            c = subprocess.run([exe, "container", "list", "--json"], capture_output=True, text=True, timeout=120)
            if a.returncode or c.returncode:
                raise RuntimeError((a.stderr or c.stderr or "modal CLI failed").strip()[-200:])
            MODAL.update(apps=json.loads(a.stdout or "[]"), containers=json.loads(c.stdout or "[]"),
                         checked=time.time(), ok_at=time.time(), error=None)
        except Exception as ex:
            MODAL.update(checked=time.time(), error=repr(ex)[:200])
        wait_for_viewer(period)


def parse_modal_ts(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace(" ", "T")).timestamp()
    except ValueError:
        return None


def clean(o: Any) -> Any:
    """NaN/inf are not JSON: send null."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


ARENA_PORT = 8081
ARENA_URL = f"http://127.0.0.1:{ARENA_PORT}/"
ARENA_LOG = ROOT / "play" / "data-aline" / "arena-launch.log"
_ARENA_STARTED: Dict[str, Any] = {"t": None, "pid": None}


def arena_up() -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", ARENA_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def arena_status() -> Dict[str, Any]:
    up = arena_up()
    pid = _ARENA_STARTED.get("pid")
    alive = False
    if pid:
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            alive = False
    st = "up" if up else ("starting" if alive else "down")
    tail = tail_lines(ARENA_LOG, 6) if st != "up" and ARENA_LOG.exists() else []
    return {"state": st, "url": ARENA_URL, "started": _ARENA_STARTED.get("t"), "log_tail": tail}


def arena_launch() -> Dict[str, Any]:
    """Start the a-line Battlesphere (play/play-aline.sh, crowned bot a6-po by default) fully detached: its own
    session, parented to init, so closing or archiving any Claude session never stops it. No-op if it's already up."""
    st = arena_status()
    if st["state"] != "down":
        return st
    ARENA_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = open(ARENA_LOG, "ab")
    log.write(f"\n=== launched from queueviz {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} ===\n".encode())
    log.flush()
    env = dict(os.environ, HOST=os.environ.get("ARENA_HOST", "0.0.0.0"))  # home network too (phone)
    pr = subprocess.Popen(["/bin/bash", str(ROOT / "play" / "play-aline.sh")], cwd=str(ROOT), start_new_session=True, env=env,
                          stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    _ARENA_STARTED.update(t=time.time(), pid=pr.pid)
    return arena_status()


# ---------------------------------------------------------------------------------------------- state cache
STATE_MAX_AGE = 120.0     # a page view rebuilds the snapshot only if it is older than this (21 Dec: <= 2 min)
REFRESH_MIN_AGE = 20.0    # the Refresh button rebuilds unless the snapshot is younger than this
VIEW_IDLE_S = 600.0       # background pollers (Kaggle logs, Modal) pause when no page has asked for 10 min


class StateCache:
    """One background builder; requests get the last snapshot at once. Nothing is built while nobody is looking."""

    def __init__(self, build=None, max_age: float = STATE_MAX_AGE, min_age: float = REFRESH_MIN_AGE) -> None:
        self._build = build
        self.max_age, self.min_age = max_age, min_age
        self.cv = threading.Condition()
        self.body: Optional[bytes] = None
        self.built_at = 0.0
        self.build_s: Optional[float] = None
        self.building = False
        self.last_view = 0.0
        self.error: Optional[str] = None
        self.started = 0.0

    def _run(self) -> None:
        t0 = time.time()
        body, err = None, None
        try:
            body = json.dumps(clean((self._build or build_state)()), default=str).encode()
        except BaseException as ex:  # keep serving the last good snapshot; show the error beside it
            import traceback
            err = repr(ex) + "\n" + traceback.format_exc()[-2000:]
        with self.cv:
            if body is not None:
                self.body, self.built_at = body, time.time()
            self.build_s, self.error, self.building = time.time() - t0, err, False
            self.cv.notify_all()

    def get(self, force: bool = False, wait: float = 0.0) -> Tuple[Optional[bytes], Dict[str, Any]]:
        """The current snapshot and its metadata. Starts a rebuild when it is stale (or on force, past min_age);
        never runs two builds at once. Blocks up to `wait` s only while there is no snapshot yet."""
        now = time.time()
        with self.cv:
            self.last_view = now
            age = now - self.built_at if self.body is not None else None
            if not self.building and (age is None or age > self.max_age or (force and age > self.min_age)):
                self.building, self.started = True, now
                threading.Thread(target=self._run, daemon=True).start()
            if self.body is None and wait > 0:
                self.cv.wait_for(lambda: self.body is not None or not self.building, timeout=wait)
            meta = {"built_at": self.built_at or None, "build_s": self.build_s, "building": self.building,
                    "max_age_s": self.max_age, "error": self.error,
                    # ages by this Mac's clock, so a phone with a wrong clock raises no false alarm
                    "age_s": time.time() - self.built_at if self.built_at else None,
                    "building_s": time.time() - self.started if self.building else None}
            return self.body, meta

    def viewed_recently(self) -> bool:
        return time.time() - self.last_view < VIEW_IDLE_S


STATE = StateCache()


def wait_for_viewer(period: float) -> None:
    """Sleep `period`, then keep sleeping while nobody has the page open (pollers cost CPU only when watched)."""
    time.sleep(period)
    while not STATE.viewed_recently():
        time.sleep(15)


SOURCES = (HERE / "server.py", HERE / "waits.py") + tuple(
    ROOT / "organic" / "expq" / f"{m}.py" for m in ("writeup", "planner", "interfaces", "store", "locks"))


def source_stamp(files=SOURCES) -> Tuple[Optional[int], ...]:
    out: List[Optional[int]] = []
    for f in files:
        try:
            out.append(f.stat().st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def compiles(files=SOURCES) -> bool:
    try:
        for f in files:
            compile(f.read_bytes(), str(f), "exec")
        return True
    except (OSError, SyntaxError, ValueError):
        return False


LOADED = source_stamp()  # taken at import: an update landing during start-up is noticed too


def loads() -> bool:
    """Syntax is not enough: an import error after the restart would leave no tracker at all."""
    r = subprocess.run([sys.executable, str(HERE / "server.py"), "--help"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
    return r.returncode == 0


def restart_on_new_code(started: Tuple[Optional[int], ...], period: float = 10.0) -> None:
    """A git pull or merge changes the code under a running server: start again in place, once the files have been
    still for one period and all of them compile. index.html needs none of this (read on every request)."""
    seen = started
    while True:
        time.sleep(period)
        now = source_stamp()
        try:
            if now != started and now == seen and compiles() and loads():
                print("queue visualiser: its code changed, restarting", flush=True)
                os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as ex:  # keep watching: the next change must still be noticed
            print(f"queue visualiser: could not restart on new code: {ex!r}", flush=True)
        seen = now


def client_kind(addr: str) -> str:
    """'local' (this Mac), 'lan' (home network: private or link-local address) or 'other' (refused)."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return "other"
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "local"
    if ip.is_private or ip.is_link_local:
        return "lan"
    return "other"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _kind(self) -> str:
        return client_kind(self.client_address[0])

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        # Changing anything (starting Battlesphere) only from this Mac; phones and other LAN devices can only look.
        if self._kind() != "local":
            self._send(403, b"only from this Mac", "text/plain")
            return
        # Only this page may press the button (same origin); the server listens on 127.0.0.1 only.
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if origin and origin.split("://", 1)[-1] != host:
            self._send(403, b"cross-origin request refused", "text/plain")
            return
        if path == "/api/arena":
            self._send(200, json.dumps(arena_launch()).encode(), "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        kind = self._kind()
        if kind == "other":  # read-only page, but only for this Mac and the home network
            self._send(403, b"home network only", "text/plain")
            return
        if path == "/api/whoami":
            self._send(200, json.dumps({"client": kind}).encode(), "application/json")
            return
        if path == "/api/arena":
            self._send(200, json.dumps(arena_status()).encode(), "application/json")
            return
        if path in ("/", "/index.html"):
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            # cached snapshot (built in the background, at most every STATE_MAX_AGE s, only while someone looks);
            # ?refresh=1 (the page's Refresh button) asks for a rebuild now
            from urllib.parse import parse_qs, urlsplit
            force = (parse_qs(urlsplit(self.path).query).get("refresh") or [""])[0] == "1"
            body, meta = STATE.get(force=force, wait=20)
            if body is None and meta["building"]:
                self._send(503, json.dumps({"starting": True}).encode(), "application/json")
                return
            if body is None:
                self._send(500, json.dumps({"error": meta.get("error") or "no snapshot yet", "cache": meta}).encode(),
                           "application/json")
                return
            # splice the cache metadata into the cached JSON object without re-encoding it
            self._send(200, body[:-1] + b', "cache": ' + json.dumps(meta).encode() + b"}", "application/json")
        elif path == "/api/cache":
            _, meta = STATE.get()
            self._send(200, json.dumps(meta).encode(), "application/json")
        elif path == "/report":
            from urllib.parse import parse_qs, urlsplit
            q = parse_qs(urlsplit(self.path).query)
            name = Path((q.get("f") or [""])[0]).name  # experiments/<name>.md only
            f = ROOT / "experiments" / name
            if name.endswith(".md") and f.is_file():
                self._send(200, f.read_bytes(), "text/plain; charset=utf-8")
            else:
                self._send(404, b"no such report", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = this Mac and the home network (phone); 127.0.0.1 = this Mac only")
    ap.add_argument("--dump", action="store_true", help="print one /api/state snapshot and exit")
    ap.add_argument("--profile", metavar="FILE", help="build one snapshot under cProfile, write the top functions "
                    "(cumulative time) to FILE, and exit")
    a = ap.parse_args()
    if a.dump:
        print(json.dumps(clean(build_state()), default=str, indent=1))
        return
    if a.profile:
        import cProfile
        import io
        import pstats
        t0 = time.time()
        pr = cProfile.Profile()
        pr.runcall(build_state)
        buf = io.StringIO()
        buf.write(f"build_state wall {time.time() - t0:.1f}s, load {os.getloadavg()}\n")
        pstats.Stats(pr, stream=buf).sort_stats("cumulative").print_stats(40)
        Path(a.profile).write_text(buf.getvalue())
        print(buf.getvalue().splitlines()[0])
        return
    import threading
    threading.Thread(target=restart_on_new_code, args=(LOADED,), daemon=True).start()
    threading.Thread(target=sample_cpu_forever, daemon=True).start()
    threading.Thread(target=poll_modal_forever, daemon=True).start()
    threading.Thread(target=poll_kaggle_live_forever, daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"queue visualiser on http://{a.host}:{a.port}/ (read-only)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Exp 250: where our compute goes, mode by mode (experiments/2026-12-20_250_resource-profile.md).

Measurement only: the workloads are our own scripts run as they run in production; this file watches them.

  sysmon --out F.jsonl           every second: whole-Mac CPU (user/sys/idle from `top`), GPU busy % (ioreg
                                 IOAccelerator "Device Utilization %"), and per process of this job's process group
                                 its CPU (cores, from proc_pid_rusage) and physical footprint (includes MPS buffers);
                                 every 5 s memory pressure and swap. Runs until SIGTERM or its parent exits.
  run --out DIR [--snap-at S | --snap-cpu C] [--snap-secs N] [--snaps K] -- CMD...
                                 runs CMD (stdout -> DIR/stdout.log), takes K stack snapshots with macOS `sample`
                                 (10 ms interval) of the busiest process in CMD's tree, S seconds after start or once
                                 CMD's tree uses C cores, and writes DIR/run.json (wall, CPU, peak footprint, marks)
  live --out DIR --run RUNDIR [--snap-secs N] -- CMD...
                                 the trainer: one snapshot while only self-play runs (before the first update is
                                 logged), one in the learner step of update 3 (after 2 log lines) and one late in it
  parse FILE...                  `sample` text -> per thread kind, samples by category (see CATS) and top leaves
  report DIR                     DIR/summary.json + summary.md from every run.json, arms.jsonl, sysmon.jsonl, snapshot

`sample` pauses the process briefly per tick, so timings taken while a snapshot runs are a little slow; the learner
arms report median per-minibatch time, which a short snapshot does not move.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "organic"))
GB = 2 ** 30


# ---------------------------------------------------------------------------------------------------------------------
# process probes (macOS; elsewhere they return None so the parser and report can be tested anywhere)
# ---------------------------------------------------------------------------------------------------------------------
def _timebase_ns() -> float:
    """mach absolute time units -> ns (Apple Silicon: 125/3)."""
    if sys.platform != "darwin":
        return 1.0

    class TB(ctypes.Structure):
        _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]
    tb = TB()
    ctypes.CDLL("/usr/lib/libSystem.dylib").mach_timebase_info(ctypes.byref(tb))
    return tb.numer / tb.denom


_TB = None


def rusage(pid: int) -> tuple[float, float] | None:
    """(CPU seconds user+system, physical footprint GB) of pid, or None."""
    global _TB
    try:
        from expq import hostmem
    except Exception:  # noqa: BLE001
        return None
    lib = hostmem._lib()
    if lib is None or sys.platform != "darwin":
        return None
    if _TB is None:
        _TB = _timebase_ns()
    ri = hostmem._RUsageV0()
    try:
        if lib.proc_pid_rusage(int(pid), 0, ctypes.byref(ri)) != 0:
            return None
    except Exception:  # noqa: BLE001
        return None
    return (ri.user_time + ri.system_time) * _TB / 1e9, ri.phys_footprint / GB


def ps_table() -> list[tuple[int, int, int, str]]:
    """(pid, ppid, pgid, command name) of every process."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid=,comm="], capture_output=True, text=True,
                             timeout=10).stdout
    except Exception:  # noqa: BLE001
        return []
    rows = []
    for ln in out.splitlines():
        p = ln.split(None, 3)
        if len(p) == 4 and p[0].isdigit():
            rows.append((int(p[0]), int(p[1]), int(p[2]), os.path.basename(p[3].strip())))
    return rows


def tree(root: int, table=None) -> list[int]:
    """root and all its descendants."""
    table = table if table is not None else ps_table()
    kids = defaultdict(list)
    for pid, ppid, _, _ in table:
        kids[ppid].append(pid)
    out, todo = [], [root]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


GPU_KEYS = {"Device Utilization %": "gpu_dev", "Renderer Utilization %": "gpu_ren", "Tiler Utilization %": "gpu_til",
            "In use system memory": "gpu_mem_gb", "Alloc system memory": "gpu_alloc_gb"}


def gpu_stats() -> dict:
    """GPU busy % and memory from `ioreg -r -d 1 -w 0 -c IOAccelerator` (no root needed)."""
    try:
        out = subprocess.run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:  # noqa: BLE001
        return {}
    r = {}
    for k, name in GPU_KEYS.items():
        m = re.search(r'"%s"=(\d+)' % re.escape(k), out)
        if m:
            v = int(m.group(1))
            r[name] = round(v / GB, 3) if name.endswith("_gb") else v
    return r


def sysctl(name: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------------------------------------------------------------
# sysmon
# ---------------------------------------------------------------------------------------------------------------------
TOP_CPU = re.compile(r"CPU usage:\s*([\d.]+)% user,\s*([\d.]+)% sys,\s*([\d.]+)% idle")


def sysmon(out: Path, interval: float, pgid: int):
    out.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    cpu = {}
    top = None
    if sys.platform == "darwin":  # one long-lived `top` gives whole-machine CPU every second
        top = subprocess.Popen(["top", "-l", "0", "-s", str(max(1, int(interval))), "-n", "0"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)

        def read_top():
            for ln in top.stdout:
                m = TOP_CPU.search(ln)
                if m:
                    cpu.update(cpu_user=float(m.group(1)), cpu_sys=float(m.group(2)), cpu_idle=float(m.group(3)))
        threading.Thread(target=read_top, daemon=True).start()
    last: dict[int, tuple[float, float]] = {}
    ppid0, n = os.getppid(), 0
    with out.open("a") as f:
        while not stop.is_set() and os.getppid() == ppid0:
            t = time.time()
            rec = {"t": round(t, 2), **cpu, **gpu_stats()}
            procs, job_cores, job_fp = [], 0.0, 0.0
            for pid, _, pg, comm in ps_table():
                if pg != pgid or pid == os.getpid():
                    continue
                ru = rusage(pid)
                if ru is None:
                    continue
                c = 0.0
                if pid in last:
                    c = max(0.0, (ru[0] - last[pid][0]) / max(t - last[pid][1], 1e-3))
                last[pid] = (ru[0], t)
                job_cores += c
                job_fp += ru[1]
                procs.append([pid, comm, round(c, 2), round(ru[1], 3)])
            procs.sort(key=lambda p: -p[3])
            rec.update(job_cores=round(job_cores, 2), job_fp_gb=round(job_fp, 3), procs=procs[:8])
            if n % 5 == 0:
                rec["pressure"] = sysctl("kern.memorystatus_vm_pressure_level")
                m = re.search(r"used = ([\d.]+)M", sysctl("vm.swapusage"))
                if m:
                    rec["swap_gb"] = round(float(m.group(1)) / 1024, 2)
            f.write(json.dumps(rec) + "\n")
            f.flush()
            n += 1
            stop.wait(max(0.05, interval - (time.time() - t)))
    if top is not None:
        top.terminate()


# ---------------------------------------------------------------------------------------------------------------------
# snapshots and run wrapper
# ---------------------------------------------------------------------------------------------------------------------
def snap(pid: int, secs: float, out: Path, interval_ms: int = 10) -> dict:
    """`sample PID secs interval_ms -file out`; returns a mark (ok or the error)."""
    t = time.time()
    try:
        r = subprocess.run(["sample", str(pid), str(int(secs)), str(interval_ms), "-mayDie", "-file", str(out)],
                           capture_output=True, text=True, timeout=secs + 120)
        ok = r.returncode == 0 and out.exists()
        err = "" if ok else (r.stderr or r.stdout)[-400:]
    except Exception as ex:  # noqa: BLE001
        ok, err = False, repr(ex)
    return {"snap": out.name, "pid": pid, "t0": round(t, 2), "t1": round(time.time(), 2), "ok": ok, "err": err}


class TreeWatch:
    """CPU and footprint of a process tree, polled every second (peak footprint, CPU rate, busiest pid)."""

    def __init__(self, root: int):
        self.root, self.prev, self.rate, self.peak_fp, self.cpu0 = root, {}, {}, 0.0, None
        self.cpu_total = 0.0
        self.seen: dict[int, float] = {}

    def poll(self):
        t = time.time()
        tot_fp = 0.0
        for p in tree(self.root):
            ru = rusage(p)
            if ru is None:
                continue
            tot_fp += ru[1]
            if p in self.prev:
                self.rate[p] = max(0.0, (ru[0] - self.prev[p][0]) / max(t - self.prev[p][1], 1e-3))
            self.prev[p] = (ru[0], t)
            self.seen[p] = ru[0]
        self.peak_fp = max(self.peak_fp, tot_fp)
        self.cpu_total = sum(self.seen.values())

    def cores(self) -> float:
        return sum(self.rate.values())

    def busiest(self) -> int:
        return max(self.rate, key=self.rate.get) if self.rate else self.root


def run_cmd(out: Path, cmd: list[str], snap_at: float, snap_cpu: float, snap_secs: float, snaps: int,
            snap_gap: float, extra_marks: list | None = None, on_poll=None) -> int:
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with (out / "stdout.log").open("w") as so:
        p = subprocess.Popen(cmd, stdout=so, stderr=subprocess.STDOUT)
    w = TreeWatch(p.pid)
    marks, next_snap, k = list(extra_marks or []), None, 0
    while p.poll() is None:
        w.poll()
        el = time.time() - t0
        if k < snaps and (snaps > 0):
            due = (snap_at > 0 and el >= snap_at and next_snap is None) or \
                  (snap_cpu > 0 and next_snap is None and w.cores() >= snap_cpu and el > 3)
            if next_snap is not None and time.time() >= next_snap:
                due = True
            if due:
                m = snap(w.busiest(), snap_secs, out / f"snap{k}.txt")
                m["cores_before"] = round(w.cores(), 2)
                marks.append(m)
                k += 1
                next_snap = time.time() + snap_gap
        if on_poll is not None and k < snaps:
            r = on_poll(w, el)
            if r:
                m = snap(w.busiest() if r == "busiest" else p.pid, snap_secs, out / f"snap{k}.txt")
                m["cores_before"] = round(w.cores(), 2)
                marks.append(m)
                k += 1
        time.sleep(1.0)
    w.poll()
    t1 = time.time()
    res = {"cmd": cmd, "rc": p.returncode, "t0": round(t0, 2), "t1": round(t1, 2), "wall_s": round(t1 - t0, 1),
           "cpu_s": round(w.cpu_total, 1), "cores": round(w.cpu_total / max(t1 - t0, 1e-3), 2),
           "peak_tree_fp_gb": round(w.peak_fp, 3), "marks": marks}
    (out / "run.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k2: res[k2] for k2 in ("rc", "wall_s", "cpu_s", "cores", "peak_tree_fp_gb")}), flush=True)
    return p.returncode


def live(out: Path, run: Path, cmd: list[str], snap_secs: float) -> int:
    """The trainer: snapshot 0 while self-play runs before any update is logged, 1 and 2 in update 3's learner step."""
    log = run / "log.jsonl"
    st = {"done": set(), "t2": None}

    def lines():
        try:
            return sum(1 for ln in log.read_text().splitlines() if ln.strip())
        except OSError:
            return 0

    def on_poll(w, el):
        n = lines()
        if "collect" not in st["done"] and n == 0 and el > 5 and w.cores() >= 2.2:
            st["done"].add("collect")
            return "busiest"
        if n >= 2 and st["t2"] is None:
            st["t2"] = time.time()
        if st["t2"] is not None and "learn" not in st["done"] and time.time() - st["t2"] >= 15:
            st["done"].add("learn")
            return "root"
        if st["t2"] is not None and "late" not in st["done"] and time.time() - st["t2"] >= 70 and n < 3:
            st["done"].add("late")
            return "root"
        return None
    return run_cmd(out, cmd, 0, 0, snap_secs, 3, 0, on_poll=on_poll)


# ---------------------------------------------------------------------------------------------------------------------
# `sample` parser
# ---------------------------------------------------------------------------------------------------------------------
LINE = re.compile(r"^(?P<pre>[\s+!:|]*?)(?P<n>\d+)\s+(?P<rest>.*)$")
SYM = re.compile(r"^(?P<sym>.*?)\s+\(in (?P<lib>[^)]*)\)")
WAITS = re.compile(r"^(__psynch_cvwait|__psynch_mutexwait|__semwait_signal|semaphore_wait_trap|semaphore_timedwait_trap|"
                   r"mach_msg2_trap|mach_msg_trap|__ulock_wait2?|__workq_kernreturn|kevent\w*|__select|__wait4|"
                   r"__sigsuspend|__pthread_kill|nanosleep|__nanosleep|read|__read_nocancel|poll|__poll)$")
GO = "github.com/adams-shaun/gorge/"
# owner categories, tried on each frame from the leaf upward; the first frame that matches owns the sample
CATS = [
    ("gpu_wait", lambda f, l: bool(re.search(r"waitUntilCompleted|MPSStream::synchronize|commitAndWait|"
                                             r"mps::.*[Ss]ynchroni[sz]e|waitUntilScheduled", f))),
    ("go_forward", lambda f, l: bool(re.search(r"organic\.\(\*GoNet\)|organic\.(linear|layerNorm|gelu|erf32|gemmNT|"
                                               r"gemmNN|addTo|row|grow)\b|cblas_sgemm|sgemm|APL_|BLAS", f))
                   or bool(re.search(r"libBLAS|vecLib|libvDSP|libLAPACK|libsparse|libBNNS", l))),
    ("go_gc", lambda f, l: bool(re.search(r"^runtime\.(gcBgMarkWorker|gcDrain|scanobject|scanblock|greyobject|"
                                          r"markroot|gcAssistAlloc|bgsweep|sweepone|bgscavenge|scavenge|"
                                          r"wbBufFlush|gcMarkDone|gcStart|findObject)", f))),
    ("go_alloc", lambda f, l: bool(re.search(r"^runtime\.(mallocgc|newobject|makeslice|growslice|memclrNoHeap|"
                                             r"memmove)", f))),
    ("cgo", lambda f, l: bool(re.search(r"^runtime\.(cgocall|asmcgocall|cgocallback|cgocallbackg|exitsyscall|"
                                        r"entersyscall)|crosscall2|_cgo_", f))),
    ("go_engine", lambda f, l: (GO + "dirac") in f or (GO + "engine") in f or (GO + "internal") in f),
    ("go_search", lambda f, l: (GO + "organic") in f or (GO + "search") in f or f.startswith("_cgoexp")),
    ("go_other", lambda f, l: f.startswith(GO)),
    ("go_runtime", lambda f, l: f.startswith("runtime.")),
    ("autograd_wait", lambda f, l: bool(re.search(r"autograd::ReadyQueue::pop|autograd::Engine::execute_with_graph_task|"
                                                  r"autograd::Engine::thread_main", f))),
    ("mps_compile", lambda f, l: bool(re.search(r"MPSGraph compileWithDevice|MPSGraphExecutable init|"
                                                r"getExecutableForDevice|commonPreInitWithDescriptor|"
                                                r"newComputePipelineState|MTLCompiler", f))),
    ("mps_encode", lambda f, l: bool(re.search(r"MetalPerformanceShaders|MPSCore|MPSNDArray|MPSGraph|MPSNeural|"
                                               r"MPSMatrix|^Metal$|AGXMetal|IOGPU|MetalTools", l))),
    ("torch_host", lambda f, l: bool(re.search(r"libtorch|libc10|libshm|_C\.cpython", l))),
    ("numpy", lambda f, l: bool(re.search(r"_multiarray_umath|numpy|_pocketfft|_umath", l))),
    ("python", lambda f, l: bool(re.search(r"^Python$|libpython|python3", l))),
]
GROUPS = [("main", lambda path, head: "com.apple.main-thread" in head or "Main Thread" in head),
          ("mps_stream", lambda path, head: "metal gpu stream" in head),
          ("autograd", lambda path, head: any("autograd::Engine::thread_main" in f for f, _ in path)
                                          and not any("PythonEngine::execute" in f for f, _ in path)),
          ("metal", lambda path, head: bool(re.search(r"Metal|MPS|AGX|IOGPU", head)) or (
              any(re.search(r"Metal|IOGPU|AGX|MTLIOAccel|MPSGraph", f + " " + l) for f, l in path)
              and not any(f.startswith(("Py", "_Py")) or f.startswith("runtime.") for f, _ in path))),
          ("python_thread", lambda path, head: any(re.search(r"pythread_wrapper|thread_run|PyThread_start", f)
                                                   for f, _ in path)),
          ("go", lambda path, head: any(f.startswith("runtime.") or f.startswith(GO) for f, _ in path)),
          ("torch_pool", lambda path, head: any(re.search(r"c10::ThreadPool|at::internal|libomp|__kmp|\bomp_", f + " " + l)
                                                for f, l in path)),
          ("other", lambda path, head: True)]


def classify(path: list[tuple[str, str]]) -> str:
    leaf_f = path[-1][0] if path else ""
    wait = bool(WAITS.match(leaf_f))
    owner = "other"
    for f, l in reversed(path):
        for name, test in CATS:
            if test(f, l):
                owner = name
                break
        else:
            continue
        break
    if owner == "gpu_wait":
        return "gpu_wait"
    if owner == "autograd_wait":
        return "wait:autograd"
    return f"wait:{owner}" if wait else owner


def parse_sample(text: str) -> dict:
    """`sample` output -> {"threads": [...], "groups": {group: {category: samples}}, "top_leaves": ...}."""
    lines = text.splitlines()
    try:
        i0 = next(i for i, ln in enumerate(lines) if ln.startswith("Call graph:")) + 1
    except StopIteration:
        return {"error": "no call graph"}
    threads, stack, cur = [], [], None
    nodes = []  # (thread index, depth col, count, func, lib, parent node index)
    for ln in lines[i0:]:
        if not ln.strip():
            if cur is not None and nodes:
                break
            continue
        if ln.startswith("Total number in stack") or ln.startswith("Sort by top of stack"):
            break
        m = LINE.match(ln)
        if not m:
            continue
        col = len(m.group("pre"))
        rest = m.group("rest")
        if rest.startswith("Thread_"):
            cur = len(threads)
            threads.append({"head": rest, "samples": int(m.group("n"))})
            stack = [(col, -1)]
            continue
        if cur is None:
            continue
        sm = SYM.match(rest)
        func, lib = (sm.group("sym").strip(), sm.group("lib").strip()) if sm else (rest.split("  ")[0].strip(), "")
        while stack and stack[-1][0] >= col:
            stack.pop()
        parent = stack[-1][1] if stack else -1
        nodes.append([cur, col, int(m.group("n")), func, lib, parent, 0])
        stack.append((col, len(nodes) - 1))
    for nd in nodes:  # children's counts, for self = count - children
        if nd[5] >= 0:
            nodes[nd[5]][6] += nd[2]
    groups: dict[str, Counter] = defaultdict(Counter)
    leaves: dict[str, Counter] = defaultdict(Counter)
    per_thread = []
    tgroup = {}
    for idx, nd in enumerate(nodes):
        self_n = nd[2] - nd[6]
        if self_n <= 0:
            continue
        path, j = [], idx
        while j >= 0:
            path.append((nodes[j][3], nodes[j][4]))
            j = nodes[j][5]
        path.reverse()
        ti = nd[0]
        if ti not in tgroup:
            head = threads[ti]["head"]
            tgroup[ti] = next(g for g, test in GROUPS if test(path, head))
        g = tgroup[ti]
        cat = classify(path)
        groups[g][cat] += self_n
        leaves[g][f"{nd[3][:90]} [{nd[4]}]"] += self_n
    for ti, t in enumerate(threads):
        per_thread.append({"head": t["head"][:80], "samples": t["samples"], "group": tgroup.get(ti, "idle")})
    out = {"threads": len(threads), "groups": {}, "top_leaves": {}}
    for g, c in groups.items():
        tot = sum(c.values())
        out["groups"][g] = {"threads": sum(1 for x in per_thread if x["group"] == g), "samples": tot,
                            "share": {k: round(v / tot, 4) for k, v in c.most_common()}}
        out["top_leaves"][g] = [[k, round(v / tot, 4)] for k, v in leaves[g].most_common(15)]
    out["per_thread"] = sorted(per_thread, key=lambda x: -x["samples"])[:40]
    return out


def busy_view(parsed: dict) -> dict:
    """Thread kinds' busy work in samples (waits removed), shares of all busy samples: what the process's CPU does."""
    busy = Counter()
    for g, d in parsed.get("groups", {}).items():
        for cat, sh in d["share"].items():
            if cat.startswith("wait:"):
                continue
            busy[cat] += sh * d["samples"]
    tot = sum(v for k, v in busy.items() if k != "gpu_wait")
    return {k: round(v / tot, 4) for k, v in busy.most_common() if k != "gpu_wait" and tot > 0}


# ---------------------------------------------------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------------------------------------------------
def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for ln in p.read_text().splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            pass
    return out


def window(sm: list[dict], t0: float, t1: float) -> dict:
    """Mean GPU busy, whole-Mac CPU and this job's cores, peak job footprint between t0 and t1."""
    rows = [r for r in sm if t0 <= r["t"] <= t1]
    if not rows:
        return {}

    def mean(k):
        v = [r[k] for r in rows if k in r]
        return round(sum(v) / len(v), 2) if v else None

    def peak(k):
        v = [r[k] for r in rows if k in r]
        return round(max(v), 3) if v else None
    busy = mean("cpu_idle")
    return {"secs": len(rows), "gpu_busy_pct": mean("gpu_dev"), "gpu_busy_max": peak("gpu_dev"),
            "mac_cpu_busy_pct": round(100 - busy, 1) if busy is not None else None, "job_cores": mean("job_cores"),
            "job_fp_peak_gb": peak("job_fp_gb"), "gpu_mem_peak_gb": peak("gpu_mem_gb"),
            "swap_gb_max": peak("swap_gb")}


def report(d: Path):
    sm = load_jsonl(d / "sysmon.jsonl")
    res = {"phases": {}, "arms": [], "snapshots": {}}
    for rj in sorted(d.rglob("run.json")):
        r = json.loads(rj.read_text())
        name = str(rj.parent.relative_to(d))
        r["window"] = window(sm, r["t0"], r["t1"])
        for m in r.get("marks", []):
            sp = rj.parent / m["snap"]
            if m.get("ok") and sp.exists():
                pp = parse_sample(sp.read_text(errors="replace"))
                pp["busy"] = busy_view(pp)
                (sp.with_suffix(".json")).write_text(json.dumps(pp, indent=1))
                res["snapshots"][f"{name}/{m['snap']}"] = {"groups": {g: {"threads": v["threads"], "share": dict(
                    list(v["share"].items())[:8])} for g, v in pp.get("groups", {}).items()}, "busy": pp["busy"]}
        res["phases"][name] = {k: r[k] for k in ("rc", "wall_s", "cpu_s", "cores", "peak_tree_fp_gb", "window")}
    for a in load_jsonl(d / "arms.jsonl"):
        a["window"] = window(sm, a.get("t0_unix", 0), a.get("t1_unix", 0))
        res["arms"].append(a)
    live_log = load_jsonl(d / "live" / "run" / "log.jsonl")
    res["live_updates"] = [{k: u.get(k) for k in ("update", "games", "rows", "train_s", "wait_s", "wait_cores",
                                                  "cpu_h", "wall_h", "epochs_done")} for u in live_log]
    for u in res["live_updates"]:  # learner time per 1,000 rows and pass: comparable with the arms' steady rows/s
        if u.get("train_s") and u.get("rows") and u.get("epochs_done"):
            u["ms_per_row_pass"] = round(1000 * u["train_s"] / (u["rows"] * u["epochs_done"]), 4)
    (d / "summary.json").write_text(json.dumps(res, indent=1))
    md = ["# Exp 250 summary (generated)", "", "## Learner arms (one update, same batch)", "",
          "| arm | torch | chunks | steady rows/s | median mb s | wall s | GPU busy % | MPS peak GB | footprint peak GB "
          "| pi_loss | v_loss |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for a in res["arms"]:
        w = a.get("window", {})
        if a.get("failed"):
            md.append(f"| {a.get('tag')} | failed (rc {a.get('rc')}) | | | | | | | | | |")
            continue
        md.append(f"| {a.get('tag')} | {a.get('torch', '')[:6]} | {a.get('len_chunks')} | {a.get('steady_rows_per_s')} "
                  f"| {a.get('mb_median_s')} | {a.get('wall_s')} | {w.get('gpu_busy_pct')} | "
                  f"{a.get('peak_dev_driver_gb')} | {a.get('peak_footprint_gb')} | {a.get('check', {}).get('pi_loss')} "
                  f"| {a.get('check', {}).get('v_loss')} |")
    md += ["", "## Phases", "", "| phase | rc | wall s | cores | GPU busy % | Mac CPU busy % | peak footprint GB |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for k, v in res["phases"].items():
        w = v.get("window", {})
        md.append(f"| {k} | {v['rc']} | {v['wall_s']} | {v['cores']} | {w.get('gpu_busy_pct')} | "
                  f"{w.get('mac_cpu_busy_pct')} | {v['peak_tree_fp_gb']} |")
    md += ["", "## Live trainer (239's settings) per update", "", "| update | rows | train s | wait s | ms per row-pass |",
           "|---:|---:|---:|---:|---:|"]
    for u in res["live_updates"]:
        if u.get("update") is None:
            continue
        md.append(f"| {u.get('update')} | {u.get('rows')} | {u.get('train_s')} | {u.get('wait_s')} | "
                  f"{u.get('ms_per_row_pass')} |")
    md += ["", "## Where busy CPU samples go (stack snapshots)", ""]
    for k, v in res["snapshots"].items():
        md.append(f"- **{k}**: " + ", ".join(f"{c} {s:.0%}" for c, s in list(v["busy"].items())[:8]))
        for g, gv in v["groups"].items():
            md.append(f"  - {g} ({gv['threads']} threads): " + ", ".join(f"{c} {s:.0%}" for c, s in gv["share"].items()))
    (d / "summary.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


def _xctrace_rows(path: Path, want: tuple[str, ...]):
    """Rows of an `xctrace export --xpath ...table[@schema=...]` XML file as dicts {tag: text} for the wanted child
    tags. xctrace writes each distinct value once with id="N" and later as ref="N"; refs are resolved."""
    import xml.etree.ElementTree as ET
    seen: dict[str, str] = {}
    for _ev, el in ET.iterparse(str(path), events=("end",)):
        if el.tag != "row":
            continue
        row = {}
        for ch in el:
            rid, ref = ch.get("id"), ch.get("ref")
            txt = seen.get(ref, "") if ref else (ch.text or "")
            if rid:
                seen[rid] = txt
            if ch.tag in want and ch.tag not in row:
                row[ch.tag] = txt
            for sub in ch.iter():      # nested values (labels) also carry ids that later rows refer to
                if sub is not ch and sub.get("id"):
                    seen[sub.get("id")] = sub.text or ""
        el.clear()
        yield row


def gpu_trace(stem: Path, skip_frac: float = 0.25) -> dict:
    """GPU busy share from a Metal System Trace export (exp 250b): metal-gpu-state-intervals gives Active/Idle
    periods; the first skip_frac of the span (model load, MPSGraph compiles) is reported apart from the rest."""
    out: dict = {"trace": stem.name}
    f = Path(f"{stem}.metal-gpu-state-intervals.xml")
    if not f.exists():
        return {**out, "error": f"no {f.name}"}
    iv = [(int(r["start-time"]), int(r["duration"]), r.get("gpu-state", ""))
          for r in _xctrace_rows(f, ("start-time", "duration", "gpu-state")) if r.get("start-time") and r.get("duration")]
    if not iv:
        return {**out, "error": "no intervals"}
    iv.sort()
    t0, t1 = iv[0][0], max(a + d for a, d, _ in iv)
    cut = t0 + skip_frac * (t1 - t0)

    def share(lo: float) -> dict:
        act = sum(max(0, min(a + d, t1) - max(a, lo)) for a, d, st in iv if st == "Active" and a + d > lo)
        idle = [d for a, d, st in iv if st == "Idle" and a >= lo]
        n_act = sum(1 for a, d, st in iv if st == "Active" and a >= lo)
        span = t1 - lo
        idle.sort()
        q = (lambda x: idle[min(len(idle) - 1, int(x * len(idle)))] / 1e6 if idle else None)
        return {"span_s": round(span / 1e9, 2), "gpu_active_frac": round(act / span, 4) if span else None,
                "active_periods_per_s": round(n_act / (span / 1e9), 1) if span else None,
                "mean_active_ms": round(act / n_act / 1e6, 3) if n_act else None,
                "idle_gap_ms_p50": q(0.5), "idle_gap_ms_p90": q(0.9), "idle_gap_ms_p99": q(0.99)}
    out["whole"] = share(t0)
    out["steady"] = share(cut)
    sub = Path(f"{stem}.metal-application-command-buffer-submissions.xml")
    if sub.exists():
        ts = [int(r["start-time"]) for r in _xctrace_rows(sub, ("start-time",)) if r.get("start-time")]
        ts = [t for t in ts if t >= cut]
        if ts:
            out["steady"]["command_buffers_per_s"] = round(len(ts) / ((t1 - cut) / 1e9), 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("sysmon")
    s.add_argument("--out", required=True)
    s.add_argument("--interval", type=float, default=1.0)
    s.add_argument("--pgid", type=int, default=0)
    s = sub.add_parser("run")
    s.add_argument("--out", required=True)
    s.add_argument("--snap-at", type=float, default=0.0)
    s.add_argument("--snap-cpu", type=float, default=0.0)
    s.add_argument("--snap-secs", type=float, default=8.0)
    s.add_argument("--snaps", type=int, default=1)
    s.add_argument("--snap-gap", type=float, default=30.0)
    s.add_argument("cmd", nargs=argparse.REMAINDER)
    s = sub.add_parser("live")
    s.add_argument("--out", required=True)
    s.add_argument("--run", required=True)
    s.add_argument("--snap-secs", type=float, default=12.0)
    s.add_argument("cmd", nargs=argparse.REMAINDER)
    s = sub.add_parser("parse")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("report")
    s.add_argument("dir")
    s = sub.add_parser("gpu-trace")
    s.add_argument("stems", nargs="+", help="trace output stems, e.g. .../trace/learner_b32_metal")
    a = ap.parse_args()
    if a.mode == "sysmon":
        sysmon(Path(a.out), a.interval, a.pgid or os.getpgid(0))
    elif a.mode in ("run", "live"):
        cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
        if not cmd:
            raise SystemExit("no command after --")
        rc = run_cmd(Path(a.out), cmd, a.snap_at, a.snap_cpu, a.snap_secs, a.snaps, a.snap_gap) if a.mode == "run" \
            else live(Path(a.out), Path(a.run), cmd, a.snap_secs)
        sys.exit(rc)
    elif a.mode == "parse":
        for f in a.files:
            pp = parse_sample(Path(f).read_text(errors="replace"))
            pp["busy"] = busy_view(pp)
            print(json.dumps({"file": f, "busy": pp["busy"], "groups": pp.get("groups")}, indent=1))
    elif a.mode == "gpu-trace":
        for st in a.stems:
            print(json.dumps(gpu_trace(Path(st))))
    else:
        report(Path(a.dir))


if __name__ == "__main__":
    main()

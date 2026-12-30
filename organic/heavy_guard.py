"""Heavy work on the Mac goes through the queue (since 2026-12-15, after the 03:11 UTC kernel panic).

On 15 Dec a Claude session ran `nice -n 19 .../python organic/train_distill.py --device mps ...` straight from its
shell as a "smoke". Nothing stopped it: the queue was a convention, `nice` doesn't limit memory, and torch let the MPS
pool grow to 1.7x the GPU working set (~20 GB on this Mac). It reached 10 GB in 3 minutes, on top of ~16 GB of
queue jobs, swap ran out on a nearly full disk and the Mac froze until the watchdog rebooted it.

This module is imported by organic/model.py and organic/env.py, so every trainer, search, match and data script gets
it before any work starts. On macOS only (Kaggle, Modal and Colab are Linux and untouched) it:
  1. caps torch's MPS memory pool (PYTORCH_MPS_HIGH_WATERMARK_RATIO) to the job's budget: QUEUE_JOB_MEM_GB for queue
     jobs, MTG_SMOKE_GB (default 3) for smokes. Over the cap torch raises "MPS backend out of memory" instead of
     swapping the Mac to death. An explicit PYTORCH_MPS_HIGH_WATERMARK_RATIO in the environment is kept.
  2. refuses to run a heavy script (HEAVY_SCRIPTS, run as the main program) unless the queue started it
     (QUEUE_JOB_ID, or a queue wrapper among its parent processes), or MTG_SMOKE=1 says it is a small smoke;
  3. for smokes, watches the process: it exits if its own footprint passes MTG_SMOKE_GB, or if the Mac's memory
     pressure goes critical / swap passes 4 GB, or free disk drops below 10 GB.

To run a quick smoke by hand:   MTG_SMOKE=1 MTG_SMOKE_GB=3 python organic/train_distill.py ... (small, short)
Anything bigger, or longer than a few minutes: queue it (experiments/COORDINATION.md "Smoke jobs").
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HEAVY_SCRIPTS = {
    "train.py", "train_a4.py", "train_distill.py", "train_search.py", "bench_train.py", "coach_165.py",
    "searchgen.py", "guesser.py", "judge.py", "playout_eval.py", "h2h.py", "grow.py", "anchor_ladder.py",
    "train_advantage.py", "lesson_score.py", "check_meta_185.py", "curve_198.py", "risk_167.py",
    "open_table_200.py", "eval_200.py", "avg_201.py", "look_202.py", "gate_272.py",
}
QUEUE_MARKERS = ("exp_queue.py", "queue-rc", "run_logged.sh", "expq/supervise.sh")
SMOKE_GB_DEFAULT = 3.0
SMOKE_SWAP_GB = 4.0
MIN_DISK_GB = 10.0
_done = False


def _gpu_working_set_gb() -> float:
    """torch.mps.recommended_max_memory() without initialising torch: Metal's recommendedMaxWorkingSetSize is about
    74% of RAM on this Mac (11.84 GB of 16, measured 2026-12-15)."""
    try:
        ram = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout)
        return 0.74 * ram / 1024 ** 3
    except Exception:
        return 11.84


def mps_cap(budget_gb: float, env: dict | None = None) -> dict:
    """Env vars that cap torch's MPS pool at about budget_gb (high watermark; the low one must not exceed it)."""
    env = os.environ if env is None else env
    if "PYTORCH_MPS_HIGH_WATERMARK_RATIO" in env or budget_gb <= 0:
        return {}
    ratio = max(0.05, min(1.0, budget_gb / _gpu_working_set_gb()))
    out = {"PYTORCH_MPS_HIGH_WATERMARK_RATIO": f"{ratio:.3f}"}
    if "PYTORCH_MPS_LOW_WATERMARK_RATIO" not in env:
        out["PYTORCH_MPS_LOW_WATERMARK_RATIO"] = f"{ratio * 0.8:.3f}"
    return out


def queued(env: dict | None = None, ancestors: list[str] | None = None) -> bool:
    env = os.environ if env is None else env
    if env.get("QUEUE_JOB_ID"):
        return True
    cmds = _ancestor_commands() if ancestors is None else ancestors
    return any(m in c for c in cmds for m in QUEUE_MARKERS)


def _ancestor_commands(limit: int = 12) -> list[str]:
    out, pid = [], os.getppid()
    for _ in range(limit):
        if pid <= 1:
            break
        try:
            line = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except Exception:
            break
        if not line:
            break
        ppid, _, cmd = line.partition(" ")
        out.append(cmd)
        try:
            pid = int(ppid)
        except ValueError:
            break
    return out


def _script() -> str:
    main = sys.modules.get("__main__")
    path = getattr(main, "__file__", None) or (sys.argv[0] if sys.argv else "")
    return Path(path).name if path else ""


def refusal(script: str, env: dict, is_queued: bool) -> str | None:
    if script not in HEAVY_SCRIPTS or is_queued or env.get("MTG_SMOKE") == "1":
        return None
    return (f"[heavy_guard] refusing to run {script} outside the queue on this Mac (2026-12-15 panic: a hand-run "
            f"MPS smoke froze the machine).\n"
            f"  Queue it:  python3 organic/exp_queue.py add <job.json>   (give mem_gb and cores; see "
            f"experiments/COORDINATION.md 'Smoke jobs')\n"
            f"  Or, for a small short smoke only:  MTG_SMOKE=1 MTG_SMOKE_GB=3 {' '.join(sys.argv[:1])} ...  "
            f"(capped at MTG_SMOKE_GB of memory; stops itself if the Mac starts to swap)")


def check() -> None:
    """Run once per process, from organic/model.py and organic/env.py. No-op off macOS and under pytest."""
    global _done
    if _done:
        return
    _done = True
    if sys.platform != "darwin" or "pytest" in sys.modules or os.environ.get("QUEUE_TEST") == "1":
        return
    script = _script()
    is_queued = queued()
    smoke = not is_queued and os.environ.get("MTG_SMOKE") == "1"
    if is_queued:
        try:
            budget = float(os.environ.get("QUEUE_JOB_MEM_GB", "0") or 0)
        except ValueError:
            budget = 0.0
    else:
        try:
            budget = float(os.environ.get("MTG_SMOKE_GB", SMOKE_GB_DEFAULT))
        except ValueError:
            budget = SMOKE_GB_DEFAULT
    os.environ.update(mps_cap(budget))
    if script not in HEAVY_SCRIPTS:
        return
    why = refusal(script, os.environ, is_queued)
    if why:
        print(why, file=sys.stderr, flush=True)
        raise SystemExit(3)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from expq import hostmem
        free, _ = hostmem.probe_disk(Path(__file__).resolve().parent)
        if free < MIN_DISK_GB:
            print(f"[heavy_guard] refusing to start {script}: only {free:.1f} GB free on disk (< {MIN_DISK_GB:g})",
                  file=sys.stderr, flush=True)
            raise SystemExit(3)
    except SystemExit:
        raise
    except Exception:
        hostmem = None
    if smoke and hostmem is not None:
        print(f"[heavy_guard] smoke run outside the queue: capped at {budget:g} GB (MPS pool and footprint)",
              file=sys.stderr, flush=True)
        threading.Thread(target=_watch, args=(hostmem, budget), daemon=True, name="heavy_guard").start()


def smoke_violation(footprint_gb: float | None, budget_gb: float, pressure: str, swap_gb: float | None,
                    disk_gb: float) -> str | None:
    if footprint_gb is not None and footprint_gb > budget_gb:
        return f"footprint {footprint_gb:.1f} GB > smoke cap {budget_gb:g} GB (queue it with mem_gb instead)"
    if pressure == "critical":
        return "the Mac's memory pressure is critical"
    if swap_gb is not None and swap_gb > SMOKE_SWAP_GB:
        return f"the Mac is swapping ({swap_gb:.1f} GB used)"
    if disk_gb < MIN_DISK_GB:
        return f"free disk {disk_gb:.1f} GB < {MIN_DISK_GB:g}"
    return None


def _watch(hostmem, budget_gb: float, every_s: float = 5.0) -> None:
    root = Path(__file__).resolve().parent
    while True:
        time.sleep(every_s)
        try:
            fp = hostmem.footprint_bytes(os.getpid())
            sw = hostmem.probe_swap()
            why = smoke_violation(None if fp is None else fp / hostmem.GB, budget_gb, hostmem.probe_pressure(),
                                  None if sw is None else sw[1], hostmem.probe_disk(root)[0])
        except Exception:
            continue
        if why:
            print(f"[heavy_guard] stopping this smoke: {why}", file=sys.stderr, flush=True)
            os._exit(137)

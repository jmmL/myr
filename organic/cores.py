"""One CPU budget for every job (parallelism audit, 2026-12-14: use multithreading and parallelism well).

The budget is how many cores this process may keep busy. It comes from, in order:
  1. CORES (set by the queue for each job, or by a launcher that splits its own CORES among several processes),
  2. the container's CPU limit (Linux cgroup cpu.max / cfs quota: Modal, Kaggle, Colab),
  3. the CPUs this process may run on (sched affinity), else os.cpu_count().

What the budget sets:
  - GOMAXPROCS for the Go engine (liborganic). Go reads it ONCE, when the library's runtime starts, from the
    environment the process was *started* with: os.environ["GOMAXPROCS"] = "2" inside Python does nothing (measured
    2026-12-14 with a probe c-shared library). So when the environment has to change, setup() re-executes the script
    once with the right environment. This happens at `import env` (organic/env.py), before any work is done.
  - torch intra-op threads: threads(n) returns n if given (> 0), else the budget, never more than the budget.
  - BLAS pools (OMP / OpenBLAS / MKL) default to 1 thread: the engine already runs one goroutine per game and calls
    BLAS from each of them (OpenBLAS on Linux), and torch sets its own count (torch.set_num_threads also sets OMP and
    MKL), so a second hidden pool would oversubscribe the cores (2026-12-14: load average 110 on the several cores Mac with four jobs packed).
An explicit GOMAXPROCS or *_NUM_THREADS in the environment is kept as it is (the caller knows best).

Every process that imports env logs one line to stderr at start, `[cores] budget=8 (CORES) GOMAXPROCS=8 ...`, and
one at exit, `[cores] used 6.9 cores of 8 (86%) over 312 s`, so a run's log shows its parallelism and its use.

Shell launchers that start several processes give each a share:  CORES=$(python3 organic/cores.py --share 4).
"""
from __future__ import annotations

import atexit
import os
import resource
import sys
import time

BLAS_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
# vecLib (macOS Accelerate) is left alone: torch on the Mac gets its matmul threads from it and has no call to set
# them, so pinning it to 1 would slow CPU training. Logged only.
LOGGED_VARS = BLAS_VARS + ("VECLIB_MAXIMUM_THREADS",)
_EXEC_FLAG = "CORES_REEXEC"
_state: dict = {}


def _cgroup_limit() -> float | None:
    """The container's CPU limit in cores (cgroup v2 cpu.max, or v1 cfs quota), or None when unlimited/unknown."""
    try:
        q, p = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        return None if q == "max" else int(q) / int(p)
    except (OSError, ValueError):
        pass
    try:
        q = int(open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read())
        p = int(open("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read())
        return q / p if q > 0 and p > 0 else None
    except (OSError, ValueError):
        return None


def machine_cores() -> int:
    """CPUs this process may use, ignoring CORES: affinity / cpu_count, capped by a container limit."""
    try:
        n = len(os.sched_getaffinity(0))
    except AttributeError:  # macOS
        n = os.cpu_count() or 1
    lim = _cgroup_limit()
    if lim:
        n = min(n, max(1, int(lim + 0.5)))
    return max(1, n)


def budget(environ=None) -> tuple[int, str]:
    """(cores, where the number came from)."""
    environ = os.environ if environ is None else environ
    v = environ.get("CORES", "").strip()
    if v:
        try:
            return max(1, int(float(v))), "CORES"
        except ValueError:
            print(f"[cores] ignoring CORES={v!r} (not a number)", file=sys.stderr)
    lim = _cgroup_limit()
    return machine_cores(), "cgroup" if lim else "machine"


def plan_env(environ, cores: int) -> dict:
    """The environment variables to add so the engine and BLAS pools fit `cores` (explicit settings are kept)."""
    want = {}
    if "GOMAXPROCS" not in environ:
        want["GOMAXPROCS"] = str(cores)
    for k in BLAS_VARS:
        if k not in environ:
            want[k] = "1"
    return want


def _reexec_ok() -> bool:
    m = sys.modules.get("__main__")
    f = getattr(m, "__file__", None)
    # only a script run as `python script.py` (not -m, -c, pytest or an embedding host such as Modal's runner)
    return bool(f) and getattr(m, "__spec__", None) is None and sys.argv and os.path.abspath(sys.argv[0]) == \
        os.path.abspath(f)


def active(environ=None) -> bool:
    """True when a budget was given (CORES). Without one every script keeps its old thread defaults exactly."""
    environ = os.environ if environ is None else environ
    return bool(environ.get("CORES", "").strip())


def setup(quiet: bool = False) -> dict:
    """Fit this process to its budget when CORES is set: re-executes the script once if the Go/BLAS environment must
    change. Without CORES it changes nothing (old defaults, Go's own GOMAXPROCS, which already honours a container
    limit) and only logs. Idempotent."""
    if _state:
        return _state
    cores, src = budget()
    want = plan_env(os.environ, cores) if active() else {}
    if want and os.environ.get(_EXEC_FLAG) != "1" and _reexec_ok():
        env = dict(os.environ, **want, **{_EXEC_FLAG: "1"})
        sys.stdout.flush()
        sys.stderr.flush()
        os.execve(sys.executable, [sys.executable] + sys.argv, env)
    for k, v in want.items():  # too late for Go (already started or never re-executed), still right for children
        os.environ.setdefault(k, v)
    _state.update(cores=cores, source=src, t0=time.time(), machine=machine_cores(),
                  gomaxprocs=os.environ.get("GOMAXPROCS", f"{machine_cores()} (Go default)"),
                  blas={k: os.environ.get(k) for k in LOGGED_VARS}, reexec=os.environ.get(_EXEC_FLAG) == "1")
    if not quiet:
        _log()
    atexit.register(report)
    _allow_profiler()
    return _state


def _allow_profiler() -> None:
    """Exp 256: with PROFILE=1 on Linux, let a sibling profiler (the Kaggle runner's py-spy) attach to this process
    under Yama ptrace_scope 1, which otherwise allows only ancestors: prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY).
    Nothing else changes; failures are ignored (no Yama, or not Linux)."""
    if os.environ.get("PROFILE") != "1" or not sys.platform.startswith("linux"):
        return
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(0x59616D61, ctypes.c_ulong(-1 & 0xFFFFFFFFFFFFFFFF), 0, 0, 0)
    except Exception:  # noqa: BLE001
        pass


def pick(n, old: int) -> int:
    """A thread flag's value: as given when given (n not None); else the budget with CORES set, else `old`, the
    script's default before 2026-12-14 (so nothing changes for jobs launched without CORES)."""
    st = setup(quiet=True) if not _state else _state
    if n is not None:
        return n
    return st["cores"] if active() else old


def threads(n=None, old: int = 1) -> int:
    """torch intra-op threads: pick(n, old), capped by the budget when CORES is set. Sets torch's count if torch is
    loaded and logs the choice."""
    st = setup(quiet=True) if not _state else _state
    t = pick(n, old)
    if active() and t > st["cores"]:
        print(f"[cores] --threads {t} capped at the budget {st['cores']}", file=sys.stderr, flush=True)
        t = st["cores"]
    t = max(1, t)
    torch = sys.modules.get("torch")
    if torch is not None:
        torch.set_num_threads(t)
        if active():
            try:
                torch.set_num_interop_threads(1)  # we never run torch ops concurrently from one thread
            except RuntimeError:
                pass  # already set or parallel work already started
    st["torch"] = t
    print(f"[cores] torch threads={t}", file=sys.stderr, flush=True)
    return t


def go_threads(n=None, old: int = 1) -> int:
    """Goroutines per game for search play-outs: pick(n, old)."""
    return max(1, pick(n, old))


def info() -> dict:
    st = setup(quiet=True) if not _state else _state
    return {k: v for k, v in st.items() if k != "t0"}


def _log():
    st = _state
    b = " ".join(f"{k.split('_')[0].lower()}={v}" for k, v in st["blas"].items())
    print(f"[cores] budget={st['cores']} ({st['source']}) machine={st['machine']} GOMAXPROCS={st['gomaxprocs']} "
          f"{b} pid={os.getpid()}", file=sys.stderr, flush=True)


def usage() -> dict:
    """Cores used since setup(): CPU seconds of this process and its waited-for children over wall seconds."""
    st = _state or setup(quiet=True)
    wall = max(time.time() - st["t0"], 1e-9)
    cpu = sum(r.ru_utime + r.ru_stime for r in (resource.getrusage(resource.RUSAGE_SELF),
                                                  resource.getrusage(resource.RUSAGE_CHILDREN)))
    return {"wall_s": round(wall, 1), "cpu_s": round(cpu, 1), "cores_used": round(cpu / wall, 2),
            "budget": st["cores"], "use": round(cpu / wall / st["cores"], 3)}


def report():
    """One line on stderr: cores used against the budget. Called at exit (and by scripts that leave by os._exit)."""
    if not _state or _state.get("reported"):
        return
    _state["reported"] = True
    u = usage()
    if u["wall_s"] < 5:
        return
    print(f"[cores] used {u['cores_used']:.1f} cores of {u['budget']} ({100 * u['use']:.0f}%) over {u['wall_s']:.0f} s",
          file=sys.stderr, flush=True)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="print this process's core budget, or one share of it")
    ap.add_argument("--share", type=int, default=1, help="split the budget among this many processes")
    a = ap.parse_args()
    n, _ = budget()
    print(max(1, n // max(1, a.share)))

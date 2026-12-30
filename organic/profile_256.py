"""Exp 256: summarise a Kaggle box's py-spy profile (run_kaggle.py's PROFILE=1 ride-along).

  python organic/profile_256.py DIR [DIR ...]     DIR holds pyspy_raw.txt and meta.json (/kaggle/working/profile/)

py-spy --native records only threads that are running, so shares are of the target's busy CPU samples. Each stack is
put in one bucket by its frames, checked in this order: GC/allocation (Go runtime GC and malloc), network forward
(gonet, gemm/BLAS, the activation and norm kernels), Go engine (any other liborganic frame), torch, waiting (futex,
poll, sleep: a thread counted busy while it waits), Python (the leaf is a Python frame or the interpreter
itself), other native.
Prints one JSON object per DIR: bucket shares, the top leaf frames, meta.json's box busy share and thread cores.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

BUCKETS = [
    ("gc_alloc", re.compile(r"runtime\.(gcBgMarkWorker|gcDrain|scanobject|mallocgc|markroot|sweepone|bgsweep|"
                            r"gcAssistAlloc|memclrNoHeapPointers)", re.I)),
    ("forward", re.compile(r"gonet|forward|gemm|openblas|cblas|blas_|matmul|erf|layernorm|layer_norm|softmax", re.I)),
    ("go_engine", re.compile(r"liborganic|organic\.so|dirac|gorge", re.I)),
    ("torch", re.compile(r"libtorch|libc10|aten::|at::native", re.I)),
    ("waiting", re.compile(r"futex|epoll_wait|nanosleep|pthread_cond|sched_yield|__select|\bpoll\b|clock_nanosleep|"
                           r"runtime\.(notesleep|futexsleep|usleep|semasleep)", re.I)),
]
PY_FRAME = re.compile(r"\(\S+\.py:\d+\)$|\((python[\d.]*|libpython[\d.]*\S*)\)$")  # Python code or the interpreter


def parse(raw: Path) -> tuple[Counter, Counter, int]:
    buckets, leaves, total = Counter(), Counter(), 0
    for ln in raw.read_text(errors="replace").splitlines():
        stack, _, n = ln.rpartition(" ")
        try:
            k = int(n)
        except ValueError:
            continue
        frames = stack.split(";")
        if frames and frames[0].startswith("thread ("):
            frames = frames[1:]
        total += k
        leaf = frames[-1] if frames else "?"
        leaves[leaf] += k
        joined = ";".join(frames)
        for name, rx in BUCKETS:
            if rx.search(joined if name != "waiting" else leaf):
                buckets[name] += k
                break
        else:
            buckets["python" if PY_FRAME.search(leaf) else "other_native"] += k
    return buckets, leaves, total


def summary(d: Path) -> dict:
    out: dict = {"dir": str(d)}
    m = d / "meta.json"
    if m.exists():
        meta = json.loads(m.read_text())
        out.update({k: meta.get(k) for k in ("target", "target_cores", "box_cores", "box_busy_frac", "thread_cores",
                                             "py_spy_rc", "ptrace_scope", "perf_event_paranoid", "error")})
    raw = d / "pyspy_raw.txt"
    if not raw.exists():
        return {**out, "profile": "missing"}
    b, leaves, total = parse(raw)
    out["samples"] = total
    out["shares"] = {k: round(v / max(total, 1), 4) for k, v in b.most_common()}
    out["top_leaves"] = [[f, round(n / max(total, 1), 4)] for f, n in leaves.most_common(20)]
    return out


def main():
    for a in sys.argv[1:]:
        print(json.dumps(summary(Path(a))))


if __name__ == "__main__":
    main()

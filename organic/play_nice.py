"""Exp 304: self-play's engine threads at a lower CPU priority than the learner (train_a4.py --play-nice N, Linux only).

Why: the learner's thread sleeps hundreds of times a second (waiting for the GPU, or for Python's lock). Each time it
wakes, it queues for a CPU behind self-play's threads, which use every core. Linux keeps a nice value per thread, and a
new thread gets its creator's, so start() loads the Go library in a helper thread that has already lowered its own
priority: every thread the Go runtime makes from then on is lowered too, and the learner's and PyTorch's are not.
Self-play still gets every cycle the learner leaves, so no core goes idle. Games and rows do not change.

Usage() reads /proc once an update, so a run's log shows whether the setting took hold and how long the learner queued.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading

NAME = "selfplay"  # the thread name the engine's threads inherit (ps -L, top -H, py-spy --native)


def start(n: int) -> None:
    """Load the Go library with its threads at nice n (1 to 19). Call from the main thread before anything loads it."""
    import env
    if not sys.platform.startswith("linux"):
        raise SystemExit("--play-nice needs Linux: elsewhere the nice value belongs to the whole process")
    if not 1 <= n <= 19:
        raise SystemExit("--play-nice must be 1 to 19 (0 = off)")
    if env._lib is not None:
        raise RuntimeError("--play-nice: the Go library is already loaded")
    base = os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
    err = []

    def load():
        try:
            tid = threading.get_native_id()
            ctypes.CDLL(None).prctl(15, NAME.encode(), 0, 0, 0)  # PR_SET_NAME, this thread only
            os.setpriority(os.PRIO_PROCESS, tid, n)
            if os.getpriority(os.PRIO_PROCESS, tid) != n:
                raise RuntimeError("the system did not take the new priority")
            env.lib()
        except BaseException as ex:  # noqa: BLE001 - raised again below, in the main thread
            err.append(ex)

    t = threading.Thread(target=load)
    t.start()
    t.join()
    if err:
        raise err[0]
    if os.getpriority(os.PRIO_PROCESS, threading.get_native_id()) != base:
        raise RuntimeError("--play-nice lowered the learner's thread too: this system has no priority per thread")


class Usage:
    """CPU use since the last call, for the training log ({} where /proc has no such files)."""

    def __init__(self):
        self.was, self.threads_was = None, {}
        self.read()

    def read(self) -> dict:
        """learner_cpu_s, learner_queue_s: the calling thread's time on a CPU, and runnable but waiting for one.
        play_cpu_s: the engine's threads, by name; play_nice: their nice values (engine threads carry the name only
        with --play-nice). threads: name@nice -> [threads, CPU seconds], the eight busiest kinds."""
        out = {}
        try:
            now = [int(x) / 1e9 for x in open(f"/proc/self/task/{threading.get_native_id()}/schedstat").read().split()[:2]]
            was, self.was = self.was or now, now
            out = {"learner_cpu_s": round(now[0] - was[0], 2), "learner_queue_s": round(now[1] - was[1], 2)}
        except (OSError, ValueError, IndexError):
            pass
        try:
            tasks = os.listdir("/proc/self/task")
        except OSError:
            return out
        hz, cpu, nices, seen, now, kinds = os.sysconf("SC_CLK_TCK"), 0.0, set(), {}, {}, {}
        for t in tasks:
            try:
                s = open(f"/proc/self/task/{t}/stat").read()
            except OSError:  # the thread ended meanwhile
                continue
            name, f = s[s.index("(") + 1:s.rindex(")")], s[s.rindex(")") + 2:].split()
            now[t] = (int(f[11]) + int(f[12])) / hz
            used = now[t] - self.threads_was.get(t, 0.0)
            k = kinds.setdefault(f"{name}@{f[16]}", [0, 0.0])  # a Go thread made during a call from Python keeps nice 0
            k[0], k[1] = k[0] + 1, k[1] + used
            if name == NAME:
                seen[t] = now[t]
                cpu += used
                nices.add(int(f[16]))
        self.threads_was = now
        out["threads"] = {k: [n, round(c, 2)] for k, (n, c) in sorted(kinds.items(), key=lambda x: -x[1][1])[:8]}
        if seen:
            out.update(play_cpu_s=round(cpu, 2), play_nice=sorted(nices), play_threads=len(seen))
        return out

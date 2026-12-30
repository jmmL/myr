"""Exp 304: play_nice.start lowers the engine's threads and no others, and refuses what it can't do. Linux, no engine needed
(python organic/test_play_nice.py). Each case runs in its own process, since a thread's priority can't be raised again."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRE = f"""
import _thread, os, sys, threading, time
sys.path.insert(0, {str(HERE)!r})
import env, play_nice
nice = lambda: os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
def engine():   # stands in for the Go runtime: loading it starts threads
    if env._lib is None:
        env._lib = object()
        for _ in range(3):
            _thread.start_new_thread(lambda: [sum(range(20000)) for _ in range(300)] and time.sleep(1), ())     # as Go's: since Python 3.14 a threading.Thread renames its thread
env.lib = engine
"""


def case(body, ok=True):
    r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, timeout=60)
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def main():
    case("""
base = nice(); u = play_nice.Usage()
play_nice.start(base + 7); time.sleep(.5)
r = u.read(); assert r["play_nice"] == [base + 7] and r["play_threads"] == 3 and r["play_cpu_s"] > 0, r
assert nice() == base
late = []; t = threading.Thread(target=lambda: late.append(nice())); t.start(); t.join(); assert late == [base]
""")
    case("u = play_nice.Usage(); assert 'play_nice' not in u.read()")   # off: nothing named, nothing lowered
    assert "1 to 19" in case("play_nice.start(20)", ok=False)
    assert "already loaded" in case("env.lib(); play_nice.start(5)", ok=False)
    assert "needs Linux" in case("sys.platform = 'darwin'; play_nice.start(5)", ok=False)
    assert "did not take" in case("os.setpriority = lambda *a: None; play_nice.start(9)", ok=False)
    assert "no engine here" in case("""
def bad(): raise OSError("no engine here")
env.lib = bad; play_nice.start(5)""", ok=False)   # an error in the helper thread stops the run
    print("ok")


if __name__ == "__main__":
    if not sys.platform.startswith("linux") or os.getpriority(os.PRIO_PROCESS, 0) > 9:
        sys.exit("needs Linux and a normal priority")
    main()

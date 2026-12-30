#!/usr/bin/env python3
"""Exp 369, the machine's side: times the learning step with each untested speed-up (arm_369.py), then self-play's answers (answers_369.py).

  MINUTES=28 python organic/cloud/run_369.py            # colab_369.py starts it, from the folder that holds organic/ and inputs369/
Rehearsal: DEVICE=cpu MINIBATCH=512 ROWS=1500 QUICK=1 TORCHDYNAMO_DISABLE=1

The arms of a group compile side by side, untimed, which is what takes the time; then each is timed alone while the others wait. A is
timed first and again last. State, results and logs are in OUT; state.json's `done` rises when there is something new to copy.
Nothing starts that can't end before MINUTES are over: what is left out is in state.json's `skipped`."""
from __future__ import annotations

import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUTS = Path(os.environ.get("INPUTS", ROOT / "inputs369"))
OUT = Path(os.environ.get("OUT", ROOT / "organic/runs/369-l4-learning-speedups/out"))
DEVICE, QUICK = os.environ.get("DEVICE", "cuda"), os.environ.get("QUICK") == "1"
BEGUN, MINUTES = time.time(), float(os.environ.get("MINUTES", "28"))
GROUPS = (("A", "B", "C", "D"), ("E", "F", "T", "X"), ("G", "H"))   # by what the card can hold at once; the most wanted first
if os.environ.get("ONLY"):           # rehearsals: ONLY=ACF
    GROUPS = tuple(g for g in (tuple(x for x in g if x in os.environ["ONLY"]) for g in GROUPS) if g)
WARM_S, TIME_S = (480, 330, 330), 120   # the longest a group may compile (B and D: seven lengths at about 22 s each), and an arm be timed
GROUP_S = (330, 330, 240)            # what a group is expected to need at most, its timing included
TAIL_S = 330                         # kept for the end: A again, 368's timings, the trace
SAME = ("A", "B", "C", "D", "E", "F", "T", "X", "G")   # whose networks are compared with A's; H has another shape
PART = 6 << 20                       # the trace travels in pieces
state = {"phase": "running", "done": 0, "failed": 0, "skipped": 0, "notes": []}


def left():
    return 60 * MINUTES - (time.time() - BEGUN)


def save(note=None, done=False, **kw):
    if note:
        print(f"[369 {time.time() - BEGUN:6.0f} s] {note}", flush=True)
        state["notes"].append(f"{time.time() - BEGUN:.0f} s: {note}")
    state.update(kw)
    state["done"] += done
    tmp = OUT / "state.tmp"
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(OUT / "state.json")


def keep(row):
    with open(OUT / "results.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")


class Arm:
    def __init__(self, name):
        self.name, self.lines = name, queue.Queue()
        cmd = [sys.executable, "organic/cloud/arm_369.py", name, str(INPUTS), str(OUT), "--device", DEVICE,
               "--minibatch", os.environ.get("MINIBATCH", "8192"), "--rows", os.environ.get("ROWS", "0"), "--seconds", "1" if QUICK else "4"]
        self.err = open(OUT / f"arm-{name}.log", "w")
        self.p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, text=True, bufsize=1,
                                  env=dict(os.environ, CORES="3"))
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for ln in self.p.stdout:
            if ln.startswith("ARM369 "):
                self.lines.put(json.loads(ln[7:]))
            else:
                self.err.write(ln)
        self.lines.put(None)

    def wait(self, event, seconds):
        """The arm's next answer of this kind, kept in results.jsonl. None: it failed, died or took too long."""
        end = time.time() + seconds
        while True:
            try:
                r = self.lines.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                save(f"{self.name}: no {event} in {seconds:.0f} s")
                self.kill()
                return None
            if r is None:
                save(f"{self.name}: ended without {event}: arm-{self.name}.log")
                return None
            keep({"arm": self.name, **r})
            if r["event"] == event:
                return r
            if r["event"] == "error":
                save(f"{self.name}: {r['cmd']}: {r['why']}")
                return None

    def ask(self, line, event, seconds):
        if self.p.poll() is not None:
            return None
        try:
            self.p.stdin.write(line + "\n")
            self.p.stdin.flush()
        except OSError:
            return None
        return self.wait(event, min(seconds, max(5, left())))

    def time(self, tag):
        r = self.ask(f"time {tag}", "time", TIME_S)
        if r:
            save(f"{tag}: {', '.join(format(x['s'], '.2f') for x in r['runs'])} s, {r['runs'][0]['compile']}")
        return r

    def quit(self):
        if self.p.poll() is None:
            try:
                self.p.stdin.write("quit\n")
                self.p.stdin.flush()
                self.p.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                self.kill()

    def kill(self):
        self.p.kill()
        self.p.wait()


def group(names, nets, warm_s):
    """Compiles these arms side by side, then times one after the other. The arms that are still up."""
    arms, up = [Arm(n) for n in names], []
    end = time.time() + min(warm_s, left() - TAIL_S)
    for a in arms:
        if a.wait("ready", max(1, end - time.time())):
            up.append(a)
        else:
            a.kill()
            save(failed=state["failed"] + 1)
    save(f"compiled: {' '.join(a.name for a in up)}")
    for a in list(up):
        if a.time(a.name + "1"):
            if a.name in SAME:
                for s in (1, 2) if a.name == "A" else (1,):
                    if a.ask(f"weights {s} {OUT / f'net-{a.name}-{s}.pt'}", "weights", 30):
                        nets.append(OUT / f"net-{a.name}-{s}.pt")
            save(done=True)
        else:
            save(failed=state["failed"] + 1)
            a.kill()
            up.remove(a)
    return up


def answers():
    """Exp 368's sizes on a card of its own."""
    budget = min(170, left() - 45)
    if budget < 40:
        return save("no time for self-play's answers", skipped=state["skipped"] + 1)
    cmd = [sys.executable, "organic/cloud/answers_369.py", str(INPUTS), str(OUT / "answers.jsonl"), "--device", DEVICE, "--budget", f"{budget - 30:.0f}",
           "--seconds", "0.3" if QUICK else "3"]
    with open(OUT / "answers.log", "w") as log:
        try:
            rc = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=budget, env=dict(os.environ, CORES="3")).returncode
        except subprocess.TimeoutExpired:
            rc = "out of time"   # a compile that went on; what was finished is in answers.jsonl
    save(f"self-play's answers: {rc}", done=True, failed=state["failed"] + (rc not in (0, "out of time")))


def trace(a):
    if left() < 120:
        return save("no time for the trace", skipped=state["skipped"] + 1)
    if not a.ask(f"trace {OUT / 'trace'}", "trace-file", 170):
        return save(failed=state["failed"] + 1)
    data = (OUT / "trace/trace.json.gz").read_bytes()
    names = []
    for i in range(0, len(data), PART):
        names.append(f"trace.json.gz.part{i // PART:02d}")
        (OUT / "trace" / names[-1]).write_bytes(data[i:i + PART])
    (OUT / "trace/parts.json").write_text(json.dumps(names))
    save(f"trace: {len(data) / 1e6:.0f} MB in {len(names)} parts", done=True)


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    save("start")
    sys.path.insert(0, str(ROOT / "organic"))
    import torch216
    save(f"PyTorch 2.16 as the next training runs have it: {torch216.use()}")
    smi = None
    if shutil.which("nvidia-smi"):
        with open(OUT / "smi.csv", "w") as f:
            smi = subprocess.Popen(["nvidia-smi", "--query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used,power.draw,clocks.sm",
                                    "--format=csv,nounits", "-lms", "500"], stdout=f, env=dict(os.environ, TZ="UTC"))
    base, nets = None, []
    try:
        for names, need, warm_s in zip(GROUPS, GROUP_S, WARM_S):
            if left() < need + TAIL_S:
                save(f"no time for {' '.join(names)}", skipped=state["skipped"] + len(names))
                continue
            up = group(names, nets, warm_s)
            for a in up:
                if a.name == "A":
                    base = a
                else:
                    a.quit()
        if base:
            if base.time("A2") and base.ask(f"weights 1 {OUT / 'net-A-again.pt'}", "weights", 30):
                nets.append(OUT / "net-A-again.pt")
            if nets and nets[0].name == "net-A-1.pt":
                base.ask("kl " + " ".join(map(str, nets)) + " start", "kl", 90)
            base.ask("beside 256", "beside", 90)
            save("A again, the comparison of the networks, answers beside learning", done=True)
            trace(base)
            base.quit()
        answers()
    finally:
        if smi:
            smi.terminate()
        if os.environ.get("RUN_LOG"):   # what the PyTorch install said, among others
            with contextlib.suppress(OSError):
                shutil.copyfile(os.environ["RUN_LOG"], OUT / "run.log")
        save("end", phase="done")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Exp 333 (job 333-l4trace), on the Colab machine (started by organic/cloud/colab_333.py): where the
learning step's time goes with today's settings (325's recipe, --rounds 16, --few-ops --sync-depth 2). Nothing is kept
from the training and no strength or speed switch is judged.

Parts: train-plain (the step's true length), train-timeline (Nsight Systems: every GPU kernel, launch and Python sample of
one update; the whole database comes back, compressed, to be split further in the cloud. Tracing CUDA graphs node by node
slows the step (325: 14.6 s against about 12.5), so take shares of the card's work from it, not idle time), train-profiled (the GPU's own
counters: how busy its arithmetic units and memory are). MINUTES, ONLY, SMALL, DEVICE as in run_325.py.
"""
import json
import lzma
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OUT_DIR", "organic/runs/333-l4trace/out")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_331 as b  # noqa: E402

r = b.r
NOW = ["--rounds", "16", "--few-ops", "--sync-depth", "2"]   # on top of run_325's --compile --embed-select --sdpa --fast-gather 2
PART = 8_000_000   # the Mac downloads each part by itself (colab_333.py): the usual copy is not made to carry them
_command = b._command


def say(*a):
    print(f"[333 {time.strftime('%H:%M:%S')}]", *a, flush=True)


r.say = b.say = say
r.command = lambda *x: [*_command(*x), *NOW]


def keep_db(db, to: Path):
    """The exported timeline, xz-compressed, in parts: `cat timeline-db-*.bin | unxz > timeline.sqlite`."""
    data = lzma.compress(Path(db).read_bytes(), preset=1)
    to.mkdir(parents=True, exist_ok=True)
    names = []
    for i in range(0, len(data), PART):
        names.append(f"timeline-db-{i // PART:02d}.bin")
        (to / names[-1]).write_bytes(data[i:i + PART])
    (to / "db-parts.json").write_text(json.dumps(names))   # written last: the parts are whole once it is there
    return len(data)


def timeline(out, deadline):
    import prof2_206 as p2
    read = p2.gpu_numbers

    def kept(db):
        try:   # the numbers below must not depend on this
            say("timeline database, compressed:", keep_db(db, r.OUT / "train-timeline"), "bytes")
        except Exception as ex:   # noqa: BLE001
            say(f"the timeline database was not kept: {type(ex).__name__}: {ex}")
        return read(db)
    p2.gpu_numbers = kept
    try:
        return r.timeline(out, deadline)
    finally:
        p2.gpu_numbers = read


def profiled():
    res = r.trainer("train-profiled", 9, profile=True)
    if "counters_learn" in res:   # the other samplers trainer() tries are not what this run is for
        res.pop("error", None)
    return res


def main():
    deadline = time.time() + 60 * (float(os.environ.get("MINUTES", "22")) - 2)
    r.OUT.mkdir(parents=True, exist_ok=True)
    out = {"machine": r.machine(), "flags": NOW, "parts": {}, "done": [], "skipped": [], "skipped_repeats": [], "failed": 0}
    r.save(out)
    plan = [  # name, minutes it needs, what it does
        ("setup", 1.0, b.setup),
        ("tools", 1.5, lambda: out.update(tools=r.get_tools())),
        ("train-plain", 4.0, lambda: r.trainer("train-plain", 9)),
        ("train-timeline", 4.5, lambda: timeline(out, deadline) if r.TOOLS.get("nsys") else {"error": "no nsys"}),
        ("train-profiled", 4.0, profiled),
    ]
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    for name, need, f in plan:
        if only and name not in only:
            continue
        if deadline - time.time() < 60 * need * float(os.environ.get("NEED_SCALE", "1")):
            out["skipped"].append(name)
            continue
        say(name)
        t = time.time()
        try:
            res = f()
            if isinstance(res, dict):
                out["parts"][name] = res
                out["failed"] += "error" in res
                say(name, json.dumps({k: res[k] for k in ("update_s", "train_s", "wait_s", "error") if k in res}))
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            out["parts"][name] = {"error": f"{type(ex).__name__}: {str(ex)[-2500:]}"}
            out["failed"] += 1
            say(name, out["parts"][name]["error"])
            if name == "setup":
                break
        out["done"].append({"name": name, "seconds": round(time.time() - t, 1)})
        r.save(out)
    r.save(out, "done")


if __name__ == "__main__":
    main()

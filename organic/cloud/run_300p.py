#!/usr/bin/env python3
"""Exp 300's L4 follow-up, on the machine, from the box root (started by organic/cloud/colab_300p.py; report section 8b):
where does a learning update's time go on the L4, and do 4 length groups help there?

  base      today's trainer for 7 updates, the GPU's hardware counters recorded beside it
  timeline  one full Nsight timeline of one update (prof2_206.py's recording)
  A B B A   the trainer with 8 (A) and 4 (B) length groups, 4 updates each, counters beside each
  reading   the recordings turned into numbers here, while the machine still has nsys

The first update of every run is dropped. profile.json is rewritten after every part; a part that would pass the deadline
is not started. A part that fails is noted and the rest goes on.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
sys.path.insert(0, str(ROOT / "organic/cloud"))
os.environ.setdefault("PROF2_LIMIT", "3600")   # prof2_206's own clock: the deadline here is what counts
import run_300 as r   # noqa: E402 - 300-colab's trainer command, unchanged
import prof2_206 as p   # noqa: E402

OUT = ROOT / os.environ.get("OUT_DIR", "organic/runs/300-learner-ops/colab")
r.FLAGS["B"] = (["--len-chunks", "4"], {})
HZ = 200   # counter samples a second: averages over whole updates need no more, and reading stays quick
READ_MIN = 3.5   # kept for the reading when deciding whether to start another run
NEED = {"base": 5.0, "timeline": 4.0, "arm": 2.8}   # minutes each part is expected to take
BIG = 60e6   # a timeline larger than this stays on the machine
WAIT = "import sys,time,pathlib\nb,s=map(pathlib.Path,sys.argv[1:])\nb.write_text(str(time.time()))\nt=time.time()\nwhile not s.exists() and time.time()-t<800: time.sleep(.05)"


def say(*a):
    print("[300p]", *a, flush=True)


def counters_cmd(nsys, rep):
    return [c.replace(f"--gpu-metrics-frequency={p.COUNTER_HZ}", f"--gpu-metrics-frequency={HZ}") for c in
            map(str, p.counters_cmd(nsys, rep))]


def rows_of(log):
    try:
        return [json.loads(x) for x in log.read_text().splitlines() if x.startswith('{"update"') and x.endswith("}")]
    except OSError:
        return []


def recorded(nsys, name, arm, updates, start, go):
    """One trainer run with the counters recording beside it. Returns run_300's numbers and the learning's time spans."""
    begun, stop = OUT / f"{name}.begun", OUT / f"{name}.stop"
    nlog = OUT / f"{name}_nsys.log"
    rec = p.spawn([*counters_cmd(nsys, OUT / f"{name}.nsys-rep"), sys.executable, "-c", WAIT, begun, stop], nlog)
    try:
        t = time.time()
        while not begun.exists():
            if rec.poll() is not None or time.time() - t > 30:
                raise RuntimeError(f"the counters did not start: {p.tail(nlog)}")
            time.sleep(0.1)
        run = OUT / name
        seen = {}   # update -> when its row appeared, the end of its learning (to within about a second)
        watch = subprocess.Popen([sys.executable, __file__, "--watch", str(run / "log.jsonl"), str(OUT / f"{name}.seen"),
                                  str(stop)])
        r.UPDATES = updates
        try:
            res = r.train(arm, run, start, go)
        finally:
            stop.touch()
            watch.wait(10)
        rec.wait(120)
        seen = json.loads((OUT / f"{name}.seen").read_text())
        rows = rows_of(run / "log.jsonl")
        res["spans"] = [[seen[str(x["update"])] - x["train_s"], seen[str(x["update"])]] for x in rows[1:] if str(x["update"]) in seen]
        res["begun"] = float(begun.read_text())
        if rec.returncode != 0 or not (OUT / f"{name}.nsys-rep").exists():
            res["counters_why"] = f"nsys exit {rec.returncode}: {p.tail(nlog)}"
        return res
    finally:
        stop.touch()
        p.end(rec)


def watch(log, out, stop):
    seen = {}
    while True:
        last = stop.exists()
        for x in rows_of(log):
            seen.setdefault(str(x["update"]), time.time())
        out.write_text(json.dumps(seen))
        if last:
            return
        time.sleep(0.2)


def timeline(bench, start, go, deadline):
    """prof2_206's recording of one update (after a warm-up update), with the trainer's command of arm A."""
    rep = bench.out / "timeline.nsys-rep"
    r.UPDATES = 4
    flags = r.command("A", bench.out / "timeline_run", start, go)[2:]
    env = dict(os.environ, CORES=str(r.play_cores()), PYTHONUNBUFFERED="1", DECK_RESULTS="off", **r.OFF)
    env.update(r.FLAGS["A"][1])   # run_300x.py switches the engine's speed-ups on for every run
    env["PROF2_NSYS"] = bench.nsys
    try:
        import cores
        if cores.active(env):   # what the trainer would set and start itself again for, which a profiler might not follow
            env = {**env, **cores.plan_env(env, cores.budget(env)[0])}
    except ImportError:
        pass
    said = []
    for what in (p.FULL, p.BARE):   # BARE: if the machine does not allow the first, as in prof2_206
        if said and deadline - time.time() < 150:
            break
        for f in (rep, bench.out / "capture.ended", bench.out / "timeline.alive", bench.out / "timeline.log"):
            f.unlink(missing_ok=True)
        cmd = [*p.timeline_cmd(bench.nsys, rep, what), sys.executable, p.__file__, "--inner", bench.out, "warm-up,timeline", *flags]
        code = bench.run(cmd, min(240, deadline - time.time()), bench.out / "timeline.log", env, bench.dead("timeline"))
        ended = (bench.out / "capture.ended").exists() or "Capture range ended" in p.tail(bench.out / "timeline.log", 20000)
        if rep.exists() and ended:   # nsys kills the trainer as the range ends: its exit code says nothing
            break
        said.append(f"{code}: {p.tail(bench.out / 'timeline.log', 600)}")
    else:
        raise RuntimeError(" | ".join(said))
    if not rep.exists():
        raise RuntimeError(" | ".join(said))
    return {"mb": round(rep.stat().st_size / 1e6, 1)}


def reading(bench, out, keep=None):
    keep = keep or save
    """Each counter recording's means over the learning, then the timeline's numbers."""
    for part in out["parts"]:
        if "spans" not in part or "counters_why" in part:
            continue
        try:
            db = bench.export(part["name"])
            each = [p.counter_numbers(db, [["learn", a, b]], part["begun"])["mean"] for a, b in part["spans"]]
            part["learn_counters"] = {k: round(mean(x[k]["learn"] for x in each if x[k]["learn"] is not None), 2)
                                      for k in each[0] if any(x[k]["learn"] is not None for x in each)}
            db.unlink()
        except Exception as ex:   # noqa: BLE001
            part["reading_why"] = f"{type(ex).__name__}: {str(ex)[-600:]}"
        keep(out)
    if (bench.out / "timeline.nsys-rep").exists():
        try:
            bench.db = bench.export("timeline")
            out["timeline"] = p.gpu_numbers(bench.db)
            bench.stats()
        except Exception as ex:   # noqa: BLE001
            out["timeline_why"] = f"{type(ex).__name__}: {str(ex)[-600:]}"


def save(out, phase="running"):
    arms = [x for x in out["parts"] if x["name"].startswith("arm") and "update_s" in x]
    got = {a: [x for x in arms if x["arm"] == a] for a in "AB"}
    if all(got.values()):
        avg = {a: {k: round(mean(x[k] for x in v), 3) for k in ("update_s", "train_s", "wait_s")} for a, v in got.items()}
        out["groups_8_against_4"] = {**avg, "train_x": round(avg["A"]["train_s"] / avg["B"]["train_s"], 3),
                                     "update_x": round(avg["A"]["update_s"] / avg["B"]["update_s"], 3)}
    (OUT / "profile.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "state.tmp").write_text(json.dumps({"phase": phase, "done": len(out["parts"]),
                                                "failed": sum("error" in x for x in out["parts"]), "skipped": len(out["skipped"])}))
    (OUT / "state.tmp").replace(OUT / "state.json")   # whole, or the Mac's status request could read half


def main():
    import watch_206
    os.environ["ORGANIC_GONET"] = "vec"
    deadline = time.time() + 60 * float(os.environ.get("MINUTES", "25"))
    OUT.mkdir(parents=True, exist_ok=True)
    start = ROOT / os.environ.get("START", "organic/runs/206-long-horizon/run/latest.pt")
    go = watch_206.export_net(start)
    out = {"cpus": os.cpu_count(), "parts": [], "skipped": []}
    save(out)
    nsys = os.environ.get("PROF2_NSYS")
    if not nsys:
        tools = ROOT.parent / "tools"
        p.fetch(tools)
        nsys = json.loads((tools / "tools.json").read_text()).get("nsys")
    if not nsys:
        out["parts"].append({"name": "tools", "error": "no nsys: nothing was run"})
        return save(out, "done")
    bench = p.Bench(OUT)
    bench.nsys = nsys
    plan = [("base", "A", 7), ("timeline", None, 0), ("arm1", "A", 4), ("arm2", "B", 4), ("arm3", "B", 4), ("arm4", "A", 4)]
    for name, arm, updates in plan:
        need = NEED.get(name, NEED["arm"]) * float(os.environ.get("NEED_SCALE", "1"))
        keep = READ_MIN * float(os.environ.get("NEED_SCALE", "1")) if name.startswith("arm") else 0
        if deadline - time.time() < 60 * (need + keep):
            say(f"no time left for {name}")
            out["skipped"].append(name)
            continue
        part = {"name": name, "arm": arm}
        try:
            part.update(timeline(bench, start, go, deadline) if name == "timeline" else recorded(nsys, name, arm, updates, start, go))
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            part["error"] = f"{type(ex).__name__}: {str(ex)[-1500:]}"
        out["parts"].append(part)
        say(json.dumps({k: v for k, v in part.items() if k != "spans"}))
        save(out)
    reading(bench, out)
    rep = OUT / "timeline.nsys-rep"
    if rep.exists() and rep.stat().st_size < BIG:
        (OUT / "send_timeline").touch()
    save(out, "done")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--watch"]:
        watch(*map(Path, sys.argv[2:5]))
    else:
        main()

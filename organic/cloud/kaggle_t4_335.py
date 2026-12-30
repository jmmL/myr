#!/usr/bin/env python3
"""Exp 335, one Kaggle T4 session of at most 50 GPU minutes: is the learner's bundle faster there, and where does a learning
step's time go on a T4? From the root of box_335.sh's package.

  base     what 325-t4 timed as "16": 308's trainer with --compile --rounds 16
  bundle   base + --few-ops --sync-depth 2 --embed-select --fast-gather 2

Parts, in this order; one that no longer fits is left out, so the third pair goes before a trace does:
  check           check_332.py: the bundle's gradients are the ordinary learner's on this GPU. If not, only base is timed and traced.
                  If only its rules about recorded graphs fail, both are, but the answer can't be to use the bundle
  base_1 bundle_1 6 updates each, the last three counted: the third still draws on games left over from the slow first one
  trace_bundle, trace_base   a timeline of one update after three others, by Nsight Systems; the recording and its tables come
                  back. Without Nsight, or if it fails here, PyTorch's own tracer
  bundle_2 base_2, then base_3 bundle_3 (both or neither)
  counters        bundle once more, untimed, with the GPU's hardware counters beside it
result.json is rewritten after every part. MINUTES: all of it, from the start of this script (47: the kernel needs about one
more, and run_kaggle.py stops everything at 50). SMALL=1 DEVICE=cpu: a rehearsal.

  --fetch   a free processor session with internet: Nsight Systems' package (prof2_206.py's address and checksum) into OUT, for
            the later sessions to mount (KERNEL_SOURCES). They have no internet. It is for Kaggle's and Colab's machines only
  --torch-trace DIR FLAGS...   used by the trace: the trainer with PyTorch's tracer on for its fourth update"""
import hashlib
import json
import lzma
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, stdev

os.environ["OUT_DIR"] = os.environ.get("BASE", "organic/runs/335-t4")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_325 as r  # noqa: E402 - its trainer(), the samplers beside it and its rows_of()

ROOT, OUT, SMALL, CPU = r.ROOT, r.OUT, r.SMALL, r.DEVICE == "cpu"
START = ROOT / "organic/runs/308-mh3-next/starts/A.pt"
WORK = ROOT / "organic/runs/335-work"   # networks and saves: not copied back
BUNDLE = ["--few-ops", "--sync-depth", "2", "--embed-select", "--fast-gather", "2"]
ARMS = {"base": [], "bundle": BUNDLE}
NOISE = "the GPU's own noise is small"   # check_332.py's rule about the gradients; its others are about recorded graphs
UPDATES, SETTLE = 4 if SMALL else 6, 3
DEADLINE = os.environ.get("DEADLINE", "2026-12-25T23:30:00+00:00")   # these hours end at midnight
# minutes a part needs, and the most it may take. 325-t4: 6.0 for the first run, which compiles (each arm has one), then 4.3 to 4.7
NEED = {"check": (5, 9), "first": (6.2, 8), "run": (4.8, 7), "trace": (5.2, 7.5), "counters": (5.2, 7)}
PLAN = ["check", "base_1", "bundle_1", "trace_bundle", "trace_base", "bundle_2", "base_2", "base_3", "bundle_3", "counters"]


def say(*a):
    print(f"[335 {time.strftime('%H:%M:%S')}]", *a, flush=True)


r.say = say


def two_gpus():
    import torch
    return torch.cuda.device_count() >= 2


def command(arm, run, updates):
    """run_308.sh's trainer command as 325-t4 ran it, and the arm's switches. One difference: the check games at
    update 0 are 1 pair, not 100, which ran on into the third update."""
    ev = r.DEVICE if CPU else "cuda:1" if two_gpus() else "cuda"
    return [r.PY, "organic/train_a4.py", "--run", str(run), "--init", str(START), "--init-go", str(START.with_suffix(".orgw")),
            "--deck-pool", r.MH3, "--deck-pool2", r.FDN, "--share2", "0.5", "--games", "60" if SMALL else "2000",
            "--slots", "64" if SMALL else "256", "--collectors", "1", "--collectors2", "1", "--vf", "1.0", "--lam", "0.95",
            "--epochs", "2", "--ent", "0.01", "--minibatch", "1024" if SMALL else "8192", "--lr", "1.5e-4", "--len-chunks", "8",
            "--train-device", r.DEVICE, "--eval-device", ev, "--data-device", "--chunk-backward", "--lean-rows", "--fused-adam",
            "--nb-copies", "--sdpa", "--eval-every", "1000", "--ckpt-tail", "1", "--eval-pairs", "1", "--eval-seed", "30890",
            "--plateau", "100000", "--updates", str(updates), "--hours", "0.3", "--cpu-hours", "60", "--seed", "308000",
            "--compile", "--rounds", "16", *ARMS[arm]]


def train_env(**more):
    """run_308.sh's, and as there the 512-bit network where the processor has it. 325-t4's machine did."""
    avx = "1" if "avx512f" in Path("/proc/cpuinfo").read_text() else "0"
    env = {k: v for k, v in os.environ.items() if k not in ("FAST_GATHER", "PLAY_NICE", "PROFILE")}
    env.update(r.JOINT, ORGANIC_GONET="vec", ORGANIC_LEANROW="1", ORGANIC_AVX512=avx, CORES=os.environ.get("CORES", "4"),
               PYTHONUNBUFFERED="1", DECK_RESULTS="off")
    return {**env, **more}


class Late(Exception):
    pass


def within(seconds, f):
    """f(), stopped by an exception after `seconds`: the parts end what they started as they leave."""
    def ring(*_):
        raise Late(f"stopped after {seconds:.0f} s")
    old = signal.signal(signal.SIGALRM, ring)
    signal.alarm(max(1, int(seconds)))
    try:
        return f()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


# ---- the parts

def check(limit):
    import prof2_206 as p2
    res, log = OUT / "check.json", OUT / "check.log"
    env = train_env(CHECK_POOLS=f"{r.MH3} {r.FDN}", CHECK_GAMES="20" if SMALL else "300", CHECK_DEVICE=r.DEVICE,
                    **({"CHECK_MINIBATCH": "1024"} if SMALL else {}))
    p2.LIMIT_S = 10 ** 6
    code = p2.Bench(OUT).run([r.PY, "organic/cloud/check_332.py", "few", START, res], limit, log, env)
    got = json.loads(res.read_text()) if res.exists() else {}
    # the check writes its answer before it counts, so a profiler that dies there doesn't fail it
    failed = [k for k, v in got.get("must", {}).items() if not v]
    sound = got.get("first", {}).get("ok") is True and got.get("refilled", {}).get("ok") is True and NOISE not in failed
    if not sound:
        raise RuntimeError(f"the bundle's gradients did not pass ({code}): {json.dumps(got)[:1500]} {r.tail(log)}")
    return {**got, "sound": True, "failed": failed, "exit": code}   # ok: sound, and nothing failed


def tidy(name):
    """The logs of WORK/name go to OUT; the networks stay behind."""
    src = WORK / name
    for f in src.rglob("*") if src.exists() else ():
        if f.is_file() and f.suffix not in (".pt", ".orgw", ".npz"):
            to = OUT / name / f.relative_to(src)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, to)
    shutil.rmtree(src, ignore_errors=True)


def train(name, arm, counters=False):
    r.OUT, r.train_env = WORK, train_env
    r.command = lambda run, updates, slots: command(arm, run, updates)
    try:
        res = r.trainer(name, UPDATES, profile=counters)
        rows = r.rows_of(WORK / name / "run/log.jsonl")
    finally:
        tidy(name)
    kept, last = rows[SETTLE:], rows[-1]
    if len(rows) != UPDATES:
        raise RuntimeError(f"{len(rows)} updates, not {UPDATES}")
    ran = last["compile"]
    if bool(ran.get("few_ops")) != (arm == "bundle") or not ran["compiled"]:
        raise RuntimeError(f"{arm} ran the wrong learner: {ran}")
    res.update({k: mean(x[k] for x in kept) for k in ("train_s", "wait_s", "gather_s", "rows", "entropy", "v_loss", "kl", "clip", "wait_cores")},
               arm=arm, compile=ran, updates=len(kept), update_s=3600 * (last["wall_h"] - rows[SETTLE - 1]["wall_h"]) / len(kept))
    res["ms_a_1000_rows"] = 1e6 * res["update_s"] / res["rows"]
    res["learner"] = {k: round(mean(x["sched"][k] for x in kept), 3) for k in ("learner_cpu_s", "learner_queue_s")}
    res["chunks_the_ordinary_way"] = [x["compile"]["eager"] for x in rows]
    grown = [x["compile"].get("grown", 0) for x in rows]
    # a row buffer grew, so every graph was recorded again, or a step was compiled, while timing
    res["slowed"] = grown[-1] != grown[SETTLE - 1] or any(x["compile"]["graphs"] for x in kept)
    if counters and "counters_learn" in res:   # trainer() also asks for samplers that this package doesn't have
        res.pop("error", None)
    return res


def torch_trace(d, argv):
    """The trainer, with PyTorch's tracer on for its fourth update: the same marks and span as prof2_206.py's timeline."""
    import threading
    sys.path.insert(0, "organic")
    (d / "timeline.alive").touch()
    import train_a4 as T
    from torch.profiler import ProfilerActivity, profile, record_function
    from prof2_206 import STAGES
    calls, prof, main_id = [], profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA]), threading.get_ident()

    def turn():   # between two updates
        calls.append(time.time())
        if len(calls) == 4:
            prof.start()
        elif len(calls) == 5:
            prof.stop()
            prof.export_chrome_trace(str(d / "part.json.gz"))
            (d / "part.json.gz").rename(d / "torch-trace.json.gz")
            os._exit(0)   # collector threads may sit inside a Go step

    def marked(fn, label):
        f = getattr(T, fn)

        def g(*a, **k):
            if threading.get_ident() != main_id:
                return f(*a, **k)
            if fn == "gather_update":
                turn()
            with record_function(label):
                return f(*a, **k)
        setattr(T, fn, g)
    for fn, label in STAGES.items():
        marked(fn, label)
    sys.argv = ["organic/train_a4.py", *argv]
    T.main()


def keep_tables(db, to):
    """The exported timeline, compressed: Nsight itself stays on Kaggle's machines, so the recording can't be read elsewhere."""
    with open(db, "rb") as src, lzma.open(to / "part.xz", "wb", preset=1) as f:
        shutil.copyfileobj(src, f)
    (to / "part.xz").rename(to / "timeline.sqlite.xz")


TRACERS = ["nsight", "nsight, card only", "torch"]   # the first is tried first; one that fails is not tried again


def trace(name, arm, limit):
    """One update's timeline, after three others."""
    import cores
    import prof2_206 as p2
    end, said = time.time() + limit, []
    p2.LIMIT_S = 10 ** 6
    d, nsys = WORK / name, r.TOOLS.get("nsys")
    bench = p2.Bench(OUT)
    bench.out, bench.nsys = d, nsys
    env = train_env(**({"PROF2_NSYS": nsys} if nsys else {}))
    env = {**env, **cores.plan_env(env, cores.budget(env)[0])}   # what the trainer would set and restart itself for
    flags = command(arm, d / "run", 8)[2:]
    try:
        while True:
            if not TRACERS or said and end - time.time() < 200:
                raise RuntimeError(" | ".join(said) or "no tracer is left")
            how, t = TRACERS[0], time.time()
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
            made = d / ("torch-trace.json.gz" if how == "torch" else "timeline.nsys-rep")
            if how == "torch":
                cmd = [r.PY, __file__, "--torch-trace", d, *flags]
            else:
                head = p2.timeline_cmd(nsys, made, p2.FULL if how == "nsight" else p2.BARE)
                if CPU:   # no GPU, so nothing would start the recording: all of it instead
                    head = [x for x in head if "capture-range" not in x and "cuda" not in x]
                    head.insert(2, "--trace=nvtx,python-gil")
                else:
                    head.insert(2, "--cuda-graph-trace=node")   # else a compiled step is one item without its kernels
                cmd = [*head, r.PY, p2.__file__, "--inner", d, "warm-up,warm-up,warm-up,timeline", *flags]
            code = bench.run(cmd, end - time.time() - 5, d / "timeline.log", env, bench.dead("timeline"))
            ended = how == "torch" or CPU or (d / "capture.ended").exists() or "Capture range ended" in p2.tail(d / "timeline.log", 20000)
            if made.exists() and ended:
                break
            said.append(f"{how}: {code}: {p2.tail(d / 'timeline.log', 800)}")
            TRACERS.pop(0)
        res = {"tracer": how, "arm": arm, "mb": round(made.stat().st_size / 1e6, 1), "record_s": round(time.time() - t, 1), "failed_first": said}
        if how == "torch":
            return res
        try:
            def read():
                db = bench.export("timeline")
                keep_tables(db, d)
                if not CPU:
                    res["gpu"] = p2.gpu_numbers(db)
                    learn, least = res["gpu"]["stages"]["learn"], 100 * res["gpu"].get("steps", {}).get("n", 1)
                    if learn.get("kernels", 0) < least:   # a compiled step is hundreds of kernels
                        raise RuntimeError(f"only {learn.get('kernels', 0)} kernels in the learning")
            within(max(1, min(120, end - time.time())), read)
        except Exception as ex:   # noqa: BLE001 - a free processor session can still read the recording
            res["not_read"] = f"{type(ex).__name__}: {str(ex)[-600:]}"
        return res
    finally:
        tidy(name)
        shutil.rmtree(bench.tmp, ignore_errors=True)


# ---- the answer

def verdict(parts):
    """bundle against base over the runs that count; the margin is two standard errors, from the runs' own spread."""
    runs = {a: [p for p in parts.values() if p.get("arm") == a and p.get("timed") and "error" not in p and not p.get("slowed")] for a in ARMS}
    out = {"check": parts.get("check", {}).get("ok") is True, "check_failed": parts.get("check", {}).get("failed"), "runs": {a: len(v) for a, v in runs.items()}}
    for k in ("update_s", "ms_a_1000_rows", "train_s", "wait_s", "rows", "entropy", "v_loss", "kl"):
        a, b = ([p[k] for p in runs[x]] for x in ("base", "bundle"))
        if a and b and mean(a) and mean(b):
            out[k] = {"base": a, "bundle": b, "times_as_fast" if k in ("update_s", "ms_a_1000_rows", "train_s") else "base_over_bundle":
                      round(mean(a) / mean(b), 4)}
            if min(len(a), len(b)) >= 2:
                out[k]["margin"] = round(2 * ((stdev(a) / mean(a)) ** 2 / len(a) + (stdev(b) / mean(b)) ** 2 / len(b)) ** 0.5, 4)
    whole = out.get("ms_a_1000_rows", {})
    same = all(k in out and abs(out[k]["base_over_bundle"] - 1) <= 0.05 for k in ("rows", "entropy", "v_loss"))
    out["use_it"] = ("not judged" if "margin" not in whole else bool(out["check"] and same and whole["times_as_fast"] - 1 > whole["margin"]))
    return out


def get_nsys():
    """Unpacks the package that --fetch's session left, if it is mounted and is the right one."""
    import prof2_206 as p2
    d = WORK / "tools"
    d.mkdir(parents=True)
    deb = next(iter(sorted(Path(os.environ.get("IN", "/kaggle/input")).rglob("nsys.deb"))), None)
    if not deb:
        raise RuntimeError("nsys.deb is not mounted")
    with open(deb, "rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest()
    if got != p2.NSYS[1]:
        raise RuntimeError(f"nsys.deb is not the file that was agreed on: {got}")
    subprocess.run(["dpkg-deb", "-x", str(deb), str(d)], check=True, capture_output=True, timeout=240)
    x = next(p for p in d.rglob("nsys") if p.is_file() and p.parent.name.startswith("target-linux"))
    if p2.version(x) < p2.NSYS_MIN:
        raise RuntimeError(f"version {p2.version(x)}")
    said = subprocess.run([str(x), "status", "--environment"], capture_output=True, text=True, timeout=60)
    (OUT / "nsys-status.txt").write_text(said.stdout + said.stderr)
    r.TOOLS["nsys"] = str(x)
    return str(x.relative_to(d))


def fetch():
    import prof2_206 as p2
    OUT.mkdir(parents=True, exist_ok=True)
    p2.download(*p2.NSYS, OUT / "part.deb")   # checks the checksum
    (OUT / "part.deb").rename(OUT / "nsys.deb")
    say("nsys.deb", (OUT / "nsys.deb").stat().st_size)


def main():
    t0, minutes = time.time(), float(os.environ.get("MINUTES", "47"))
    end = t0 + 60 * minutes
    if end > datetime.fromisoformat(DEADLINE).timestamp() and not CPU:
        sys.exit(f"[335] would run past {DEADLINE}: not started")
    OUT.mkdir(parents=True)
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    out = {"done": False, "arms": ARMS, "parts": {}, "left_out": {}}
    need, slowest, scale = dict(NEED), 0, float(os.environ.get("NEED_SCALE", "1"))

    def save():
        out["minutes"] = round((time.time() - t0) / 60, 2)
        try:
            out["verdict"] = verdict(out["parts"])
        except Exception as ex:   # noqa: BLE001 - the parts must reach the file whatever they hold
            out["verdict"] = {"error": f"{type(ex).__name__}: {ex}"}
        (OUT / "result.tmp").write_text(json.dumps(out, indent=1, default=str))
        (OUT / "result.tmp").replace(OUT / "result.json")

    save()
    try:
        out["nsys"] = get_nsys()
    except Exception as ex:   # noqa: BLE001 - the timing needs no tracer, and PyTorch has one
        out["no_nsys"] = f"{type(ex).__name__}: {str(ex)[-500:]}"
        TRACERS[:] = ["torch"]
        say(out["no_nsys"])
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    for name in PLAN:
        kind, arm = {"check": ("check", "bundle"), "counters": ("counters", "bundle"), "trace_bundle": ("trace", "bundle"),
                     "trace_base": ("trace", "base"), "base_1": ("first", "base"), "bundle_1": ("first", "bundle")}.get(name, ("run", name.split("_")[0]))
        left, passed = (end - time.time()) / 60, out["parts"].get("check", {}).get("sound") is True
        why = None
        if only and name not in only:
            why = "not asked for"
        elif name != "check" and not passed and (arm == "bundle" or name in ("base_2", "base_3")):
            why = "the check did not pass"
        elif kind == "counters" and "nsys" not in r.TOOLS:
            why = "no Nsight"
        elif name == "bundle_3" and "base_3" not in out["parts"]:
            why = "its pair was left out"
        elif left < scale * need[kind][0] * (2 if name == "base_3" else 1):
            why = f"{left:.1f} minutes left"
        if why:
            out["left_out"][name] = why
            say(name, "left out:", why)
            save()
            continue
        say(name, f"{left:.1f} minutes left")
        t, most = time.time(), 60 * min(left, need[kind][1])
        try:
            if kind == "check":
                res = check(most)
            elif kind == "trace":
                res = trace(name, arm, most)
            else:
                res = {**within(most, lambda: train(name, arm, kind == "counters")), "timed": kind != "counters"}
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            res = {"error": f"{type(ex).__name__}: {str(ex)[-2500:]}"}
        res["minutes"] = round((time.time() - t) / 60, 2)
        if kind == "run" and "error" not in res:   # what this machine has shown, from here on
            slowest = max(slowest, res["minutes"])
            need["run"] = (1.03 * slowest, need["run"][1])
        out["parts"][name] = res
        say(name, json.dumps({k: res[k] for k in ("minutes", "update_s", "train_s", "wait_s", "rows", "mb", "error", "ok") if k in res}))
        save()
    shutil.rmtree(WORK, ignore_errors=True)
    out["done"] = True
    save()
    say(json.dumps(out["verdict"]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--torch-trace"]:
        torch_trace(Path(sys.argv[2]), sys.argv[3:])
    elif sys.argv[1:] == ["--fetch"]:
        fetch()
    else:
        main()

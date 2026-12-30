#!/usr/bin/env python3
"""Exp 325, on the Colab machine (started by organic/cloud/colab_325.py, from the unpacked bundle's mtg-rl folder): a
profile of the fastest setup: a whole training update, self-play alone per set, and searched play.

Parts run in order of value; one that would pass the deadline is skipped. Everything lands in OUT, copied to the Mac after
every part: profile.json (the numbers) and one folder a part (logs, pprof files, perf tables, traces, samples).
  ORGANIC_LIB (libs/liborganic.so) is 303's engine rebuilt with symbols; assets/ holds the 297 engine and the cards.
  MINUTES: the time left. ONLY=a,b: just those parts (rehearsals). SMALL=1: tiny sizes (rehearsals). DEVICE=cpu.
"""
import json
import lzma
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from statistics import mean

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
sys.path.insert(0, str(ROOT / "organic/cloud"))
OUT = ROOT / os.environ.get("OUT_DIR", "organic/runs/325-profile/out")
SMALL = os.environ.get("SMALL") == "1"
DEVICE = os.environ.get("DEVICE", "cuda")
CPUS = os.cpu_count() or 4
PLAY = int(os.environ.get("PLAY_CORES", max(1, CPUS - 2)))   # as 206's and 300's trainer on the L4
MH3, FDN = "draft-zero/data/gorge-mh3/pool.tsv", "draft-zero/data/gorge/pool.tsv"
JOINT = {"ORGANIC_SET": "fdnblbmh3", "ORGANIC_PLCTR": "1"}
FAST = {"ORGANIC_GONET": "vec", "ORGANIC_LEANROW": "1", "ORGANIC_AVX512": "1"}
A = ROOT / "assets"
NET_DIR = ROOT / "nets"
PY = sys.executable
TOOLS = {}


def say(*a):
    print(f"[325 {time.strftime('%H:%M:%S')}]", *a, flush=True)


def base_env(**more):
    env = dict(os.environ, PYTHONUNBUFFERED="1", CORES=str(PLAY), DECK_RESULTS="off", PROFILE="1")
    env.update(more)
    return env


def tail(p, n=1500):
    try:
        return Path(p).read_text(errors="replace")[-n:]
    except OSError:
        return ""


# ---- what the processors and the GPU were doing

class Sampler(threading.Thread):
    """Every EVERY seconds: each processor's busy share, and each thread of `pid`'s processor time; the GPU once a second."""
    EVERY = 0.25

    def __init__(self, pid, out):
        super().__init__(daemon=True)
        self.pid, self.out, self.halt = pid, out, threading.Event()
        self.smi = None
        if shutil.which("nvidia-smi") and DEVICE != "cpu":
            self.smi = subprocess.Popen(["nvidia-smi", "dmon", "-s", "um", "-d", "1", "-o", "T"],
                                        stdout=open(f"{out}.gpu.txt", "w"), stderr=subprocess.STDOUT)
        self.start()

    def run(self):
        tick, prev, named = os.sysconf("SC_CLK_TCK"), None, set()
        with open(f"{self.out}.cpu.jsonl", "w") as f:
            while not self.halt.wait(self.EVERY):
                try:
                    cpu = [[int(x) for x in ln.split()[1:9]] for ln in open("/proc/stat") if ln.startswith("cpu") and ln[3] != " "]
                    th, new = {}, {}
                    for t in Path(f"/proc/{self.pid}/task").glob("*"):
                        try:
                            s = (t / "stat").read_text()
                        except OSError:
                            continue
                        r = s.rsplit(")", 1)[1].split()
                        th[t.name] = (int(r[11]) + int(r[12])) / tick
                        if t.name not in named:   # name and priority (19: self-play's low priority threads)
                            named.add(t.name)
                            new[t.name] = [s[s.find("(") + 1:s.rfind(")")], int(r[16])]
                except OSError:
                    continue
                now = (time.time(), cpu, th)
                if prev:
                    busy = []
                    for a, b in zip(prev[1], cpu):
                        d = [y - x for x, y in zip(a, b)]
                        busy.append(round(1 - (d[3] + d[4]) / max(sum(d), 1), 3))
                    dt = now[0] - prev[0]
                    f.write(json.dumps({"t": round(now[0], 3), "cpu": busy, "threads": {
                        k: round((v - prev[2].get(k, v)) / dt, 2) for k, v in th.items() if v - prev[2].get(k, v) > 0}}) + "\n")
                    f.flush()
                if new:
                    f.write(json.dumps({"names": new}) + "\n")
                prev = now

    def stop(self):
        self.halt.set()
        self.join(5)
        if self.smi:
            self.smi.kill()


# ---- perf and py-spy, attached to a running program

def perf_start(pid, seconds, data, log):
    if not TOOLS.get("perf"):
        return None
    return subprocess.Popen([TOOLS["perf"], "record", "-e", "cpu-clock", "-F", "199", "-g", "-p", str(pid), "-o", str(data),
                             "--", "sleep", str(seconds)], stdout=open(log, "a"), stderr=subprocess.STDOUT)


def perf_tables(data):
    """perf's own tables, made here because they need the machine's libraries. The recording itself stays behind."""
    data = Path(data)
    if not data.exists():
        return "no recording"
    for name, args in {"dso": ["--no-children", "--sort", "dso"], "comm": ["--no-children", "--sort", "comm,pid,dso"],
                       "self": ["--no-children", "--sort", "dso,sym"], "children": ["--children", "--sort", "dso,sym"]}.items():
        r = subprocess.run([TOOLS["perf"], "report", "-i", str(data), "-g", "none", "--percent-limit", "0.3", *args],
                           capture_output=True, text=True, timeout=300)
        Path(f"{data}.{name}.txt").write_text("\n".join(r.stdout.splitlines()[:250]) + "\n" + r.stderr[-500:])
    data.unlink()
    return "ok"


def pyspy_start(pid, seconds, out, log):
    if not TOOLS.get("spy"):
        return None
    # --gil: without it a thread inside Go, whose stack py-spy can't join to Python's, makes it drop the sample (exp 206)
    return subprocess.Popen([TOOLS["spy"], "record", "--pid", str(pid), "--gil", "--native", "--threads", "--rate", "100",
                             "--duration", str(seconds), "--format", "raw", "--output", str(out)],
                            stdout=open(log, "a"), stderr=subprocess.STDOUT)


def finish(p, limit=120):
    if p:
        try:
            p.wait(limit)
        except subprocess.TimeoutExpired:
            p.send_signal(signal.SIGINT)
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()


def bench_run(cmd, env, d, name, tool, limit=300, late=False):
    """Runs a benchmark that writes NAME.json and, when its timed window starts, NAME.ready; `tool` watches that window."""
    d.mkdir(parents=True, exist_ok=True)
    res, ready, log, done = d / f"{name}.json", d / f"{name}.ready", d / f"{name}.log", d / f"{name}.done"
    at = d / f"{name}.late" if late else ready   # searched play: perf and the trace look at the window's end
    for f in (res, ready, done, d / f"{name}.late"):
        f.unlink(missing_ok=True)
    if tool in ("trace", "prof", "pprof+trace"):
        env = dict(env, ORGANIC_EXECTRACE=str(d / f"{name}.trace"), ORGANIC_EXECTRACE_AT=str(at), GODEBUG="gctrace=1")
    cmd = [*cmd[:cmd.index("@")], str(res), *cmd[cmd.index("@") + 1:]]
    if tool in ("pprof", "pprof+trace"):
        cmd += ["--pprof", str(d / f"{name}.pprof.d")]
    attached, t = [], time.time()
    with open(log, "w") as f:
        p = subprocess.Popen(cmd, env=env, stdout=f, stderr=subprocess.STDOUT)
        sampler, perfed, stopped = None, False, False
        try:
            while p.poll() is None:
                if tool in ("perf", "prof") and at.exists() and not perfed:
                    perfed = True
                    attached.append(perf_start(p.pid, 25, d / f"{name}.perf", log))
                if ready.exists() and sampler is None:
                    sampler = Sampler(p.pid, d / name)
                    if tool == "pyspy":
                        attached.append(pyspy_start(p.pid, 120, d / f"{name}.pyspy.txt", log))
                if done.exists() and not stopped:   # SIGINT: perf and py-spy write what they have
                    stopped = True
                    for x in attached:
                        if x and x.poll() is None:
                            x.send_signal(signal.SIGINT)
                if time.time() - t > limit:
                    raise RuntimeError(f"no end after {limit} s")
                time.sleep(0.05)
        finally:
            p.kill()
            p.wait()
            if sampler:
                sampler.stop()
            for x in attached:
                finish(x)
    if not res.exists():
        raise RuntimeError(f"exit {p.returncode}: {tail(log)}")
    out = json.loads(res.read_text())
    if tool in ("perf", "prof"):
        out["perf"] = perf_tables(d / f"{name}.perf")
    want = {"pprof": [f"{name}.pprof.d"], "trace": [f"{name}.trace"], "pprof+trace": [f"{name}.pprof.d", f"{name}.trace"],
            "pyspy": [f"{name}.pyspy.txt"], "perf": [f"{name}.perf.self.txt"], "prof": [f"{name}.perf.self.txt", f"{name}.trace"]}
    out["missing"] = [x for x in want.get(tool, []) if not filled(d / x)]
    return out


def filled(p):
    return any(x.stat().st_size for x in p.iterdir()) if p.is_dir() else p.exists() and p.stat().st_size > 0


def arm(out, part, name, run, said):
    """One arm; its failure, or a profiler that left nothing, counts as a failure but the other arms still run."""
    try:
        part[name] = r = run()
        say(name, said(r))
        if r.get("missing"):
            out["failed"] += 1
            say(name, "no output:", r["missing"])
    except Exception as ex:   # noqa: BLE001 - the other arms are still worth having
        part[name] = {"error": f"{type(ex).__name__}: {str(ex)[-1500:]}"}
        out["failed"] += 1
        say(name, part[name]["error"])
    save(out)


# ---- self-play alone

SETS = {"both": [MH3, FDN], "mh3": [MH3], "fdn": [FDN]}


def selfplay(out, which, arms):
    d = OUT / f"selfplay-{which}"
    part = out["parts"].setdefault(f"selfplay-{which}", {})
    for name, tool in arms:
        env = base_env(**JOINT, **FAST)
        slots = 128 if SMALL else 512 if name.startswith("slots512") else 256   # 512: exp 318's finding
        cmd = [PY, "organic/bench_325.py", str(NET_DIR / "k2.orgw"), "@", *SETS[which], "--slots", str(slots),
               "--rounds", "60" if SMALL else "2000", "--warm", "10" if SMALL else "30"]
        arm(out, part, name, lambda: bench_run(cmd, env, d, name, tool),
            lambda r: f"{which} {r['rows_a_second']} rows/s {r['hash'][:8]}")


# ---- searched play

def search_env(which):
    env = base_env(ORGANIC_GONET="vec", CORES=str(CPUS), ORGANIC_LIB=str(ROOT / "libs297/liborganic.so"),
                   GORGE_CARDS=str(ROOT / "cards297"))
    env["LD_LIBRARY_PATH"] = f"{ROOT / 'libs297'}:{env.get('LD_LIBRARY_PATH', '')}"
    if which == "mh3":
        env.update(JOINT)
    else:
        for k in JOINT:
            env.pop(k, None)
    return env


def searched_some(r):
    if not r["searched_moves"]:
        raise RuntimeError(f"no searched move in the window ({r['bad_deals']} deals refused)")
    return r


def search(out, which, arms):
    d = OUT / f"search-{which}"
    part = out["parts"].setdefault(f"search-{which}", {})
    net = NET_DIR / ("a9.orgw" if which == "fdn" else "k2.orgw")
    games, secs, warm = (2, 30, 5) if SMALL else (CPUS, 120, 60)   # seconds 60 to 180: past the cheap opening turns
    for name, tool in arms:
        cmd = [PY, "organic/search_325.py", which, str(net), "@", "--games", str(games), "--secs", str(secs), "--warm", str(warm),
               "--open-rule", str(NET_DIR / "a9-open_rule.json"), "--bottom-rule", str(NET_DIR / "a9-bottom_rule.json")]
        arm(out, part, name, lambda: searched_some(bench_run(cmd, search_env(which), d, name, tool, limit=secs + warm + 120, late=True)),
            lambda r: f"{which} {r['moves_a_second']} searched moves a second, {r['cores']} cores")


# ---- the training update

def command(run, updates, slots=256):
    """308's recipe (both sets, half each) with every speed switch that passed: --compile, --embed-select, --fast-gather."""
    mb = "512" if SMALL else "8192"
    return [PY, "organic/train_a4.py", "--run", str(run), "--init", str(NET_DIR / "k2.pt"), "--init-go", str(NET_DIR / "k2.orgw"),
            "--deck-pool", MH3, "--deck-pool2", FDN, "--share2", "0.5", "--games", "40" if SMALL else "2000",
            "--slots", "64" if SMALL else str(slots), "--collectors", "1", "--collectors2", "1", "--minibatch", mb, "--lr", "0.00015",
            "--vf", "1.0", "--lam", "0.95", "--epochs", "2", "--ent", "0.01", "--len-chunks", "8", "--train-device", DEVICE,
            "--eval-device", DEVICE, "--data-device", "--chunk-backward", "--lean-rows", "--sdpa", "--embed-select",
            "--fast-gather", "2", *(["--fused-adam", "--nb-copies", "--compile"] if DEVICE != "cpu" else []),
            "--threads", "2", "--eval-every", "1000", "--eval-pairs", "1", "--eval-threads", "1", "--plateau", "1000000",
            "--updates", str(updates), "--hours", "1", "--cpu-hours", "20", "--seed", "325000"]


def train_env(**more):
    return base_env(**JOINT, **FAST, PLAY_NICE="19", **more)


def rows_of(log):
    try:
        return [json.loads(x) for x in log.read_text().splitlines() if x.startswith('{"update"') and x.endswith("}")]
    except OSError:
        return []


def trainer(name, updates, slots=256, profile=False):
    """One run of the real trainer. Returns means over its updates after the first two (start-up, graph recording)."""
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    run, log = d / "run", d / "trainer.log"
    cmd = command(run, updates, slots)
    counters = None
    if profile and TOOLS.get("nsys"):
        import run_300p
        import prof2_206 as p2
        stop = d / "counters.stop"
        counters = p2.spawn([*run_300p.counters_cmd(TOOLS["nsys"], d / "counters.nsys-rep"), PY, "-c", run_300p.WAIT,
                             d / "counters.begun", stop], d / "counters.log")
    seen, attached, spans, spy = {}, [], {}, None
    with open(log, "w") as f:
        p = subprocess.Popen(cmd, env=train_env(), stdout=f, stderr=subprocess.STDOUT)
        sampler, t = Sampler(p.pid, d / "trainer"), time.time()
        try:
            while p.poll() is None:
                for x in rows_of(run / "log.jsonl"):
                    seen.setdefault(x["update"], time.time())
                if profile and 2 in seen and "perf" not in spans and TOOLS.get("perf"):
                    spans["perf"] = [time.time(), time.time() + 25]
                    attached.append(perf_start(p.pid, 25, d / "trainer.perf", d / "tools.log"))
                if profile and 5 in seen and time.time() > spans.get("perf", [0, 0])[1] + 3 and "pyspy" not in spans:
                    spans["pyspy"] = [time.time(), time.time() + 20]
                    spy = pyspy_start(p.pid, 20, d / "pyspy.txt", d / "tools.log")
                    attached.append(spy)
                if spy and spy.poll() is None:
                    spans["pyspy"][1] = time.time() + 1
                if time.time() - t > 600:
                    raise RuntimeError("no end after 600 s")
                time.sleep(0.2)
        finally:
            p.kill()
            p.wait()
            sampler.stop()
            for x in attached:
                finish(x)
            if counters:
                (d / "counters.stop").touch()
                try:
                    counters.wait(90)
                except subprocess.TimeoutExpired:
                    counters.kill()
    if p.returncode:
        raise RuntimeError(f"trainer exit {p.returncode}: {tail(log)}")
    rows = rows_of(run / "log.jsonl")
    for x in rows:
        seen.setdefault(x["update"], time.time())
    kept = rows[2:] or rows[1:]
    avg = lambda k: round(mean(x[k] for x in kept), 3)   # noqa: E731
    res = {"updates": len(kept), "train_s": avg("train_s"), "wait_s": avg("wait_s"), "gather_s": avg("gather_s"),
           "rows": avg("rows"), "games": mean(sum(x["games_by_env"].values()) for x in kept), "build": rows[-1].get("build"),
           "update_s": round(3600 * (kept[-1]["wall_h"] - rows[len(rows) - len(kept) - 1]["wall_h"]) / len(kept), 3),
           "each": [{k: x.get(k) for k in ("update", "train_s", "wait_s", "gather_s", "rows", "collect", "sched", "col_steps")} for x in rows],
           "seen": {str(k): v for k, v in seen.items()}, "tool_spans": spans}
    if profile:
        res["perf"] = perf_tables(d / "trainer.perf") if (d / "trainer.perf").exists() else "no recording"
        if (d / "counters.nsys-rep").exists():
            try:
                import prof2_206 as p2
                bench = p2.Bench(d)
                bench.nsys = TOOLS["nsys"]
                db = bench.export("counters")
                begun = float((d / "counters.begun").read_text())
                for stage, span in (("learn", "train_s"), ("wait", "wait_s")):
                    each = []
                    for x in kept:
                        a, b = seen[x["update"]] - x["train_s"] - x["wait_s"], seen[x["update"]]
                        if any(a < e and b > s for s, e in spans.values()):   # a sampler was slowing this update
                            continue
                        end = seen[x["update"]] - (0 if stage == "learn" else x["train_s"])
                        each.append(p2.counter_numbers(db, [["learn", end - x[span], end]], begun)["mean"])
                    res[f"counters_{stage}_updates"] = len(each)
                    res[f"counters_{stage}"] = {k: round(mean(x[k]["learn"] for x in each if x[k]["learn"] is not None), 2)
                                                for k in each[0] if any(x[k]["learn"] is not None for x in each)}
                db.unlink()
            except Exception as ex:   # noqa: BLE001
                res["counters_why"] = f"{type(ex).__name__}: {str(ex)[-800:]}"
    if profile:
        res["missing"] = [x for x in ["counters_learn"] if x not in res] + [x for x in ["pyspy.txt"] if not filled(d / x)]
        if res["missing"]:
            res["error"] = f"no output: {res['missing']}; {res.get('counters_why', '')}"   # counted as a failed part
    for big in d.rglob("*"):   # weights and the like stay here
        if big.suffix in (".pt", ".orgw", ".nsys-rep"):
            big.unlink()
    return res


def timeline(out, deadline):
    """Nsight Systems' timeline of one whole update after three warm-up updates (prof2_206.py's recording)."""
    import prof2_206 as p2
    d = OUT / "train-timeline"
    d.mkdir(parents=True, exist_ok=True)
    bench = p2.Bench(d)
    bench.nsys = TOOLS["nsys"]
    rep = d / "timeline.nsys-rep"
    flags = command(d / "run", 8)[2:]
    env = train_env(PROF2_NSYS=bench.nsys)
    import cores
    if cores.active(env):   # what the trainer would set and start itself again for, which a profiler might not follow
        env = {**env, **cores.plan_env(env, cores.budget(env)[0])}
    said = []
    for what in (p2.FULL, p2.BARE):
        if said and deadline - time.time() < 200:
            break
        for f in (rep, d / "capture.ended", d / "timeline.alive", d / "timeline.log"):
            f.unlink(missing_ok=True)
        cmd = p2.timeline_cmd(bench.nsys, rep, what)
        cmd[2:2] = ["--cuda-graph-trace=node"]   # --compile runs as CUDA graphs: by default each is one item, no kernels
        cmd = [*cmd, PY, p2.__file__, "--inner", d, "warm-up,warm-up,warm-up,timeline", *flags]
        p2.LIMIT_S = 10**6
        code = bench.run(cmd, min(300, deadline - time.time()), d / "timeline.log", env, bench.dead("timeline"))
        if rep.exists() and ((d / "capture.ended").exists() or "Capture range ended" in p2.tail(d / "timeline.log", 20000)):
            break
        said.append(f"{code}: {p2.tail(d / 'timeline.log', 800)}")
    if not rep.exists():
        raise RuntimeError(" | ".join(said))
    res = {"mb": round(rep.stat().st_size / 1e6, 1), "second_try": bool(said)}
    out["parts"]["train-timeline"] = res
    save(out)
    res["note"] = "traced with --cuda-graph-trace=node (heavy): take durations from the plain runs, not from here"
    read = False
    try:
        bench.db = bench.export("timeline")
        res["stats"] = [bench.run([bench.nsys, "stats", "--report", r, "--format", "csv", "--output", d / "stats", bench.db], 60,
                                  d / "export.log") for r in ("cuda_kern_exec_sum", "cuda_api_sum", "nvtx_sum")]
        res["gpu"] = p2.gpu_numbers(bench.db)
        learn = res["gpu"].get("stages", {}).get("learn", {})
        least = 100 * max(1, res["gpu"].get("steps", {}).get("n", 1))   # a compiled step is hundreds of kernels, not a few
        if learn.get("kernels", 0) < least:
            res["error"] = f"only {learn.get('kernels', 0)} GPU kernels inside the learning step in the timeline"
        read = "error" not in res
    finally:
        if getattr(bench, "db", None) and Path(bench.db).exists():
            Path(bench.db).unlink()
        if rep.exists() and (read or rep.stat().st_size > 25e6):   # else it is copied back, to be read in the cloud
            rep.unlink()
    return res


# ---- tools

def perf_allowed():
    """Whether the machine lets a program open a performance counter at all (Colab has refused: exp 206)."""
    import ctypes
    attr = (ctypes.c_uint64 * 16)(1, 0)   # type software, config cpu clock
    attr[0] |= 128 << 32                  # size
    libc = ctypes.CDLL(None, use_errno=True)
    for flags in (0, 1 << 5):   # 1 << 5: not the kernel, which perf record settles for where it may not see it
        attr[5] = flags
        fd = libc.syscall(298, attr, 0, -1, -1, 0)   # perf_event_open, x86-64
        if fd >= 0:
            os.close(fd)
            return True
    return False


def get_tools():
    import prof2_206 as p2
    d = ROOT.parent / "tools"
    if DEVICE != "cpu":
        p2.fetch(d)
        TOOLS.update(json.loads((d / "tools.json").read_text()))
        TOOLS["spy"] = TOOLS.pop("py-spy", None)
    TOOLS["spy"] = TOOLS.get("spy") or shutil.which("py-spy") or os.environ.get("PYSPY")
    perf = os.environ.get("PERF")
    if not perf and not perf_allowed():
        say("no perf: this machine refuses performance counters")
    elif not perf:
        r = subprocess.run("apt-get install -y -q linux-tools-generic linux-tools-common || (apt-get update -q && "
                           "apt-get install -y -q linux-tools-generic linux-tools-common)", shell=True,
                           capture_output=True, text=True, timeout=200)
        found = sorted(Path("/usr/lib").glob("linux-tools*/*/perf")) + sorted(Path("/usr/lib/linux-tools").glob("*/perf"))
        perf = str(found[-1]) if found else None
        if not perf:
            say("no perf:", r.stderr[-300:])
    if perf:
        t = subprocess.run([perf, "record", "-e", "cpu-clock", "-o", "/tmp/perf.test", "--", "true"], capture_output=True, text=True)
        TOOLS["perf"] = perf if t.returncode == 0 else None
        if t.returncode:
            say("perf can't record:", t.stderr[-400:])
    return dict(TOOLS)


def setup():
    """Unpacks the 297 engine, its cards and the networks' exports."""
    for name, to in (("p297.so.xz", ROOT / "libs297/liborganic.so"),):
        to.parent.mkdir(parents=True, exist_ok=True)
        with lzma.open(A / name) as src, open(to, "wb") as f:
            shutil.copyfileobj(src, f)
    if not (ROOT / "cards297").exists():
        shutil.copytree(ROOT / "gorge-organic/.cards", ROOT / "cards297")
        with tarfile.open(A / "cards297-extra.tar.xz") as tf:
            tf.extractall(ROOT / "cards297", filter="data")
    code = ("import sys\nfrom pathlib import Path\nsys.path.insert(0,'organic')\nfrom env import Env\nfrom export_go import export\n"
            "from model import load\np=Path('draft-zero/data/gorge/pool.tsv')\n"
            "d=p.parent/'decks'/(p.read_text().splitlines()[1].split('\\t')[0]+'.json')\ne=Env([d,d],batch=1)\n"
            "export(load('nets/k2.pt',e.spec,e.cards()).eval(),Path('nets/k2.orgw'))")
    r = subprocess.run([PY, "-c", code], env=base_env(**JOINT), capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError(f"export: {r.stderr[-1500:]}")


def save(out, phase="running"):
    (OUT / "profile.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "state.tmp").write_text(json.dumps({"phase": phase, "done": len(out["done"]), "failed": out["failed"],
                                               "skipped": len(out["skipped"])}))
    (OUT / "state.tmp").replace(OUT / "state.json")   # whole, or the Mac's status request could read half


def machine():
    info = {"cpus": CPUS, "play_cores": PLAY, "model": next((x.split(":", 1)[1].strip() for x in open("/proc/cpuinfo")
                                                           if x.startswith("model name")), "")}
    for cmd in (["lscpu"], ["nvidia-smi", "-L"]):
        if shutil.which(cmd[0]):
            info[cmd[0]] = subprocess.run(cmd, capture_output=True, text=True).stdout[-3000:]
    return info


def main():
    deadline = time.time() + 60 * (float(os.environ.get("MINUTES", "45")) - 3)   # the Mac worked it out before the unpacking
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"machine": machine(), "parts": {}, "done": [], "skipped": [], "skipped_repeats": [], "failed": 0}
    save(out)
    PP, PF, TR = ("pprof", "pprof"), ("perf", "perf"), ("trace", "trace")

    def arms(*a):   # without perf its arms would only repeat the plain ones under another name
        return [x for x in a if TOOLS.get("perf") or x[1] != "perf"]

    def searched():   # prof: perf and Go's trace at the window's end; without perf, a second plain window for the range
        if TOOLS.get("perf"):
            return [("off1", None), PP, ("prof", "prof")]
        return [("off1", None), ("pprof", "pprof+trace"), ("off2", None)]
    plan = [  # name, minutes it needs, what it does
        ("setup", 1.5, lambda: setup()),
        ("tools", 2.0, lambda: out.update(tools=get_tools())),
        ("train-plain", 4.0, lambda: trainer("train-plain", 9)),
        ("train-timeline", 4.5, lambda: timeline(out, deadline) if TOOLS.get("nsys") else {"error": "no nsys"}),
        ("selfplay-both", 4.0, lambda: selfplay(out, "both", arms(("off1", None), PP, PF, TR, ("off2", None), ("pyspy", "pyspy")))),
        ("train-profiled", 4.0, lambda: trainer("train-profiled", 11, profile=True)),
        ("search-fdn", 10.5, lambda: search(out, "fdn", searched())),
        ("search-mh3", 10.5, lambda: search(out, "mh3", searched())),
        ("selfplay-mh3", 1.5, lambda: selfplay(out, "mh3", arms(("off1", None), PP, PF))),
        ("selfplay-fdn", 1.5, lambda: selfplay(out, "fdn", arms(("off1", None), PP, PF))),
        ("train-slots512", 3.5, lambda: trainer("train-slots512", 9, slots=512)),
        ("selfplay-slots", 2.5, lambda: selfplay(out, "both", [("slots512a", None), ("off3", None), ("slots512b", None)])),
        ("train-plain2", 3.5, lambda: trainer("train-plain2", 9)),
    ]
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    scale = float(os.environ.get("NEED_SCALE", "1"))
    for name, need, f in plan:
        if only and name not in only:
            continue
        if deadline - time.time() < 60 * need * scale:
            out["skipped_repeats" if name in ("selfplay-slots", "train-plain2") else "skipped"].append(name)
            continue
        say(name)
        t = time.time()
        try:
            r = f()
            if isinstance(r, dict):
                out["parts"][name] = r
                if "error" in r:
                    out["failed"] += 1
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            out["parts"].setdefault(name, {})["error"] = f"{type(ex).__name__}: {str(ex)[-2500:]}"
            out["failed"] += 1
            say(name, out["parts"][name]["error"])
            if name == "setup":
                break
        out["done"].append({"name": name, "seconds": round(time.time() - t, 1)})
        say(name, f"done in {time.time() - t:.0f} s")
        save(out)
    save(out, "done")


if __name__ == "__main__":
    main()

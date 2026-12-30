"""Exp 206: a real timeline of one training update, on the Colab machine while the long run is paused (organic/cloud/swap_206.py).

  python prof2_206.py --fetch DIR   # before the pause: downloads both tools, checks them, writes DIR/tools.json. Installs nothing
  PROF_INIT=WEIGHTS PROF2_NSYS=... PROF2_SPY=... ORGANIC_GONET=vec python prof2_206.py OUT   # from the folder mtg-rl, in the
                                    # trainer's environment; at most LIMIT_S seconds, then it ends by itself. Downloads nothing
  python prof2_206.py --sweep       # ends what a killed OUT run left behind: only processes with its own mark (TAG)
  PROF2_NSYS=... python prof2_206.py --read OUT   # the numbers again from the recordings (PROF2_READ=later leaves them to this)

Question: is the learner held back by the CPU work that starts GPU operations, by Python's lock (GIL), or by the GPU?
Same training as prof_206.py: watch_206.py's own command for its first setting, a copy of the weights PROF_INIT, own seed,
everything in OUT and a temporary folder. Two trainers one after the other, each with an unmeasured warm-up update:
  trainer 1, started by Nsight Systems   timeline   one whole update: GPU operations, thread switches, Python stacks, GIL
  trainer 2, no profiler attached        plain      nothing: what the others cost
                                         counters   Nsight's GPU hardware counters, from a separate process
                                         py-spy     who holds the GIL, with native stacks, from a separate process
A tool that is missing, fails or hangs is noted in summary.json and the rest goes on. The main thread waits between two
updates while a tool starts or writes its file: the games are complete then, so nothing else is held up or measured.
OUT: summary.txt and summary.json (read these), timeline.nsys-rep and counters.nsys-rep (open in Nsight Systems 2026.6 or
newer), pyspy.txt, stats_*.csv, times_*.json, environment.txt, *.log.
Options checked in Dec 2026 against the Nsight Systems 2026.6 User Guide and py-spy's README.
"""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

LIMIT_S = int(os.environ.get("PROF2_LIMIT", "480"))   # everything, from the start; swap_206.py kills it at 500
TIMELINE_S, MAIN_S, ALIVE_S = int(os.environ.get("PROF2_TIMELINE", "200")), 190, 75   # most for each part; ALIVE_S: a trainer has to have begun
KEEP_S = 15   # left at the end for cleaning up
STEPS = int(os.environ.get("PROF2_STEPS", "0"))   # the timeline stops after this many optimizer steps; 0: the whole update
TAG = "PROF2_CHILD"   # in the environment of everything started here, so that nothing can be left behind
NSYS = ("https://developer.download.nvidia.com/devtools/repos/ubuntu2404/amd64/NsightSystems-linux-cli-public-2026.6.1.251-39333969.deb",
        "3455b6832266542fcf3b5a4c60a3abcdd1340444c7307c9ad20731efbeb0686a")   # 232,894,230 bytes
PYSPY = ("https://files.pythonhosted.org/packages/67/48/7e1e82c5e8f8d8c26c1c0be4e4ea47e546ea473ac56c7b69cf61b0495bd8/"
         "py_spy-0.4.4-py2.py3-none-manylinux1_x86_64.manylinux_2_5_x86_64.whl",
         "286a9ab113d255ffc10bf7e7fe2ae78c82d0dedb95259888e72935cdbd8f41d2")   # 2,985,738 bytes
NSYS_MIN = (2026, 6)
STAGES = {"gather_update": "copy", "gae": "targets", "DeviceRows": "upload", "update": "learn", "export": "export"}   # upload is inside learn
SPY_HZ, COUNTER_HZ, PYTHON_HZ = 100, 2000, 500

FULL = ["--trace=cuda,nvtx,python-gil", "--cpuctxsw=process-tree", "--python-sampling=true", f"--python-sampling-frequency={PYTHON_HZ}"]
BARE = ["--trace=cuda,nvtx", "--cpuctxsw=none"]   # second try if the machine doesn't allow the first: still shows the GPU's gaps


def timeline_cmd(nsys, rep, what):
    return [nsys, "profile", *what, "--sample=none", "--capture-range=cudaProfilerApi", "--capture-range-end=stop-shutdown",
            "--kill=sigkill", "--wait=primary", "--force-overwrite=true", f"--output={rep}"]


def counters_cmd(nsys, rep):
    return [nsys, "profile", "--trace=none", "--sample=none", "--cpuctxsw=none", "--gpu-metrics-devices=0",
            f"--gpu-metrics-frequency={COUNTER_HZ}", "--force-overwrite=true", f"--output={rep}"]


def pyspy_cmd(spy, pid, txt):
    # --gil: only the thread that holds the lock is unwound. Without it one collector thread inside Go, whose stack py-spy
    # can't join to Python's, makes it drop the whole sample
    return [spy, "record", "--pid", str(pid), "--gil", "--native", "--threads", "--rate", str(SPY_HZ), "--format", "raw", "--output", str(txt)]


# ---- starting and ending programs

def tagged():
    """Processes started here or by anything started here, whatever group or session they moved to."""
    me, found = os.getpid(), []
    if Path("/proc/self/environ").exists():
        for p in Path("/proc").glob("[0-9]*"):
            try:
                if int(p.name) != me and f"{TAG}=1".encode() in (p / "environ").read_bytes().split(b"\0"):
                    found.append(int(p.name))
            except OSError:
                pass
    else:   # the tests on a Mac
        for ln in subprocess.run(["ps", "-axEww", "-o", "pid=,command="], capture_output=True, text=True, errors="replace").stdout.splitlines():
            if f" {TAG}=1" in ln and int(ln.split()[0]) != me:
                found.append(int(ln.split()[0]))
    return found


def sweep():
    n = 0
    for _ in range(5):   # again, for one that was just starting another
        pids = tagged()
        for p in pids:
            try:
                os.kill(p, signal.SIGKILL)
                n += 1
            except OSError:
                pass
        if not pids:
            break
        time.sleep(0.2)
    return n


def end(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass


def spawn(cmd, log, env=None):
    with open(log, "ab") as f:
        return subprocess.Popen([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                env={**(env or os.environ), TAG: "1"}, start_new_session=True)


def tail(path, n=600):
    try:
        return Path(path).read_text(errors="replace")[-n:].strip()
    except OSError:
        return ""


def command(work, start, updates):
    """watch_206.py's own command and environment for its first setting: training from `start` in `work`."""
    import watch_206 as w
    games = int(os.environ.get("PROF_GAMES", "2000"))
    a = w.argparse.Namespace(out=str(work), init=str(start), goal=updates * games, hours=1, games=games, seed=906_000,
                             device=os.environ.get("PROF_DEVICE", "cuda"), play_threads=max(1, (os.cpu_count() or 4) - 2))
    w.export_net(start)   # launch() would do it, but Popen is replaced there
    got, real = {}, subprocess.Popen
    w.subprocess.Popen = lambda cmd, **k: got.update(cmd=cmd, env=k["env"])   # the command only
    try:
        w.Run(a).launch(a.goal, w.CONFIGS[0])
    finally:
        w.subprocess.Popen = real
    return got["cmd"], got["env"]


# ---- inside the trainer

class Tools:
    """Starts and stops the separate-process recordings from the trainer, between two updates."""

    def __init__(self, out):
        self.out, self.notes, self.p = out, [], None
        self.nsys, self.spy = os.environ.get("PROF2_NSYS"), os.environ.get("PROF2_SPY")

    def start(self, name):
        if name in ("warm-up", "plain"):
            return True
        note = {"name": name, "ok": False}
        self.notes.append(note)
        tool, log, t = {"counters": self.nsys, "py-spy": self.spy}[name], self.out / f"{name}.log", time.time()
        try:
            if not tool:
                raise RuntimeError("not on this machine")
            if name == "counters":   # the counters belong to the whole GPU, so nsys only has to run beside the trainer
                self.stopfile, begun = self.out / "counters.stop", self.out / "counters.begun"
                cmd = [*counters_cmd(tool, self.out / "counters.nsys-rep"), sys.executable, __file__, "--idle", begun, self.stopfile]
                ready = begun.exists
            else:
                cmd = pyspy_cmd(tool, os.getpid(), self.out / "pyspy.txt")
                ready = lambda: "Sampling process" in tail(log, 5000)   # noqa: E731
            note["cmd"] = " ".join(map(str, cmd))
            self.p = spawn(cmd, log)
            while not ready():
                if self.p.poll() is not None:
                    raise RuntimeError(f"ended with {self.p.returncode} before recording")
                if time.time() - t > 25:
                    raise RuntimeError("not recording after 25 s")
                time.sleep(0.05)
            note.update(ok=True, start_s=round(time.time() - t, 1))
        except Exception as ex:   # noqa: BLE001 - whatever it is, the training goes on without this tool
            note["why"] = f"{ex}: {tail(log)}"
            if self.p:
                end(self.p)
        return note["ok"]

    def stop(self, name):
        if name in ("warm-up", "plain"):
            return
        note, t = self.notes[-1], time.time()
        if name == "counters":
            self.stopfile.touch()
        elif self.p.poll() is None:
            self.p.send_signal(signal.SIGINT)   # py-spy then writes its file
        try:
            note["exit"] = self.p.wait(45)
        except subprocess.TimeoutExpired:
            note["exit"] = "too long"
        end(self.p)
        made = self.out / {"counters": "counters.nsys-rep", "py-spy": "pyspy.txt"}[name]
        note["stop_s"] = round(time.time() - t, 1)
        if not made.exists() or note["exit"] != 0:
            note.update(ok=False, why=f"exit {note['exit']}, {'a' if made.exists() else 'no'} file: {tail(self.out / f'{name}.log')}")


def idle(begun, stop):
    """The program nsys starts for the counters: waits for the file `stop`, two minutes at most."""
    t = time.time()
    begun.write_text(str(t))
    while not stop.exists() and time.time() - t < 120:
        time.sleep(0.02)


def thread_cpu():
    """CPU seconds so far by thread name (Linux; nothing elsewhere)."""
    tick, d = os.sysconf("SC_CLK_TCK"), {}
    for t in Path("/proc/self/task").glob("*"):
        try:
            s = (t / "stat").read_text()
        except OSError:
            continue
        who, f = s[s.index("(") + 1:s.rindex(")")], s.rsplit(")", 1)[1].split()
        who = "main" if int(t.name) == os.getpid() else who
        d[who] = d.get(who, 0) + (int(f[11]) + int(f[12])) / tick
    return d


def inner(out, plan, argv):
    sys.path.insert(0, "organic")
    name = plan[-1] if plan[-1] == "timeline" else "main"
    (out / f"{name}.alive").touch()
    import train_a4 as T
    import torch
    if sys.platform == "linux":   # py-spy is this process's child: where only a parent may look into a process, allow it
        import ctypes
        ctypes.CDLL(None).prctl(0x59616d61, ctypes.c_ulong(-1), 0, 0, 0)   # PR_SET_PTRACER, any
    cuda, main_id, t0 = torch.cuda.is_available(), threading.get_ident(), time.time()
    tools, plan, now, updates, on = Tools(out), list(plan), [None], [], [False]
    leave = os._exit

    def save():
        (out / f"times_{name}.json").write_text(json.dumps({"t0": t0, "updates": updates, "tools": tools.notes}, indent=1))

    def capture(start):
        on[0] = start
        if cuda:
            (torch.cuda.profiler.start if start else torch.cuda.profiler.stop)()
        (out / f"capture.{'begun' if start else 'ended'}").touch()

    def turn():
        """Between two updates: the last one's games are trained and the next one's are complete."""
        if now[0]:
            u = updates[-1]
            before, after = u["cpu"], thread_cpu()
            u.update(seconds=round(time.time() - u.pop("t"), 3), cpu={k: round(v - before.get(k, 0), 2) for k, v in after.items()})
            save()
            if now[0] == "timeline":
                finish_capture()
            else:
                tools.stop(now[0])
        while plan:
            now[0] = plan.pop(0)
            if now[0] == "timeline" or tools.start(now[0]):
                break
        else:
            save()
            leave(0)   # collector threads may sit inside a Go step
        if now[0] == "timeline":
            capture(True)
        updates.append({"what": now[0], "at": time.time(), "t": time.time(), "cpu": thread_cpu(), "stages": {}, "steps": 0})
        save()

    def finish_capture():
        if on[0]:
            save()
            capture(False)
        time.sleep(20)   # nsys ends this process here
        leave(0)

    marks = cuda and name == "timeline"

    def push(label):   # returns None: torch takes anything else from an optimizer hook as new arguments (Kaggle, 23 Dec)
        if marks:
            torch.cuda.nvtx.range_push(label)

    def pop():
        if marks:
            torch.cuda.nvtx.range_pop()

    def ranged(fn, label, stage=False):
        f = getattr(T, fn)

        def g(*a, **k):
            if threading.get_ident() != main_id:
                return f(*a, **k)
            if fn == "gather_update":
                turn()
            t = time.time()
            push(label)
            try:
                return f(*a, **k)
            finally:
                pop()
                if stage and updates:
                    s = updates[-1]["stages"]
                    s[label] = round(s.get(label, 0) + time.time() - t, 3)
                    updates[-1].setdefault("spans", []).append([label, round(t, 4), round(time.time(), 4)])
        setattr(T, fn, g)

    for fn in ("_part_loss", "_run_parts"):
        ranged(fn, {"_part_loss": "forward", "_run_parts": "forward and backward"}[fn])
    plain = T.update

    def update(*a, **k):   # one range a step, from the end of the last optimizer step to the end of this one
        push("step 1")
        try:
            return plain(*a, **k)
        finally:
            pop()
    T.update = update
    for fn, label in STAGES.items():
        ranged(fn, label, True)
    from torch.optim.optimizer import register_optimizer_step_post_hook, register_optimizer_step_pre_hook
    register_optimizer_step_pre_hook(lambda *_: push("optimizer"))

    def stepped(*_):
        pop()
        pop()
        if updates:
            updates[-1]["steps"] += 1
            if STEPS and now[0] == "timeline" and updates[-1]["steps"] == STEPS:
                finish_capture()
        push(f"step {updates[-1]['steps'] + 1 if updates else 1}")
    register_optimizer_step_post_hook(stepped)
    sys.argv = ["organic/train_a4.py", *argv]
    try:
        T.main()
    finally:
        save()


# ---- the machine

class Bench:
    def __init__(self, out):
        self.out, self.t0, self.note = out, time.time(), {"parts": {}}
        self.tmp = Path(tempfile.mkdtemp(prefix="prof2_206."))

    def left(self):
        return LIMIT_S - KEEP_S - (time.time() - self.t0)

    def run(self, cmd, limit, log, env=None, until=None):
        """Exit code, or why there is none. `until`: called every 0.2 s, a text ends the program."""
        try:
            p = spawn(cmd, log, env)
        except OSError as ex:
            return f"can't start: {ex}"
        t, why = time.time(), None
        limit = min(limit, self.left())
        try:
            while p.poll() is None and not why:
                time.sleep(0.05)
                why = "too long" if time.time() - t > limit else until and until(time.time() - t)
        finally:
            end(p)
            sweep()
        return why or p.returncode

    def part(self, name, f, *a):
        t = time.time()
        try:
            r = f(*a)
        except Exception as ex:   # noqa: BLE001 - every part is optional
            r = f"failed: {type(ex).__name__}: {ex}"
        self.note["parts"][name] = {"result": r, "seconds": round(time.time() - t, 1)}
        print(f"[prof2] {name}: {r} ({time.time() - t:.0f} s)", flush=True)
        self.save()

    def save(self):
        self.note["seconds"] = round(time.time() - self.t0, 1)
        (self.out / "summary.json").write_text(json.dumps(self.note, indent=1, default=str))

    # -- tools

    def look(self):
        """The tools named by the environment or found on the machine, and what this machine allows. Downloads nothing."""
        env, said = self.out / "environment.txt", []
        with open(env, "w") as f:
            for p in ("/etc/os-release", "/proc/sys/kernel/perf_event_paranoid", "/proc/sys/kernel/yama/ptrace_scope", "/proc/version",
                      "/proc/driver/nvidia/params", "/proc/self/status"):
                want = ("",) if "sys/kernel" in p else ("PRETTY", "CapEff", "Seccomp", "RmProfiling", "Linux version")
                f.write(f"{p}:\n" + "".join(f"  {ln}\n" for ln in tail(p, 20000).splitlines() if ln.startswith(want)))
        self.nsys, self.spy = (os.environ.get(k) or shutil.which(n) for k, n in (("PROF2_NSYS", "nsys"), ("PROF2_SPY", "py-spy")))
        if self.nsys:
            v = version(self.nsys)
            said.append("nsys " + ".".join(map(str, v)))
            # what this machine allows, in nsys's own words
            for a in (["status", "--environment"], ["profile", "--gpu-metrics-devices=help"]) if v >= NSYS_MIN else ():
                r = self.run([self.nsys, *a], 15, env)
                with open(env, "a") as f:
                    f.write(f"(nsys {' '.join(a)}: {r})\n")
                if r == "too long":
                    v = (0,)
                    break
            if v < NSYS_MIN:
                said.append("not usable: too old, or no answer")
                self.nsys = None
        else:
            said.append("no nsys")
        said.append("py-spy" if self.spy else "no py-spy")
        return ", ".join(said)

    # -- recordings

    def trainer(self, plan, before=()):
        """The command and environment of a trainer that runs `plan`, one update each."""
        work = self.tmp / plan[-1]
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        start = work / "start.pt"
        shutil.copyfile(self.weights, start)
        cmd, env = command(work, start, len(plan) + 2)
        env["DECK_RESULTS"] = "off"   # these games stay out of the machine's deck record
        env.pop("FAST_GATHER", None)   # today's row copy, whatever the caller's environment says
        import cores
        if cores.active(env):   # what the trainer would set and then start itself again for, which a profiler might not follow
            env = {**env, **cores.plan_env(env, cores.budget(env)[0])}
        env.update({k: v for k, v in (("PROF2_NSYS", self.nsys), ("PROF2_SPY", self.spy)) if v})
        return [*before, sys.executable, __file__, "--inner", self.out, ",".join(plan), *cmd[2:]], env

    def dead(self, name):
        return lambda t: "the trainer had not begun after %d s" % ALIVE_S if t > ALIVE_S and not (self.out / f"{name}.alive").exists() else None

    def timeline(self):
        if not self.nsys:
            return "skipped: no nsys"
        rep, said = self.out / "timeline.nsys-rep", []
        for what in (FULL, BARE):
            if said and self.left() < MAIN_S + 60:
                break
            for f in ("timeline.alive", "capture.begun", "capture.ended"):
                (self.out / f).unlink(missing_ok=True)
            rep.unlink(missing_ok=True)
            (self.out / "timeline.log").unlink(missing_ok=True)
            head = timeline_cmd(self.nsys, rep, what)
            self.note["timeline_cmd"] = " ".join(map(str, head))
            cmd, env = self.trainer(["warm-up", "timeline"], head)
            r = self.run(cmd, TIMELINE_S, self.out / "timeline.log", env, self.dead("timeline"))
            ended = (self.out / "capture.ended").exists() or "Capture range ended" in (self.out / "timeline.log").read_text(errors="replace")
            if rep.exists() and ended:   # nsys kills the trainer as the range ends, often before capture.ended is written; its exit code is 137
                return "recorded" + (f", {rep.stat().st_size / 1e6:.0f} MB" + (" (second try: GPU and our ranges only)" if said else ""))
            said.append(f"{r}: {tail(self.out / 'timeline.log', 400)}")
            if (self.out / "capture.begun").exists() and r == "too long":
                break   # it worked but was slow: no second try
        return "failed: " + " | ".join(said)

    def main(self):
        cmd, env = self.trainer(["warm-up", "plain", "counters", "py-spy"])
        r = self.run(cmd, MAIN_S, self.out / "main.log", env, self.dead("main"))
        return "recorded" if r == 0 else f"{r}: {tail(self.out / 'main.log', 400)}"

    # -- numbers

    def export(self, name):
        rep, db = self.out / f"{name}.nsys-rep", self.tmp / f"{name}.sqlite"
        if not rep.exists():
            raise RuntimeError("no recording")
        r = self.run([self.nsys, "export", "--type=sqlite", "--force-overwrite=true", f"--output={db}", rep], 120, self.out / "export.log")
        if r != 0 or not db.exists():
            raise RuntimeError(f"nsys export: {r}: {tail(self.out / 'export.log')}")
        return db

    def numbers(self):
        self.note["times"] = {}
        for f in self.out.glob("times_*.json"):
            d = json.loads(f.read_text())
            self.note["times"][f.stem[6:]] = [{k: u.get(k) for k in ("what", "seconds", "stages", "steps", "cpu")} for u in d["updates"]]
            self.note.setdefault("tools", []).extend(d["tools"])
        if (self.out / "pyspy.txt").exists():
            u = next((u for u in self.note["times"].get("main", []) if u["what"] == "py-spy"), {})
            self.note["pyspy"] = spy_numbers((self.out / "pyspy.txt").read_text(errors="replace"), u.get("seconds"))
        return "ok"

    def timeline_numbers(self):
        self.db = self.export("timeline")
        self.note["timeline"] = gpu_numbers(self.db)
        return "ok"

    def counter_numbers(self):
        spans = next(u["spans"] for u in json.loads((self.out / "times_main.json").read_text())["updates"] if u["what"] == "counters")
        self.note["counters"] = counter_numbers(self.export("counters"), spans, float((self.out / "counters.begun").read_text()))
        return "ok"

    def stats(self):
        """nsys's own tables, from the same export."""
        done = []
        for r in ("cuda_kern_exec_sum", "cuda_api_sum", "nvtx_sum"):
            if self.left() < 10:
                break
            done.append(f"{r} {self.run([self.nsys, 'stats', '--report', r, '--format', 'csv', '--output', self.out / 'stats', self.db], 40, self.out / 'export.log')}")
        return ", ".join(done)

    def everything(self):
        self.weights = Path(os.environ["PROF_INIT"])
        self.part("tools", self.look)
        self.part("timeline", self.timeline)
        self.part("main", self.main)
        if os.environ.get("PROF2_READ") != "later":
            self.read()

    def read(self):
        for k in ("tools", "timeline", "counters", "pyspy"):
            self.note.pop(k, None)
        self.part("numbers", self.numbers)
        self.part("counter numbers", self.counter_numbers)
        self.part("timeline numbers", self.timeline_numbers)
        if "timeline" in self.note:
            self.part("nsys tables", self.stats)


# ---- getting the tools

def version(nsys):
    try:   # NVIDIA Nsight Systems version 2026.6.1.251-...
        t = subprocess.run([str(nsys), "--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout
        return tuple(int(x) for x in t.rsplit("version", 1)[1].split("-")[0].strip().split(".")[:3])
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError):
        return (0,)


def download(url, sha, to):
    import hashlib
    import urllib.request
    t, h, name = time.time(), hashlib.sha256(), url.rsplit("/", 1)[1]
    with urllib.request.urlopen(url, timeout=30) as r, open(to, "wb") as f:
        while b := r.read(1 << 20):
            h.update(b)
            f.write(b)
            if time.time() - t > 300:
                raise TimeoutError(f"{name}: not here after 300 s")
    if h.hexdigest() != sha:
        to.unlink()
        raise ValueError(f"{name}: not the file that was agreed on (SHA-256 {h.hexdigest()})")


def fetch(d):
    """Both tools into d, unpacked and tried once. 0 if both work."""
    import zipfile
    d.mkdir(parents=True, exist_ok=True)
    (d / "tools.json").unlink(missing_ok=True)
    got, t = {}, time.time()

    def nsys():
        download(*NSYS, d / "nsys.deb")
        shutil.rmtree(d / "nsys", ignore_errors=True)
        r = subprocess.run(["dpkg-deb", "-x", str(d / "nsys.deb"), str(d / "nsys")], capture_output=True, text=True, timeout=300)   # unpacks; runs none of the package's scripts
        (d / "nsys.deb").unlink()
        x = [p for p in (d / "nsys").rglob("nsys") if p.is_file() and p.parent.name.startswith("target-linux")]
        if r.returncode or not x or version(x[0]) < NSYS_MIN:
            raise RuntimeError(f"unpacked with {r.returncode}, {len(x)} programs, version {version(x[0]) if x else None}: {r.stderr[-300:]}")
        return x[0], ".".join(map(str, version(x[0])))

    def spy():
        download(*PYSPY, d / "spy.whl")
        with zipfile.ZipFile(d / "spy.whl") as z:
            (d / "py-spy").write_bytes(z.read(next(n for n in z.namelist() if n.endswith("/scripts/py-spy"))))
        (d / "spy.whl").unlink()
        (d / "py-spy").chmod(0o755)
        r = subprocess.run([str(d / "py-spy"), "--version"], capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise RuntimeError(f"py-spy --version: {r.returncode}: {r.stderr[-300:]}")
        return d / "py-spy", r.stdout.strip()
    for name, f in (("nsys", nsys), ("py-spy", spy)):
        try:
            path, v = f()
            got[name] = str(path)
            print(f"[prof2] {name}: {v}, {path} ({time.time() - t:.0f} s)", flush=True)
        except Exception as ex:   # noqa: BLE001 - the other one is still worth having
            print(f"[prof2] {name}: {type(ex).__name__}: {ex}", flush=True)
    (d / "tools.json").write_text(json.dumps(got, indent=1))
    return 0 if len(got) == 2 else 1


# ---- reading the recordings

def union(s, e):
    """Overlapping intervals merged: sorted starts and ends."""
    import numpy as np
    if not len(s):
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    o = np.argsort(s, kind="stable")
    s, top = s[o], np.maximum.accumulate(e[o])
    new = np.r_[True, s[1:] > top[:-1]]
    return s[new], top[np.r_[np.flatnonzero(new)[1:] - 1, len(s) - 1]]


def covered(u, a, b):
    """How much of each interval [a, b] the merged intervals u cover."""
    import numpy as np
    us, ue = u
    if not len(us):
        return np.zeros(len(a), np.int64)
    before = np.r_[0, np.cumsum(ue - us)]

    def upto(t):
        i = np.searchsorted(us, t, "right")
        return before[i] - np.where(i > 0, np.maximum(ue[np.maximum(i - 1, 0)] - t, 0), 0)
    return upto(np.asarray(b)) - upto(np.asarray(a))


def gpu_numbers(db):
    """What the GPU did during each of our stages, and what the CPU was doing while it stood still."""
    import numpy as np
    c = sqlite3.connect(db)
    tables = {n: c.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    res = {"rows": {k: v for k, v in tables.items() if v and not k.startswith(("ENUM_", "META_", "TARGET_INFO"))}}

    def rows(sql, n):
        return np.array(c.execute(sql).fetchall(), np.int64).reshape(-1, n).T

    text = "COALESCE(e.text, (SELECT value FROM StringIds WHERE id = e.textId))"
    ours = c.execute(f"SELECT {text}, e.start, e.end, e.globalTid FROM NVTX_EVENTS e WHERE e.eventType = 59 AND e.end IS NOT NULL").fetchall()
    stage = {k: [x[1:] for x in ours if x[0] == k] for k in STAGES.values()}
    steps = np.array(sorted((x[1], x[2]) for x in ours if x[0] and x[0].startswith("step ")), np.int64).reshape(-1, 2)
    if not stage["learn"]:   # the recording stopped inside the learning (PROF2_STEPS): take the finished steps
        if not len(steps):
            raise RuntimeError(f"none of our ranges in the recording: {res['rows']}")
        stage["learn"] = [(int(steps[0, 0]), int(steps[-1, 1]), next(x[3] for x in ours if x[0].startswith("step ")))]
    main = stage["learn"][0][2]
    ops = [t for t in ("CUPTI_ACTIVITY_KIND_KERNEL", "CUPTI_ACTIVITY_KIND_MEMCPY", "CUPTI_ACTIVITY_KIND_MEMSET") if tables.get(t)]
    if not ops:
        raise RuntimeError(f"no GPU operation in the recording: {res['rows']}")
    k = rows(" UNION ALL ".join(f"SELECT start, end, correlationId, {int(t.endswith('KERNEL'))} FROM {t}" for t in ops) + " ORDER BY 1", 4)
    kern = k[3] == 1   # the others are copies and fills
    busy, any_ = union(k[0][kern], k[1][kern]), union(k[0], k[1])
    # each GPU operation's start call: the thread that made it and when
    r = rows("SELECT start, end, correlationId, globalTid FROM CUPTI_ACTIVITY_KIND_RUNTIME WHERE correlationId IN "
             f"({' UNION ALL '.join(f'SELECT correlationId FROM {t}' for t in ops)}) ORDER BY correlationId, start", 4)
    first = np.r_[True, r[2][1:] != r[2][:-1]] if r.shape[1] else np.zeros(0, bool)
    r = r[:, first]
    at = np.minimum(np.searchsorted(r[2], k[2]), max(r.shape[1] - 1, 0))
    known = r[2][at] == k[2] if r.shape[1] else np.zeros(k.shape[1], bool)
    call0, call1, tid = (np.where(known, r[i][at], -1) if r.shape[1] else np.full(k.shape[1], -1) for i in (0, 1, 3))
    # the GIL: nsys keeps its events as NVTX ranges in a domain of their own (its name isn't in the guide: found by search)
    gil = [x for x in c.execute(f"SELECT {text}, e.start, e.end, e.globalTid FROM NVTX_EVENTS e WHERE e.end IS NOT NULL AND e.eventType IN (59, 60) AND "
                                f"(e.domainId IN (SELECT domainId FROM NVTX_EVENTS WHERE eventType = 75 AND text LIKE '%GIL%') OR {text} LIKE '%GIL%')")]
    res["domains"] = [x[0] for x in c.execute("SELECT DISTINCT text FROM NVTX_EVENTS WHERE eventType = 75").fetchall()]
    res["gil_events"] = {t: sum(1 for x in gil if x[0] == t) for t in list(dict.fromkeys(x[0] for x in gil))[:20]}

    def gil_union(word, t):
        a = np.array([(s, e) for n, s, e, g in gil if n and word in n.lower() and g == t], np.int64).reshape(-1, 2).T
        return union(a[0], a[1])
    waits = gil_union("wait", main)
    # when a thread was off the CPU
    off = {}
    if tables.get("SCHED_EVENTS"):
        for t in {main, *np.unique(tid[tid >= 0]).tolist()}:
            s = rows(f"SELECT start, isSchedIn FROM SCHED_EVENTS WHERE globalTid = {int(t)} ORDER BY start", 2)
            i = np.flatnonzero(s[1][:-1] == 0)
            off[t] = (s[0][i], s[0][i + 1]) if len(i) else (np.zeros(0, np.int64),) * 2
    ms = lambda x: round(float(np.sum(x)) / 1e6, 1)   # noqa: E731

    def window(a, b):
        in_ = kern & (k[0] >= a) & (k[0] < b)
        w = {"seconds": round((b - a) / 1e9, 3), "kernels": int(in_.sum()), "kernels_busy_ms": ms(covered(busy, [a], [b])), "gpu_busy_ms": ms(covered(any_, [a], [b]))}
        w["kernels_busy_share"], w["gpu_busy_share"] = (round(1e6 * w[x] / (b - a), 3) for x in ("kernels_busy_ms", "gpu_busy_ms"))
        if not in_.any():
            return w
        # gaps between GPU operations, cut to this window
        s, e = (np.clip(x, a, b) for x in (np.r_[a, any_[1]], np.r_[any_[0], b]))
        keep = e > s
        s, e = s[keep], e[keep]
        w["gaps"] = {n: [int(((e - s) >= lo).sum() - ((e - s) >= hi).sum()), ms((e - s)[((e - s) >= lo) & ((e - s) < hi)])]
                     for n, lo, hi in (("under 5 us", 0, 5e3), ("5 to 20 us", 5e3, 2e4), ("20 to 100 us", 2e4, 1e5), ("0.1 to 1 ms", 1e5, 1e6), ("over 1 ms", 1e6, 1e18))}
        # a gap ends with an operation; until its start call began, nothing had been asked of the GPU
        nxt = np.searchsorted(k[0], e)
        last, nxt = nxt == k.shape[1], np.minimum(nxt, k.shape[1] - 1)
        asked = np.where(last, e, np.where(call0[nxt] >= 0, np.clip(call0[nxt], s, e), s))
        g = {"idle_ms": ms(e - s), "nothing_asked_for_ms": ms(asked - s), "asked_for_but_not_started_ms": ms(e - asked),
             "nothing_asked_while_main_waits_for_gil_ms": ms(covered(waits, s, asked)) if gil else None}
        if off:
            who = tid[nxt]
            g["nothing_asked_while_the_starting_thread_is_off_the_cpu_ms"] = ms([covered(off[t], s[who == t], asked[who == t]).sum() for t in off])
        w["while_the_gpu_is_idle"] = g
        ok = in_ & known
        lat, queue = (k[0] - call0)[ok] / 1e3, (k[0] - call1)[ok] / 1e3
        w["start_call_to_kernel_us"] = dict(zip(("p10", "median", "p90"), np.round(np.percentile(lat, [10, 50, 90]), 1).tolist())) if ok.any() else None
        w["kernels_that_queued_share"] = round(float((queue > 0).mean()), 3) if ok.any() else None
        w["start_call_us"] = round(float((call1 - call0)[ok].mean() / 1e3), 2) if ok.any() else None
        w["kernel_us"] = dict(zip(("p10", "median", "p90"), np.round(np.percentile((k[1] - k[0])[in_] / 1e3, [10, 50, 90]), 1).tolist()))
        names = dict(c.execute("SELECT t.globalTid, s.value FROM ThreadNames t JOIN StringIds s ON s.id = t.nameId").fetchall()) if tables.get("ThreadNames") else {}
        w["started_by"] = {("main" if t == main else f"{names.get(t, '?')}:{t % 0x1000000}"): int(((tid == t) & ok).sum()) for t in np.unique(tid[ok]).tolist()}
        w["main_waits_for_gil_ms"] = ms(covered(waits, [a], [b])) if gil else None
        if len(off.get(main, ((),))[0]):
            w["main_off_the_cpu_ms"] = ms(covered(off[main], [a], [b]))
        return w
    res["stages"] = {n: window(min(x[0] for x in v), max(x[1] for x in v)) for n, v in stage.items() if v}
    res["update"] = window(min(x[0] for v in stage.values() for x in v), max(x[1] for v in stage.values() for x in v))
    if len(steps):
        res["steps"] = {"n": len(steps), "median_ms": round(float(np.median(steps[:, 1] - steps[:, 0])) / 1e6, 1)}
    c.close()
    return res


def counter_numbers(db, spans, begun):
    """Mean of every hardware counter over the recording and over the learning. `begun`: when the recording's own program started."""
    c = sqlite3.connect(db)
    has = {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "GPU_METRICS" not in has:
        raise RuntimeError(f"no counters in the recording: {sorted(has)[:40]}")
    zero, exact = begun * 1e9, False   # the recording starts a moment before its program
    if "TARGET_INFO_SESSION_START_TIME" in has:
        row = c.execute("SELECT utcEpochNs FROM TARGET_INFO_SESSION_START_TIME").fetchone()
        if row:
            zero, exact = row[0], True
    a, b = next((x[1] * 1e9 - zero, x[2] * 1e9 - zero) for x in spans if x[0] == "learn")
    q = ("SELECT i.metricName, AVG(m.value), AVG(CASE WHEN m.timestamp BETWEEN ? AND ? THEN m.value END), COUNT(*) FROM GPU_METRICS m "
         "JOIN (SELECT DISTINCT typeId, metricId, metricName FROM TARGET_INFO_GPU_METRICS) i ON i.metricId = m.metricId AND i.typeId = m.typeId GROUP BY i.metricName")
    r = {n: {"update": round(x, 2), "learn": None if y is None else round(y, 2)} for n, x, y, _ in c.execute(q, (a, b))}
    c.close()
    return {"clock": "the recording's own" if exact else "the program's start, up to a second off", "mean": r}


def spy_numbers(txt, seconds):
    """py-spy's raw format: 'thread;frame;...;frame count' a line. With --gil a sample exists only while some thread holds the lock."""
    who, leaf, n = {}, {}, 0
    for ln in txt.splitlines():
        stack, _, k = ln.rpartition(" ")
        if not k.isdigit():
            continue
        fr, k = stack.split(";"), int(k)
        n += k
        who[fr[0]] = who.get(fr[0], 0) + k
        leaf[(fr[0], fr[-1])] = leaf.get((fr[0], fr[-1]), 0) + k
    of = SPY_HZ * seconds if seconds else None
    share = lambda k: round(k / of, 3) if of else None   # noqa: E731
    return {"samples": n, "gil_held_share_of_time": share(n), "by_thread": {t: share(k) or k for t, k in sorted(who.items(), key=lambda x: -x[1])[:12]},
            "top": [[t, f, k] for (t, f), k in sorted(leaf.items(), key=lambda x: -x[1])[:25]]}


def report(n):
    """summary.txt: the numbers that answer the question, in words."""
    ln = [f"Exp 206, second profile: {n.get('seconds')} s in all"]
    ln += [f"  {k}: {v['result']} ({v['seconds']} s)" for k, v in n["parts"].items()]
    ln += [f"  {t['name']}: {'recorded' if t['ok'] else 'NOT recorded: ' + t.get('why', '')}" for t in n.get("tools", [])]
    ln += ["", "Seconds an update (learn includes upload)", f"  {'':10}{'all':>8}" + "".join(f"{s:>9}" for s in STAGES.values())]
    for u in (u for us in n.get("times", {}).values() for u in us if u["seconds"]):
        ln.append(f"  {u['what']:10}{u['seconds']:8.1f}" + "".join(f"{u['stages'].get(s, 0):9.2f}" for s in STAGES.values()))
    t = n.get("timeline")
    if t:
        ln += ["", "Timeline: the GPU in each stage"]
        for s, w in {**t["stages"], "all": t["update"]}.items():
            ln.append(f"  {s:8} {w['seconds']:7.2f} s, {w['kernels']:7,} kernels, GPU busy {w['gpu_busy_share']:.0%} (kernels alone {w['kernels_busy_share']:.0%})")
        w = t["stages"]["learn"]
        g = w.get("while_the_gpu_is_idle")
        if g:
            ln += [f"Learning: GPU idle {g['idle_ms']:,} ms", f"  nothing had been asked of it (the CPU was behind): {g['nothing_asked_for_ms']:,} ms",
                   f"    of that, main thread waiting for the GIL: {g['nothing_asked_while_main_waits_for_gil_ms']} ms",
                   f"    of that, the thread that starts the next operation not on a CPU: {g.get('nothing_asked_while_the_starting_thread_is_off_the_cpu_ms')} ms",
                   f"  asked for but not started yet: {g['asked_for_but_not_started_ms']:,} ms",
                   f"  kernels that had to queue: {w['kernels_that_queued_share']}, start call to kernel {w['start_call_to_kernel_us']} us, kernel {w['kernel_us']} us",
                   f"  gaps [number, ms]: {w['gaps']}", f"  started by: {w['started_by']}",
                   f"  main thread waits for the GIL {w['main_waits_for_gil_ms']} ms (GIL events: {t['gil_events']}; None: no such events found, look in the .nsys-rep)"]
    if n.get("counters"):
        ln += ["", f"Hardware counters, mean over the learning and the whole update ({n['counters']['clock']} clock)"]
        ln += [f"  {k}: {v['learn']} / {v['update']}" for k, v in n["counters"]["mean"].items()]
    if n.get("pyspy"):
        p = n["pyspy"]
        ln += ["", f"py-spy: some Python thread holds the GIL {p['gil_held_share_of_time']} of the time ({p['samples']} samples); by thread: {p['by_thread']}"]
        ln += [f"  {k:6} {t} | {f}" for t, f, k in p["top"][:12]]
    return "\n".join(ln) + "\n"


def outer(out, read=False):
    if any((p / "progress.json").exists() for p in (out, *out.parents)):
        sys.exit(f"{out} is in a run's folder")
    if read:
        b = Bench(out)
        b.note = json.loads((out / "summary.json").read_text())
        b.nsys = os.environ.get("PROF2_NSYS") or shutil.which("nsys")
    else:
        if not Path(os.environ.get("PROF_INIT", "")).is_file():
            sys.exit("PROF_INIT has to name the weights")
        if out.exists() and any(out.iterdir()) and not (out / "begun.json").exists():
            sys.exit(f"{out} holds something else")
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        (out / "begun.json").write_text(json.dumps({"at": time.time()}))
        b = Bench(out)
    sys.path.insert(0, str(Path("organic").resolve()))

    def stop(n, _):
        raise SystemExit(f"stopped after {time.time() - b.t0:.0f} s by {signal.Signals(n).name}")
    for s in (signal.SIGALRM, signal.SIGTERM, signal.SIGINT):
        signal.signal(s, stop)
    signal.alarm(max(1, LIMIT_S - KEEP_S + 3))
    try:
        b.read() if read else b.everything()
    except SystemExit as ex:
        b.note["stopped"] = str(ex)
        print(f"[prof2] {ex}", flush=True)
    finally:
        signal.alarm(0)
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, signal.SIG_IGN)
        b.note["left_behind"] = sweep()
        shutil.rmtree(b.tmp, ignore_errors=True)
        for p in [*out.glob("*.alive"), *out.glob("capture.*"), *out.glob("counters.stop")]:
            p.unlink()
        b.save()
        try:
            (out / "summary.txt").write_text(report(b.note))
        except Exception as ex:   # noqa: BLE001 - the numbers are in summary.json
            (out / "summary.txt").write_text(f"could not be written: {ex!r}\n")
        print(f"[prof2] {b.note['seconds']} s, {out}/summary.txt", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--inner":
        inner(Path(sys.argv[2]), sys.argv[3].split(","), sys.argv[4:])
    elif sys.argv[1] == "--idle":
        idle(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1] == "--sweep":
        print("[prof2] ended", sweep(), "left-over processes")
        for d in Path(tempfile.gettempdir()).glob("prof2_206.*"):
            shutil.rmtree(d, ignore_errors=True)
    elif sys.argv[1] == "--fetch":
        sys.exit(fetch(Path(sys.argv[2]).resolve()))
    elif sys.argv[1] == "--read":
        outer(Path(sys.argv[2]).resolve(), read=True)
    else:
        outer(Path(sys.argv[1]).resolve())

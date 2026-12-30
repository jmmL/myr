"""Exp 206: new trainer code (and a profile) on the live Colab machine, without closing it.

  python organic/cloud/swap_206.py send [--no-profile]   # on the Mac, beside the running controller colab_206.py
  python DIR/swap_206.py run                             # on the machine, started by `send`; DIR = .../x206/swap

On the machine, while training goes on: checks, and the profiler's download (prof2_206.py --fetch). Then the gap:
  1. The watcher (watch_206.py) is frozen, so it can't take the stop for a crash. The trainer finishes its update, saves
     weights and optimizer, and exits. The watcher ends, its own code records the save, and a copy goes to DIR/saved.
  2. prof2_206.py profiles a copy of the weights, in DIR, within a time limit.
  3. The new files go in, the watcher and trainer start again, and must train UPDATES updates at FLOOR games an hour.
Two processes: `work` does this, `run` only waits for it. When work fails, or DEADLINE_S after the stop, run ends everything,
puts the old files and the saved point back and starts those. If that doesn't train either, it reports "stopped", which makes
the controller copy the files and close the machine for good; without the Mac it closes the machine itself CLOSE_S later.
All the while x206/pid names a live process and state.json says "training", so the controller sees an ordinary run; its unit
limit and the machine's own guard (no contact for 30 minutes) don't depend on the watcher and stay in force.
Result: run/profile/swap.json (copied to the Mac with the run's files) and DIR/swap.log; profile: /content/x206_prof2.tar.gz."""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

LIMITS = dict(deadline_s=900, stop_s=150, fetch_s=600, prof_s=480, grace_s=20, start_s=270, back_s=270, close_s=300, margin_s=30, updates=5, back_updates=2,
              floor=235_000, poll_s=0.5)
OVER = ("done", "stopped", "too slow", "failed")
DIR = Path(__file__).resolve().parent
TOP = DIR.parent
WORK = TOP / "mtg-rl"
RUN = WORK / "organic/runs/206-long-horizon/run"


def write(path, obj):
    tmp = path.with_name(path.name + ".partial")
    tmp.write_text(obj if isinstance(obj, str) else json.dumps(obj, indent=1))
    tmp.replace(path)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def procs():
    """{pid: (parent, state letter, command line)}"""
    out = {}
    if Path("/proc/self/stat").exists():
        for p in Path("/proc").glob("[0-9]*"):
            try:
                s = (p / "stat").read_text().rsplit(")", 1)[1].split()
                out[int(p.name)] = (int(s[1]), s[0], (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
            except (OSError, IndexError):
                pass
    else:   # the test on a Mac
        for ln in subprocess.run(["ps", "-axo", "pid=,ppid=,stat=,command="], capture_output=True, text=True).stdout.splitlines():
            a = ln.split(None, 3)
            out[int(a[0])] = (int(a[1]), a[2][0], a[3] if len(a) > 3 else "")
    return out


def trainers():
    """Live trainers of this run, never another's."""
    return [k for k, (_, st, cmd) in procs().items() if st != "Z" and f"--run {RUN}/seg" in cmd]


def kill(pid, sig=signal.SIGKILL):
    try:
        os.killpg(pid, sig)   # watcher and trainers lead their own groups
    except OSError:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def environ(pid):
    p = Path(f"/proc/{pid}/environ")
    if p.exists():
        return dict(x.split("=", 1) for x in p.read_bytes().decode().split("\0") if "=" in x)
    return json.loads((TOP / "environ.json").read_text())   # the test on a Mac


class Swap:
    def __init__(self):
        self.plan = json.loads((DIR / "plan.json").read_text())
        self.lim = {**LIMITS, **self.plan.get("limits", {})}
        self.f = DIR / "swap.json"
        self.r = json.loads(self.f.read_text()) if self.f.exists() else {"phase": "checking", "t": {}}

    def note(self, phase=None, **kw):
        if phase:
            self.r["phase"] = phase
            self.r["t"][phase] = round(time.time(), 1)
        self.r.update(kw)
        write(self.f, self.r)
        (RUN / "profile").mkdir(exist_ok=True)
        write(RUN / "profile/swap.json", self.r)
        print(time.strftime("%H:%M:%SZ", time.gmtime()), phase or "", kw, flush=True)

    # before the gap: training goes on, and a failure changes nothing
    def check(self):
        sup = int((TOP / "pid").read_text())
        st = json.loads((RUN / "state.json").read_text())
        assert st["phase"] == "training" and not st.get("restarts"), f"the run isn't training undisturbed: {st['phase']}, {st.get('restarts')}"
        pr = json.loads((RUN / "progress.json").read_text())
        assert "gate" in pr or pr["games"] < 1_900_000, "the 2-million match is close"
        kids = [k for k in trainers() if procs()[k][0] == sup]
        assert len(kids) == 1 and "watch_206.py" in procs()[sup][2], f"watcher {sup}, its trainers {kids}"
        for f, h in self.plan["files"].items():
            assert sha(WORK / f) == h["old"], f"{f} on this machine isn't the file it should be"
            assert sha(DIR / "new" / f) == h["new"], f"{f} arrived damaged"
            compile((DIR / "new" / f).read_text(), f, "exec")
        env = environ(sup)
        write(DIR / "env.json", {**env, "PWD": str(WORK)})
        hours = float(re.search(r"--hours[ ,]+([\d.]+)", env["VM_ARGS"])[1])
        if self.plan["profile"]:
            nice = [] if sys.platform == "darwin" else ["nice", "-n", "19"]
            subprocess.run([*nice, sys.executable, str(DIR / "prof2_206.py"), "--fetch", str(DIR / "tools")], cwd=DIR, env=env, check=True,
                           timeout=self.lim["fetch_s"])
        for f in self.plan["files"]:
            (DIR / "old" / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(WORK / f, DIR / "old" / f)
        return sup, kids[0], st["started"] + 3600 * hours

    def start(self, which, **env):
        """The watcher again, as it was started the first time, with what is left of its hours."""
        for f in self.plan["files"]:
            tmp = (WORK / f).with_suffix(".partial")
            shutil.copyfile(DIR / which / f, tmp)
            tmp.replace(WORK / f)
        e = json.loads((DIR / "env.json").read_text())
        e.pop("FAST_GATHER", None)
        left = max(0.1, (self.r["ends"] - time.time()) / 3600)
        e.update(env, VM_ARGS=re.sub(r"(--hours[ ,]+)[\d.]+", lambda m: f"{m[1]}{left:.2f}", e["VM_ARGS"]))
        with open(RUN / "supervisor.log", "a") as log:
            p = subprocess.Popen(["bash", "organic/run_206.sh", "vm"], cwd=WORK, env=e, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.note(watchers=self.r.get("watchers", []) + [p.pid])
        return p

    def trains(self, p, seg, updates, limit, floor=0, option=None):
        """Waits until segment seg has trained `updates` updates; raises when the watcher or its trainer had to begin again."""
        end, log, t0 = time.time() + limit, RUN / f"seg{seg:02d}/log.jsonl", time.time()
        while True:
            time.sleep(self.lim["poll_s"])
            st = json.loads((RUN / "state.json").read_text())
            again = st.get("restarts") if st["updated"] > t0 else None
            if p.poll() is not None or again or st["phase"] in OVER or st.get("segment", 0) > seg:
                raise RuntimeError(f"it stopped: watcher exit {p.poll()}, {st['phase']}, {again}, "
                                   f"trainer said: {(RUN / 'trainer.log').read_text()[-500:]}")
            rows = []
            for x in log.read_text().splitlines() if log.exists() else ():
                if x.startswith('{"update"') and x.endswith("}"):
                    rows.append(json.loads(x))
            if len(rows) >= updates:
                break
            if time.time() > end:
                raise RuntimeError(f"{len(rows)} of {updates} updates in {limit} s")
        if option:
            has = json.loads((RUN / f"seg{seg:02d}/config.json").read_text())
            has = has.get("args", has)
            assert has.get(option[0]) == option[1], f"{option} isn't on"
        a, b = rows[min(1, updates - 2)], rows[-1]
        rate = (b["games"] - a["games"]) / max(1e-9, b["wall_h"] - a["wall_h"])
        if rate < floor:
            raise RuntimeError(f"{rate:,.0f} games an hour, under {floor:,}")
        return {"rate": round(rate), "updates": [{k: r.get(k) for k in ("games", "wait_s", "train_s", "gather_s", "rows", "kl", "entropy", "v_loss")} for r in rows]}

    def record(self):
        """What the watcher does when a trainer ends, with its own code: the newest weights into latest.pt and progress.json."""
        sys.path.insert(0, str(WORK / "organic"))
        import watch_206
        st = json.loads((RUN / "state.json").read_text())
        before, seg = st["games"] - st["segment_games"], RUN / f"seg{st['segment']:02d}"
        w = watch_206.Run(argparse.Namespace(out=str(RUN), init="", hours=1, goal=st["goal"]))
        logged = [r["games"] for r in w.rows(seg)]
        assert w.pr["games"] - before in logged, f"progress {w.pr['games']} doesn't fit the log"
        w.child = argparse.Namespace(poll=lambda: 0)
        w.newest(seg, before)
        return w.pr, before + logged[-1], (seg / "final.pt").exists()

    def work(self):
        lim, r = self.lim, self.r
        sup, tr, dead = r["old_watcher"], r["old_trainer"], r["t"]["stopping"] + self.lim["deadline_s"]
        os.kill(sup, signal.SIGSTOP)
        time.sleep(0.2)
        st = json.loads((RUN / "state.json").read_text())
        (RUN / f"seg{st['segment']:02d}/STOP").touch()
        end = time.time() + lim["stop_s"]
        while tr in trainers() and time.time() < end:
            time.sleep(0.1)
        clean = tr not in trainers()
        kill(tr)
        kill(sup)
        time.sleep(0.3)
        pr, logged, final = self.record()
        (DIR / "saved").mkdir()
        for f in ("latest.pt", "progress.json"):   # progress last: saved/progress.json means the copy is whole
            shutil.copyfile(RUN / f, DIR / "saved" / f)
        self.note("saved", clean=clean and final, games=pr["games"], logged_games=logged, weights=sha(RUN / "latest.pt"), seg=pr["seg"])
        if self.plan["profile"]:
            self.profile(min(lim["prof_s"], dead - time.time() - lim["start_s"] - lim["margin_s"] - lim["grace_s"]), lim["grace_s"])
        self.note("starting")
        p = self.start("new", **self.plan["env"])
        got = self.trains(p, pr["seg"], lim["updates"], lim["start_s"], lim["floor"], self.plan.get("option"))
        write(TOP / "pid", str(p.pid))
        self.note("done", new=got)

    def profile(self, limit, grace):
        """On a copy, in DIR. Whatever goes wrong here, the run goes on. grace: seconds the profiler gets to end by itself."""
        self.note("profiling", profile_limit_s=round(limit))
        out = DIR / "prof"
        out.mkdir()
        shutil.copyfile(DIR / "saved/latest.pt", DIR / "prof_init.pt")
        e = {**json.loads((DIR / "env.json").read_text()), **self.tools(), "PROF2_READ": "later",
             "PROF_INIT": str(DIR / "prof_init.pt"), "PROF2_LIMIT": str(int(limit)), "ORGANIC_GONET": "vec"}
        cmd, said = [sys.executable, str(DIR / "prof2_206.py")], None
        with open(DIR / "prof.log", "w") as log:
            p = subprocess.Popen([*cmd, str(out)], cwd=WORK, env=e, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            self.note(profiler=p.pid)
            try:
                said = p.wait(limit + grace)
            except subprocess.TimeoutExpired:
                said = "cut off"
            kill(p.pid)
            try:
                subprocess.run([*cmd, "--sweep"], cwd=DIR, env=e, stdout=log, stderr=subprocess.STDOUT, timeout=20)
            except subprocess.TimeoutExpired:
                said = f"{said}, sweep too"
        self.note(profile_exit=said)

    @staticmethod
    def tools():
        t = json.loads((DIR / "tools/tools.json").read_text())
        return {"PROF2_NSYS": t["nsys"], "PROF2_SPY": t["py-spy"]}

    def back(self, why):
        """The old code from the saved point."""
        self.note("going back", went_wrong=str(why)[-900:])
        for k in [self.r["old_watcher"], *self.r.get("watchers", []), *filter(None, [self.r.get("profiler")]), *trainers()]:
            kill(k)
        time.sleep(0.5)
        for k in trainers():   # one that began in between
            kill(k)
        if self.r.get("profiler"):
            subprocess.run([sys.executable, str(DIR / "prof2_206.py"), "--sweep"], cwd=DIR, timeout=30)
        used = [int(p.name[3:]) for p in RUN.glob("seg*")]
        src = DIR / "saved" if (DIR / "saved/progress.json").exists() else RUN
        pr = json.loads((src / "progress.json").read_text())
        if src != RUN:
            shutil.copyfile(src / "latest.pt", RUN / "latest.partial")
            (RUN / "latest.partial").replace(RUN / "latest.pt")
            (RUN / "latest.orgw").unlink(missing_ok=True)
        pr["seg"] = max(used) + 1
        write(RUN / "progress.json", pr)
        st = json.loads((RUN / "state.json").read_text())
        write(RUN / "state.json", {**st, "phase": "training", "games": pr["games"], "restarts": []})
        p = self.start("old")
        got = self.trains(p, pr["seg"], self.lim["back_updates"], self.lim["back_s"])
        write(TOP / "pid", str(p.pid))
        self.note("back on the old code", old=got, games_after=pr["games"])

    def give_up(self, why):
        self.note("closing", closing_because=str(why)[-900:])
        for k in [*self.r.get("watchers", []), *trainers()]:
            kill(k)
        st = json.loads((RUN / "state.json").read_text())
        write(RUN / "state.json", {**st, "phase": "stopped", "why": f"code change failed, and the old code didn't start again: {str(why)[-300:]}"})
        time.sleep(self.lim["close_s"])   # the controller copies the files and closes the machine within a minute or two
        reached = time.time()
        while time.time() - reached < 86400:   # as colab_206_remote.py's GUARD: only a day without any answer ends it
            try:
                q = urllib.request.Request("http://" + os.environ["TBE_RUNTIME_ADDR"] + "/unassign", data=b"", method="POST")
                print("closing this machine:", urllib.request.urlopen(q, timeout=30).status, flush=True)
                reached = time.time()
            except Exception as ex:
                print("closing failed:", ex, flush=True)
                if hasattr(ex, "code"):
                    reached = time.time()
            time.sleep(30)

    def run(self):
        try:
            self.note("checking")
            sup, tr, ends = self.check()
        except BaseException as ex:
            self.note("not started", went_wrong=repr(ex)[-900:])
            return 1
        write(TOP / "pid", str(os.getpid()))   # from here the controller watches this process
        self.note("stopping", old_watcher=sup, old_trainer=tr, ends=ends)
        try:
            w = subprocess.Popen([sys.executable, str(DIR / "swap_206.py"), "work"], start_new_session=True)
            try:
                code = w.wait(self.lim["deadline_s"])
            except subprocess.TimeoutExpired:
                code = f"not finished {self.lim['deadline_s']} s after the stop"
                kill(w.pid)
                w.wait()
            self.r = json.loads(self.f.read_text())
            if self.r["phase"] == "done":
                self.pack()
                return 0
            why = f"{code}, at '{self.r['phase']}': {self.r.get('error', '')}"
        except BaseException as ex:
            why = repr(ex)
        try:
            self.back(why)
            self.pack()
            return 2
        except BaseException as ex:
            self.give_up(repr(ex))

    def pack(self):
        """The profile's numbers and one file to fetch, beside the training that is running again."""
        if (DIR / "prof").exists():
            with open(DIR / "prof.log", "a") as log:
                try:
                    subprocess.run(["nice", "-n", "19", sys.executable, str(DIR / "prof2_206.py"), "--read", str(DIR / "prof")], cwd=WORK, stdout=log,
                                   stderr=subprocess.STDOUT, timeout=600, env={**json.loads((DIR / "env.json").read_text()), **self.tools()})
                except subprocess.TimeoutExpired:
                    print("reading the profile took too long", flush=True)
            subprocess.run(["nice", "-n", "19", "tar", "czf", str(TOP.parent / "x206_prof2.partial"), "-C", str(DIR), "prof", "prof.log", "swap.json"])
            (TOP.parent / "x206_prof2.partial").replace(TOP.parent / "x206_prof2.tar.gz")
            self.note(packed=(TOP.parent / "x206_prof2.tar.gz").stat().st_size)


LAUNCH = '''
import os, subprocess, sys, tarfile
from pathlib import Path
D = Path("/content/x206/swap")
D.mkdir()   # once only
with tarfile.open("/content/x206_swap.tar.gz") as tf:
    tf.extractall(D, filter="data")
p = subprocess.Popen([sys.executable, str(D / "swap_206.py"), "run"], stdout=open(D / "swap.log", "a"), stderr=subprocess.STDOUT, start_new_session=True)
print("SWAP started", p.pid, flush=True)
'''


def send(c, name, new_rev, old_rev, files=("organic/train_a4.py", "organic/watch_206.py"), profile=None, env=None, option=("fast_gather", 2), limits=None):
    """c: the controller's module (its colab command). profile: prof2_206.py's path, or None for no profile."""
    import tempfile
    show = lambda rev, f: subprocess.run(["git", "show", f"{rev}:{f}"], cwd=c.ROOT, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        new = {f: show(new_rev, f) if new_rev else files[f][1] for f in files}
        old = {f: show(old_rev, f) if old_rev else files[f][0] for f in files}
        h = lambda b: hashlib.sha256(b).hexdigest()
        (td / "plan.json").write_text(json.dumps({"files": {f: {"old": h(old[f]), "new": h(new[f])} for f in files}, "profile": bool(profile),
                                                  "env": env or {"FAST_GATHER": "2"}, "option": option, "limits": limits or {}}))
        with tarfile.open(td / "x206_swap.tar.gz", "w:gz") as tf:
            tf.add(td / "plan.json", arcname="plan.json")
            tf.add(__file__, arcname="swap_206.py")
            if profile:
                tf.add(profile, arcname="prof2_206.py")
            for f, b in new.items():
                (td / "x").write_bytes(b)
                tf.add(td / "x", arcname=f"new/{f}")
        (td / "launch.py").write_text(LAUNCH)
        for k in range(4):
            try:
                c.cli("upload", "-s", name, str(td / "x206_swap.tar.gz"), "/content/x206_swap.tar.gz", timeout=120)
                break
            except Exception:
                if k == 3:
                    raise
                time.sleep(5)
        t = c.cli("exec", "-s", name, "-f", str(td / "launch.py"), "--timeout", "60", timeout=90)
    if "SWAP started" not in t:
        raise RuntimeError(t[-600:])
    return t


def saved_copy(c):
    """The Mac's own copy of the run, before anything stops: recent, whole, and with the optimizer."""
    import torch
    p = c.RUN / "latest.pt"
    games, age = json.loads((c.RUN / "progress.json").read_text())["games"], time.time() - p.stat().st_mtime
    d = torch.load(p, map_location="cpu", weights_only=False)
    opt = d["extra"]["opt"]["state"]
    bad = [k for k, v in d["state"].items() if v.is_floating_point() and not torch.isfinite(v).all()]
    said = {"games": games, "age_min": round(age / 60, 1), "tensors": len(d["state"]), "optimizer_tensors": len(opt),
            "optimizer_step": int(next(iter(opt.values()))["step"]), "sha256": sha(p)}
    assert age < 900 and not bad and opt, (said, bad)
    return said


def main():
    if sys.argv[1] == "run":
        return Swap().run()
    if sys.argv[1] == "work":
        s = Swap()
        try:
            return s.work()
        except BaseException as ex:
            s.note(error=repr(ex)[-900:])
            raise
    sys.path.insert(0, str(DIR))
    import colab_206 as c
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["send"])
    ap.add_argument("--new", required=True, help="commit of the new files")
    ap.add_argument("--old", required=True, help="commit the box was made from")
    ap.add_argument("--no-profile", action="store_true")
    a = ap.parse_args()
    s = json.loads(c.LEDGER.read_text())["sessions"][-1]
    assert not s["closed"], "no open machine"
    print("copy on the Mac:", saved_copy(c))
    print(send(c, s["name"], a.new, a.old, profile=None if a.no_profile else DIR / "prof2_206.py"))


if __name__ == "__main__":
    sys.exit(main())

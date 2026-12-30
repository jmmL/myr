"""Exp 206 on a Colab L4, driven from the Mac by the queue (job 206-colab; never by hand). Needs organic/run_206.sh box.

At most CAP = 50 compute units in all sessions together, set-up included (set 22 Dec). The run stops itself at
OPERATING, which leaves room for the last copy and for closing the machine. Units used are the larger of what the balance
shows and what time x rate says, summed over sessions in LEDGER.

  - no L4 free (HTTP 503): tries again every 5 minutes for ALLOC_H hours; nothing is used while waiting
  - another GPU than an L4, or one that a fresh Python with the trainer's environment can't use: closed at once, before
    anything is uploaded. The game library gets the same test after unpacking
  - every minute: status. Every 5: the balance. Every 10: newest weights, curve and logs are copied to RUN
  - no answer for 10 minutes: closed. The machine or the connection was lost (Colab ends sessions, some after 12 hours):
    a new one goes on from the copied files, up to SESSIONS in all
  - the machine closes itself when this Mac has not asked for its status for 30 minutes (asleep, offline), and at the
    unit limit whatever happens. The Mac then opens a new one when it is back and goes on from its last copy
  python organic/cloud/colab_206.py selftest   # does a machine close itself? Opens one without a GPU, about 0.02 units
The stop rules on strength are watch_206.py's; when it stops, the machine is closed.
Speed (22 Dec): the first speed check measured 246,883 games an hour on SETTING, under its 250,000 bar, and the
run carried on with it. No new speed check. The run stops the first time 15 minutes average under FLOOR.
Exit: 0 goal reached, 2 out of units or sessions (progress kept, run the job again only once approved), 3 a stop
rule fired, 1 failure.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "organic/runs/206-long-horizon"
RUN, BOX, LEDGER = BASE / "run", BASE / "box", BASE / "colab_units.json"
STATUS = ROOT / "organic/runs/colab/status.json"   # the tracker's Colab lane
REMOTE = ROOT / "organic/cloud/colab_206_remote.py"
COLAB = os.environ.get("COLAB_BIN", os.path.expanduser("~/.local/bin/colab"))
GPU = "L4"
CAP, OPERATING = 50.0, 48.5
SESSIONS = int(os.environ.get("SESSIONS", "6"))
ALLOC_H = float(os.environ.get("ALLOC_H", "10"))
RETRY_S, POLL_S, UNITS_S, SYNC_S, LOST_S = 300, 60, 300, 600, 600
PIECE, UP_TRIES, UP_AT_ONCE, UP_WAIT_S = 2 << 20, 8, 3, 3   # the upload: bytes a piece, tries a piece, pieces at a time, wait
CLOSE_TRIES, CLOSE_WAIT_S, CLOSE_MAX_S, CLOSE_H = 8, 5, 120, 24   # closing: see closing()
GUARD_S = 1800   # the machine closes itself after this long without a status request
SETTING = {"minibatch": 8192, "lr": 1.5e-4, "collectors": 3, "slots": 384}   # watch_206.py's first
FLOOR = 235_000   # games an hour
GATHER, GATHER_FILES = 0, ("train_a4.py", "watch_206.py")   # --fast-gather threads; above 0 the machine gets these two
GATHER_REV = ""   # files from this commit over the box's (box/ itself stays as the earlier machines had it)
TARGET = round(FLOOR / 0.8)   # watch_206.py calls a run slow under 80% of --target
MIN_LEFT = 2.0   # units: below this a new machine isn't worth its set-up
OVER = ("done", "stopped", "too slow", "failed")


class Lost(Exception):
    """The machine stopped answering, or its supervisor vanished."""


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print(f"[206-colab {now()}] {msg}", flush=True)


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def cli(*args, timeout=90):
    r = subprocess.run([COLAB, "--no-public-api", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(f"colab {args[0]} exited {r.returncode}: {(r.stdout + r.stderr)[-500:]}")
    return r.stdout + r.stderr


def usage():
    """(balance, units per hour, machines assigned)"""
    t = cli("usage", timeout=60)
    m = [re.search(k + r":\s*([\d.]+)", t, re.I) for k in ("balance", "rate", "assignments")]
    if not all(m):
        raise RuntimeError(f"colab usage: {t[-200:]}")
    return float(m[0][1]), float(m[1][1]), int(float(m[2][1]))


def closing(units):
    """One turn for every try to close a machine, with growing waits in between. A machine that closes itself gets a few. One that
    has no guard yet would go on using units, so it gets tries for a day, the longest that Colab keeps a machine."""
    t, k = time.time(), 0
    while True:
        yield k
        k += 1
        if k >= CLOSE_TRIES if units.guarded else time.time() - t > 3600 * CLOSE_H:
            return
        if k == CLOSE_TRIES:
            log(f"THE MACHINE MAY STILL BE OPEN and can't close itself: trying for up to {CLOSE_H} hours. To close it by hand: "
                "colab.research.google.com > Manage sessions")
        time.sleep(min(CLOSE_WAIT_S * 1.5 ** (k - 1), CLOSE_MAX_S))


class Units:
    """Units used by this experiment, over all its sessions."""

    def __init__(self):
        self.d = json.loads(LEDGER.read_text()) if LEDGER.exists() else {"used_before": 0.0, "sessions": []}
        self.t0, self.guarded = None, False

    def open(self, name, balance):
        self.t0, self.b0, self.rate, self.seen = time.time(), balance, 0.0, 0.0
        self.contact, self.guarded = self.t0, False
        self.d["sessions"].append({"name": name, "opened": now(), "balance": balance, "used": 0.0, "closed": None})
        self.save()

    def note(self, balance, rate):
        self.seen, self.rate = max(self.seen, self.b0 - balance), max(self.rate, rate)

    def session(self):
        """The balance's own figure, or time x rate if that is more: up to when the machine will have closed itself."""
        if not self.t0:
            return 0.0
        end = min(time.time(), self.contact + GUARD_S + 300) if self.guarded else time.time()
        return max(self.seen, (end - self.t0) / 3600 * self.rate)

    def used(self):
        return self.d["used_before"] + self.session()

    def save(self):
        if self.t0:
            self.d["sessions"][-1]["used"] = round(self.session(), 2)
        self.d.update(used=round(self.used(), 2), cap=CAP, checked=now())
        write(LEDGER, self.d)

    def close(self):
        if self.t0:
            self.d["sessions"][-1].update(used=round(self.session(), 2), closed=now())
            self.d["used_before"] = round(self.used(), 2)
            self.t0 = None
            self.save()


class Session:
    def __init__(self, units):
        self.name, self.units, self.made, self.started = f"x206-{time.strftime('%d%H%M%S')}", units, False, None

    def remote(self, action, timeout=90, **env):
        flags = [x for k, v in dict(env, ACTION=action).items() for x in ("--env", f"{k}={v}")]
        t = cli("exec", "-s", self.name, "-f", str(REMOTE), "--timeout", str(timeout), *flags, timeout=timeout + 30)
        for ln in t.splitlines():
            if ln.startswith("RESULT_JSON "):
                return json.loads(ln[12:])
        raise RuntimeError(f"no result from {action}: {t[-500:]}")

    def open(self):
        """Waits for a free L4. False: none within ALLOC_H hours."""
        end = time.time() + 3600 * ALLOC_H
        while True:
            balance, _, active = usage()
            if active:
                raise RuntimeError("another Colab machine is open: its units could not be told apart from this run's")
            if balance < MIN_LEFT:
                raise RuntimeError(f"only {balance} units on the account")
            self.units.open(self.name, balance)
            self.made = True   # an allocation that failed half-way also gets closed
            try:
                cli("new", "--gpu", GPU, "-s", self.name, timeout=600)
                self.units.note(*usage()[:2])
                self.units.save()
                return True
            except Exception as ex:
                full = "503" in str(ex)
                log(f"no machine: {str(ex)[-160:]}")
                self.close(quiet=full)
                self.units.d["sessions"].pop()
                self.units.save()
                if not full:
                    raise
            if time.time() + RETRY_S > end:
                return False
            show("waiting for an L4")
            time.sleep(RETRY_S)

    def setup(self, hours):
        t = time.time()
        if (RUN / "progress.json").exists():   # with a setting named there, the supervisor skips the speed check
            pr = json.loads((RUN / "progress.json").read_text())
            if pr.get("config") != SETTING:
                write(RUN / "progress.json", {**pr, "config": SETTING})
        r = self.remote("check", timeout=200, GPU=GPU)
        if not r["ok"]:
            raise RuntimeError(r["why"])
        log(f"GPU check passed: {r['gpu']}, {r['threads']} threads, {r['torch']}"
            + (f"; no {', '.join(r['slow_forward'])}: self-play will be slow" if r["slow_forward"] else ""))
        profile = not (RUN / "profile/times.json").exists()   # once, before the run goes on (22 Dec)
        with tempfile.TemporaryDirectory() as td:
            tar = Path(td) / "bundle.tar"
            with tarfile.open(tar, "w:gz", compresslevel=6) as tf:
                tf.add(BOX / "box.tar.gz", arcname="box.tar.gz")
                for p in sorted((BOX / "libs").iterdir()):
                    if p.name != "liborganic-torch.so":   # only Kaggle's set-up asks for it
                        tf.add(p, arcname=f"libs/{p.name}")
                tf.add(ROOT / "organic/cloud/prof_206.py", arcname="prof_206.py")
                for f in GATHER_FILES if GATHER else ():
                    (Path(td) / f).write_bytes(subprocess.run(["git", "show", f"{GATHER_REV}:organic/{f}"], cwd=ROOT, check=True,
                                                              capture_output=True).stdout)
                    tf.add(Path(td) / f, arcname=f"new/organic/{f}")
                if (RUN / "progress.json").exists() and (RUN / "latest.pt").exists():
                    for p in [RUN / "progress.json", RUN / "latest.pt", *sorted((RUN / "curve").glob("gate*.pt")),
                              *sorted((RUN / "match").glob("*.json"))]:
                        tf.add(p, arcname=f"resume/{p.relative_to(RUN)}")
            parts, i = [], 0
            with open(tar, "rb") as f:
                while b := f.read(PIECE):   # a piece that takes too long is cut off (22 Dec: 8 MB on a slow uplink)
                    parts.append(Path(td) / f"x206_part_{i:03d}")
                    parts[-1].write_bytes(b)
                    i += 1

            def put(p):
                for k in range(UP_TRIES):
                    try:
                        return cli("upload", "-s", self.name, str(p), f"/content/{p.name}", timeout=240)
                    except Exception:
                        if k == UP_TRIES - 1:
                            raise
                        time.sleep(UP_WAIT_S * (k + 1))
            with ThreadPoolExecutor(UP_AT_ONCE) as ex:
                list(ex.map(put, parts))
        gate = json.loads((BASE / "gate.json").read_text())
        if not gate["pass"]:
            raise RuntimeError("run_206.sh gate has not passed")
        if profile:
            hours -= 0.14   # the 8 minutes it may take
        r = self.remote("start", timeout=300, PROFILE=int(profile), FAST_GATHER=GATHER or "", VM_ARGS=f"--hours,{hours:.2f},--configs,1,--target,{TARGET}", GUARD_S=GUARD_S, HARD_H=f"{hours + .25 + .14 * profile:.2f}")
        if not r["ok"]:
            raise RuntimeError(r["why"])
        log(f"started on {r['gpu']}, {r['threads']} threads, {r['new_files']} newer files, set-up {time.time() - t:.0f} s, at most {hours:.1f} h")
        self.units.guarded, self.units.contact = r["closes_itself"], time.time()
        if not r["closes_itself"]:
            log("this machine can't close itself: keep the Mac awake")
        self.started = time.time()

    def sync(self):
        have = ",".join(p.name for p in (RUN / "curve").glob("*.pt"))
        r = self.remote("sync", timeout=120, HAVE=have)
        tgz = BASE / ".sync.tar.gz"
        cli("download", "-s", self.name, "/content/x206_sync.tar.gz", str(tgz), timeout=300)
        with tempfile.TemporaryDirectory(dir=BASE) as td:   # a cut-off copy never replaces good files
            with tarfile.open(tgz) as tf:
                tf.extractall(td, filter="data")
            old = json.loads((RUN / "progress.json").read_text())["games"] if (RUN / "progress.json").exists() else 0
            new = json.loads((Path(td) / "progress.json").read_text())["games"]
            if new < old:
                raise RuntimeError(f"the machine has {new} games, this Mac {old}")
            for p in sorted(Path(td).rglob("*"), key=lambda p: p.name == "progress.json"):   # progress last: it names the rest
                if p.is_file():
                    q = RUN / p.relative_to(td)
                    if q.name in ("trainer.log", "supervisor.log"):
                        q = q.with_name(f"{self.name}.{q.name}")
                    q.parent.mkdir(parents=True, exist_ok=True)
                    p.replace(q)
        tgz.unlink()
        log(f"copied {r['files']} files, {new} games")

    def close(self, quiet=False):
        if not self.made:
            return
        for _ in closing(self.units):
            try:
                cli("stop", "-s", self.name, timeout=60)
                break
            except Exception as ex:
                try:
                    if usage()[2] == 0:   # already gone
                        break
                except Exception:
                    pass
                if not quiet:
                    log(f"stop failed: {str(ex)[-200:]}")
        else:
            self.units.save()
            raise SystemExit("[206-colab] COULD NOT CLOSE THE COLAB MACHINE: close it at colab.research.google.com > "
                             "Manage sessions, or it keeps using units")
        self.made = False
        try:
            self.units.note(usage()[0], 0.0)
        except Exception:
            pass
        self.units.close()


def close_leftover(units):
    """The machine of a try that was cut off, or that could not be closed: closed and counted before anything else."""
    old = units.d["sessions"][-1] if units.d["sessions"] else None
    if not old or old["closed"]:
        return
    if usage()[2]:
        log(f"{old['name']} may still be open: closing it")
        try:
            cli("stop", "-s", old["name"], timeout=60)
        except Exception as ex:
            log(f"stop failed: {str(ex)[-200:]}")
        if usage()[2]:
            raise RuntimeError(f"a Colab machine is open and could not be closed as {old['name']}: close it at colab.research.google.com > "
                               "Manage sessions, or it keeps using units")
    old.update(used=round(max(old["used"], old["balance"] - usage()[0]), 2), closed="cut off")
    units.d["used_before"] = round(units.d["used_before"] + old["used"], 2)
    units.save()


units, session, view = None, None, {}


def show(notes, **kw):
    """The tracker's Colab lane."""
    view.update(kw)
    s = view.get("state", {})
    games, goal = s.get("games", 0), s.get("goal", 4_000_000)
    rate = s.get("rate")
    try:
        write(STATUS, {"session": {"state": "running" if session and session.started else "allocating", "gpu": view.get("gpu", GPU),
                                   "started_utc": units.d["sessions"][-1]["opened"] if units.d["sessions"] else None},
                       "compute_units": {"used": round(units.used(), 2), "cap": CAP, "checked_utc": now()},
                       "jobs": [{"id": "206-colab", "exp": "206", "state": "running", "progress": round(games / goal, 3),
                                 "progress_text": f"{games:,} of {goal:,} games" + (f", {rate:,.0f} an hour" if rate else ""),
                                 "eta_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600 * (goal - games) / rate))
                                 if rate else None, "description": "a8's network, 4 million more self-play games"}],
                       "results_dir": "organic/runs/206-long-horizon/run/", "notes": notes, "updated_utc": now()})
    except OSError as ex:
        log(f"status file: {ex}")


def watch(s):
    """One machine until its supervisor stops or the units run out. Returns the supervisor's last state, or None."""
    last_ok = last_units = last_sync = time.time()
    fails, slow = 0, False
    while True:
        time.sleep(POLL_S)
        try:
            r = s.remote("status")
            last_ok = units.contact = time.time()
            fails = 0
        except Exception as ex:
            log(f"no answer: {str(ex)[-160:]}")
            if units.used() >= OPERATING:
                return None
            fails += 1
            if time.time() - last_ok > LOST_S and fails >= 5:   # 5: a Mac that just woke gets time to reconnect
                raise Lost("no answer for 10 minutes")
            continue
        st = r["state"]
        if time.time() - last_units > UNITS_S:
            try:
                units.note(*usage()[:2])
                last_units = time.time()
            except Exception as ex:
                log(f"usage: {str(ex)[-160:]}")
            log(f"{st['phase']}: {st.get('games', 0):,} games, {st.get('rate') or 0:,.0f} an hour, GPU {r['gpu']}, "
                f"load {r['load']:.0f}, {units.used():.1f} units, {st.get('last')}")
        units.save()
        show(st["phase"], state=st, gpu=r["gpu"].split(",")[0])
        if not slow and any(x["why"] == "slow" for x in st.get("restarts", [])):   # the supervisor alone would restart once
            log(f"under {FLOOR:,} games an hour over 15 minutes: stopping")
            try:
                s.remote("pause")
                slow = True
            except Exception as ex:
                log(f"pause: {str(ex)[-160:]}")   # asked again a minute later
        over = st["phase"] in OVER
        if over or not r["alive"]:
            for k in range(4):
                try:
                    s.sync()
                    break
                except Exception as ex:
                    log(f"last copy, try {k + 1}: {str(ex)[-200:]}")
                    time.sleep(10)
            if not over:
                log(r["tail"])
                raise Lost("the supervisor vanished")
            if slow:
                st = {**st, "phase": "too slow", "why": f"under {FLOOR:,} games an hour over 15 minutes"}
            return st
        if units.used() >= OPERATING:
            log(f"{units.used():.1f} units used: closing")
            try:
                s.sync()
            except Exception as ex:
                log(f"last copy: {str(ex)[-200:]}")
            return None
        if time.time() - last_sync > SYNC_S:
            try:
                s.sync()
                last_sync = time.time()
            except Exception as ex:
                log(f"copy: {str(ex)[-200:]}")


def selftest():
    """Opens a machine without a GPU, never asks for its status, and expects it to be gone by itself."""
    s = Session(Units())
    if usage()[2]:
        raise RuntimeError("another Colab machine is open")
    b0 = usage()[0]
    s.made = True
    try:
        cli("new", "-s", s.name, timeout=600)
        r = s.remote("selftest", GUARD_S=60, HARD_H=1)
        log(f"machine open, closes itself: {r['ok']}")
        t = time.time()
        while time.time() - t < 420 and (n := usage()[2]):
            time.sleep(POLL_S / 3)
        log(f"after {time.time() - t:.0f} s: {'PASS, it closed itself' if r['ok'] and not n else 'FAIL, still open'}; "
            f"{b0 - usage()[0]:.2f} units")
        s.units.d["used_before"] += round(b0 - usage()[0], 2)   # counts in the cap
        s.units.save()
        return 0 if r["ok"] and not n else 1
    finally:
        s.close()


def awake():
    """Keeps the Mac from sleeping for as long as this process lives, the wait for an L4 included (a closed lid still wins)."""
    if sys.platform == "darwin":
        subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())])


def main():
    global units, session
    awake()
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    units = Units()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda n, _: sys.exit(f"signal {n}"))
    close_leftover(units)
    for k in range(SESSIONS):
        left = OPERATING - units.used()
        if left < MIN_LEFT:
            log(f"{units.used():.1f} of {CAP:.0f} units used")
            return 2
        session = Session(units)
        try:
            if not session.open():
                log(f"no {GPU} free in {ALLOC_H:.0f} h")
                return 2
            hours = (OPERATING - units.used()) / max(units.rate, 0.1) - 0.15   # 0.15 h: upload before, last copy after
            session.setup(min(hours, 24))
            st = watch(session)
        except Lost as ex:
            log(f"{ex}: {'opening another machine' if k + 1 < SESSIONS else 'no sessions left'}")
            continue
        finally:
            session.close()
            log(f"closed; {units.used():.1f} units used in all")
        if st is None or st.get("why") == "out of time":
            return 2
        log(f"{st['phase']}: {st.get('why')}")
        return {"done": 0, "failed": 1}.get(st["phase"], 3)
    return 2


if __name__ == "__main__":
    sys.exit(main())

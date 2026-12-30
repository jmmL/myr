#!/usr/bin/env python3
"""Exp 334 on a Colab L4, driven from the Mac by the queue (job 334-colab; never by hand): 8 million more self-play games.

At most CAP = 42 compute units over all its machines, set-up included (set 25 Dec). It stops itself at OPERATING.
Its own ledger: organic/runs/334-scaling/colab_units.json. What opens, guards and closes a machine is colab_300.py's (a guard on the
machine before anything else, a machine ID of our own); the long watch, the copies every 10 minutes and going on after a lost
machine are colab_206.py's. watch_334.py on the machine holds the training and its stop rules.
  - the machine closes itself when this Mac hasn't asked for its status for GUARD_S seconds, and at the unit limit whatever happens
  - a machine that is lost or ended by Colab: a new one goes on from the last copy, up to SESSIONS in all
What it sends: the code of this folder, the engine package, the start and both pools, by organic/setup_334.json, all checked by hash first.
  python organic/cloud/colab_334.py check     # free, opens nothing: files, hashes, the colab tool, the balance
  python organic/cloud/colab_334.py bundle F  # free: writes the upload to F
Exit: 0 goal reached, 1 failure, 2 out of units, time or machines (progress kept), 3 a stop rule fired, 75 no machine was
free (progress kept; the queue starts it again if the approval allowed that, within the same units).
"""
from __future__ import annotations

import calendar
import hashlib
import io
import json
import signal
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300 as m  # noqa: E402
NO_MACHINE = 75     # expq.store.NO_MACHINE (a test holds them equal); the queue's packages aren't imported here

c, ROOT, HERE = m.c, m.ROOT, m.HERE
SETUP = ROOT / "organic/setup_334.json"
BASE = ROOT / "organic/runs/334-scaling"
HELD_OUT = "organic/runs/080-a5/L/config.json"   # Foundations' held-out decks, as in every raw match
SEALED = "organic/runs/280-searched-anchors/crown_decks.tsv"
POOLS = {"gorge": ("train",), "gorge-mh3": ("train", "eval")}   # Foundations' held-out decks come from HELD_OUT
CAP, OPERATING, SESSIONS, GOAL = 42.0, 40.5, 6, 8_000_000
MACHINE_MIN, GUARD_S, ALLOC_H, UPLOAD_MIN = 24 * 60, 1800, 10, 15
TAIL_H = 0.12   # kept free at the end for the last save and copy
NO_GAMES = 2    # machines in a row that may fail before their first new game
PAUSE_S = 60    # before the next machine, so that Colab no longer counts the last one
USAGE_TRIES, USAGE_WAIT_S = 5, 30   # colab usage hangs now and then; one failure must not end the run
FLAT = 4_000_000   # watch_334.py's --flat: a machine that opens before that check needs the older saves
LAST_COPY_S = 900   # how long the last copy of a finished run is tried
TRIES_GUARDED = 190   # tries to close a machine that closes itself: about 6 hours without a network
_closing, _usage = c.closing, c.usage


def log(msg):
    print(f"[334-colab {c.now()}] {msg}", flush=True)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def engine_lib(setup):
    with tarfile.open(ROOT / setup["engine"]) as tf:
        return tf.extractfile("base/libs/liborganic.so").read()


def problems():
    """Everything that would stop the run, found before a machine is asked for."""
    s, out = json.loads(SETUP.read_text()), []
    for k in ("start", "engine"):
        p = ROOT / s[k]
        if not p.exists():
            out.append(f"missing {s[k]}")
        elif sha(p) != s[f"{k}_sha256"]:
            out.append(f"{s[k]} is not the file that setup_334.json names (sha256)")
    out += [f"missing {x}" for x in (HELD_OUT, SEALED, *(f"draft-zero/data/{p}/pool.tsv" for p in POOLS)) if not (ROOT / x).exists()]
    if not out:
        rows = {p: [r.split("\t")[:2] for r in (ROOT / f"draft-zero/data/{p}/pool.tsv").read_text().splitlines()[1:]] for p in POOLS}
        train = {d for r in rows.values() for d, split in r if split == "train"}
        held = {Path(d).stem for d in json.loads((ROOT / HELD_OUT).read_text())["eval_decks"]} | {d for r in rows.values() for d, split in r if split == "eval"}
        sealed = {x.split("\t")[0] for x in (ROOT / SEALED).read_text().splitlines() if x[:1] != "#"}
        out += [f"{len(train & x)} {name} decks are in the training pools" for name, x in (("held-out", held), ("sealed", sealed)) if train & x]
        lib = engine_lib(s)
        out += [f"the engine lacks {x}" for x in s["engine_needs"] if x.encode() not in lib]
    return out


def make_box(box: Path):
    s = json.loads(SETUP.read_text())

    def add(tf, name, data, mode=0o644):
        i = tarfile.TarInfo(name)
        i.size, i.mode = len(data), mode
        tf.addfile(i, io.BytesIO(data))
    with tarfile.open(box, "w:gz", compresslevel=4) as tf:
        code = [*sorted((ROOT / "organic").glob("*.py")), *sorted((ROOT / "organic/cloud").glob("*.py")), ROOT / "organic/raw_match.sh", SETUP]
        for p in code:
            add(tf, f"mtg-rl/{p.relative_to(ROOT)}", p.read_bytes())
        for x, splits in POOLS.items():
            base = ROOT / f"draft-zero/data/{x}"
            head, *rows = (base / "pool.tsv").read_text().splitlines()
            rows = [r for r in rows if r.split("\t")[1] in splits]
            add(tf, f"mtg-rl/draft-zero/data/{x}/pool.tsv", "\n".join([head, *rows, ""]).encode())
            for r in rows:
                name = f"draft-zero/data/{x}/decks/{r.split(chr(9))[0]}.json"
                add(tf, f"mtg-rl/{name}", (ROOT / name).read_bytes())
        held = [f"draft-zero/data/gorge/decks/{Path(d).name}" for d in json.loads((ROOT / HELD_OUT).read_text())["eval_decks"]]   # same order, so the same deals
        for d in held:
            add(tf, f"mtg-rl/{d}", (ROOT / d).read_bytes())
        add(tf, f"mtg-rl/{HELD_OUT}", json.dumps({"deck_pool": "draft-zero/data/gorge/pool.tsv", "eval_decks": held}).encode())
        add(tf, f"mtg-rl/{SEALED}", (ROOT / SEALED).read_bytes())
        add(tf, "mtg-rl/start.pt", (ROOT / s["start"]).read_bytes())
        libs = {}
        with tarfile.open(ROOT / s["engine"]) as e:
            for x in e.getmembers():
                if x.isfile() or x.issym() or x.islnk():
                    data = e.extractfile(x).read()
                    if x.name.startswith("base/cards/"):
                        add(tf, f"mtg-rl/gorge-organic/.cards/{x.name[11:]}", data)
                    elif x.name.startswith("base/libs/") and not x.name.endswith("liborganic-torch.so"):   # only Kaggle's set-up asks for that one
                        libs[x.name[10:]] = data
    return libs


def bundle(tar: Path):
    box = tar.with_name("box334.tar.gz")
    libs = make_box(box)
    with tarfile.open(tar, "w:gz", compresslevel=1) as tf:
        tf.add(box, arcname="box.tar.gz")
        for name, data in libs.items():
            i = tarfile.TarInfo(f"libs/{name}")
            i.size, i.mode = len(data), 0o755
            tf.addfile(i, io.BytesIO(data))
        if (c.RUN / "progress.json").exists() and (c.RUN / "latest.pt").exists():   # what a later machine goes on from
            for p in (c.RUN / "progress.json", c.RUN / "latest.pt"):
                tf.add(p, arcname=f"resume/{p.name}")
            if json.loads((c.RUN / "progress.json").read_text())["games"] < FLAT + 100_000:
                for p in sorted((c.RUN / "curve").glob("g0*.pt")):
                    if int(p.stem[1:]) > 0.4 * FLAT:
                        tf.add(p, arcname=f"resume/curve/{p.name}")
    box.unlink()
    return hashlib.sha256(libs["liborganic.so"]).hexdigest()[:16]


def remote_script(to: Path):
    """206's machine side and 300's, each without its last line (the action it runs), then 334's."""
    text = []
    for f in ("colab_206_remote.py", "colab_300_remote.py"):
        lines = (HERE / f).read_text().rstrip().split("\n")
        if 'os.environ["ACTION"]' not in lines[-1]:
            raise RuntimeError(f"{f}'s last line is no longer the action table")
        text += lines[:-1]
    to.write_text("\n".join(text) + "\n\n" + (HERE / "colab_334_remote.py").read_text())


class Units(m.Units):
    """300's ledger. A machine that was cut off had its guard: it lived at most GUARD_S after the last minute noted here."""

    def __init__(self):
        d = json.loads(c.LEDGER.read_text()) if c.LEDGER.exists() else {}
        last = (d.get("sessions") or [None])[-1]
        keep, cut = m.HARD_MIN, last and not last["closed"]
        if cut and last.get("guarded"):
            at = [calendar.timegm(time.strptime(x, "%Y-%m-%dT%H:%M:%SZ")) for x in (last["opened"], last.get("heard", d["checked"]))]
            m.HARD_MIN = min(keep, (at[1] - at[0] + GUARD_S + 300) / 60)
        try:
            super().__init__()
            if cut:
                self.left_open["longest_h"] = m.HARD_MIN / 60 if last.get("guarded") else c.CLOSE_H
                self.save()
        finally:
            m.HARD_MIN = keep

    def save(self):
        if self.t0:   # when the machine last heard from here: its guard counts from then
            self.d["sessions"][-1]["heard"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.contact))
        super().save()

    def settle(self, balance):
        """The machine that was left open is closed now: it may have lived on since it was counted. Without a guard there may never have
        been one (a try that was stopped while it waited for an L4): then what the account has lost since, and 0.7 for what it shows late."""
        old = self.left_open
        alive = (time.time() - calendar.timegm(time.strptime(old["opened"], "%Y-%m-%dT%H:%M:%SZ"))) / 3600
        most = round(max(old["used"], min(alive, old.get("longest_h", c.CLOSE_H)) * m.RATE), 2)
        if not old.get("guarded") and balance <= old["balance"] + 0.05:   # more than before: units were bought, so it can't tell
            most = min(most, round(old["balance"] - balance + 0.7, 2))
        self.d["used_before"] = round(self.d["used_before"] + most - old["used"], 2)
        old["used"] = most
        del old["left"]
        self.save()


def show(notes, **kw):
    """The tracker's Colab lane."""
    c.view.update(kw)
    s, u = c.view.get("state", {}), c.units
    games, rate = s.get("games", 0), s.get("rate")
    eta = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600 * (GOAL - games) / rate)) if rate else None
    try:
        c.write(c.STATUS, {"session": {"state": "running" if c.session and c.session.started else "allocating", "gpu": c.view.get("gpu", c.GPU),
                                       "started_utc": u.d["sessions"][-1]["opened"] if u.d["sessions"] else None},
                           "compute_units": {"used": round(u.used(), 2), "cap": CAP, "checked_utc": c.now()},
                           "jobs": [{"id": "334-colab", "exp": "334", "state": "running", "progress": round(games / GOAL, 3),
                                     "progress_text": f"{games:,} of {GOAL:,} games" + (f", {rate:,.0f} an hour" if rate else ""), "eta_utc": eta,
                                     "description": "8 million more self-play games on Foundations and MH3"}],
                           "results_dir": "organic/runs/334-scaling/run/", "notes": notes, "updated_utc": c.now()})
    except OSError as ex:
        log(f"status file: {ex}")


def closing(units):
    """206's turns for closing a machine. One that has its guard goes 30 minutes after the network does, so an outage is waited out."""
    c.CLOSE_TRIES = TRIES_GUARDED if units.guarded else 8
    yield from _closing(units)


def usage():
    for k in range(USAGE_TRIES):
        try:
            return _usage()
        except Exception as ex:
            if k == USAGE_TRIES - 1:
                raise
            log(f"usage, try {k + 1}: {str(ex)[-160:]}")
            time.sleep(USAGE_WAIT_S)


def configure():
    m.CAP, m.OPERATING, m.HARD_MIN, m.GUARD_S, m.ALLOC_H, m.UPLOAD_MIN = CAP, OPERATING, MACHINE_MIN, GUARD_S, ALLOC_H, UPLOAD_MIN
    c.CAP, c.OPERATING, c.GUARD_S = CAP, OPERATING, GUARD_S
    c.BASE, c.RUN, c.LEDGER = BASE, BASE / "run", BASE / "colab_units.json"
    c.FLOOR = 450_000   # watch_334.py's; here only for a message
    c.closing, c.usage, c.LOST_S = closing, usage, 1500   # an outage shorter than the machine's own guard costs nothing: it trains on meanwhile
    c.show, c.log, m.log = show, log, log


def games_here():
    p = c.RUN / "progress.json"
    return json.loads(p.read_text())["games"] if p.exists() else 0


def setup(s, tar, lib_sha):
    """An open machine: guard, GPU check, upload, start."""
    u, t = c.units, time.time()
    r = m.ask(s, "guard", GUARD_S=GUARD_S, HARD_H=f"{(u.hard_min() - u.minutes()) / 60:.4f}")   # before anything else
    if not r["ok"]:
        raise RuntimeError(f"this machine can't close itself ({r['why']}): closed, nothing was run")
    u.guard_set()
    r = m.ask(s, "check", GPU=c.GPU)
    if not r["ok"]:
        raise RuntimeError(r["why"])
    log(f"GPU check passed: {r['gpu']}, {r['threads']} threads, {r['torch']}")
    m.upload(s, tar, tar.parent)
    hours = (u.hard_min() - u.minutes()) / 60 - TAIL_H
    if hours < 0.2:
        raise RuntimeError("no time left on this machine")
    env = dict(HOURS=f"{hours:.3f}", LIB_SHA=lib_sha, GOAL=GOAL)
    u.contact = time.time()
    u.save()   # the guard counts anew from the check and the start: the ledger's time must not be older
    try:
        r = s.remote("start", timeout=m.CALL_S["start"], **env)
        if not r["ok"]:
            raise RuntimeError(r["why"])
    except m.subprocess.TimeoutExpired:   # it may have started: never asked twice, the status calls tell
        log("start: no answer in time; asking for its status")
    u.contact = s.started = time.time()
    u.save()
    log(f"started after {time.time() - t:.0f} s of set-up, at most {hours:.1f} h on this machine; {u.used():.2f} units used")


def last_copy(s, phase):
    """An ended run has only ended once its last save and its own account of the end are here."""
    def here():
        p = c.RUN / "state.json"
        return p.exists() and json.loads(p.read_text())["phase"] == phase and (phase != "done" or games_here() >= GOAL)
    t = time.time()
    while not here() and time.time() - t < LAST_COPY_S:
        time.sleep(c.POLL_S)
        c.units.contact = time.time()   # a copy call renews the machine's guard
        c.units.save()
        try:
            s.sync()
        except Exception as ex:
            log(f"last copy: {str(ex)[-200:]}")
    return here()


def main():
    configure()
    args, missing = sys.argv[1:], problems()
    if args[:1] == ["bundle"] and not missing:
        print(bundle(Path(args[1])), Path(args[1]).stat().st_size)
        return 0
    for x in missing:
        log(x)
    if missing:
        return 1
    if args not in ([], ["check"]):
        log(f"unknown arguments {args}: 'check', 'bundle FILE', or none for the run itself")
        return 1
    m.create_works()
    balance, _, active = c.usage()
    log(f"every file is here; {balance:.1f} units on the account, {active} machines open, limit {CAP:.0f}")
    if args:
        return 0
    c.awake()
    c.units = Units()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda n, _: sys.exit(f"signal {n}"))
    if old := c.units.left_open:   # an earlier try's machine may still be open: first of all
        log(f"{old['name']} was not closed: making sure that it is")
        s = m.Session(c.units, old["name"], old.get("id"))
        s.made, s.asked = True, calendar.timegm(time.strptime(old["opened"], "%Y-%m-%dT%H:%M:%SZ"))
        s.close()
        c.units.settle(c.usage()[0])
    if games_here() >= GOAL:   # started again after the goal: no machine
        log(f"done already: {games_here():,} games")
        return 0
    if balance < CAP - c.units.used():
        log(f"{balance:.1f} units are less than this run may still use")
        return 2
    empty = 0
    with tempfile.TemporaryDirectory() as td:
        c.REMOTE = Path(td) / "remote.py"
        remote_script(c.REMOTE)
        for k in range(SESSIONS):
            if k:
                time.sleep(PAUSE_S)
            if OPERATING - c.units.used() < c.MIN_LEFT:
                break
            before, st = games_here(), None
            tar = Path(td) / f"bundle{k}.tar"
            lib_sha = bundle(tar)   # before a machine is open
            m.CAP = CAP - c.units.used()   # Session.open() wants this much on the account
            c.session = s = m.Session(c.units, f"x334-{time.strftime('%d%H%M%S')}")
            try:
                if not s.open():
                    log(f"no {c.GPU} free in {ALLOC_H} h")
                    return NO_MACHINE
                setup(s, tar, lib_sha)
                st = c.watch(s)
                if st and not last_copy(s, st["phase"]) and st["phase"] == "done":
                    raise c.Lost("the last save could not be copied")
            except (c.Lost, RuntimeError, m.subprocess.TimeoutExpired) as ex:   # the last two: a machine that could not be set up
                st = None
                log(f"{ex}: going on from {games_here():,} games")
            finally:
                s.close()
                tar.unlink(missing_ok=True)
                log(f"closed; {c.units.used():.2f} units used in all, {games_here():,} games")
            if st and st["phase"] in ("done", "too slow", "failed") or st and st.get("why") != "out of time":
                log(f"{st['phase']}: {st.get('why')}")
                show(f"{st['phase']}: {st.get('why')}")
                return {"done": 0, "failed": 1}.get(st["phase"], 3)
            empty = 0 if games_here() > before else empty + 1   # counts tries, also one that got no machine: a fault that stays ends the run
            if empty >= NO_GAMES:
                log("two machines in a row ended without a new game")
                return 1
    log(f"{c.units.used():.1f} of {CAP:.0f} units used, {games_here():,} games")
    return 2


if __name__ == "__main__":
    sys.exit(main())

"""Exp 300's short test on a Colab L4, driven from the Mac by the queue (never by hand). After 206 has finished.

At most CAP = 2 units, set-up and every earlier try included; 206's ledger plus CAP must fit in that run's 50-unit
cap. The units ledger and the remote helpers are 206's (colab_206.py, colab_206_remote.py). What keeps the cap:
  - The machine closes itself HARD_MIN minutes after it was asked for (sooner if an earlier try used units), or GUARD_S
    seconds after this Mac last spoke to it. That starts as the first thing on the machine, before the GPU check and the
    upload. A machine that can't do it is closed and the test stops.
  - The upload has UPLOAD_MIN minutes. The arms don't start unless there is time for all of them.
  - Every request for a machine carries this test's own ID (CREATE), so a machine that opened after its request had failed
    can be looked up by it (LOOK), and never someone else's. LOOK can't open one. The ledger keeps the ID.
  - A try that was cut off (no closing entry in the ledger) counts for the most it can have used.
  - A machine that has no guard yet is closed with tries for up to a day. If that fails too, the ledger keeps it as open, and every
    later start closes it, or finds it gone, before anything else.

Needs: 206's box (organic/runs/206-long-horizon/box), its final weights with optimizer state (run/latest.pt) and 303's
engine (organic/runs/303-avx512/box/engine303.tgz), which every arm uses.
  python organic/cloud/colab_300.py check   # free, opens nothing: does the installed colab tool still work the way CREATE and LOOK need?
Exit: 0 every arm ran, 1 failure, 2 no L4 or out of units (what was measured is in organic/runs/300-learner-ops/colab).
"""
from __future__ import annotations

import calendar
import io
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_206 as c  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = c.ROOT
BASE206 = c.BASE
OUT = ROOT / "organic/runs/300-learner-ops/colab"
ENGINE = ROOT / "organic/runs/303-avx512/box/engine303.tgz"
TREE = ROOT   # whose code goes over the box's
NEEDS = None   # files that must be on the Mac before anything is asked for; None: 300's (exp 325 sets its own)
CAP, OPERATING, TOTAL = 2.0, 1.9, 50.0
RATE = 2.73   # units an hour of an L4 (measured, 206); a higher rate shown by Colab counts instead
HARD_MIN, NEED_MIN, ARMS_MIN = 42, 30, 22   # the longest a machine lives; the least worth opening one for; what the arms need
UPLOAD_MIN, COPY_MIN, GUARD_S, POLL_S, LOST_S = 8, 2, 600, 30, 300   # COPY_MIN: kept free for the last copy
TRIES, CALL_S = 3, {"guard": 40, "check": 75, "start": 240}   # seconds; the Mac waits 30 more for each
ALLOC_H, RETRY_S, LATE_S, CHECK_S = 1.75, 300, 300, 30   # wait for an L4 (the job's limit is 3 h); a request can succeed this late
CREATE_S = 600   # one request, the tool's own retry included

# Runs inside the colab tool's own Python: `colab new` with a machine ID we choose instead of a random one.
CREATE = """import sys, uuid
ID = uuid.UUID(sys.argv.pop(1))
uuid.uuid4 = lambda: ID
from colab_cli.cli import main
sys.argv[0] = "colab"
main()
"""
# The same command without the means to open a machine. The tool first looks up what is open under the ID (a GET); only if
# there is nothing does it ask for a machine (a POST). Here everything but a GET ends the command before it is sent.
NONE = "NO MACHINE UNDER THIS ID"
LOOK_ONLY = f"""from colab_cli.client import Client
_send = Client._issue_request
def get_only(self, endpoint, method="GET", *a, **k):
    if method.upper() != "GET":
        raise SystemExit("{NONE}")
    return _send(self, endpoint, method, *a, **k)
Client._issue_request = get_only
"""
LOOK = LOOK_ONLY + CREATE
# The tool still works the way both rely on (0.8.1 does): it looks up ID, takes the machine open under it, and asks for one
# only if there is none, which LOOK_ONLY stops. Nothing is sent to Colab.
CREATE_CHECK = LOOK_ONLY + f"""import types, uuid
ID = uuid.UUID(int=300)
uuid.uuid4 = lambda: ID
from colab_cli.client import Accelerator, Assignment, GetAssignmentResponse, Variant, uuid_to_web_safe_base64
from colab_cli.commands.session import assign_runtime
mine, sent = Assignment.model_construct(endpoint="mine"), []
def answer(found):
    def send(self, endpoint, method="GET", *a, **k):
        sent.append((method, endpoint))
        return found
    return send
def ask():
    client = Client(types.SimpleNamespace(domain="https://x", api="https://x", public_api="https://x"), None)
    return assign_runtime(client, variant=Variant.GPU, accelerator=Accelerator.L4, shape=None)
_send = answer(mine)
assert ask() is mine
_send = answer(GetAssignmentResponse.model_construct(token="t"))
try:
    ask()
    raise AssertionError("it did not ask for a machine")
except SystemExit as ex:
    assert str(ex) == "{NONE}", ex
assert [m for m, _ in sent] == ["GET", "GET"] and all(uuid_to_web_safe_base64(ID) in e for _, e in sent), sent
print("ok")
"""


def log(msg):
    print(f"[300-colab {c.now()}] {msg}", flush=True)


def colab_python():
    """The Python that the colab command runs in, from the command's first lines."""
    head = Path(c.COLAB).read_bytes()[:600].decode(errors="replace")
    m = re.search(r"(/[^\n'\"]*?/python[\d.]*)(?=['\"\s])", head)
    if not m:
        raise RuntimeError(f"can't tell which Python {c.COLAB} uses")
    return m[1]


def create_works():
    r = subprocess.run([colab_python(), "-c", CREATE_CHECK], capture_output=True, text=True, timeout=120)
    if r.stdout.strip() != "ok":
        raise RuntimeError(f"the colab tool has changed, so a late machine could not be found: {(r.stdout + r.stderr)[-400:]}")


class Units(c.Units):
    """206's ledger, with a try that was cut off counted for the most it can have used."""

    def __init__(self):
        super().__init__()
        last = self.d["sessions"][-1] if self.d["sessions"] else None
        if last and not last["closed"]:
            alive = time.time() - calendar.timegm(time.strptime(last["opened"], "%Y-%m-%dT%H:%M:%SZ"))
            longest = HARD_MIN / 60 if last.get("guarded", True) else c.CLOSE_H   # without its guard it lives as long as Colab lets it
            most = round(max(last["used"], min(alive / 3600, longest) * RATE), 2)
            log(f"the last try was cut off: counted as {most} units")
            last.update(used=most, closed="cut off", left=True)   # left: until it is known to be closed
            self.d["used_before"] = round(self.d["used_before"] + most, 2)
            self.save()
        self.left_open = next((x for x in reversed(self.d["sessions"]) if x.get("left")), None)

    def guard_set(self):
        self.guarded, self.contact = True, time.time()
        self.d["sessions"][-1]["guarded"] = True
        self.save()

    def open(self, name, balance, ident=None):
        super().open(name, balance)
        self.d["sessions"][-1].update(id=ident, guarded=False)
        self.save()

    def drop(self):
        """The last request opened nothing."""
        self.t0 = None
        self.d["sessions"].pop()
        self.save()

    def hard_min(self):
        """Minutes after the request at which the machine must be gone, whatever happens."""
        return min(HARD_MIN, (OPERATING - self.d["used_before"]) / max(RATE, self.rate if self.t0 else 0) * 60)

    def minutes(self):
        return (time.time() - self.t0) / 60


class Session(c.Session):
    def __init__(self, units, name=None, ident=None):
        super().__init__(units)
        self.name = name or f"x300-{time.strftime('%d%H%M%S')}"
        self.ident, self.asked = ident or str(uuid.uuid4()), 0.0

    def _new(self, code, timeout):
        env = dict(os.environ, COLAB_CLI_ASSIGN_RETRIES="1", COLAB_CLI_REQUEST_TIMEOUT="120")
        r = subprocess.run([colab_python(), "-c", code, self.ident, "--no-public-api", "new", "--gpu", c.GPU, "-s", self.name],
                           capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, r.stdout + r.stderr

    def create(self):
        """Asks for an L4 under this test's ID: a new machine, or the one that is already open under it."""
        self.made, self.asked = True, time.time()
        try:
            code, said = self._new(CREATE, CREATE_S)
        finally:
            self.asked = time.time()
        if code:
            raise RuntimeError(f"colab new exited {code}: {said[-400:]}")

    def look(self):
        """Is a machine open under this test's ID? If so the colab tool now knows it by our name. Never opens one."""
        code, said = self._new(LOOK, 150)
        if code and NONE not in said:
            raise RuntimeError(f"looking for our machine: {said[-300:]}")
        return not code

    def open(self):
        """Waits for a free L4. False: none within ALLOC_H hours."""
        end, tried = time.time() + 3600 * ALLOC_H, False
        while True:
            balance, _, active = c.usage()
            if active and not tried:
                raise RuntimeError("another Colab machine is open: its units could not be told apart from this test's")
            if balance < CAP:
                raise RuntimeError(f"only {balance} units on the account")
            if not active:   # so nothing asked for earlier has cost anything
                if tried:
                    self.units.drop()
                self.units.open(self.name, balance, self.ident)
            tried = True
            try:
                self.create()
                break
            except Exception as ex:
                log(f"no machine: {str(ex)[-300:]}")
            if time.time() + RETRY_S > end:
                return False
            t = time.time()
            while time.time() - t < RETRY_S:   # a machine that opens late is taken at once, not after the wait
                time.sleep(CHECK_S)
                try:
                    if c.usage()[2]:
                        break
                except Exception as ex:
                    log(f"usage: {str(ex)[-160:]}")
        _, rate, active = c.usage()
        self.units.note(balance, max(RATE, rate))
        self.units.save()
        if active > 1:
            raise RuntimeError("another Colab machine opened at the same time: closing ours, not that one")
        return True

    def gone(self):
        """After a stop that failed: True once no machine of this test is open and its last request can't bring one any more.
        False: ours is open, and can now be stopped by name."""
        while True:
            late = time.time() - self.asked < LATE_S   # before looking: a machine may open in between
            n = c.usage()[2]
            if n and self.look():
                return False
            if not late:
                if n:
                    log("a machine is open, but not this test's: left alone")
                return True
            time.sleep(CHECK_S)

    def close(self, quiet=False):
        """Closes this test's machine, also one that opened after its request had failed. Never another one."""
        if not self.made:
            return
        for _ in c.closing(self.units):
            try:
                c.cli("stop", "-s", self.name, timeout=60)
                break
            except Exception as ex:
                log(f"stop: {str(ex)[-200:]}")
            try:
                if self.gone():
                    break
            except Exception as ex:
                log(f"while closing: {str(ex)[-200:]}")
        else:
            self.units.save()
            raise SystemExit("[300-colab] COULD NOT CLOSE THE COLAB MACHINE: "
                             + (f"it closes itself {self.units.hard_min():.0f} minutes after its request at the latest; check"
                                if self.units.guarded else "it keeps using units; close it")
                             + " at colab.research.google.com > Manage sessions")
        self.made = False
        try:
            self.units.note(c.usage()[0], 0.0)
        except Exception:
            pass
        self.units.close()


def remote_script(to: Path):
    """colab_206_remote.py without its last line (the action it runs), then colab_300_remote.py."""
    lines = (HERE / "colab_206_remote.py").read_text().rstrip().split("\n")
    if 'os.environ["ACTION"]' not in lines[-1]:
        raise RuntimeError("colab_206_remote.py's last line is no longer the action table")
    to.write_text("\n".join(lines[:-1]) + "\n\n" + (HERE / "colab_300_remote.py").read_text())


def bundle(tar: Path):
    with tarfile.open(tar, "w:gz", compresslevel=6) as tf:
        tf.add(BASE206 / "box/box.tar.gz", arcname="box.tar.gz")
        for p in sorted((BASE206 / "box/libs").iterdir()):
            if p.name not in ("liborganic-torch.so", "liborganic.so"):
                tf.add(p, arcname=f"libs/{p.name}")
        with tarfile.open(ENGINE) as e:   # 303's library for every arm: with its switches off it plays as 206's does
            data = e.extractfile("base/libs/liborganic.so").read()
        for switch in (b"ORGANIC_LEANROW", b"ORGANIC_AVX512"):
            if switch not in data:
                raise RuntimeError(f"{ENGINE} has no {switch.decode()}")
        info = tarfile.TarInfo("libs/liborganic.so")
        info.size, info.mode = len(data), 0o755
        tf.addfile(info, io.BytesIO(data))
        # this tree's code over the box's (the box is from before --embed-select)
        for p in [*sorted((TREE / "organic").glob("*.py")), TREE / "organic/cloud/run_300.py"]:
            tf.add(p, arcname=f"new/{p.relative_to(TREE)}")
        tf.add(BASE206 / "run/latest.pt", arcname="new/organic/runs/206-long-horizon/run/latest.pt")


def upload(s, tar: Path, td: Path):
    end, parts = time.time() + 60 * UPLOAD_MIN, []
    with open(tar, "rb") as f:
        while b := f.read(c.PIECE):
            parts.append(td / f"x300_part_{len(parts):03d}")
            parts[-1].write_bytes(b)

    def put(p):
        for k in range(c.UP_TRIES):
            left = end - time.time()
            if left < 1 or units_over():
                raise RuntimeError(f"the upload did not finish in {UPLOAD_MIN} minutes")
            try:
                return c.cli("upload", "-s", s.name, str(p), f"/content/{p.name}", timeout=min(240, left))
            except Exception:
                if k == c.UP_TRIES - 1:
                    raise
                time.sleep(max(0, min(c.UP_WAIT_S * (k + 1), end - time.time())))
    ex = c.ThreadPoolExecutor(c.UP_AT_ONCE)
    try:
        list(ex.map(put, parts))
    finally:
        ex.shutdown(cancel_futures=True)


def units_over():
    return c.units.used() >= OPERATING or c.units.minutes() >= c.units.hard_min()


def fetch(s, tries=1):
    """Copies the results. The last copy gets several tries."""
    for k in range(tries):
        try:
            r = s.remote("sync", timeout=60)
            OUT.mkdir(parents=True, exist_ok=True)
            tgz = OUT / ".sync.tar.gz"
            c.cli("download", "-s", s.name, "/content/x300_sync.tar.gz", str(tgz), timeout=120)
            with tarfile.open(tgz) as tf:
                tf.extractall(OUT, filter="data")
            tgz.unlink()
            log(f"copied {r['files']} files")
            return True
        except Exception as ex:
            log(f"copy, try {k + 1} of {tries}: {str(ex)[-200:]}")
            time.sleep(min(5, POLL_S) if k + 1 < tries else 0)
    return False


def ask(s, action, **env):
    """A set-up call that is safe to repeat (a second guard only closes the machine as well). Calls to Colab hang at times,
    also on a working machine: about one in ten during 206's run, more on 23 Dec."""
    for k in range(TRIES):
        try:
            return s.remote(action, timeout=CALL_S[action], **env)
        except Exception as ex:
            log(f"{action}, try {k + 1} of {TRIES}: {str(ex)[-160:]}")
            if k == TRIES - 1 or units_over():
                raise


def run(s, tar):
    left = c.units.hard_min() - c.units.minutes()
    r = ask(s, "guard", GUARD_S=GUARD_S, HARD_H=f"{left / 60:.4f}")   # before anything else
    if not r["ok"]:
        raise RuntimeError(f"this machine can't close itself ({r['why']}): closed, nothing was run")
    c.units.guard_set()
    log(f"the machine closes itself in {left:.0f} minutes, or {GUARD_S / 60:.0f} without this Mac")
    r = ask(s, "check", GPU=c.GPU)
    if not r["ok"]:
        raise RuntimeError(r["why"])
    log(f"GPU check passed: {r['gpu']}, {r['threads']} threads")
    upload(s, tar, tar.parent)
    left = c.units.hard_min() - c.units.minutes() - COPY_MIN
    if left < ARMS_MIN:
        raise RuntimeError(f"set-up took too long: {left:.0f} minutes left, all the arms need {ARMS_MIN}")
    try:
        r = s.remote("start", timeout=CALL_S["start"], MINUTES=f"{left:.1f}")
        if not r["ok"]:
            raise RuntimeError(r["why"])
    except subprocess.TimeoutExpired:   # it may have started: never asked twice, the status calls below tell
        log("start: no answer in time; asking for its status")
    c.units.contact = time.time()
    log(f"arms started; at most {left:.0f} more minutes")
    last_ok, done = time.time(), 0
    while True:
        time.sleep(POLL_S)
        try:
            r = s.remote("status", timeout=60)
            last_ok = c.units.contact = time.time()
        except Exception as ex:
            log(f"no answer: {str(ex)[-160:]}")
            if time.time() - last_ok > LOST_S or units_over():
                return 2
            continue
        try:
            c.units.note(*c.usage()[:2])
        except Exception as ex:
            log(f"usage: {str(ex)[-160:]}")
        c.units.save()
        st = r["state"]
        over = st["phase"] == "done" or not r["alive"] or units_over()
        if st["done"] > done or over:
            done = st["done"]
            log(f"{done} arms run, {st.get('failed', 0)} of them failed, {c.units.used():.2f} units")
            copied = fetch(s, 4 if over else 1)
        if over:
            if st["phase"] != "done":
                log(r["tail"] or "out of units")
                return 2 if units_over() else 1
            if not copied:
                log("the results could not be copied")
            if st.get("failed") or st.get("skipped"):
                log(f"incomplete: {st.get('failed', 0)} arms failed, {st.get('skipped', 0)} not started")
            return 0 if copied and not st.get("failed") and not st.get("skipped") else 1


def main():
    if sys.argv[1:] == ["check"]:
        create_works()
        log("the colab tool can find a late machine, and look without opening one")
        return 0
    if sys.argv[1:]:   # never the paid test by a slip of the hand
        log(f"unknown arguments {sys.argv[1:]}: 'check', or none for the test itself")
        return 1
    c.awake()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    create_works()
    c.CAP, c.LEDGER, c.GUARD_S = CAP, OUT.parent / "colab_units.json", GUARD_S
    c.show = lambda *a, **k: None   # the tracker's Colab lane is 206's
    c.units = Units()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda n, _: sys.exit(f"signal {n}"))
    if old := c.units.left_open:   # an earlier try's machine may still be open: first of all, whatever this start goes on to do
        log(f"{old['name']} was not closed: making sure that it is")
        s = Session(c.units, old["name"], old.get("id"))
        s.made, s.asked = True, calendar.timegm(time.strptime(old["opened"], "%Y-%m-%dT%H:%M:%SZ"))
        s.close()
        del old["left"]
        c.units.save()
    spent = json.loads((BASE206 / "colab_units.json").read_text())["used"] if (BASE206 / "colab_units.json").exists() else 0.0
    if spent + CAP > TOTAL:
        log(f"206 has used {spent} units: {CAP} more would pass the {TOTAL} approved")
        return 2
    for need in NEEDS or [BASE206 / "box/box.tar.gz", BASE206 / "run/latest.pt", ENGINE]:
        if not need.exists():
            log(f"missing {need.relative_to(ROOT)}")
            return 1
    if c.units.hard_min() < NEED_MIN:
        log(f"{c.units.used():.2f} of {CAP} units used already: too little left for a whole test")
        return 2
    if (OUT / "result.json").exists():   # an earlier try's
        OUT.rename(OUT.with_name(f"colab_{int((OUT / 'result.json').stat().st_mtime)}"))
    with tempfile.TemporaryDirectory() as td:
        c.REMOTE = Path(td) / "colab_300_remote_full.py"
        remote_script(c.REMOTE)
        tar = Path(td) / "bundle.tar"
        bundle(tar)   # before a machine is open: a wrong engine or a missing file costs nothing
        s = Session(c.units)
        try:
            if not s.open():
                log("no L4 free")
                return 2
            return run(s, tar)
        finally:
            s.close()
            log(f"closed; {c.units.used():.2f} units used in all")


if __name__ == "__main__":
    sys.exit(main())

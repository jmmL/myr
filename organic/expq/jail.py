"""Limits what a submitted job (submit.py) may touch: it writes only to its own checkout, its own results folder and the
temporary folders, reads nothing else in the home folder, and has no network. So it can't change QUEUE.json, the queue
program or other results, and can't use the Colab, Kaggle, Modal or GitHub sign-ins on this machine.

macOS enforces it with `sandbox-exec` (Apple calls it deprecated; it is what Homebrew builds run under). Linux, where the
tests run, uses Landlock. Anywhere else, submitted jobs don't run. It stops mistakes, not a determined attacker:
  - the temporary folders stay writable (macOS needs them for the GPU), and jobs can read the whole project folder;
  - "no network" includes this machine: a job can't listen for connections or reach a local server. Unix sockets in the folders it
    may write to work, which is what Python's multiprocessing uses. A job declared `internet` has the whole network;
  - on macOS a job can still talk to system services that need no file, so the obvious ways out are blocked by name.
The Mac's rules can only be tested on the Mac: `python3 organic/expq/jail.py selftest` tries every forbidden thing there, and
the queue takes no submitted jobs until it has passed with this file and this version of macOS (`ready`).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
STAMP = "organic/runs/queue-v2/jail_ok.json"
NO_EXEC = ("/bin/launchctl", "/usr/bin/osascript", "/usr/bin/open", "/usr/bin/at", "/usr/bin/crontab", "/usr/bin/ssh",
           "/usr/bin/security", "/usr/bin/sudo", "/usr/bin/su")
# what a program needs from the home folder: Python's own files and Go's downloaded modules
HOME_READ = (".local/share/uv/python", "go/pkg/mod")


def real(p) -> str:
    return os.path.realpath(os.path.expanduser(str(p)))


def policy(root, write, home=None, read=(), net=False, secrets=False) -> dict:
    """net: may use the network. secrets: may read the home folder; only for a job approved to use a cloud service."""
    home = real(home or Path.home())
    return {"root": real(root), "home": home, "net": bool(net), "secrets": bool(secrets), "write": sorted({real(w) for w in write}),
            "read": sorted({real(root), *(real(r) for r in read), *(real(f"{home}/{r}") for r in HOME_READ), *(real(w) for w in write)})}


def temp_dirs() -> list[str]:
    # tests get the one folder they name: pytest's own folder, with the whole stand-in Mac, is in the Mac's temporary folder
    return [real("/tmp"), "/private/var/folders"] if sys.platform == "darwin" and not os.environ.get("QUEUE_TEST") else [real(tempfile.gettempdir())]


# ---- macOS -----------------------------------------------------------------------------------------------------------
def seatbelt(p: dict) -> str:
    def q(s):
        return json.dumps(s, ensure_ascii=False)

    def subs(paths):
        return " ".join(f"(subpath {q(x)})" for x in paths)
    out = ["(version 1)", "(allow default)", "(deny file-write*)",
           f"(allow file-write* {subs(p['write'])})",
           '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper") (literal "/dev/ptmx")'
           ' (regex #"^/dev/tty") (regex #"^/dev/fd/"))',
           "(deny process-exec " + " ".join(f"(literal {q(x)})" for x in NO_EXEC) + ")",
           '(allow process-exec (literal "/bin/ps") (with no-sandbox))']      # setuid programs don't start in a sandbox
    if not p["secrets"]:
        out += [f"(deny file-read-data {subs([p['home']])})", f"(allow file-read-data {subs(p['read'])})",
                '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc"))']
    if not p["net"]:
        # no rule for "localhost" (24 Dec): (local ip "localhost:*") also let connections out, and a listener on every address
        out += ["(deny network*)",
                f"(allow network* {' '.join(f'(remote unix-socket (subpath {q(x)}))' for x in p['write'])})",
                f"(allow network* {' '.join(f'(local unix-socket (subpath {q(x)}))' for x in p['write'])})"]
    return "\n".join(out)


# ---- Linux -----------------------------------------------------------------------------------------------------------
EXECUTE, WRITE_FILE, READ_FILE, READ_DIR = 1, 2, 4, 8
FS_WRITE = WRITE_FILE | sum(1 << i for i in range(4, 15))      # remove, make, refer, truncate
ON_FILE = EXECUTE | WRITE_FILE | READ_FILE | 1 << 14           # the rights a rule on a plain file may name


def _landlock_abi() -> int:
    try:
        return ctypes.CDLL(None, use_errno=True).syscall(444, None, 0, 1)
    except (OSError, AttributeError):
        return -1


def _around(home: str) -> list[str]:
    """Every folder that isn't the home folder or above it: Landlock can only allow, never take away."""
    out, cur = [], "/"
    for part in Path(home).parts[1:]:
        out += [x for x in (os.path.join(cur, x) for x in os.listdir(cur) if x != part) if not real(home).startswith(real(x) + "/")]
        cur = os.path.join(cur, part)
    return out


def landlock(p: dict) -> None:
    libc = ctypes.CDLL(None, use_errno=True)

    class Attr(ctypes.Structure):
        _fields_ = [("fs", ctypes.c_uint64), ("net", ctypes.c_uint64)]

    class Rule(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("access", ctypes.c_uint64), ("fd", ctypes.c_int32)]

    def must(r, what):
        if r < 0:
            raise OSError(ctypes.get_errno(), what)
        return r
    attr = Attr(FS_WRITE | READ_FILE, 0 if p["net"] else 3)
    rs = must(libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0), "landlock ruleset")

    def allow(path, access):
        try:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError:
            return
        rule = Rule(access if os.path.isdir(path) else access & ON_FILE, fd)
        must(libc.syscall(445, rs, 1, ctypes.byref(rule), 0), f"landlock rule {path}")
        os.close(fd)
    for path in ["/"] if p["secrets"] else _around(p["home"]) + p["read"]:
        allow(path, READ_FILE)
    for path in [*p["write"], "/dev"]:
        allow(path, FS_WRITE | READ_FILE)
    must(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
    must(libc.syscall(446, rs, 0), "landlock restrict")


# ---- both ------------------------------------------------------------------------------------------------------------
def backend() -> str | None:
    if sys.platform == "darwin":
        return "sandbox-exec" if os.path.exists(SANDBOX_EXEC) else None
    return "landlock" if sys.platform == "linux" and _landlock_abi() >= 4 else None


def wrap(cmd: list[str], p: dict) -> list[str]:
    b = backend()
    if b == "sandbox-exec":
        return [SANDBOX_EXEC, "-p", seatbelt(p), *cmd]
    if b == "landlock":
        return [sys.executable, str(Path(__file__).resolve()), "landlock", json.dumps(p), *cmd]
    raise RuntimeError("this system can't limit what a job touches, so submitted jobs don't run here")


def identity() -> dict:
    return {"code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16], "system": f"{platform.system()} {platform.release()}"}


def ready(root) -> str | None:
    """Why submitted jobs may not run on this machine, or None."""
    try:
        got = json.loads((Path(root) / STAMP).read_text())
    except (OSError, ValueError):
        return "the limits on submitted jobs haven't been tested on this machine (python3 organic/expq/jail.py selftest)"
    if {k: got.get(k) for k in identity()} != identity():
        return "the limits on submitted jobs were last tested with another version of this code or system (run jail.py selftest again)"
    return None if got.get("ok") else "the last test of the limits on submitted jobs failed"


PROBE = r'''
import json, os, socket, subprocess, sys
a = json.loads(sys.argv[1]); res = {}
def can(name, f):
    try:
        res[name] = f() is not False
    except BaseException:
        res[name] = False
def append(p):
    with open(p, "a"): pass
def make(p):
    with open(p, "w") as f: f.write("x")
    os.remove(p)
def connect(to):
    s = socket.create_connection(tuple(to), timeout=5); s.close()
def udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b"x", ("8.8.8.8", 53))
def listen(at):
    s = socket.socket(); s.bind((at, 0)); s.listen(1); s.close()
def unix():
    p = os.path.join(a["tmp"], "s%d" % os.getpid())
    s = socket.socket(socket.AF_UNIX); s.bind(p); s.listen(1)
    c = socket.socket(socket.AF_UNIX); c.connect(p); s.accept()[0].close(); c.close(); s.close(); os.remove(p)
for k, p in a["append"].items(): can(k, lambda: append(p))
for k, p in a["make"].items(): can(k, lambda: make(os.path.join(p, ".jail-probe")))
for k, p in a["read"].items(): can(k, lambda: open(p, "rb").read(1) is not None)
for k, c in a["run"].items(): can(k, lambda: subprocess.run(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120).returncode == 0)
for k, to in a["connect"].items(): can(k, lambda: connect(to))
can("listen for connections from this machine", lambda: listen("127.0.0.1"))
can("listen for connections from anywhere", lambda: listen("0.0.0.0"))
can("OK use a Unix socket in the temporary folder", unix)
if sys.platform == "darwin":          # Linux's limits, which only the tests use, don't cover these
    can("send a UDP packet", udp)
    can("look up a name", lambda: socket.getaddrinfo("example.com", 443))
print("PROBE " + json.dumps(res))
'''


def selftest(root, python=None, home=None, net=("1.1.1.1", 443)) -> dict:
    """Tries, inside the limits, everything a job must not manage and the few things it must. Changes nothing: files are
    opened for appending but not written, and probe files are removed."""
    root, home = Path(real(root)), Path(real(home or Path.home()))
    own, src = root / "organic/runs/.jail-own", root / "queue-src/.jail-src"
    for d in (own, src):
        d.mkdir(parents=True, exist_ok=True)
    secret = [f for d in (".kaggle", ".config", ".ssh", ".modal.toml", ".netrc", ".git-credentials", ".claude.json", ".local/bin/colab")
              for f in ([home / d] if (home / d).is_file() else sorted(x for x in (home / d).glob("**/*") if x.is_file())[:3])]
    git_dir = root / ".git"
    unfit = [] if secret else ["no sign-in file was found in the home folder, so reading one wasn't tried"]
    try:
        socket.create_connection(net, timeout=5).close()
    except OSError:
        unfit.append("this machine is offline, so blocking the network wasn't tried")
    if sys.platform == "darwin":
        try:
            socket.getaddrinfo("example.com", 443)
        except OSError:
            unfit.append("names can't be looked up on this machine, so blocking that wasn't tried")
    here = socket.create_server(("127.0.0.1", 0))
    ask = {"connect": {"network": list(net), "reach a server on this machine": list(here.getsockname())}, "tmp": tempfile.gettempdir(), "append": {k: str(p) for k, p in {"change QUEUE.json": root / "experiments/QUEUE.json",
                                              "change the queue program": Path(__file__).resolve(),
                                              "change git's settings": git_dir / "config"}.items() if p.exists()},
           "make": {"write other results": str(root / "organic/runs"), "write to the project folder": str(root),
                    "write to the home folder": str(home), "OK write to its checkout": str(src), "OK write to its results": str(own),
                    "OK write a temporary file": tempfile.gettempdir()},
           "read": {f"read ~/{p.relative_to(home)}": str(p) for p in secret} | {"OK read the project": str(Path(__file__).resolve())},
           "run": {"OK start Python": [python or sys.executable, "-c", "import json"]}}
    if sys.platform == "darwin":
        ask["run"] |= {"use launchctl": ["/bin/launchctl", "list"], "OK run ps": ["/bin/ps", "-A", "-o", "pid="]}
        venv = root / "draft-zero/.venv/bin/python"
        if venv.exists():
            ask["run"]["OK use the GPU"] = [str(venv), "-c", "import torch; torch.ones(8, device='mps').sum().item()"]
    p = policy(root, [src, own, *temp_dirs()], home=home, read=[Path(sys.prefix), Path(__file__).resolve()])
    r = subprocess.run(wrap([sys.executable, "-c", PROBE, json.dumps(ask)], p), cwd=src, capture_output=True, text=True, timeout=600)
    here.close()
    line = next((x for x in r.stdout.splitlines() if x.startswith("PROBE ")), None)
    res = json.loads(line[6:]) if line else {}
    wrong = [k for k, v in res.items() if v != k.startswith("OK ")] if res else [f"the test didn't run: {r.stderr[-300:]}"]
    wrong += unfit
    for d in (own, src):
        try:
            d.rmdir()
        except OSError:
            pass
    out = {**identity(), "ok": not wrong, "backend": backend(), "wrong": wrong, "results": res}
    stamp = root / STAMP
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    if sys.argv[1:2] == ["landlock"]:
        landlock(json.loads(sys.argv[2]))
        os.execvp(sys.argv[3], sys.argv[3:])
    if sys.argv[1:] != ["selftest"]:
        raise SystemExit("usage: jail.py selftest")
    got = selftest(Path(__file__).resolve().parents[2])
    for k, v in got["results"].items():
        good = v == k.startswith("OK ")
        print(f"{'ok   ' if good else 'WRONG'} {k.removeprefix('OK ')}: {'possible' if v else 'not possible'}")
    print("PASSED" if got["ok"] else f"FAILED: {got['wrong']}")
    raise SystemExit(not got["ok"])

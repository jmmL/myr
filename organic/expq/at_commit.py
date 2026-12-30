"""Runs one submitted job from its own checkout of the commit it named, inside the limits of jail.py.

    python3 organic/expq/at_commit.py JOB_ID        (started by the queue, from the project folder)

This part is the queue's own code and is trusted; the job's script runs inside the limits. Before anything of the job
runs, everything it names is checked again. If something is wrong it is refused (exit 90, a REFUSED line in the log).
  1. a fresh checkout of the commit in queue-src/JOB_ID (git's files only, and the engine's 33,000 only for a job that asks for them)
  2. links to what the job needs from outside git, after comparing hashes; its results folder; Python's packages
  3. the job's command, with a clean environment and an empty home folder, unless it was approved to use a cloud sign-in
  4. libraries it built move to organic/, never over an existing file; then the checkout is removed
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from expq import inputs, jail, sweep  # noqa: E402
from expq.store import atomic_write, file_lock, in_test_mode, load_queue, utc_now  # noqa: E402

REFUSED, NO_WORK = 90, 91
SRC = "queue-src"
ENGINE = "gorge-organic"          # the engine's folder in the commits of top/main since it moved there
HERE = "this commit"              # engine_source of a job that needs the engine its own commit holds
VENV = "draft-zero/.venv"
BUILT = "organic/runs/queue-v2/built.json"
KEEP_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "CORES", "QUEUE_JOB_ID", "QUEUE_JOB_ATTEMPT", "QUEUE_JOB_MEM_GB",
            "PYTORCH_MPS_HIGH_WATERMARK_RATIO", "PYTORCH_MPS_LOW_WATERMARK_RATIO", "QUEUE_TEST")
CLOUD_WRITE = (".config", ".cache", ".kaggle", ".modal.toml")      # where the cloud tools keep their state


class Refused(Exception):
    pass


def git(root: Path, *args: str, ok: bool = True) -> str:
    r = subprocess.run(["git", "-c", "gc.auto=0", *args], cwd=root, capture_output=True, text=True, errors="replace",
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if r.returncode and ok:
        raise Refused(f"git {args[0]}: {(r.stderr or r.stdout).strip()[-200:]}")
    return r.stdout


def built(root: Path) -> dict:
    try:
        return json.loads((root / BUILT).read_text())
    except (OSError, ValueError):
        return {}


def wrong_inputs(root: Path, job: dict, queued: bool = False) -> list[str]:
    """What is wrong with the job's `needs`. queued: the check at submission, when a library may still have to be built."""
    out = []
    for n in job.get("needs", []):
        p, want = n["path"], n.get("sha256")
        sweep.put_back_path(root, p)          # the clean-up may hold it in its bin
        if "from" in n:
            made = built(root).get(p)
            if queued and not (root / p).exists():
                continue
            if not made or made["job"] != n["from"]:
                out.append(f"{p} was not built by {n['from']}")
                continue
            want = made["sha256"]
        got = inputs.digest(root, p)
        if got is None:
            out.append(f"{p} is not on the Mac")
        elif got != want:
            out.append(f"{p} is not the file you named: its sha256 on the Mac is {got}")
    return out


def results_differ(root: Path, sha: str, results: str) -> list[str]:
    """Files the commit holds in the job's results folder that are different on the Mac."""
    out = []
    for ln in git(root, "ls-tree", "-r", sha, "--", results + "/").splitlines():
        blob, path = ln.split()[2], ln.split("\t", 1)[1]
        if (root / path).exists() and git(root, "hash-object", "--", path).strip() != blob:
            out.append(path)
    return out


def temp_prefix(jid: str) -> str:
    """Start of the name of a job's temporary folder. Short: macOS allows the path of a Unix socket 104 characters."""
    return f"mtgq-{hashlib.sha256(jid.encode()).hexdigest()[:8]}-"


def remove(root: Path, ck: Path) -> bool:
    """Take away one of our own checkouts. Links in it are removed, never followed."""
    if ck.parent != root / SRC or ck.is_symlink():
        raise ValueError(f"{ck} is not a checkout of the queue")
    git(root, "worktree", "remove", "--force", "--force", str(ck), ok=False)
    if ck.exists():
        shutil.rmtree(ck, ignore_errors=True)
        git(root, "worktree", "prune", ok=False)
    return not ck.exists()


def link(ck: Path, root: Path, rel: str) -> None:
    dst = ck / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.exists():
        raise Refused(f"{rel} is in the checkout already")
    dst.symlink_to(root / rel)


def prepare(root: Path, job: dict, ck: Path) -> None:
    why = jail.ready(root) if not in_test_mode() else None
    if why:
        raise Refused(why)
    if job.get("uses") and not job.get("approved"):
        raise Refused("it uses a cloud sign-in and nobody approved it")
    bad = wrong_inputs(root, job)
    if bad:
        raise Refused("; ".join(bad))
    differ = results_differ(root, job["commit"], job["results"])
    if differ:
        raise Refused(f"different on the Mac than in the commit: {', '.join(differ[:5])}")
    lay_out(root, job, ck)


def check_out(root: Path, sha: str, ck: Path, engine: bool) -> None:
    """A checkout of the commit. Without the engine's folder unless the job wants it: that is 33,000 files and 250 MB of the 41,000 and
    450. The files left out are marked in the checkout's own index, so git doesn't call them deleted; nothing in the repository's settings changes."""
    if engine or not git(root, "ls-tree", "--name-only", sha, "--", ENGINE + "/").strip():
        if engine and not git(root, "ls-tree", sha, "--", f"{ENGINE}/go.mod").strip():
            raise Refused(f"the commit holds no engine in {ENGINE}/")
        git(root, "worktree", "add", "-q", "--detach", str(ck), sha)
        return
    git(root, "worktree", "add", "-q", "--detach", "--no-checkout", str(ck), sha)
    git(ck, "read-tree", "HEAD")
    names = git(ck, "ls-files", "-z", "--", ENGINE)
    subprocess.run(["git", "update-index", "-z", "--skip-worktree", "--stdin"], cwd=ck, input=names, text=True, check=True, capture_output=True)
    git(ck, "checkout-index", "-q", "-a", "-u")


def lay_out(root: Path, job: dict, ck: Path) -> None:
    """The checkout a job runs in. Also used for a rehearsal (rehearse.py)."""
    sha, res = job["commit"], job["results"]
    if ck.exists() and not remove(root, ck):
        raise Refused(f"can't clear the old checkout {ck.name}")
    ck.parent.mkdir(exist_ok=True)
    src = job.get("engine_source")
    check_out(root, sha, ck, engine=src == HERE)
    if git(ck, "rev-parse", "HEAD").strip() != sha:
        raise Refused("the checkout is not at the commit it named")
    (root / res).mkdir(parents=True, exist_ok=True)
    if (ck / res).exists():          # files the commit holds there: the Mac has the same ones, or gets them now
        for f in sorted(p for p in (ck / res).rglob("*") if p.is_file()):
            to = root / f.relative_to(ck)
            if not to.exists():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, to)
        shutil.rmtree(ck / res)
    link(ck, root, res)
    for n in job.get("needs", []):
        link(ck, root, n["path"])
    if (root / VENV).exists() and not (ck / VENV).exists():
        link(ck, root, VENV)
    if src == HERE:
        (ck / "gorge-src").symlink_to(ENGINE)       # scripts find the engine under this name wherever it came from
    elif src:
        g = root / "gorge-dz"
        git(g, "fetch", "-q", "--no-tags", "private", f"+refs/heads/{src['branch']}:refs/expq/{src['branch']}")
        git(g, "merge-base", "--is-ancestor", src["commit"], f"refs/expq/{src['branch']}")
        git(root, "clone", "-q", "--shared", "--no-checkout", str(g), str(ck / "gorge-src"))
        git(ck / "gorge-src", "fetch", "-q", str(g), f"refs/expq/{src['branch']}")
        git(ck / "gorge-src", "checkout", "-q", "--detach", src["commit"])
    for d in (".home", ".home/bin"):
        (ck / d).mkdir()
    py = ck / ".home/bin/python3"        # the queue's own Python, wherever it lives: folders in the home folder leave the PATH
    py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    py.chmod(0o755)


def environment(root: Path, job: dict, ck: Path, tmp: str) -> dict:
    if job.get("uses"):              # approved on the Mac to use its sign-ins
        env = dict(os.environ)
    else:
        home = str(Path.home())
        env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
        env["PATH"] = os.pathsep.join([str(ck / ".home/bin"), *(p for p in env.get("PATH", "/usr/bin:/bin").split(os.pathsep) if not p.startswith(home))])
        env |= {"HOME": str(ck / ".home"), "GOPATH": str(ck / ".home/go"), "GOMODCACHE": f"{home}/go/pkg/mod", "GOPROXY": "off",
                "GOCACHE": str(root / SRC / ".go-build")}
    return env | {"TMPDIR": tmp, "QUEUE_SUBMITTED": "1"} | {k: str(v) for k, v in (job.get("run_env") or {}).items()}


def limits(root: Path, job: dict, ck: Path) -> dict:
    uses, home = bool(job.get("uses")), Path.home()
    write = [ck, root / job["results"], *jail.temp_dirs()]
    if job.get("builds_lib"):
        (root / SRC / ".go-build").mkdir(parents=True, exist_ok=True)
        write.append(root / SRC / ".go-build")
    if uses:
        write += [home / d for d in CLOUD_WRITE if (home / d).exists()]
    return jail.policy(root, write, read=[sys.prefix, sys.base_prefix], net=uses or bool(job.get("internet")), secrets=uses)


def publish(root: Path, job: dict, ck: Path) -> None:
    libs = job.get("builds_lib") or []
    for rel in [libs] if isinstance(libs, str) else libs:
        made, to = ck / rel, root / rel
        if made.is_symlink() or not made.is_file():
            raise Refused(f"the job ended well but didn't build {rel}")
        try:
            os.link(made, to)        # fails if the file is there: a library is never replaced
        except FileExistsError:
            raise Refused(f"{rel} is on the Mac already; libraries are never replaced") from None
        made.unlink()
        sha = inputs.digest(root, rel)
        with file_lock((root / BUILT).with_name("built.json.lock")):
            atomic_write(root / BUILT, json.dumps(built(root) | {rel: {"job": job["id"], "sha256": sha, "commit": job["commit"], "utc": utc_now()}}, indent=1))
        print(f"BUILT {rel} sha256 {sha}", flush=True)


def lines_of(root: Path, pattern: str) -> int:
    n = 0
    for f in glob.glob(str(root / pattern), recursive=True):
        with open(f, "rb") as fh:
            n += sum(1 for ln in fh if ln.strip())
    return n


def group() -> dict[int, int]:
    """{pid: parent} of the live processes in this process group."""
    ps = subprocess.Popen(["ps", "-axo", "pid=,ppid=,pgid=,stat="], stdout=subprocess.PIPE, text=True)
    rows = [ln.split() for ln in ps.communicate()[0].splitlines()]
    return {int(x[0]): int(x[1]) for x in rows if len(x) == 4 and int(x[0]) != ps.pid and int(x[2]) == os.getpgrp() and not x[3].startswith("Z")}


def stop_rest(before: dict[int, int]) -> int:
    """Stop what the job's script left running in the background: whatever is in our group and doesn't belong to the processes that
    were there before it (the queue's wrapper). A program that made a group of its own (setsid) is out of reach."""
    if os.getppid() not in before:        # ps failed: nobody can tell the wrapper from a leftover
        return 0

    def left():
        now, out = group(), []
        for pid in now:
            top = pid
            while top in now and top != os.getpid() and top not in before:
                top = now[top]
            if pid != os.getpid() and (top == os.getpid() or top not in before):
                out.append(pid)
        return out
    first = left()
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in left():
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        end = time.time() + 3
        while left() and time.time() < end:
            time.sleep(0.1)
    return len(first)


def results_kept(root: Path, job: dict, ck: Path) -> str | None:
    """None if the results folder is still the link to the real one. Else the script replaced it: save what it wrote, and say so."""
    there = ck / job["results"]
    if there.is_symlink() and os.path.realpath(there) == os.path.realpath(root / job["results"]):
        return None
    why = "the script removed its results folder (empty the folder instead of removing it)"
    if there.is_dir() and not there.is_symlink():
        to = root / job["results"] / f"rescued-{job['id']}-{int(time.time())}"
        shutil.copytree(there, to, symlinks=True)
        why += f"; what it wrote afterwards is in {to.relative_to(root)}"
    return why


def run(root: Path, job: dict) -> int:
    ck, tmp = root / SRC / job["id"], ""
    # the queue stops a whole process group; this process outlives the job's script by a moment, to clean up
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, lambda *_: None)
    try:
        prepare(root, job, ck)
        print(f"running commit {job['commit'][:10]} in {SRC}/{job['id']}", flush=True)
        tmp = tempfile.mkdtemp(prefix=temp_prefix(job["id"]), dir=jail.temp_dirs()[0])
        before = group()
        child = subprocess.Popen(jail.wrap([str(x) for x in job["run"]], limits(root, job, ck)), cwd=ck, env=environment(root, job, ck, tmp))
        rc = child.wait()
        rc = 128 - rc if rc < 0 else rc
        n = stop_rest(before)
        if n:
            print(f"stopped {n} processes the script left running", flush=True)
        gone = results_kept(root, job, ck)
        if gone:
            print(f"DID NO WORK: {gone}", flush=True)
            rc = NO_WORK
        if rc == 0:
            x = job.get("expect")
            if x and lines_of(root, x["lines"]) < x["min"]:
                print(f"DID NO WORK: {lines_of(root, x['lines'])} result lines in {x['lines']}, expected at least {x['min']}", flush=True)
                rc = NO_WORK
            else:
                publish(root, job, ck)
        stray = [f for f in git(ck, "ls-files", "-o", "-x", "__pycache__", "-x", ".home", "-x", "gorge-src", ok=False).splitlines()
                 if not (ck / f).is_symlink()]
        if stray:
            print(f"left behind in the checkout, so lost: {', '.join(stray[:10])}{' ...' if len(stray) > 10 else ''}", flush=True)
        return rc
    except (Refused, RuntimeError, ValueError, OSError) as exc:
        print(f"REFUSED: {exc}", flush=True)
        return REFUSED
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        if ck.exists() and not remove(root, ck):
            print(f"couldn't remove {SRC}/{job['id']}; the queue tries again later", flush=True)


def main() -> int:
    root = Path.cwd().resolve()
    job = next((j for j in load_queue(root / "experiments/QUEUE.json")["jobs"] if j["id"] == sys.argv[1]), None)
    if job is None or job.get("status") != "running" or os.environ.get("QUEUE_JOB_ID") != job["id"]:
        print("REFUSED: only the queue starts this, for a job it is running", flush=True)
        return REFUSED
    return run(root, job)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Upgrade what we depend on, test it, and keep it only if the tests still pass. No agent, no GitHub service.

    python3 tools/upgrade/upgrade.py --dry-run    # upgrade in scratch copies and test; commit and install nothing
    python3 tools/upgrade/upgrade.py              # the same, then push what passed (and upgrade Homebrew on a Mac)

Each part (web, Go, and everything in pixi.toml: Python, PyTorch, compilers, maths library) is upgraded in a fresh checkout of the branch it lives on. Its tests run before
and after; anything that newly fails keeps the old version, and nothing is pushed over a step that already fails.
Your own checkouts and installed environments are never touched, and packaged or running jobs carry their own copies.
What we run and why: docs/software.md. Only failures, and holes the scanners find, are reported.
"""
import argparse, datetime, fcntl, json, os, platform, re, shutil, signal, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((Path(__file__).parent / "config.json").read_text())
HOLD = CONFIG["hold"]
MAIN, ENGINE = "top/main", "gorge/claude/arena-next"
QUICK = ["organic/test_torch216.py", "organic/test_308.py", "organic/test_325_gae.py", "organic/test_334.py",
         "organic/test_analyze_191.py", "tools/test_quiet.py", "tools/test_software.py"]
report = []
held = []  # the lock file that stops the queue starting Mac jobs; children inherit it
OVERDUE_D, WARN_D, WAIT_H = 14, 21, 8


def kill_tree(pid):
    rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    kids = {}
    for child, parent in zip(rows[::2], rows[1::2]):
        kids.setdefault(int(parent), []).append(int(child))
    todo, tree = [pid], []
    while todo:
        tree.append(todo.pop())
        todo += kids.get(tree[-1], [])
    for p in tree:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass


def run(cmd, cwd=ROOT, check=True, env=None, timeout=3600):
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env={**os.environ, **(env or {})}, pass_fds=[f.fileno() for f in held])
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException:
        kill_tree(p.pid)
        p.wait()  # not communicate(): a helper we missed may keep the pipes open for good
        p.stdout.close()
        p.stderr.close()
        raise
    r = subprocess.CompletedProcess(cmd, p.returncode, out, err)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))} failed: {(r.stderr or r.stdout)[-600:]}")
    return r


def cutoff():
    return datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=CONFIG["min_age_days"])


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "upgrade-check"}), timeout=60) as r:
        return r.read().decode()


def num(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def newest_go(listing):
    return max(re.findall(r"go(\d+\.\d+\.\d+)\.linux-amd64", listing), key=num)


def new_failures(before, after):
    return sorted(after - before)


def whole_steps(names):
    """Failures that are a whole step, not single Go tests: they would hide anything newly broken in that step."""
    return sorted(n for n in names if n.startswith("step "))


def failures(steps, cwd, env=None):
    """The names of what failed: whole steps, and single Go tests and packages."""
    bad = set()
    for name, cmd in steps:
        r = run(cmd, cwd=cwd, check=False, env=env, timeout=7200)
        if r.returncode:
            # into the log, so a failure that only happens on this machine can be read afterwards
            print(f"--- {name} failed in {cwd}:\n{(r.stdout + r.stderr)[-6000:]}", flush=True)
            found = re.findall(r"^\s*--- FAIL: (\S+)|^FAIL\s+(\S+)", r.stdout, re.M)
            bad |= {a or b for a, b in found} or {f"step {name}"}
    return bad


# --- the parts: each has its branch, an upgrade and its tests

def lowered(old, new, direct):
    """Direct dependencies whose locked version would go down (npm's --before can do that to a very new release)."""
    a, b = (json.loads(t)["packages"] for t in (old, new))
    return sorted(k for k in a.keys() & b.keys() if "version" in a[k] and "version" in b[k]
                  and k.replace("node_modules/", "", 1) in direct and num(b[k]["version"]) < num(a[k]["version"]))


def web_upgrade(tree, majors):
    web = tree / "web"
    lock = (web / "package-lock.json").read_text()
    before = f"--before={cutoff().date()}"
    run(["npm", "update", before, "--no-audit", "--no-fund"], cwd=web)
    if majors:
        out = json.loads(run(["npm", "outdated", "--json", before], cwd=web, check=False).stdout or "{}")
        want = [f"{n}@{v['latest']}" for n, v in out.items()
                if f"npm:{n}" not in HOLD and num(v["latest"])[0] > num(v.get("current", v["latest"]))[0]]
        if want:
            run(["npm", "install", "--save-dev", *want, before, "--no-audit", "--no-fund"], cwd=web)


    pkg = json.loads((web / "package.json").read_text())
    down = lowered(lock, (web / "package-lock.json").read_text(), {*pkg.get("dependencies", {}), *pkg.get("devDependencies", {})})
    if down:
        raise RuntimeError(f"would downgrade {down[:5]}")


def web_tests(tree):
    web = tree / "web"
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=web)
    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        run(["npx", "playwright", "install", "chromium"], cwd=web)
    return failures([(s, ["npm", "run", s]) for s in ("check", "lint", "build")] + [("vitest", ["npx", "vitest", "run"])], web)


def go_upgrade(tree, majors):
    new = newest_go(get("https://proxy.golang.org/golang.org/toolchain/@v/list"))
    mod = tree / "go.mod"
    old = re.search(r"^toolchain go(\S+)", mod.read_text(), re.M)[1]
    if num(new) > num(old):
        mod.write_text(mod.read_text().replace(f"toolchain go{old}", f"toolchain go{new}"))


def go_tests(tree):
    env = {"GOCACHE": str(ROOT / "queue-src/.go-build")} if (ROOT / "queue-src").exists() else {}
    # the merge gate AGENTS.md requires, then gorge's own tests
    return failures([("engine check", [sys.executable, str(ROOT / "tools/engine_check.py"), str(tree)]),
                     ("go test", ["go", "test", "-timeout", "40m", "./..."])], tree, env)


def pins_upgrade(tree, majors):
    """The private repo's copies of the Go version (run scripts, cloud downloads) follow the engine's."""
    old = re.search(r'GO_VERSION = "go([^"]+)"', (tree / "organic/cloud/modal_app.py").read_text())[1]
    new = newest_go(get("https://proxy.golang.org/golang.org/toolchain/@v/list"))
    if num(new) > num(old):
        for f in run(["git", "grep", "-lF", old, "--", "organic/*.sh", "organic/cloud", "play/*.sh"], cwd=tree).stdout.split():
            (tree / f).write_text((tree / f).read_text().replace(old, new))


def software_upgrade(tree, majors):
    """Everything in pixi.toml to its latest stable release, and the files made from pixi.lock."""
    run(["pixi", "update"], cwd=tree)
    py = ["pixi", "run", "--locked", "python", "tools/software/check.py"]
    run([*py, "--write"], cwd=tree)
    r = run([*py, "--latest"], cwd=tree, check=False)
    said = r.stdout or r.stderr[-600:]
    if r.returncode and said not in report:
        report.append(said)  # held back by another package, an exception that has run out: a person should look, the upgrade goes on


def software_tests(tree):
    """Our quick tests in that environment (the graphics card is checked where the run starts)."""
    cmd = ["pixi", "run", "--locked", "python"]
    return failures([(f, cmd + (["-m", "pytest", "-q", f] if "\ndef test_" in (tree / f).read_text() else [f]))
                     for f in QUICK], tree)


def shell_tests(tree):
    return failures([(f, ["bash", "-n", f]) for f in run(["git", "ls-files", "--", "*.sh", ":!gorge-organic"], cwd=tree).stdout.split()], tree)


PARTS = [  # name, hold key, branch, upgrade, tests
    ("web packages", "web", ENGINE, web_upgrade, web_tests),
    ("Go toolchain", "go", ENGINE, go_upgrade, go_tests),
    ("Go version pins", "go", MAIN, pins_upgrade, shell_tests),
    ("Python, PyTorch, compilers and libraries", "software", MAIN, software_upgrade, software_tests),
]


def checkout(remote, branch, tree):
    """A scratch checkout of the branch as the remote has it now, through a ref nothing else writes."""
    ref = "refs/upgrade/" + branch
    run(["git", "fetch", "-q", "--no-write-fetch-head", remote, f"+{branch}:{ref}"])
    run(["git", "worktree", "add", "-q", "--detach", str(tree), ref])


def changed(tree):
    return run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=tree).stdout.strip()


def one_part(remote, scratch, name, branch, upgrade, tests, push):
    tree = scratch / re.sub(r"\W+", "-", name)
    checkout(remote, branch, tree)
    try:
        upgrade(tree, True)
        if not changed(tree):
            return
        run(["git", "checkout", "-q", "."], cwd=tree)
        before = tests(tree)
        if whole_steps(before):
            raise RuntimeError(f"already failing before any upgrade: {', '.join(whole_steps(before))}")
        for majors in (True, False):  # if the newest of everything fails, try without new major versions
            run(["git", "checkout", "-q", "."], cwd=tree)
            try:
                upgrade(tree, majors)
                bad = new_failures(before, tests(tree))
            except Exception as e:  # for one, a major version that npm cannot install
                bad = [str(e)[-300:]]
            if not bad:
                break
            report.append(f"{name}, {'newest of everything' if majors else 'without new major versions'}: "
                          f"newly fails: {', '.join(bad[:6])}")
        if bad or not changed(tree):
            return
        if push:
            run(["git", "commit", "-qam", f"upgrade: {name} (tests pass; tools/upgrade)"], cwd=tree)
            run(["git", "push", "-q", remote, f"HEAD:{branch}"], cwd=tree)  # fast-forward only; a moved branch waits a week
        else:
            print(f"would push {name} to {branch}:\n" + run(["git", "diff", "--stat"], cwd=tree).stdout)
    finally:
        run(["git", "worktree", "remove", "--force", str(tree)], check=False)


def scan(remote, scratch):
    """Free scanners. A scanner that can't run is reported, so silence means it looked."""
    tree = scratch / "scan"
    for label, branch, sub, cmd in (
            ("Python", MAIN, ".", ["uvx", "pip-audit", "--disable-pip", "--no-deps", "-r", "requirements-lock.txt"]),
            # until the Mac's jobs run from pixi.lock
            ("Python (the Mac's older environment)", MAIN, ".", ["uvx", "pip-audit", "--disable-pip", "--no-deps", "-r",
                                                               "experiments/notes/software-before-30-dec/draft-zero-venv.txt"]),
            ("web", ENGINE, "web", ["npm", "audit"]),
            ("Go", ENGINE, ".", ["go", "run", "golang.org/x/vuln/cmd/govulncheck@latest", "./..."])):
        try:
            checkout(remote, branch, tree)
            r = run(cmd, cwd=tree / sub, check=False)
            if r.returncode:
                report.append(f"{label} security scan:\n{(r.stdout + r.stderr)[-1200:]}")
        except Exception as e:
            report.append(f"{label} security scan did not run: {e}")
        finally:
            run(["git", "worktree", "remove", "--force", str(tree)], check=False)


def hold_queue():
    """Until this process and its children end, the queue starts no Mac job (organic/expq/store.upgrade_gate)."""
    path = ROOT / "experiments/.upgrade.lock"
    path.parent.mkdir(exist_ok=True)
    fh = path.open("a")
    for _ in range(60):  # the queue holds it for a moment each time it takes a job
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.append(fh)
            return True
        except BlockingIOError:
            time.sleep(1)
    fh.close()  # another upgrade run has it
    return False


def release_queue():
    while held:
        fh = held.pop()
        fcntl.flock(fh, fcntl.LOCK_UN)  # frees it even if a child that was left behind still has the file open
        fh.close()


def running_jobs():
    q = ROOT / "experiments/QUEUE.json"
    jobs = json.loads(q.read_text())["jobs"] if q.exists() else []
    return [j for j in jobs if str(j.get("status")).startswith("running")
            and not str(j.get("resource")).startswith(("kaggle", "modal"))]


def busy():
    """Is a queue job running on this Mac's copy of the project?"""
    return bool(running_jobs())


def ends_within(job, seconds):
    """Whether the job's own time limit ends it in time. False if that can't be told."""
    try:
        start = datetime.datetime.fromisoformat(job["started_utc"].replace("Z", "+00:00"))
        end = start + datetime.timedelta(hours=float(job["wall_cap_h"]))
    except (KeyError, ValueError, TypeError):
        return False
    return end <= datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)


def take_turn(age, wait=WAIT_H * 3600, step=60):
    """True once the queue is held and no Mac job runs. When overdue, wait for the running jobs to end,
    but only if their time limits say they will within the wait."""
    overdue = age is not None and age > OVERDUE_D
    if busy() and not (overdue and all(ends_within(j, wait) for j in running_jobs())):
        return False
    if not hold_queue():
        return False
    end = time.monotonic() + wait
    while busy():
        if not overdue or time.monotonic() > end:
            release_queue()
            return False
        time.sleep(step)
    return True


def brew(push):
    tools = [t for t in CONFIG["brew"] if f"brew:{t}" not in HOLD and shutil.which(t)]
    env = {"HOMEBREW_NO_INSTALL_CLEANUP": "1", "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK": "1"}
    run(["brew", "update", "--quiet"], env=env)
    plan = run(["brew", "upgrade", "--dry-run", *tools], env=env, check=False)
    text = plan.stdout + plan.stderr
    if re.search(r"(^|[\s/])(go|python@[\d.]+|llvm|openblas)([\s@]|$)", text, re.M):
        report.append(f"Homebrew: skipped, the upgrade would also change Go, Python, llvm or openblas:\n{text[-600:]}")
    elif push:
        run(["brew", "upgrade", *tools], env=env)
        for t in CONFIG["uv_tools"]:
            if run(["uv", "tool", "upgrade", t], check=False).returncode:
                report.append(f"uv tool upgrade {t} failed")
    else:
        print("Homebrew plan:\n" + text)


def tell(mac):
    if not report:
        return 0
    print("\n\n".join(report))
    if mac:
        log = Path.home() / "Library/Logs/mtgrl-upgrade.log"
        run(["osascript", "-e", f'display notification "{len(report)} problem(s), see {log.name}" with title "Upgrades"'], check=False)
    return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--if-due", action="store_true", help="do nothing if it ran to the end in the last 7 days")
    args = ap.parse_args()
    mac = platform.system() == "Darwin"
    try:
        upgrade_all(args, mac)
    except Exception as e:
        report.append(f"the upgrade run stopped: {e}")
    return tell(mac)


def upgrade_all(args, mac):
    stamp = ROOT / "experiments/.upgraded"
    age = (datetime.datetime.now().timestamp() - stamp.stat().st_mtime) / 86400 if stamp.exists() else None
    tried = stamp.with_name(".upgrade_tried")
    if args.if_due and (age is not None and age < 7
                        or tried.exists() and time.time() - tried.stat().st_mtime < 86400):
        return
    if age is None:  # never run: count from a week ago, so a Mac that is never idle still gets its turn
        stamp.parent.mkdir(exist_ok=True)
        stamp.touch()
        os.utime(stamp, (stamp.stat().st_atime, stamp.stat().st_mtime - 8 * 86400))
        age = 8
    if not take_turn(age):
        print("a queue job or another upgrade is running: nothing done")
        if age > OVERDUE_D and any(not j.get("started_utc") or not j.get("wall_cap_h") for j in running_jobs()):
            report.append("a running queue job has no start time or time limit, so the upgrade cannot wait it out")
        if age > WARN_D:
            report.append(f"upgrades have been skipped for {age:.0f} days: the Mac has not been free")
        return
    if not args.dry_run:
        tried.touch()  # held the queue: whatever happens now, not again for a day
    try:
        upgrade_parts(args, mac, stamp)
    finally:
        release_queue()


def upgrade_parts(args, mac, stamp):
    remotes = dict(re.findall(r"^(\S+)\s+(\S+) \(push\)", run(["git", "remote", "-v"]).stdout, re.M))
    remote = next((n for n, url in remotes.items() if "private-repo" in url), None)
    if not remote:
        raise RuntimeError("no remote for the private repository: nothing is ever pushed anywhere else")
    failed = set()
    with tempfile.TemporaryDirectory(prefix="upgrade-") as scratch:
        for name, key, branch, upgrade, tests in PARTS:
            if key in HOLD or key in failed:
                continue
            try:
                one_part(remote, Path(scratch), name, branch, upgrade, tests, not args.dry_run)
            except Exception as e:
                failed.add(key)  # the Go pins must not move if the engine's Go did not
                report.append(f"{name}: not upgraded: {e}")
            if any(r.startswith(name) for r in report):
                failed.add(key)
        scan(remote, Path(scratch))
    if mac and shutil.which("brew"):
        try:
            brew(not args.dry_run)
        except Exception as e:
            report.append(f"Homebrew: {e}")
    if not args.dry_run:
        stamp.parent.mkdir(exist_ok=True)
        stamp.touch()


if __name__ == "__main__":
    sys.exit(main())

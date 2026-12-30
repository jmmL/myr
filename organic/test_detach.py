"""exp 171: running detached from Claude sessions (start_detached.sh, supervise.sh, the attached check)."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from expq.detach import claude_ancestor  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

EXPQ = HERE / "expq"
EXP_QUEUE = HERE / "exp_queue.py"


def wait_for(cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def test_claude_ancestor_walk():
    ps = "\n".join([
        "  100     1 /Applications/Claude.app/Contents/MacOS/Claude",
        "  200   100 /bin/zsh -c source /Users/u/.claude/shell-snapshots/snapshot-zsh-1.sh && eval 'x'",
        "  300   200 python3 organic/exp_queue.py run",
        "  400     1 /bin/bash /private/tmp/claude-501/x/organic/expq/supervise.sh",
        "  500   400 python3 /private/tmp/claude-501/x/organic/exp_queue.py run",
        "  600     1 node /usr/local/bin/claude",
        "  700   600 python3 organic/exp_queue.py run",
    ])
    assert "shell-snapshots" in claude_ancestor(300, lambda: ps)
    assert claude_ancestor(500, lambda: ps) is None            # detached supervisor: "claude" in a path is fine
    assert claude_ancestor(400, lambda: ps) is None            # parent pid 1
    assert "pid 600" in claude_ancestor(700, lambda: ps)


def test_run_refuses_when_attached(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[])
    fake = tmp_path / "bin"
    fake.mkdir()
    # a parent whose program name says claude: the scheduler must refuse (exit 4) unless --allow-attached
    claude = fake / "claude"
    claude.write_text('#!/bin/bash\n"$@"\nexit $?\n')     # stays the scheduler's parent
    claude.chmod(0o755)
    e = dict(os.environ, QUEUE_TEST="1", QUEUE_TEST_ATTACHED_CHECK="1", QUEUE_TEST_HOST="quiet")
    base = [sys.executable, str(EXP_QUEUE), "run", *env.argv("--poll-s", "0.1"), "--until-empty"]
    r = subprocess.run([str(claude), *base], env=e, capture_output=True, text=True, timeout=60)
    assert r.returncode == 4, r.stderr
    assert "start_detached" in r.stderr
    r = subprocess.run([str(claude), *base, "--allow-attached"], env=e, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_start_detached_any_command(tmp_path):
    log = tmp_path / "d" / "out.log"
    r = subprocess.run([str(EXPQ / "start_detached.sh"), str(log), "--", "/bin/sh", "-c", "echo hi; sleep 30"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    pid = int(r.stdout.strip())
    try:
        out = subprocess.run(["ps", "-o", "ppid=,pgid=,sess=", "-p", str(pid)], capture_output=True, text=True).stdout
        ppid, pgid = out.split()[:2]
        assert ppid == "1" and int(pgid) != os.getpgid(0)      # parent launchd; own session (double fork)
        assert os.getsid(pid) != os.getsid(0)
        assert wait_for(lambda: "hi" in log.read_text())
    finally:
        os.killpg(os.getpgid(pid), signal.SIGKILL)


def _fake_scheduler(tmp_path, codes):
    """A stand-in for python3: exits with the next code from `codes` each time it is run."""
    seq = tmp_path / "codes"
    seq.write_text("\n".join(map(str, codes)) + "\n")
    fake = tmp_path / "fakepy"
    fake.write_text(f'#!/bin/bash\necho "run $*" >> {tmp_path}/runs\nc=$(head -1 {seq}); tail -n +2 {seq} > {seq}.n; mv {seq}.n {seq}\n'
                    f'exit "${{c:-0}}"\n')
    fake.chmod(0o755)
    return fake


@pytest.mark.parametrize("codes,expect_runs,expect_rc", [([137, 3, 0], 3, 0), ([1, 4], 2, 4), ([2], 1, 2)])
def test_supervise_restarts_on_crash_and_stops_on_clean_exit(tmp_path, codes, expect_runs, expect_rc):
    fake = _fake_scheduler(tmp_path, codes)
    log = tmp_path / "sup.log"
    e = dict(os.environ, QUEUE_PYTHON=str(fake), SUPERVISE_LOG=str(log), SUPERVISE_RESTART_S="0.1")
    r = subprocess.run(["/bin/bash", str(EXPQ / "supervise.sh"), "--poll-s", "1"], env=e, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == expect_rc, log.read_text()
    runs = (tmp_path / "runs").read_text().splitlines()
    assert len(runs) == expect_runs and all("exp_queue.py run --poll-s 1" in x for x in runs)


def test_job_survives_killing_the_schedulers_parent(tmp_path):
    """Archiving a Claude session kills its process tree: the scheduler dies, its jobs (own sessions) must not."""
    env = QueueEnv.create(tmp_path, jobs=[{"id": "m", "exp_id": "x", "approved": True, "status": "pending",
                                           "resource": "mac-cpu", "command": ["sleep", "30"], "wall_cap_h": 0.02,
                                           "cores": 2, "mem_gb": 2}])
    e = dict(os.environ, QUEUE_TEST="1", QUEUE_TEST_HOST="quiet")
    log = (tmp_path / "sched.log").open("a")
    parent = subprocess.Popen(["/bin/bash", "-c", '"$@"; sleep 60', "sh", "nice", "-n", "19", sys.executable,
                               str(EXP_QUEUE), "run", *env.argv("--poll-s", "0.1")],
                              stdout=log, stderr=subprocess.STDOUT, env=e, start_new_session=True)
    job_pid = None
    try:
        assert wait_for(lambda: env.job("m").get("status") == "running" and env.job("m").get("pid"))
        job_pid = env.job("m")["pid"]
        os.killpg(parent.pid, signal.SIGKILL)                   # parent shell + scheduler, like a session close
        parent.wait()
        time.sleep(0.5)
        assert alive(job_pid)
    finally:
        if parent.poll() is None:
            os.killpg(parent.pid, signal.SIGKILL)
        if job_pid:
            try:
                os.killpg(job_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

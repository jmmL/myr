"""Tests for the post-write-up cleanup of build output (organic/expq/cleanup.py). Everything runs in a temp root."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq import cleanup, scheduler  # noqa: E402
from expq.interfaces import Plan  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

HDR = "exp_id\tdate\tagent\tlane\tstatus\thypothesis\n"
E1 = "2026-12-01_201_done"        # written up, nothing references its output
E2 = "2026-12-01_202_open"        # still needs-writeup
E3 = "2026-12-01_203_busy"        # written up but has a pending job
E4 = "2026-12-01_204_crowned"     # written up; dylib named by CROWNED_BOT.md
E5 = "2026-12-01_205_used"        # written up; box referenced by another report, libs by a queue spec's parent dir


def touch(p: Path, n: int = 1000) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    return p


def git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def world(tmp_path):
    jobs = [{"id": "203-x", "exp_id": E3, "status": "pending", "approved": True, "resource": "mac-cpu",
             "command": ["true"]}]
    env = QueueEnv.create(tmp_path / "root", jobs=jobs)
    r = env.root
    rows = [(E1, "keep"), (E2, "needs-writeup"), (E3, "diagnostic"), (E4, "keep"), (E5, "discard")]
    (r / "experiments" / "INDEX.tsv").write_text(HDR + "".join(f"{e}\t2026-12-01\ta\tl\t{s}\th\n" for e, s in rows))
    for e, _ in rows:
        (r / "experiments" / f"{e}.md").write_text(f"# {e}\n")
    # E1's own report names its dylib: that doesn't keep it
    (r / "experiments" / f"{E1}.md").write_text(f"# {E1}\nbuilt organic/liborganic-201.dylib\n")
    for n in ("201", "201b", "202", "203", "204", "205"):
        touch(r / "organic" / f"liborganic-{n}.dylib")
    touch(r / "organic" / "liborganic-2010.dylib")           # another number: never matched
    rd = r / "organic" / "runs" / "201-done"
    touch(rd / "box.tar.gz", 5000)
    touch(rd / "kaggle" / "box-a5.tar.gz", 3000)
    touch(rd / "ubuntu24_libs" / "liborganic.so", 2000)
    touch(rd / "ubuntu24_libs" / "libgfortran.so.5", 100)
    touch(rd / "ubuntu24_libs" / "liborganic.h", 10)
    touch(rd / "ubuntu24_libs" / "util.log", 7)
    touch(rd / "ubuntu24_libs" / "BUILD_INFO", 7)
    touch(rd / "final.pt", 4000)
    touch(rd / "results.jsonl", 4000)
    touch(rd / "run.log", 4000)
    touch(r / "organic" / "run_201.sh").write_text("lib=organic/liborganic-201.dylib\n")  # own script: no pin
    (r / "CROWNED_BOT.md").write_text("Needs `organic/liborganic-204.dylib`\n")
    rd5 = r / "organic" / "runs" / "205-used"
    touch(rd5 / "box.tar.gz")
    touch(rd5 / "kaggle" / "ubuntu24_libs" / "liborganic.so")
    (r / "experiments" / "2026-12-01_206_other.md").write_text("reuses runs/205-used/box.tar.gz\n")
    (r / "experiments" / "queue_specs").mkdir()
    (r / "experiments" / "queue_specs" / "x.json").write_text('{"command": "ls organic/runs/205-used/kaggle"}')
    (r / "organic" / "other.py").write_text("print('liborganic-205.dylib')\n")
    return env


def rels(res, root):
    return sorted(c.rel(root) for c in res.candidates)


def test_scan_picks_only_build_output_of_written_up_experiments(world):
    r = world.root
    res = cleanup.scan(r, world.queue)
    assert rels(res, r) == ["organic/liborganic-201.dylib", "organic/liborganic-201b.dylib",
                            "organic/runs/201-done/box.tar.gz", "organic/runs/201-done/kaggle/box-a5.tar.gz",
                            "organic/runs/201-done/ubuntu24_libs"]
    kept = {k.path: k.reason for k in res.kept}
    assert "crowned" in kept["organic/liborganic-204.dylib"]
    assert "pending/running" in kept["organic/liborganic-203.dylib"]
    assert "report 2026-12-01_206_other.md" in kept["organic/runs/205-used/box.tar.gz"]
    assert "folder above" in kept["organic/runs/205-used/kaggle/ubuntu24_libs"]
    assert "code organic/other.py" in kept["organic/liborganic-205.dylib"]
    assert not any("202" in p for p in kept)            # needs-writeup: not even considered


def test_worktree_only_when_clean_and_pushed(world, tmp_path):
    r = world.root
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    git("init", "--bare", "-q", str(origin), cwd=tmp_path)
    git("init", "-q", str(repo), cwd=tmp_path)
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "--allow-empty", "-qm", "a", cwd=repo)
    git("remote", "add", "origin", str(origin), cwd=repo)
    git("worktree", "add", "-q", "-b", "claude/201-x", str(r / "wt-201"), cwd=repo)
    git("worktree", "add", "-q", "-b", "claude/201-y", str(r / "wt-dirty"), cwd=repo)
    res = cleanup.scan(r, world.queue)
    kept = {k.path: k.reason for k in res.kept}
    assert "not pushed" in kept["wt-201"] and "not pushed" in kept["wt-dirty"]
    git("push", "-q", "origin", "claude/201-x", "claude/201-y", cwd=repo)
    (r / "wt-dirty" / "f.txt").write_text("edit")
    res = cleanup.scan(r, world.queue)
    assert "wt-201" in rels(res, r)
    assert "uncommitted" in {k.path: k.reason for k in res.kept}["wt-dirty"]
    (r / "wt-201" / ".gitignore").write_text("runs/\n*.pyc\n")
    git("add", ".gitignore", cwd=r / "wt-201")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b", cwd=r / "wt-201")
    git("push", "-q", "origin", "claude/201-x", cwd=repo)
    touch(r / "wt-201" / "x.pyc")
    assert cleanup.worktree_safe(r / "wt-201") is None
    touch(r / "wt-201" / "runs" / "scores.txt")             # git would delete ignored files without a word
    assert "ignored files" in cleanup.worktree_safe(r / "wt-201")
    assert "own" in cleanup.worktree_safe(repo)


def test_scheduler_heartbeat_and_cleanup_pass(world, monkeypatch):
    from expq import sweep
    started = []

    class Done:
        returncode = 0

        def poll(self):
            return 0
    monkeypatch.setattr(sweep, "start", lambda root, queue, why: started.append(why) or Done())
    monkeypatch.setattr(sweep, "in_the_way", lambda *a: None)
    lines = []
    data = json.loads(world.queue.read_text())
    data["defaults"]["cleanup"] = {"enabled": True}
    world.queue.write_text(json.dumps(data))
    s = scheduler.Scheduler(world.queue, world.locks, world.audit_lock, world.root, poll_s=0.05,
                            legacy_ps_fn=lambda: "", out=lines.append)
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=1000.0)
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=1100.0)   # within both intervals: silent
    assert sum("heartbeat" in m for m in lines) == 1
    assert started == ["timer"]
    assert (world.root / "organic" / "liborganic-201.dylib").exists()
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=1000.0 + scheduler.Scheduler.HEARTBEAT_S)
    assert sum("heartbeat" in m for m in lines) == 2
    sweep.atomic_write(world.root / sweep.OWN / "sweep.json", json.dumps({"last_ts": time.time()}))      # it swept just now
    n = len(started)
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=5000.0)
    assert len(started) == n
    sweep.note_end(world.root, {"id": "201-x", "log_path": "organic/runs/201-done/q.log"})
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=9000.0)
    assert started[n:] == ["job"]
    data["defaults"]["cleanup"] = {"enabled": False}
    world.queue.write_text(json.dumps(data))
    s.housekeeping(Plan(starts=(), reservations=(), notes=()), now=13000.0)
    assert len(started) == n + 1


# ---- exp 242: specs, finished reports, crown record, kcmd boxes ---------------------------------------------------
def _spec(r: Path, name: str, jobs: list[dict]) -> Path:
    p = r / "experiments" / "queue_specs" / name
    p.write_text(json.dumps({"jobs": jobs}))
    return p


def _set_jobs(world, jobs: list[dict]) -> None:
    data = json.loads(world.queue.read_text())
    data["jobs"] += jobs
    world.queue.write_text(json.dumps(data))


def test_queue_spec_pins_only_while_its_jobs_are_pending_or_running(world):
    r = world.root
    # another experiment's spec reuses 201's library
    _spec(r, "210_jobs.json", [{"id": "210-run", "command": ["x", "organic/liborganic-201b.dylib"]}])
    _set_jobs(world, [{"id": "210-run", "exp_id": "2026-12-01_210_reuse", "status": "done", "approved": True,
                       "resource": "mac-cpu", "command": ["true"]}])
    assert "organic/liborganic-201b.dylib" in rels(cleanup.scan(r, world.queue), r)    # all its jobs done
    data = json.loads(world.queue.read_text())
    next(j for j in data["jobs"] if j["id"] == "210-run")["status"] = "pending"
    world.queue.write_text(json.dumps(data))
    kept = {k.path: k.reason for k in cleanup.scan(r, world.queue).kept}
    assert "queue spec" in kept["organic/liborganic-201b.dylib"]


def test_queue_spec_not_yet_added_pins_only_while_fresh(world):
    r = world.root
    p = _spec(r, "209_new.json", [{"id": "209-new", "command": ["x", "organic/liborganic-201b.dylib"]}])
    kept = {k.path: k.reason for k in cleanup.scan(r, world.queue).kept}
    assert "queue spec" in kept["organic/liborganic-201b.dylib"]
    old = p.stat().st_mtime - cleanup.SPEC_FRESH_S - 60
    import os
    os.utime(p, (old, old))
    assert "organic/liborganic-201b.dylib" in rels(cleanup.scan(r, world.queue), r)
    assert cleanup.spec_pins(p, "not json", {}) and cleanup.spec_pins(p, '{"command": "x"}', {})


def test_finished_experiments_reports_and_notes_do_not_pin(world):
    r = world.root
    idx = r / "experiments" / "INDEX.tsv"
    idx.write_text(idx.read_text() + "2026-12-01_207_finished\t2026-12-01\ta\tl\tdiscard\th\n"
                   "2026-12-01_208_planned\t2026-12-01\ta\tl\tplanned\th\n")
    (r / "experiments" / "2026-12-01_207_finished.md").write_text("used organic/liborganic-201b.dylib\n")
    (r / "experiments" / "REVIEW_2026-12-01.md").write_text("remove runs/201-done/box.tar.gz\n")
    res = cleanup.scan(r, world.queue)
    assert {"organic/liborganic-201b.dylib", "organic/runs/201-done/box.tar.gz"} <= set(rels(res, r))
    (r / "experiments" / "2026-12-01_208_planned.md").write_text("will reuse organic/liborganic-201b.dylib\n")
    kept = {k.path: k.reason for k in cleanup.scan(r, world.queue).kept}
    assert kept["organic/liborganic-201b.dylib"] == "referenced by report 2026-12-01_208_planned.md"


def test_crowned_libraries_are_never_candidates(world):
    r = world.root
    (r / "CROWNED_BOT.md").write_text("Library: liborganic-204 on the Mac (gorge claude/204-x)\n")   # no .dylib
    (r / "organic" / "crown_a9.json").write_text('{"_doc": "needs organic/liborganic-201b.dylib"}')
    res = cleanup.scan(r, world.queue)
    kept = {k.path: k.reason for k in res.kept}
    assert "crowned" in kept["organic/liborganic-204.dylib"] and "crowned" in kept["organic/liborganic-201b.dylib"]
    assert "organic/liborganic-201.dylib" in rels(res, r)


def test_kcmd_boxes_of_finished_experiments(world):
    r = world.root
    k = r / "organic" / "runs" / "kcmd"
    touch(k / "201-box" / "box.tar.gz", 6000)
    touch(k / "201-box" / "box.list", 60)
    touch(k / "201-box" / "kaggle_adapter.log", 6)
    touch(k / "201p-box" / "box.tar.gz", 600)
    touch(k / "205-box" / "box.tar.gz", 600)
    touch(k / "17x-box" / "box.tar.gz", 600)
    touch(k / "17x-box" / "libs-17x" / "ubuntu24_libs_a5" / "liborganic.so", 600)
    touch(k / "202-box" / "box.tar.gz", 600)                               # 202 still needs-writeup
    (r / "organic" / "run_201.sh").write_text("D=organic/runs/kcmd/201-box\n")      # own script: no pin
    (r / "organic" / "cloud").mkdir(parents=True, exist_ok=True)
    (r / "organic" / "cloud" / "modal_x.py").write_text('B = "organic/runs/kcmd/205-box"\n')
    (r / "organic" / "kcmd_tool.py").write_text('K = ROOT / "organic/runs/kcmd"\n')  # the box root pins nothing
    res = cleanup.scan(r, world.queue)
    got = rels(res, r)
    assert {"organic/runs/kcmd/201-box/box.tar.gz", "organic/runs/kcmd/201-box/box.list",
            "organic/runs/kcmd/201p-box/box.tar.gz"} <= set(got)
    assert not any("17x" in g or "202-box" in g or "205-box" in g or g.endswith(".log") for g in got)
    kept = {k_.path: k_.reason for k_ in res.kept}
    assert "modal_x.py" in kept["organic/runs/kcmd/205-box/box.tar.gz"]


def test_scripts_that_pending_jobs_run_pin_what_they_name(world):
    r = world.root
    (r / "organic" / "run_201.sh").write_text("lib=organic/liborganic-201b.dylib\n")   # 201's own script
    assert "organic/liborganic-201b.dylib" in rels(cleanup.scan(r, world.queue), r)
    _set_jobs(world, [{"id": "211-reuse", "exp_id": "2026-12-01_211_reuse", "status": "pending", "approved": True,
                       "resource": "mac-cpu", "command": ["bash", "organic/run_201.sh", "match"]}])
    kept = {k.path: k.reason for k in cleanup.scan(r, world.queue).kept}
    assert "queue job" in kept["organic/liborganic-201b.dylib"]

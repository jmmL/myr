"""Tests for the clean-up that runs by itself (organic/expq/sweep.py): above all, what it must leave alone."""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq import at_commit, hostmem, submit, sweep  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402

DONE, OPEN = "2026-12-01_201_done", "2026-12-01_202_open"
ALL = list(sweep.KINDS)
RUN = "organic/runs/201-done"


def git(*a, cwd):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout


class World:
    def __init__(self, base: Path):
        self.env = QueueEnv.create(base / "root", defaults={"cleanup": {"enabled": True, "apply": True, "kinds": ALL}})
        self.root, self.queue = self.env.root, self.env.queue
        self.busy = None
        self.opened = {"/nothing"}
        self.write("experiments/INDEX.tsv", "exp_id\tstatus\tobserved\n" + f"{DONE}\tkeep\tit won\n{OPEN}\trunning\t\n")
        self.write(f"experiments/{DONE}.md", "# done\n")
        self.write(f"experiments/{OPEN}.md", "# open\n")
        self.write("CROWNED_BOT.md", "Network organic/runs/305-crown-206/final/net.orgw, library organic/liborganic-297.dylib\n")
        self.write("experiments/cleanup_keep.tsv", "path\twhy\norganic/runs/206-long-horizon\ta9's saves\n")
        self.write(".gitignore", "*/runs/\n*.dylib\n__pycache__/\n/experiments/QUEUE*\n*.pt\n*.lock\n")
        git("init", "-q", cwd=self.root)
        self.commit()

    def commit(self):
        git("add", "-A", cwd=self.root)
        git("commit", "-qm", "x", "--allow-empty", cwd=self.root)

    def write(self, rel, data="x" * 20000):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def jobs(self, *jobs):
        d = json.loads(self.queue.read_text())
        d["jobs"] = [{"approved": True, "resource": "mac-cpu", **j} for j in jobs]
        self.queue.write_text(json.dumps(d))

    def config(self, **kw):
        d = json.loads(self.queue.read_text())
        d["defaults"]["cleanup"].update(kw)
        self.queue.write_text(json.dumps(d))

    def sweeper(self):
        return sweep.Sweeper(self.root, self.queue, out=lambda m: None, busy=lambda: self.busy, opened=lambda: self.opened)

    def sweep(self, why="timer"):
        return self.sweeper().sweep(why)

    def scan(self):
        res, _ = sweep.scan(self.root, self.queue, opened=lambda: self.opened)
        return {i.path: i.kind for i in res.go}, {i.path: i.why for i in res.doubtful}

    def there(self, rel):
        return os.path.lexists(self.root / rel)


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setattr(sweep, "SETTLED_S", -5.0)
    monkeypatch.setattr(sweep, "MIN_BYTES", {"unpacked": 0, "cache": 0})
    monkeypatch.setattr(sweep, "CHECK_S", 0.0)
    monkeypatch.setattr(hostmem, "probe_disk", lambda p: (100.0, 0.5))
    return World(tmp_path)


def lib(w, n="201"):
    return w.write(f"organic/liborganic-{n}.dylib")


# ---- nothing goes unless asked for ---------------------------------------------------------------------------------------
def test_lists_only_until_a_kind_is_named(w):
    lib(w)
    for cfg in ({"kinds": []}, {"kinds": ["save"]}, {"kinds": ALL, "apply": False}):
        w.config(**cfg)
        r = w.sweep()
        assert w.there("organic/liborganic-201.dylib") and r["removed"] == {} and r["could_go"]["dylib"]["n"] == 1
    w.config(apply=True)
    assert w.sweep()["removed"]["dylib"]["n"] == 1 and not w.there("organic/liborganic-201.dylib")


def test_the_off_switch(w):
    lib(w)
    w.config(enabled=False)
    assert w.sweep()["stopped"] == "switched off" and w.there("organic/liborganic-201.dylib")
    assert sweep.due(w.root, w.queue, {"enabled": False, "interval_s": 1}, time.time()) is None
    w.queue.write_text("{broken")
    assert not sweep.cleanup.cleanup_config(w.queue)["enabled"]
    for odd in ({"enabled": "false"}, {"enabled": 0}, {"enabled": None}, {"enabled": []}, False, None, "off"):
        w.queue.write_text(json.dumps({"jobs": [], "defaults": {"cleanup": odd}}))
        assert not sweep.cleanup.cleanup_config(w.queue)["enabled"], odd
    w.queue.write_text(json.dumps({"jobs": [], "defaults": {"cleanup": {"bin_h": None, "kinds": 5, "interval_s": "x", "after_job_gb": -1}}}))
    c = sweep.cleanup.cleanup_config(w.queue)
    assert (c["bin_h"], c["kinds"], c["interval_s"], c["after_job_gb"]) == (24, [], 43200, 0.5)


def test_a_clock_set_back(w):
    (w.root / sweep.OWN).mkdir(parents=True)
    (w.root / sweep.OWN / "sweep.json").write_text(json.dumps({"last_ts": time.time() + 9e6}))
    assert sweep.due(w.root, w.queue, {"enabled": True, "interval_s": 43200}, time.time()) == "timer"


def test_the_list_command_changes_nothing(w, capsys):
    lib(w)
    before = sorted(str(p) for p in w.root.rglob("*"))
    assert q.main(w.env.argv("cleanup")) == 0
    assert "liborganic-201" in capsys.readouterr().out
    assert sorted(str(p) for p in w.root.rglob("*") if "__pycache__" not in str(p)) == before


def test_gos_cache_is_measured_and_left_alone(w, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("GOCACHE", raising=False)
    assert w.sweep()["go_cache_bytes"] is None
    f = tmp_path / "home/Library/Caches/go-build/ab/x-d"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x" * 100_000)
    assert w.sweep()["go_cache_bytes"] >= 100_000 and f.exists()
    monkeypatch.setattr(sweep, "go_cache_bytes", lambda tick: (_ for _ in ()).throw(sweep.MakeWay("a game")))
    r = w.sweep()
    assert r["go_cache_bytes"] >= 100_000 and "stopped" not in r
    monkeypatch.undo()
    assert q.main(w.env.argv("cleanup")) == 0


# ---- the bin -----------------------------------------------------------------------------------------------------------------
def guard(w):
    return sweep.scan(w.root, w.queue, opened=lambda: w.opened)[1]


def age_bin(w):
    w.config(bin_h=1e-9)


def test_bin_restore_and_emptying(w):
    p = lib(w)
    data = p.read_bytes()
    w.sweep()
    s = w.sweeper()
    assert s.empty_old(guard(w)) == 0 and s.bin()                                # a day in the bin
    assert q.main(w.env.argv("cleanup", "--restore", s.bin()[0].name)) == 0
    assert p.read_bytes() == data and not s.bin()
    w.sweep()
    assert p.exists() and "out of the bin" in w.scan()[1]["organic/liborganic-201.dylib"]      # put back: left alone from now on
    lib(w, "201b")
    w.sweep()
    lib(w, "201b")
    with pytest.raises(ValueError, match="there again"):
        s.restore(s.bin()[0].name)
    age_bin(w)
    outside = w.write("organic/runs/202-open/final.pt")
    (s.bin()[0] / "link").symlink_to(outside.parent)
    assert s.empty_old(guard(w)) > 0 and not s.bin() and outside.exists()
    for bad in (w.root / "organic", w.root / sweep.OWN / "bin", w.root / sweep.OWN / "bin" / ".." / "bin"):
        with pytest.raises(RuntimeError):
            s.empty(bad)


def test_a_nearly_full_disk_empties_the_bin(w, monkeypatch):
    lib(w)
    w.sweep()
    sweep.atomic_write(w.root / sweep.OWN / "sweep.json", json.dumps({"last_ts": time.time() - 4000}))
    cfg = {"enabled": True, "interval_s": 43200}
    assert sweep.due(w.root, w.queue, cfg, time.time()) is None
    monkeypatch.setattr(hostmem, "probe_disk", lambda p: (20.0, 0.1))
    assert sweep.due(w.root, w.queue, cfg, time.time()) == "disk"
    assert w.sweeper().empty_old(guard(w)) == 0 and w.sweeper().bin()             # an hour at least to change one's mind
    monkeypatch.setattr(sweep, "HURRY_S", -5.0)
    assert w.sweeper().empty_old(guard(w)) > 0 and not w.sweeper().bin()


def test_what_a_new_job_names_goes_back_from_the_bin(w):
    p = lib(w)
    w.sweep()
    age_bin(w)
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", env={"L": "organic/liborganic-201.dylib"}, log_path=""))
    w.sweep()
    assert p.exists() and not w.sweeper().bin()


def test_a_submitted_job_finds_what_the_bin_holds(w):
    p = lib(w)
    f = w.write(f"{RUN}/__pycache__/a.pyc")
    need = [{"path": x, "sha256": at_commit.inputs.digest(w.root, x)} for x in ("organic/liborganic-201.dylib", RUN)]
    w.sweep()
    assert not p.exists() and not f.exists()
    assert at_commit.wrong_inputs(w.root, {"needs": need}, queued=True) == [] and p.exists() and f.exists() and not w.sweeper().bin()
    w.sweep()
    assert p.exists()                                                                # and it stays


@pytest.mark.parametrize("spec", [{"env": {"L": "organic/liborganic-201.dylib"}}, {"command": ["bash", "organic/run_209.sh", "201"]}])
def test_a_job_that_starts_gets_its_files_back(w, spec):
    p = lib(w)
    w.write("organic/run_209.sh", "cat organic/liborganic-$1.dylib\n")
    w.sweep()
    said = []
    assert not sweep.put_back_for(w.root, job("209-w", exp="2026-12-01_209_x", log_path="", command=["true"]), said.append)
    assert "organic/liborganic-201.dylib" in sweep.put_back_for(w.root, job("209-x", exp="2026-12-01_209_x", log_path="", **spec), said.append) and p.exists()
    assert not said


def test_what_cannot_go_back_is_said(w):
    p = lib(w)
    w.sweep()
    lib(w)
    said = []
    assert sweep.put_back_for(w.root, job("209-x", exp="x", env={"L": "organic/liborganic-201.dylib"}, log_path=""), said.append) == []
    assert "there again" in said[0] and p.exists() and w.sweeper().bin()


def test_a_link_made_during_the_sweep_brings_it_back(w):
    p = lib(w)
    w.sweep()
    (w.root / "organic/start.dylib").symlink_to(p)
    age_bin(w)
    w.sweeper().empty_old(guard(w))
    assert p.exists()


def test_taking_back_and_emptying_do_not_mix(w):
    lib(w)
    w.sweep()
    s = w.sweeper()
    d, done = s.bin()[0], []
    with s.leaving(d):
        t = [threading.Thread(target=lambda f=f: done.append(f())) for f in (lambda: s.restore(d.name), lambda: s.empty(d))]
        t[0].start()
        time.sleep(0.2)
        t[1].start()
        time.sleep(0.2)
        assert done == [0] and d.exists()                    # emptying does not wait, putting back does for a moment
    for x in t:
        x.join(5)
    assert not d.exists() and w.there("organic/liborganic-201.dylib")
    with pytest.raises(ValueError):
        s.restore(d.name)


def test_nobody_takes_out_what_is_still_going_in(w):
    rels = [f"{RUN}/ubuntu24_libs/l{i}.so" for i in range(20)]
    s, stop = w.sweeper(), []

    def ask():
        while not stop:
            sweep.put_back_path(w.root, f"{RUN}/ubuntu24_libs")
    t = threading.Thread(target=ask)
    t.start()
    try:
        for _ in range(15):
            for x in rels:
                w.write(x, "x")
            s.to_bin(sweep.Item("linux-libs", f"{RUN}/ubuntu24_libs", 1, "x", DONE, rels))
            for x in rels:
                end = time.monotonic() + 5
                while not w.there(x) and time.monotonic() < end:
                    time.sleep(0.005)
                assert w.there(x)
    finally:
        stop.append(1)
        t.join()


def test_a_deletion_cut_off_halfway_is_finished_not_put_back(w, monkeypatch):
    w.write(f"{RUN}/__pycache__/a.pyc")
    w.sweep()
    s = w.sweeper()
    d = s.bin()[0]

    def cut(p, *a, **k):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(sweep.shutil, "rmtree", cut)
        with pytest.raises(KeyboardInterrupt):
            s.empty(d)
    with pytest.raises(ValueError, match="half deleted"):
        s.restore(d.name)
    assert not w.there(f"{RUN}/__pycache__") and s.empty_old(guard(w)) > 0 and not s.bin()


def test_a_bin_name_used_again_is_another_folder(w):
    lib(w)
    w.sweep()
    s = w.sweeper()
    d = s.bin()[0]
    t, said = None, []

    def ask():
        try:
            s.restore(d.name)
        except ValueError as exc:
            said.append(str(exc))
    with s.leaving(d):
        t = threading.Thread(target=ask)
        t.start()
        time.sleep(0.2)
        d.rename(d.with_name("gone"))
        (d / "files").mkdir(parents=True)
    t.join(8)
    assert "no " + d.name in said[0] and (d / "files").exists()


def test_half_gone_when_git_dropped_its_record_first(w):
    git("worktree", "add", "-q", str(w.root / "wt-x"), cwd=w.root)
    assert not sweep.half_gone(w.root / "wt-x")
    sweep.shutil.rmtree(w.root / ".git/worktrees/wt-x")
    assert sweep.half_gone(w.root / "wt-x")


def test_half_gone_is_only_missing_files(w):
    assert not sweep.half_gone(w.root)
    (w.root / "CROWNED_BOT.md").unlink()
    assert sweep.half_gone(w.root)
    w.write("tools/new.py", "x")
    assert not sweep.half_gone(w.root)


def test_a_file_the_record_does_not_name_stays(w):
    lib(w)
    w.sweep()
    s = w.sweeper()
    extra = s.bin()[0] / "files/organic/other"
    extra.write_text("x")
    with pytest.raises(ValueError, match="stay in the bin"):
        s.restore(s.bin()[0].name)
    assert extra.exists() and w.there("organic/liborganic-201.dylib")
    extra.rename(extra.with_name(".DS_Store"))                      # Finder's, worth nothing
    s.restore(s.bin()[0].name)
    assert not s.bin()


def test_a_long_deletion_holds_nobody_up(w):
    p = lib(w)
    lib(w, "201b")
    w.sweep()
    s = w.sweeper()
    gone = next(d for d in s.bin() if s.item(d)["path"].endswith("201b.dylib"))
    with s.leaving(gone):
        t = time.monotonic()
        assert sweep.put_back_path(w.root, "organic/liborganic-201.dylib") and p.exists() and time.monotonic() - t < 2


def test_long_text_without_a_path_is_quick():
    t = time.monotonic()
    assert sweep.paths_in("a" * 300_000) == set() and time.monotonic() - t < 2


def test_emptying_makes_way_and_obeys_the_switch(w):
    for n in ("201", "201b"):
        lib(w, n)
    w.sweep()
    age_bin(w)
    g = guard(w)
    w.busy = "a timing job"
    with pytest.raises(sweep.MakeWay):
        w.sweeper().empty_old(g)
    w.busy = None
    w.config(kinds=[])
    assert w.sweeper().empty_old(g) == 0 and len(w.sweeper().bin()) == 2


def test_a_removal_cut_off_halfway_leaves_a_record(w, monkeypatch):
    p = lib(w)
    monkeypatch.setattr(sweep.os, "rename", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        w.sweep()
    monkeypatch.undo()
    assert p.exists() and json.loads((w.sweeper().bin()[0] / "item.json").read_text())["path"] == "organic/liborganic-201.dylib"
    (w.sweeper().bin()[0] / "item.json").unlink()
    age_bin(w)
    assert w.sweeper().empty_old(guard(w)) == 0 and w.sweeper().bin()                  # no record: never emptied


# ---- what a job declared ---------------------------------------------------------------------------------------------------------
def job(i, status="done", exp=OPEN, **kw):
    return {"id": i, "exp_id": exp, "status": status, "command": ["true"], "log_path": "organic/runs/202-open/q.log",
            "started_utc": "2026-12-20T00:00:00Z", "finished_utc": "2099-01-01T00:00:00Z", **kw}


def test_declared_temporary_goes_when_the_job_is_done(w):
    w.write("organic/runs/202-open/shards/a.npz")
    w.write("organic/runs/202-open/x1.raw")
    w.write("organic/runs/202-open/scores.jsonl")
    w.jobs(job("202-a", temp=["organic/runs/202-open/shards", "organic/runs/202-open/*.raw"]))
    sweep.note_end(w.root, job("202-a"))
    r = w.sweep("job")
    assert r["removed"]["temp"]["n"] == 2 and len(w.sweeper().bin()) == 2 and r["jobs"][0]["big"]
    assert not w.there("organic/runs/202-open/shards") and w.there("organic/runs/202-open/scores.jsonl")
    assert not list((w.root / sweep.OWN / "sweep-due").iterdir())


@pytest.mark.parametrize("other", [
    job("202-a", "failed"), job("202-a", "pending"), job("202-a", "running"),                                    # the job itself may run again
    job("202-b", "pending"), job("202-b", "failed"),                                                         # another of its experiment
    job("209-x", "pending", "2026-12-01_209_x", depends_on=["202-a"], log_path=""),                         # waits for it
    job("209-x", "failed", "2026-12-01_209_x", env={"D": "organic/runs/202-open/shards/a.npz"}, log_path=""),       # names it
    job("209-x", "skipped", "2026-12-01_209_x", command=["bash", "organic/run_209.sh"], log_path="")])            # its script does
def test_declared_temporary_waits_for_unfinished_jobs(w, other):
    w.write("organic/runs/202-open/shards/a.npz")
    w.write("organic/run_209.sh", "cat runs/202-open/shards/*\n")
    first = job("202-a", temp=["organic/runs/202-open/shards"])
    w.jobs(*([dict(other, temp=first["temp"])] if other["id"] == "202-a" else [first, other]))
    assert not w.sweep()["removed"] and w.there("organic/runs/202-open/shards/a.npz")


def test_a_declaration_does_not_reach_later_files(w):
    p = w.write("organic/runs/202-open/labels_by_hand.npz")
    for end in ("2026-12-20T01:00:00Z", None):
        w.jobs(job("202-a", temp=["organic/runs/202-open/*.npz"], finished_utc=end))
        w.sweep()
        assert p.exists()


def test_an_archived_failure_still_counts(w):
    p = w.write("organic/runs/202-open/shards/a.npz")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    w.write("experiments/QUEUE.archive.json", json.dumps({"jobs": [job("202-a", "failed", finished_utc=now, temp=["organic/runs/202-open/shards"])]}))
    w.sweep()
    assert p.exists()


@pytest.mark.parametrize("f", ["policy.pt", "K3.orgw", "scores.json", "elo.json", "sub/results/t.json", "sub/final/weights.bin", "ok/.git"])
def test_declared_folders_with_something_worth_keeping(w, f):
    p = w.write(f"organic/runs/202-open/work/{f}")
    w.jobs(job("202-a", temp=["organic/runs/202-open/work"]))
    w.sweep()
    assert p.exists()


def test_declarations_that_reach_too_far(w):
    keep = [w.write(f"organic/runs/202-open/{f}") for f in ("out/final.pt", "out2/games.jsonl", "out3/report.md", "ok/a.npz")]
    other = w.write("organic/runs/203-other/a.npz")
    (w.root / "organic/runs/202-open/link").symlink_to(other.parent)
    (w.root / "organic/runs/202-open/in").mkdir()
    (w.root / "organic/runs/202-open/in/link").symlink_to(other)
    w.jobs(job("202-a", temp=["organic/runs/202-open/out*", "organic/runs/202-open", "organic/runs/202-open/../203-other", "organic/runs/203-other/a.npz",
                              "organic/runs/202-open/link", "organic/runs/202-open/link/a.npz", "organic/runs/202-open/in", "organic/**", "/etc", 7]))
    assert not w.sweep()["removed"]
    assert all(p.exists() for p in [*keep, other])


# ---- the guards, on a library that would otherwise go ----------------------------------------------------------------------
def stays(w, rel, word):
    go, doubt = w.scan()
    w.sweep()
    assert rel not in go and w.there(rel), go
    assert word in doubt.get(rel, word), doubt


def test_guards(w, monkeypatch):
    p, rel = lib(w), "organic/liborganic-201.dylib"
    assert rel in w.scan()[0]
    w.opened = {str(p)}
    stays(w, rel, "open")
    w.opened = None
    stays(w, rel, "can't tell")
    w.opened = {"/nothing"}
    monkeypatch.setattr(sweep, "SETTLED_S", 86400.0)
    stays(w, rel, "last day")
    monkeypatch.setattr(sweep, "SETTLED_S", -5.0)
    link = w.root / "play/bin/lib.dylib"
    link.parent.mkdir(parents=True)
    link.symlink_to(p)
    stays(w, rel, "is a link to it")
    link.unlink()
    for keep in ("organic/liborganic-201*", "organic"):
        w.write("experiments/cleanup_keep.tsv", f"path\twhy\n{keep}\tbecause\n")
        stays(w, rel, "because")
    w.write("experiments/cleanup_keep.tsv", "path\twhy\nx\ty\n")
    w.write("organic/bots/c1.json", json.dumps({"lib": "liborganic-201"}))
    stays(w, rel, "")
    (w.root / "organic/bots/c1.json").unlink()
    git("add", "-f", rel, cwd=w.root)
    stays(w, rel, "git holds")
    git("rm", "-q", "--cached", rel, cwd=w.root)
    w.write("experiments/INDEX.tsv", f"exp_id\tstatus\tobserved\n{DONE}\tkeep\tx\n2026-12-02_201_second\trunning\t\n")        # two experiments, one number
    stays(w, rel, "written up")
    w.write("experiments/INDEX.tsv", f"exp_id\tstatus\tobserved\n{DONE}\tkeep\tx\n")
    assert rel in w.scan()[0]
    w.write("experiments/INDEX.tsv", f"exp_id\tstatus\tobserved\n{DONE}\tidea\tx\n")
    stays(w, rel, "")


@pytest.mark.parametrize("spec", [
    {"command": ["cat", "organic/runs/201*/A.dylib"]}, {"command": ["bash", "-c", "N=201; ls organic/liborganic-$N.dylib"]},
    {"env": {"N": "201"}}, {"command": ["bash", "-c", "cd organic\n./liborganic-201.dylib"]}, {"command": ["x", "ORGANIC/LIBORGANIC-201.DYLIB"]},
    {"command": ["x", "organic/liborganic-{201,202}.dylib"]}, {"command": ["bash", "organic/run_209.sh"]},
    *({"command": ["x", f"organic/run_{n}"]} for n in ("210.sh", "211.sh 201", "212.sh", "213.sh", "214.sh", "215.sh", "216.py", "217.py", "218.sh", "219.sh", "221.sh")),
    {"command": ["x", "organic/plan.json"]}])
def test_roundabout_names_count(w, spec):
    lib(w)
    w.write("organic/run_210.sh", "bash organic/run_211.sh 201\n")
    w.write("organic/run_211.sh", "ls organic/runs/$1-done organic/liborganic-$1.dylib\n")
    w.write("organic/run_212.sh", "f() { ls organic/liborganic-$1.dylib; }\nf 201\n")
    w.write("organic/run_213.sh", "for n in $(seq 200 205); do ls organic/liborganic-$n.dylib; done\n")
    w.write("organic/run_214.sh", "N=${N:-201}; ls organic/liborganic-$N.dylib\n")
    w.write("organic/run_215.sh", 'NUMS=(200 201)\nfor n in "${NUMS[@]}"; do ls "organic/liborganic-$n.dylib"; done\n')
    w.write("organic/run_216.py", 'for n in range(200, 205):\n    open("organic/liborganic-%d.dylib" % n)\n')
    w.write("organic/run_217.py", 'SETS = {201: "a", 200: "b"}\nfor n in SETS:\n    open("organic/liborganic-" + str(n) + ".dylib")\n')
    w.write("organic/run_218.sh", "for n in {200..205}; do ls organic/liborganic-$n.dylib; done\n")
    w.write("organic/run_219.sh", "for n in $(seq -w 200 205); do bash organic/run_220.sh $n; done\n")
    w.write("organic/run_221.sh", "for n in $(seq -f '%03g' -s ' ' 200 205); do bash organic/run_220.sh $n; done\n")
    w.write("organic/run_220.sh", "bash organic/run_211.sh $1\n")
    w.write("organic/plan.json", '{"engines": [201, 200]}')
    w.write("organic/run_209.sh", "for n in 200 201; do cat organic/liborganic-$n.dylib; done\n")
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", log_path="", **spec))
    assert "organic/liborganic-201.dylib" not in w.scan()[0]


def test_the_queues_own_records_name_nobody(w):
    """They list every experiment there ever was."""
    lib(w)
    w.write("experiments/QUEUE.archive.json", json.dumps({"jobs": [{"id": "201-x", "status": "done", "exp_id": DONE, "env": {"L": "organic/liborganic-201.dylib"}}]}))
    w.write("organic/run_209.sh", "python3 x.py experiments/QUEUE.archive.json experiments/INDEX.tsv\n")
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", log_path="", command=["bash", "organic/run_209.sh"]))
    assert "organic/liborganic-201.dylib" in w.scan()[0]


def test_a_draft_report_is_no_write_up(w):
    lib(w)
    w.write(f"experiments/{DONE}.md", sweep.writeup.MARK)
    assert "draft" in w.scan()[1]["organic/liborganic-201.dylib"]


def test_a_lock_keeps_what_was_declared_temporary(w):
    w.write("organic/runs/202-open/tmp/x.bin")
    w.jobs(job("202-a", temp=["organic/runs/202-open/tmp"]))
    assert "organic/runs/202-open/tmp" in w.scan()[0]
    w.write("experiments/LOCKS.tsv", (w.root / "experiments/LOCKS.tsv").read_text() + f"t\tme\tACTIVE\t{OPEN}\t\t\t\t\t\t\n")
    assert "lock" in w.scan()[1]["organic/runs/202-open/tmp"]


def test_names_with_a_part_filled_in():
    assert sweep.paths_in("$ROOT/organic/runs/$N-done/a ${X}/organic/runs/$RUN/b organic/runs/{201,202}-done organic/liborganic-$N.dylib") == {
        "organic/runs/*-done/a", "organic/runs/*-done"}


def test_a_job_that_goes_through_a_link(w):
    s = "organic/runs/201-done/x/__pycache__/a.pyc"
    w.write(s)
    assert "organic/runs/201-done/x/__pycache__" in w.scan()[0]
    (w.root / "organic/start").symlink_to(w.root / "organic/runs/201-done")
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", command=["ls", "organic/start/x"], log_path=""))
    assert "organic/runs/201-done/x/__pycache__" not in w.scan()[0]


def test_locks_and_new_specs_count(w):
    lib(w)
    head = (w.root / "experiments/LOCKS.tsv").read_text()
    w.write("experiments/LOCKS.tsv", head + f"t\tme\tACTIVE\t{DONE}\t\t\t\t\t\t\n")
    assert not w.scan()[0]
    w.write("experiments/LOCKS.tsv", head)
    w.write("experiments/queue_specs/209.json", json.dumps([{"id": "209-new", "env": {"L": "organic/liborganic-201.dylib"}}]))
    assert not w.scan()[0]


def test_changes_after_the_scan_count(w):
    p = lib(w)
    s = w.sweeper()
    for change in (lambda: w.write("experiments/cleanup_keep.tsv", "path\twhy\norganic/liborganic-201.dylib\tnew\n"),
                   lambda: w.write("organic/bots/c1.json", '{"lib": "liborganic-201"}'),
                   lambda: w.write("experiments/INDEX.tsv", f"exp_id\tstatus\tobserved\n{DONE}\trunning again\t\n")):
        was = {f: (w.root / f).read_bytes() for f in ("experiments/cleanup_keep.tsv", "experiments/INDEX.tsv")}
        res, g = sweep.scan(w.root, w.queue, opened=lambda: w.opened)
        change()
        assert not s.remove(res.go[0], g) and p.exists()
        for f, b in was.items():
            w.write(f, b)
        (w.root / "organic/bots/c1.json").unlink(missing_ok=True)
    res, g = sweep.scan(w.root, w.queue, opened=lambda: w.opened)
    w.opened, g.opened_t = {str(p)}, -1e9
    assert not s.remove(res.go[0], g) and p.exists()


def test_the_queue_is_not_locked_for_long(w):
    d = f"{RUN}/ubuntu24_libs"
    for i in range(400):
        w.write(f"{d}/l{i}.so", "x")
    res, g = sweep.scan(w.root, w.queue, opened=lambda: w.opened)
    held, real = [], sweep.file_lock

    @__import__("contextlib").contextmanager
    def timed(p):
        with real(p):
            t = time.monotonic()
            yield
            held.append(time.monotonic() - t)
    sweep.file_lock = timed
    try:
        assert w.sweeper().remove(res.go[0], g)
    finally:
        sweep.file_lock = real
    assert held[0] < 2.0


def test_an_unreadable_folder_or_bot_file_stops_everything(w, monkeypatch):
    lib(w)
    w.write("organic/bots/c1.json", "{}")
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(13, "no")) if self.name == "c1.json" else real(self, *a, **k))
    with pytest.raises(PermissionError):
        w.sweep()
    assert w.there("organic/liborganic-201.dylib")


def test_nothing_goes_when_the_records_cannot_be_read(w):
    lib(w)
    for f in ("CROWNED_BOT.md", "experiments/INDEX.tsv", "experiments/cleanup_keep.tsv"):
        text = (w.root / f).read_text()
        w.write(f, "")
        with pytest.raises(RuntimeError):
            w.sweep()
        w.write(f, text)
        assert w.there("organic/liborganic-201.dylib")
    assert sweep.due(w.root, w.queue, {"enabled": True, "interval_s": 1}, time.time()) is None         # not again at once


def test_a_job_that_comes_in_during_the_sweep(w):
    lib(w)
    s = w.sweeper()
    res, g = sweep.scan(w.root, w.queue, opened=lambda: w.opened)
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", env={"ORGANIC_LIB": "organic/liborganic-201.dylib"}, log_path=""))
    assert not s.remove(res.go[0], g) and w.there("organic/liborganic-201.dylib")
    assert sweep.read_log(w.root)[-1]["event"] == "kept"


def test_a_sweep_makes_way_and_goes_on_later(w):
    for n in ("201", "201b"):
        lib(w, n)
    s, n = w.sweeper(), []
    real = s.remove
    s.remove = lambda it, g: (n.append(1), real(it, g), setattr(w, "busy", "a timing job"))[1]
    r = s.sweep()
    assert r["stopped"] == "a timing job" and len(n) == 1 and "last_ts" not in sweep.read_state(w.root)
    assert sweep.due(w.root, w.queue, {"enabled": True, "interval_s": 43200}, time.time()) == "timer"
    w.busy = None
    w.sweep()
    assert not list((w.root / "organic").glob("*.dylib")) and sweep.read_state(w.root)["last"]["removed"]["dylib"]["n"] == 1


def test_in_the_way(w):
    idle = lambda: "bash\n"  # noqa: E731
    assert sweep.in_the_way(w.root, w.queue, idle) is None
    w.jobs(job("x", "running", timing_sensitive=True))
    assert "itself" in sweep.in_the_way(w.root, w.queue, idle)
    w.jobs(job("x", "running", cores=4))
    assert sweep.in_the_way(w.root, w.queue, idle) is None
    ev = w.write("play/data-aline/GAME/t.events")
    ps = lambda: f"{w.root}/play/bin/playaline -addr 0.0.0.0:8081 -dir {w.root}/play/data-aline\n"  # noqa: E731
    assert "game" in sweep.in_the_way(w.root, w.queue, ps)
    os.utime(ev, (1, 1))
    assert sweep.in_the_way(w.root, w.queue, ps) is None


# ---- saves -----------------------------------------------------------------------------------------------------------------------
def test_saves_need_a_backed_up_final_network_and_nobody_naming_them(w):
    for u in ("00010", "00020"):
        w.write(f"{RUN}/A/ckpt/u{u}.pt", f"save {u}")
    s = f"{RUN}/A/ckpt/u00010.pt"
    assert "no final network" in w.scan()[1][s]
    final = w.write(f"{RUN}/A/final.pt", "the network")
    assert "backed-up" in w.scan()[1][s]
    w.write("experiments/notes/2026-12-24_archived-networks.tsv", f"path\tsha256\n{RUN}/A/final.pt\t{sweep.sha256(final, lambda: None)}\n")
    assert "backed-up" in w.scan()[1][s]                                # git doesn't hold that list yet
    w.commit()
    assert s in w.scan()[0]
    w.write("organic/later.py", "START = 'runs/201-done/A/ckpt/u00020.pt'\n")
    w.commit()
    go, doubt = w.scan()
    assert s in go and "name it" in doubt[f"{RUN}/A/ckpt/u00020.pt"]
    pick = w.write(f"{RUN}/pick.json", '{"best": "u00010"}')
    assert "name it" in w.scan()[1][s]
    pick.unlink()
    for f, text in (("organic/a201.sh", "U=u00010\n"), ("organic/b.sh", "cd organic/runs/201-done/A; ls ckpt/u00010.pt\n")):
        p = w.write(f, text)
        w.commit()
        assert "name it" in w.scan()[1][s], f
        p.unlink()
        w.commit()
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", env={"FROM": "201-done", "U": "10"}, log_path=""))        # only the folder's name
    assert s not in w.scan()[0]
    w.jobs()
    w.sweep()
    assert not w.there(s) and w.there(f"{RUN}/A/ckpt/u00020.pt") and final.exists()
    # another experiment's saves
    w.write("organic/runs/202-open/ckpt/u00010.pt")
    w.write("organic/runs/202-open/final.pt", "the network")
    assert "written up" in w.scan()[1]["organic/runs/202-open/ckpt/u00010.pt"]


# ---- unpacked copies --------------------------------------------------------------------------------------------------------------
def test_unpacked_copy_goes_only_if_it_is_the_same(w):
    for f in ("a.txt", "sub/b.txt"):
        w.write(f"{RUN}/pack/{f}", f)
    with tarfile.open(w.root / RUN / "pack.tar.gz", "w:gz") as t:
        t.add(w.root / RUN / "pack", "pack")
    assert w.scan()[0] == {f"{RUN}/pack": "unpacked"}
    extra = w.write(f"{RUN}/pack/new.txt", "written later")
    assert "differs" in w.scan()[1][f"{RUN}/pack"]
    extra.unlink()
    w.write(f"{RUN}/pack/a.txt", "A.txt")                                   # same size, other bytes
    assert "differs" in w.scan()[1][f"{RUN}/pack"]
    w.write(f"{RUN}/pack/a.txt", "a.txt")
    whole = (w.root / RUN / "pack.tar.gz").read_bytes()
    w.write(f"{RUN}/pack.tar.gz", whole[:-20])
    assert f"{RUN}/pack" not in w.scan()[0]                                    # a damaged archive is no copy
    w.write(f"{RUN}/pack.tar.gz", whole)
    p = w.write("organic/later.sh", "ls organic/runs/201-done/pack/a.txt\n")
    w.commit()
    assert "later.sh names it" in w.scan()[1][f"{RUN}/pack"]
    p.unlink()
    w.commit()
    w.write(f"{RUN}/log.txt", "hello" * 100)
    w.write(f"{RUN}/log.txt.gz", gzip.compress(b"hello" * 100))
    w.write("organic/runs/202-open/log.txt", "hello")
    w.write("organic/runs/202-open/log.txt.gz", gzip.compress(b"hello"))
    r = w.sweep()
    assert r["removed"]["unpacked"]["n"] == 2 and w.there(f"{RUN}/pack.tar.gz") and w.there(f"{RUN}/log.txt.gz")
    assert w.there("organic/runs/202-open/log.txt")


def test_a_damaged_archive_or_network_does_not_stop_the_sweep(w, monkeypatch):
    lib(w)
    w.write(f"{RUN}/x.txt", "x" * 999)
    good = gzip.compress(os.urandom(999))
    w.write(f"{RUN}/x.txt.gz", good[:20] + b"\xff" * 50 + good[70:])
    w.write(f"{RUN}/A/ckpt/u00010.pt")
    w.write(f"{RUN}/A/final.pt")
    real = sweep.sha256
    monkeypatch.setattr(sweep, "sha256", lambda p, t: (_ for _ in ()).throw(PermissionError(13, "no")) if p.name == "final.pt" else real(p, t))
    r = w.sweep()
    assert set(r["removed"]) == {"dylib"} and "can't be read" in w.scan()[1][f"{RUN}/A/ckpt/u00010.pt"]


def test_an_archive_that_changed_since(w):
    w.write(f"{RUN}/log.txt", "hello" * 100)
    a = w.write(f"{RUN}/log.txt.gz", gzip.compress(b"hello" * 100))
    res, g = sweep.scan(w.root, w.queue, opened=lambda: w.opened)
    a.write_bytes(b"")
    assert not w.sweeper().remove(res.go[0], g) and w.there(f"{RUN}/log.txt")


def test_a_copy_stays_when_its_archive_goes(w):
    w.write(f"{RUN}/box/a.txt", "a")
    with tarfile.open(w.root / RUN / "box.tar.gz", "w:gz") as t:
        t.add(w.root / RUN / "box", "box")
    w.sweep()
    w.sweep()
    assert w.there(f"{RUN}/box/a.txt") and not w.there(f"{RUN}/box.tar.gz")


# ---- caches, worktrees, the rest ----------------------------------------------------------------------------------------------------
def test_caches_are_known_by_their_contents(w):
    w.write("organic/__pycache__/a.cpython-313.pyc")
    w.write("tools/__pycache__/a.cpython-313.pyc")
    w.write("tools/__pycache__/notes.txt")
    go = f"{RUN}/gocache"
    w.write(f"{go}/README", sweep.GO_CACHE_README + "\n")
    w.write(f"{go}/ab/{'a' * 64}-d")
    bad = f"{RUN}/gocache2"
    w.write(f"{bad}/README", sweep.GO_CACHE_README + "\n")
    w.write(f"{bad}/scores.txt")
    w.sweep()
    assert not w.there("organic/__pycache__") and not w.there(go)
    assert w.there("tools/__pycache__/notes.txt") and w.there(f"{bad}/scores.txt")


def test_worktrees(w, tmp_path, monkeypatch):
    origin, repo = tmp_path / "o.git", w.root / "gorge/main"
    git("init", "--bare", "-q", str(origin), cwd=tmp_path)
    git("init", "-q", str(repo), cwd=tmp_path)
    git("commit", "--allow-empty", "-qm", "a", cwd=repo)
    git("remote", "add", "origin", str(origin), cwd=repo)
    for n in ("wt-201", "wt-201b", "wt-play", "wt-202"):
        git("worktree", "add", "-q", "-b", f"claude/{n}", str(w.root / "gorge" / n), cwd=repo)
    git("push", "-q", "origin", "--all", cwd=repo)
    git("commit", "--allow-empty", "-qm", "not pushed", cwd=w.root / "gorge/wt-201b")
    go, doubt = w.scan()
    assert go == {"gorge/wt-201": "worktree"}
    assert "not pushed" in doubt["gorge/wt-201b"] and "no finished" in doubt["gorge/wt-play"]
    monkeypatch.setattr(sweep, "SETTLED_S", 3600.0)
    index = repo / ".git/worktrees/wt-201/index"
    for p in (w.root / "gorge/wt-201", *(w.root / "gorge/wt-201").iterdir(), index, repo / ".git/worktrees/wt-201/logs/HEAD"):
        os.utime(p, (1e9, 1e9))
    assert "gorge/wt-201" in w.scan()[0]
    os.utime(index)
    assert "touched" in w.scan()[1]["gorge/wt-201"]
    monkeypatch.setattr(sweep, "SETTLED_S", -5.0)
    out = tmp_path / "elsewhere.git"
    (repo / ".git").rename(out)                                 # a repository outside the project folder
    (repo / ".git").symlink_to(out)
    assert "gorge/wt-201" not in w.scan()[0]
    (repo / ".git").unlink()
    out.rename(repo / ".git")
    # git says it failed, but the folder had moved already: it stays in the bin, on record
    real = sweep.Sweeper.move_worktree
    monkeypatch.setattr(sweep.Sweeper, "move_worktree", lambda *a: real(*a) and False)
    w.sweep()
    s = w.sweeper()
    assert len(s.bin()) == 1 and (s.bin()[0] / "files/gorge/wt-201/.git").exists()
    monkeypatch.setattr(sweep.Sweeper, "move_worktree", real)
    s.restore(s.bin()[0].name)
    (w.root / sweep.OWN / "cleanup_log.jsonl").unlink()
    w.write("gorge/.gitkeep", "")
    r = w.sweep()
    assert r["removed"]["worktree"]["n"] == 1 and not w.there("gorge/wt-201")
    s = w.sweeper()
    s.restore(s.bin()[0].name)
    assert git("status", "--porcelain", cwd=w.root / "gorge/wt-201") == "" and not s.bin()
    (w.root / sweep.OWN / "cleanup_log.jsonl").unlink()                       # forget that it was put back
    (w.root / "gorge/wt-201/new.go").write_text("x")
    git("config", "status.showUntrackedFiles", "no", cwd=repo)
    assert "uncommitted" in w.scan()[1]["gorge/wt-201"]
    (w.root / "gorge/wt-201/new.go").unlink()
    (repo / ".git/info/exclude").write_text("bin/\n")
    (w.root / "gorge/wt-201/bin").mkdir()
    (w.root / "gorge/wt-201/bin/games.jsonl").write_text("x")
    assert "ignored files" in w.scan()[1]["gorge/wt-201"]
    (w.root / "gorge/wt-201/bin/games.jsonl").rename(w.root / "gorge/wt-201/bin/tool")
    w.sweep()
    age_bin(w)
    late = s.bin()[0] / "files/gorge/wt-201/late.go"
    late.write_text("x")
    w.sweep()
    assert late.exists()                                                    # git's own check stands in the bin too
    late.unlink()
    w.sweep()
    assert not s.bin() and "wt-201b" in git("worktree", "list", cwd=repo) and "wt-201 " not in git("worktree", "list", cwd=repo)
    assert all(w.there(f"gorge/{n}") for n in ("wt-201b", "wt-play", "wt-202", "main"))


LIVE = ("wt-arena-next", "wt-arena-ux", "cards", "gorge/.git", "gorge/.cards", "gorge-organic", "gorge-dz", "gorge-up", "gym", "release", "play", "draft-zero",
        "organic/runs/297-bundle-candidate", "organic/liborganic-305.dylib")


@pytest.mark.parametrize("live", LIVE)
def test_what_live_programs_use_is_on_the_real_keep_list(w, live):
    w.write("experiments/cleanup_keep.tsv", (Path(__file__).resolve().parents[1] / "experiments/cleanup_keep.tsv").read_text())
    g = guard(w)
    for kind in sweep.KINDS:
        for rel in (live, live + "/x/y"):
            assert (g.wants(kind, rel, DONE) or "").startswith("kept on purpose"), (kind, rel)


def test_what_is_kept_on_purpose_is_not_listed_as_doubtful(w, monkeypatch):
    monkeypatch.setattr(sweep, "BIG", 1000)
    w.write("experiments/cleanup_keep.tsv", "path\twhy\nwt-arena-*\tlive\ncards\tlive\n")
    w.write("cards/t.bin")
    for n in ("wt-arena-next", "wt-play"):
        git("worktree", "add", "-q", str(w.root / n), cwd=w.root)
    doubt = w.scan()[1]
    assert "wt-play" in doubt and not {"wt-arena-next", "cards"} & set(doubt)


def old_worktree(w, tmp_path, name="wt-201"):
    origin, repo = tmp_path / "o.git", w.root / "gorge"
    git("init", "--bare", "-q", str(origin), cwd=tmp_path)
    git("init", "-q", str(repo), cwd=tmp_path)
    (repo / ".gitignore").write_text(".cards\nnode_modules/\n")
    (repo / "a.go").write_text("a")
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "a", cwd=repo)
    git("remote", "add", "origin", str(origin), cwd=repo)
    git("push", "-q", "origin", "--all", cwd=repo)
    wt = w.root / name
    git("worktree", "add", "-q", "--detach", str(wt), cwd=repo)
    (wt / ".cards").symlink_to("../cards")
    (wt / "node_modules/.bin").mkdir(parents=True)
    (wt / "node_modules/v").write_text("v")
    (wt / "node_modules/.bin/v").symlink_to("../v")
    settle(wt)
    return wt


def settle(wt):
    for p in wt.rglob("*"):
        if not p.is_dir():
            os.utime(p, (1e9, 1e9), follow_symlinks=False)


def test_a_worktree_the_user_decided_on(w, tmp_path, monkeypatch):
    wt = old_worktree(w, tmp_path)
    w.config(kinds=[])
    w.write("experiments/cleanup_keep.tsv", "path\twhy\nwt-*\twork folders\n")
    (wt / "a.go").write_text("b")
    (wt / "new.go").write_text("n")
    git("add", "-A", cwd=wt)
    tree, s = git("write-tree", cwd=wt).strip(), w.sweeper()
    with pytest.raises(ValueError, match="uncommitted"):
        s.bin_asked("wt-201")
    with pytest.raises(ValueError, match="not the ones"):
        s.bin_asked("wt-201", "0" * 40)
    (wt / "late.go").write_text("x")
    with pytest.raises(ValueError, match="late.go"):
        s.bin_asked("wt-201", tree)
    (wt / "late.go").unlink()
    monkeypatch.setattr(sweep, "SETTLED_S", 86400.0)
    with pytest.raises(ValueError, match="last day"):
        s.bin_asked("wt-201", tree)
    settle(wt)
    w.opened = {str(wt / "bin/server")}
    with pytest.raises(ValueError, match="open"):
        w.sweeper().bin_asked("wt-201", tree)
    w.opened = {"/nothing"}
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", log_path="", command=["ls", "wt-201"]))
    with pytest.raises(ValueError, match="names it|names wt-201"):
        s.bin_asked("wt-201", tree)
    w.jobs()
    for bad in ("gorge", "wt-none", "../wt-201", "organic"):
        with pytest.raises(ValueError):
            s.bin_asked(bad)
    s.bin_asked("wt-201", tree)
    s.restore(s.bin()[0].name)
    assert git("write-tree", cwd=wt).strip() == tree and (wt / "new.go").read_text() == "n"
    s.bin_asked("wt-201", tree)
    w.sweep()
    assert s.bin() and not wt.exists()                          # a day
    age_bin(w)
    (s.bin()[0] / "files/wt-201/late.go").write_text("x")
    w.sweep()
    assert s.bin()                                              # not what was checked any more
    (s.bin()[0] / "files/wt-201/late.go").unlink()
    w.jobs(job("209-x", "pending", "2026-12-01_209_x", log_path="", command=["ls", "organic/runs/201-done/a"]))
    assert not sweep.put_back_for(w.root, json.loads(w.queue.read_text())["jobs"][0], print)       # the number alone
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, "", "no") if "remove" in cmd else real(cmd, *a, **k))
    w.sweep()
    monkeypatch.setattr(subprocess, "run", real)
    there = s.bin()[0] / "files/wt-201"
    assert git("write-tree", cwd=there).strip() == tree and (there / "new.go").read_text() == "n"      # git refused: still whole
    w.sweep()
    assert not s.bin() and not wt.exists() and "wt-201" not in git("worktree", "list", cwd=w.root / "gorge")


def test_only_links_from_elsewhere_count(tmp_path):
    (tmp_path / "wt-201").mkdir()
    (tmp_path / "wt-201/f").write_text("f")
    for name in ("wt-201/in", "a", "wt-201/z"):
        (tmp_path / name).symlink_to(tmp_path / "wt-201/f")
    real = os.path.realpath(tmp_path / "wt-201")
    assert sweep.link_to(sweep.walk(tmp_path, lambda: None), real, "wt-201") == "a"
    (tmp_path / "a").unlink()
    assert sweep.link_to(sweep.walk(tmp_path, lambda: None), real, "wt-201") is None
    d = sweep.Disk(links={real + "/f": [f"{sweep.OWN}/bin/20261225T000000-0/files/wt-201/in"]})
    assert sweep.link_to(d, real, "wt-201") is None


def test_the_apps_virtual_machine_keeps_nothing(monkeypatch):
    text = f"p{os.getpid()}\ncpython\nn/a/b\np7\nccom.apple.Virtualization.VirtualMachine\nn/c/d\np8\ncplayaline\nn/e/f\n"
    monkeypatch.setattr(sweep.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, text, ""))
    assert sweep.open_files() == {"/a/b", "/e/f"}


def test_big_things_nobody_explains_are_listed(w, monkeypatch):
    monkeypatch.setattr(sweep, "BIG", 1)
    w.write("organic/runs/299-mystery/blob.bin")
    w.write("organic/runs/206-long-horizon/u.bin")
    go, doubt = w.scan()
    assert "no rule" in doubt["organic/runs/299-mystery"] and "organic/runs/206-long-horizon" not in doubt and not go
    w.sweep()
    assert w.there("organic/runs/299-mystery/blob.bin")


def test_a_small_job_starts_no_sweep(w):
    lib(w)
    w.write("organic/runs/202-open/a.txt")
    w.jobs(job("202-a"))
    sweep.note_end(w.root, job("202-a"))
    assert sweep.due(w.root, w.queue, {"enabled": True, "interval_s": 1e12}, time.time()) == "job"
    assert w.sweep("job")["small"] and w.there("organic/liborganic-201.dylib")
    assert sweep.due(w.root, w.queue, {"enabled": True, "interval_s": 1e12}, time.time()) is None
    w.config(after_job_gb=1e-6)
    sweep.note_end(w.root, job("202-a"))
    assert w.sweep("job")["jobs"][0]["largest"][0]["path"] == "organic/runs/202-open/a.txt" and not w.there("organic/liborganic-201.dylib")


def test_a_second_sweep_does_not_start(w):
    import fcntl
    (w.root / sweep.OWN).mkdir(parents=True)
    with (w.root / sweep.OWN / "sweep.lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert w.sweep() is None


def test_the_job_field():
    class C:
        kind = staticmethod(lambda p: "blob")
    base = {"id": "1-a", "exp_id": DONE, "resource": "mac-cpu", "cores": 1, "mem_gb": 1, "wall_cap_h": 1, "description": "d", "results": RUN,
            "command": ["bash", "organic/x.sh"]}
    ask = lambda t: [x for x in submit.check_job(dict(base, temp=t), C, submit.Capacities())[0] if "temp" in x]  # noqa: E731
    assert not ask([f"{RUN}/shards", f"{RUN}/*.npz"])
    for bad in ([], "x", [RUN], ["organic/runs/other/x"], [f"{RUN}/../x"], [f"{RUN}/**"], [f"{RUN}/final.pt"], [f"{RUN}/results"], [f"{RUN}/games.jsonl"], [3]):
        assert ask(bad), bad


def test_every_library_name_is_known(w):
    """Builds beside the main one ("-201a8", "-201ref", "-201-study") go like it; a finished experiment's jobs that never ran don't hold them."""
    names = [f"organic/liborganic-201{x}.dylib" for x in ("a8", "ref", "-study")]
    for rel in names:
        w.write(rel)
    w.write("organic/liborganic-2010.dylib")
    w.jobs(*({"id": f"201-{s}", "exp_id": DONE, "status": s, "command": ["x", names[0]]} for s in ("disabled", "skipped")))
    go, _ = w.scan()
    assert set(names) <= set(go) and "organic/liborganic-2010.dylib" not in go
    w.write("CROWNED_BOT.md", "liborganic-201-study-based, and organic/liborganic-201a8.dylib\n")
    go, _ = w.scan()
    assert not set(names) & set(go) - {names[1]} and names[1] in go


def test_a_header_goes_only_after_its_library(w):
    p = lib(w)
    head, other = "organic/liborganic-201.h", "organic/liborganic-201b.dylib.h"
    w.write(head), w.write(other), w.write("organic/liborganic.h")
    w.write(".gitignore", (w.root / ".gitignore").read_text() + "/organic/liborganic*.h\n")
    w.commit()
    go, _ = w.scan()
    assert go.get(other) == "dylib" and head not in go and "organic/liborganic.h" not in go
    p.unlink()
    assert head in w.scan()[0]
    w.jobs({"id": "j", "exp_id": DONE, "status": "pending", "command": ["x", "organic/liborganic-201.dylib"]})
    assert head not in w.scan()[0]


def test_a_sweep_archives_closed_jobs_and_old_locks_if_told_to(w):
    w.write("experiments/INDEX.tsv", f"exp_id\tstatus\tobserved\treport_file\n{DONE}\tkeep\tx\t{DONE}.md\n{OPEN}\trunning\t\t\n")
    w.commit()
    w.jobs({"id": "old", "exp_id": DONE, "status": "done", "finished_utc": "2026-12-02T00:00:00Z"}, {"id": "live", "exp_id": OPEN, "status": "pending"})
    def live():
        return [j["id"] for j in json.loads(w.queue.read_text())["jobs"]]
    assert "records" not in w.sweep() and live() == ["old", "live"]
    w.config(records=True)
    assert "Archived 1 jobs" in w.sweep()["records"] and live() == ["live"]

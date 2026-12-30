import datetime, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "upgrade"))
import upgrade as u  # noqa: E402


def test_newest_releases():
    assert u.newest_go("v0.0.1-go1.27.5.linux-amd64\nv0.0.1-go1.28rc1.linux-amd64\nv0.0.1-go1.27.10.linux-amd64") == "1.27.10"


def test_only_new_failures_count(tmp_path):
    bad = u.failures([("ok", ["true"]), ("broken", ["false"]),
                      ("go", ["sh", "-c", "printf -- '--- FAIL: TestA (0s)\\nFAIL\\tpkg/b\\t1s\\n'; exit 1"])], tmp_path)
    assert bad == {"step broken", "TestA", "pkg/b"}
    assert u.whole_steps(bad) == ["step broken"]
    assert u.new_failures({"TestA"}, bad) == ["pkg/b", "step broken"]


def test_a_downgrade_is_seen():
    lock = lambda v: '{"packages": {"node_modules/vite": {"version": "%s"}}}' % v
    assert u.lowered(lock("8.4.6"), lock("8.3.0"), {"vite"}) == ["node_modules/vite"]
    assert u.lowered(lock("8.4.6"), lock("8.5.0"), {"vite"}) == []
    assert u.lowered(lock("8.4.6"), lock("8.3.0"), {"svelte"}) == []


def test_queue_is_held_and_released_even_when_killed(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "organic"))
    from expq.store import upgrade_gate
    monkeypatch.setattr(u, "ROOT", tmp_path)
    (tmp_path / "experiments").mkdir()
    code = (f"import sys, time, pathlib; sys.path.insert(0, {str(Path(u.__file__).parent)!r}); import upgrade as u; "
            f"u.ROOT = pathlib.Path({str(tmp_path)!r}); assert u.hold_queue(); print('held', flush=True); time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    with upgrade_gate(tmp_path) as free:
        assert not free
    p.kill()
    p.wait()
    with upgrade_gate(tmp_path) as free:
        assert free


def test_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(u, "ROOT", tmp_path)
    short = {"started_utc": "2000-01-01T00:00:00Z", "wall_cap_h": 1}
    states = iter([[short], [short], []])
    monkeypatch.setattr(u, "running_jobs", lambda: next(states))
    monkeypatch.setattr(u, "busy", lambda: bool(u.running_jobs()))
    monkeypatch.setattr(u, "ends_within", lambda j, s: True)
    monkeypatch.setattr(u, "busy", iter([True, True, False]).__next__)
    monkeypatch.setattr(u, "running_jobs", lambda: [short])
    assert u.take_turn(15, step=0)          # overdue: waits for the job to end
    u.release_queue()
    monkeypatch.setattr(u, "busy", lambda: True)
    assert not u.take_turn(8)               # not overdue: leaves the queue alone
    assert not u.take_turn(15, wait=0, step=0) and not u.held


def test_a_long_job_is_not_waited_for():
    assert u.ends_within({"started_utc": "2000-01-01T00:00:00Z", "wall_cap_h": 24}, 3600)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert not u.ends_within({"started_utc": now, "wall_cap_h": 24}, 8 * 3600)
    assert not u.ends_within({}, 8 * 3600)


def test_release_and_timeout_leave_nothing_holding(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "organic"))
    from expq.store import upgrade_gate
    monkeypatch.setattr(u, "ROOT", tmp_path)
    assert u.hold_queue()
    try:
        u.run(["sh", "-c", "sleep 30 & wait"], cwd=tmp_path, timeout=1)
    except subprocess.TimeoutExpired:
        pass
    u.release_queue()
    with upgrade_gate(tmp_path) as free:
        assert free

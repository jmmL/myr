"""queueviz StateCache: one background build at a time, stale-only rebuilds, Refresh rate limit (21 Dec speed fix)."""
import importlib.util
import threading
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("qv_server", Path(__file__).with_name("server.py"))
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)


def make(max_age=120.0, min_age=20.0, delay=0.0):
    calls = []
    gate = threading.Event()

    def build():
        calls.append(time.time())
        if delay:
            gate.wait(delay)
        return {"n": len(calls)}
    return srv.StateCache(build=build, max_age=max_age, min_age=min_age), calls, gate


def wait_idle(c):
    for _ in range(200):
        if not c.building:
            return
        time.sleep(0.01)


def test_first_get_waits_then_serves_cache():
    c, calls, _ = make()
    body, meta = c.get(wait=5)
    assert body == b'{"n": 1}' and meta["building"] is False and meta["build_s"] is not None
    for _ in range(5):
        assert c.get()[0] == b'{"n": 1}'
    assert len(calls) == 1


def test_stale_snapshot_served_while_rebuilding():
    c, calls, gate = make(max_age=0.0, delay=5)
    gate.set()
    c.get(wait=5)
    wait_idle(c)
    gate.clear()
    body, meta = c.get()              # stale: a rebuild starts, the old snapshot comes back at once
    assert body == b'{"n": 1}' and meta["building"] is True
    c.get(), c.get()                  # no second concurrent build
    assert len(calls) == 2
    gate.set()
    wait_idle(c)
    assert c.get()[0] in (b'{"n": 2}', b'{"n": 3}')


def test_refresh_rate_limit():
    c, calls, _ = make(min_age=60.0)
    c.get(wait=5)
    c.get(force=True)
    wait_idle(c)
    assert len(calls) == 1            # younger than min_age: Refresh doesn't rebuild
    c.min_age = 0.0
    c.get(force=True)
    wait_idle(c)
    assert len(calls) == 2


def test_build_error_keeps_last_snapshot():
    state = {"fail": False}

    def build():
        if state["fail"]:
            raise RuntimeError("bad")
        return {"ok": 1}
    c = srv.StateCache(build=build, max_age=0.0)
    c.get(wait=5)
    wait_idle(c)
    state["fail"] = True
    c.get()
    wait_idle(c)
    body, meta = c.get()
    assert body == b'{"ok": 1}' and "bad" in (meta["error"] or "")


def test_viewed_recently():
    c, _, _ = make()
    assert not c.viewed_recently()
    c.get(wait=5)
    assert c.viewed_recently()

"""queueviz must not freeze on old data (27 Dec: 96 links to deleted decks crashed every rebuild for a day, unseen)."""
import importlib.util
import json
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("qv_server", Path(__file__).with_name("server.py"))
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    run = d / "organic" / "runs" / "999-x"
    run.mkdir(parents=True)
    (run / "deck.json").symlink_to(d / "deleted.json")
    (run / "old.jsonl").symlink_to(d / "deleted.jsonl")
    (run / "good.json").write_text(json.dumps({"score": 0.55, "ci95": 0.02, "pairs": 100}))
    srv.ROOT = d
    arms = srv.scan_results("999")
    assert [a["label"] for a in arms] == ["good"], arms
    print("ok: links to deleted files are skipped")

    def boom(num, ttl):
        raise FileNotFoundError("gone")
    problems = {}
    assert srv.safe_scan(boom, "999", 1.0, problems) == [] and "999" in problems
    print("ok: one unreadable experiment is reported, not fatal")

    f = d / "code.py"
    f.write_text("x = 1\n")
    a = srv.source_stamp((f,))
    assert srv.compiles((f,))
    f.write_text("x = (\n")
    assert not srv.compiles((f,))
    f.unlink()
    assert srv.source_stamp((f,)) != a and not srv.compiles((f,))
    print("ok: changed code is noticed, broken code is not restarted into")

c = srv.StateCache(build=lambda: 1 / 0)
c.get(wait=5)
_, meta = c.get()
assert "ZeroDivisionError" in meta["error"] and meta["age_s"] is None
print("ok: a failed rebuild reaches the page")

import time
with tempfile.TemporaryDirectory() as d:
    srv.COLAB_STATUS = Path(d) / "status.json"
    srv.ROOT, srv.load_index = Path(d), dict
    now = time.time()
    srv.COLAB_STATUS.write_text(json.dumps({"updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                                            "session": {"state": "running"}, "jobs": [{"id": "999-x", "state": "running"}]}))
    assert srv.read_colab(now, backed={"999-x"})["jobs"][0]["state"] == "running"
    other = srv.read_colab(now, backed={"998-y"})
    assert other["jobs"][0]["state"] != "running"
    c = srv.read_colab(now, backed=set())
    assert c["unbacked"] and c["jobs"][0]["state"] != "running" and c["phase"] == "stopped"
print("ok: a status file alone cannot make a Colab job show as running")

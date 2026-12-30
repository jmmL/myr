"""The clean-up's line on the tracker: the numbers come from the sweep's own state file, and an odd one can't break the page."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


def test_last_sweep(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROOT", tmp_path)
    assert server.read_cleanup() == {}
    f = tmp_path / "organic/runs/queue-v2/sweep.json"
    f.parent.mkdir(parents=True)
    last = {"utc": "2026-12-25T01:00:00Z", "removed_bytes": 5, "freed_bytes": 3, "bin_bytes": 2, "free_gb": 33.1, "go_cache_bytes": 9, "could_go": {"save": {"n": 1, "bytes": 7}}, "doubtful": {}}
    f.write_text(json.dumps({"last": last, "stopped": {"utc": "2026-12-25T00:00:00Z", "why": "old"}}))
    c = server.read_cleanup()
    assert (c["removed"], c["freed"], c["bin"], c["listed"], c["note"], c["failed"], c["go_cache"]) == (5, 3, 2, 7, "", False, 9)
    f.write_text(json.dumps({"last": last, "error": {"utc": "2026-12-25T02:00:00Z", "why": "x"}}))
    assert server.read_cleanup()["failed"]
    for odd in ("[]", "{", '{"last": 3}', '{"last": {"could_go": 4}}'):
        f.write_text(odd)
        assert server.read_cleanup() == {}

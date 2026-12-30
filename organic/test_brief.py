"""`exp_queue.py status --brief` (token-saving trial, 21 Dec)."""
import datetime as dt

import exp_queue as qmod
from expq.brief import MAX_FAILED, NEXT_PER_MACHINE, brief_lines
from expq.testing import QueueEnv

NOW = dt.datetime(2026, 12, 21, 18, 0, tzinfo=dt.timezone.utc)


def job(i, **kw):
    d = {"id": i, "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu", "command": ["true"]}
    d.update(kw)
    return d


def jobs():
    return [
        job("run1", status="running", started_utc="2026-12-21T16:30:00Z", cores=10),
        job("k1", status="running", resource="kaggle-cpu", started_utc="2026-12-21T17:50:00Z"),
        job("old-fail", status="failed", finished_utc="2026-12-19T10:00:00Z", fail_reason="ancient"),
        job("new-fail", status="failed", finished_utc="2026-12-21T12:00:00Z", fail_reason="exit_1 " + "x" * 200),
        job("gate", status="done", finished_utc="2026-12-21T13:00:00Z",
            gate_result={"passed": False, "observed": 0.48, "op": ">=", "threshold": 0.5}),
        job("p1"), job("p2", depends_on=["p1"]), job("p3", approved=False), job("p4"), job("p5"),
        job("kp", resource="kaggle-cpu"),
    ]


def test_brief_sections_and_marks():
    out = brief_lines(jobs(), NOW)
    text = "\n".join(out)
    assert out[0].startswith("Queue 2026-12-21 18:00Z: 2 running, 6 pending, 2 failed in 24h")
    assert "run1" in text and "1h30m" in text and "10c" in text and "10m" in text
    assert "p1, p2*, p3! (+2)" in text          # queue order, capped, deps and approval marks
    assert "kaggle-cpu  kp" in text
    assert "new-fail" in text and "gate FAIL 0.48 >= 0.5" in text and "old-fail" not in text
    assert all(len(ln) <= 110 for ln in out)    # long fail reasons are cut
    assert len(out) <= 20


def test_brief_caps_long_queues():
    many = [job(f"f{i}", status="failed", finished_utc="2026-12-21T17:00:00Z") for i in range(12)]
    many += [job(f"p{i}") for i in range(30)]
    out = brief_lines(many, NOW)
    assert sum(ln.startswith("  f") for ln in out) == MAX_FAILED
    assert "  … 7 more" in out
    assert f"(+{30 - NEXT_PER_MACHINE})" in "\n".join(out)
    assert len(out) <= 20


def test_brief_empty_queue():
    out = brief_lines([], NOW)
    assert out[0].startswith("Queue") and out.count("  (none)") == 2


def test_cli_status_brief(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=jobs())
    assert qmod.main(env.argv("status", "--brief")) == 0
    sub = capsys.readouterr().out
    assert sub.startswith("Queue ") and "NEXT" in sub and len(sub.splitlines()) <= 20
    assert qmod.main(env.argv("--status", "--brief")) == 0
    assert capsys.readouterr().out.startswith("Queue ")
    assert qmod.main(env.argv("status")) == 0
    assert capsys.readouterr().out.startswith("Queue ")
    assert qmod.main(env.argv("status", "--full")) == 0
    assert "Next eligible job" in capsys.readouterr().out


def test_a_match_that_ended_at_a_look_is_decided_not_failed():
    def look(i, passed, says):
        return job(i, status="done", exit_code=int(not passed), look={"at": 1000}, finished_utc="2026-12-21T13:00:00Z",
                   gate_result={"passed": passed, "observed": 0.53, "op": "at", "threshold": f"1000 pairs: {says}"})
    text = "\n".join(brief_lines([look("won", False, "win"), look("flat", False, "stop: no gain"), look("goes-on", True, "play on")], NOW))
    assert "FAILED" not in text and "0 failed" in text and "goes-on" not in text
    assert "DECIDED (24h)" in text and "1000 pairs: win (score 0.53)" in text and "stop: no gain" in text

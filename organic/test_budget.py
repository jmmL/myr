"""Approval by experiment (expq/budget.py): what a budget covers, what it never covers, and jobs about a bot that went out of use."""
import json
import math

import pytest

from expq import budget, cli
from expq.store import approve_job, edit_job, load_queue, mutate_queue, reset_job, resume_attempt, retry_job
from expq.testing import QueueEnv

E = "2026-12-27_900_x"


def kag(i, shards=5, hours=10, **kw):
    return {"id": i, "exp_id": E, "resource": "kaggle-cpu", "status": "pending", "approved": False, "kaggle": {"shards": shards, "hours": hours}} | kw


def mac(i, h=2, **kw):
    return {"id": i, "exp_id": E, "resource": "mac-cpu", "status": "pending", "approved": False, "wall_cap_h": h} | kw


def data(*jobs, **caps):
    return {"version": 1, "jobs": list(jobs), "experiments": {"900": {"by": "approver"} | {k.replace("_", "-"): v for k, v in caps.items()}}}


def test_jobs_are_approved_while_the_hours_last():
    d = data(kag("a"), kag("b"), kag("c"), kag("small", 1), kaggle_cpu=115)
    assert budget.cover(d, []) == ["a", "b", "small"]
    assert "115 h of kaggle-cpu, 110 used or promised, and this job may take 50" in budget.over(d, [], d["jobs"][2])
    assert budget.cover(d, []) == []


def test_hours_used_count_also_when_archived():
    d = data(mac("done", 9, status="done", wall_s=3600), mac("off", 9, status="disabled"), mac("run", 3, status="running"), mac("new", 2), mac=7)
    old = [mac("old", 9, status="failed", wall_s=7200), mac("done", 9, status="done", wall_s=3600)]
    assert budget.spent(d, old, "900", "mac") == 6
    assert budget.cover(d, old) == []
    assert budget.cover(d, []) == ["new"]


def test_what_a_budget_never_covers():
    never = [mac("money", uses=["colab"]), mac("author", held_by_author=True), mac("hand", held_by_hand=True), mac("when", approve_when={"after_job": ["x"]}),
             mac("guard", needs_approval=["the memory guard stopped it 2 times"]), mac("void", approval_void="no"), mac("bot", held_for_bot="c1"),
             mac("nobid", needs_approval=["uses Kaggle GPU hours, and has no bid (x)"]), {k: v for k, v in mac("endless").items() if k != "wall_cap_h"}]
    other = mac("other") | {"exp_id": "2026-12-27_901_y"}
    d = data(*never, other, {"id": "light", "exp_id": E, "resource": "local-light", "status": "pending", "approved": False}, kag("unnamed pool"), mac=1000)
    assert budget.hours(never[-1]) == math.inf
    assert budget.cover(d, []) == []


def test_earlier_runs_count_and_a_retry_can_go_over(tmp_path):
    env = QueueEnv.create(tmp_path, jobs=[kag("a", approved=True, status="failed", shards_state={"0": {"state": "collected"}}),
                                          mac("m", approved=True, status="failed", wall_s=3600), kag("never", approved=True, status="skipped")])
    mutate_queue(env.queue, lambda d: budget.set_budget(d, "900", {"kaggle-cpu": 99, "mac": 3}, "u"))

    def fits(d, back):
        return next((w for j in d["jobs"] if j["id"] in back and (w := budget.over(d, [], j))), None)
    with pytest.raises(ValueError, match="budget"):
        retry_job(env.queue, "a", fits)
    assert env.job("a")["status"] == "failed" and "hours_before" not in env.job("a")
    assert retry_job(env.queue, "m", fits) == ["m"]
    assert budget.hours(env.job("m")) == 3
    reset_job(env.queue, "never")
    assert "hours_before" not in env.job("never")


def test_a_released_job_stays_within_the_budget():
    d = data(kag("a", held_by_author=True), kag("b", held_by_author=True), mac("long", 20, held_by_author=True, needs_approval=["may run for more than 8 hours"]), kaggle_cpu=60)
    assert budget.release(d, [], "a") == "released a" and d["jobs"][0]["approved"]
    assert budget.OVER in budget.release(d, [], "b") and not d["jobs"][1]["approved"]
    assert "more than 8 hours" in budget.release(d, [], "long") and not d["jobs"][2]["approved"]
    d["experiments"]["900"]["mac"] = 30
    assert budget.cover(d, []) == ["long"] and d["jobs"][2]["needs_approval"] == ["may run for more than 8 hours"]       # the memory guard still sees that it costs


def test_a_restart_that_would_go_over_waits(tmp_path):
    start = {"approved": True, "status": "running", "attempt_id": "x", "started_utc": "2026-12-20T00:00:00Z"}
    env = QueueEnv.create(tmp_path, jobs=[mac("a", 3, **start), mac("b", 3, **start) | {"exp_id": "2026-12-27_901_y"}])
    mutate_queue(env.queue, lambda d: budget.set_budget(d, "900", {"mac": 3}, "u"))
    assert resume_attempt(env.queue, "a", "x", "a crash") and resume_attempt(env.queue, "b", "x", "a crash")
    assert env.job("a")["hours_before"] == 3                 # not the days since: the Mac was off
    assert not env.job("a")["approved"] and budget.OVER in env.job("a")["needs_approval"][0] and env.job("b")["approved"]


def test_a_held_job_counts_only_what_it_used():
    d = data(mac("held", 20, hours_before=2, held_by_hand=True), mac("new", 3), mac=10)
    assert budget.spent(d, [], "900", "mac") == 2 and budget.cover(d, []) == ["new"]


def test_release_looks_again_at_the_holds():
    for k in ("held_by_hand", "held_for_bot", "approve_when", "approval_void"):
        d = data(mac("a", held_by_author=True, **{k: "x"}), mac=10)
        assert "only be approved on the Mac" in budget.release(d, [], "a") and not d["jobs"][0]["approved"]


def test_zero_keeps_an_experiment_off_a_machine():
    d = data(mac("a"), kag("b"), mac=0, kaggle_cpu=50)
    assert budget.over(d, [], d["jobs"][0]) and budget.cover(d, []) == ["b"]


def test_a_retired_bot_holds_its_waiting_jobs_once():
    d = data(kag("tag", target_bot="c1", approved=True), kag("exp", approved=True), kag("run", target_bot="c1", status="running", approved=True),
             kag("free", approved=True) | {"exp_id": "2026-12-27_901_y"}, bot="c1")
    assert budget.hold_retired(d, {"c0"}) == []             # c1 was never in use here: a wrong name, or a commit still to come
    assert budget.hold_retired(d, {"c1"}) == [] and budget.hold_retired(d, set()) == []
    assert budget.hold_retired(d, {"c2"}) == [("tag", "c1"), ("exp", "c1")]
    assert not d["jobs"][0]["approved"] and d["jobs"][2]["approved"]
    d["jobs"][0]["approved"] = True                       # someone wants it all the same
    assert budget.hold_retired(d, {"c2"}) == []


def test_bots_now(tmp_path):
    assert budget.bots_now(tmp_path) == set()
    (tmp_path / "organic/bots").mkdir(parents=True)
    (tmp_path / budget.BOTS).write_text(json.dumps({"_doc": "x", "mh3": {"bot": "c1", "battlesphere": {"bot": "K2"}}, "engine": "dirac"}))
    assert budget.bots_now(tmp_path) == {"c1"}


def test_a_better_bid_goes_first():
    jobs = [{"id": i, "exp_id": f"2026-12-27_{n}_x", "resource": r, "status": s} for i, n, r, s in
            (("run", 901, "kaggle-gpu", "running"), ("cpu", 902, "kaggle-cpu", "pending"), ("poor", 903, "kaggle-gpu", "pending"), ("none", 904, "kaggle-gpu", "pending"))]
    new = {"id": "n", "exp_id": E, "resource": "kaggle-gpu"}
    assert budget.place_before(jobs, new, {"900": 2.0, "903": 1.0}) == "poor"
    assert budget.place_before(jobs, new, {"900": 0.5, "903": 1.0}) == "none"
    assert budget.place_before(jobs, new, {"903": 1.0}) is None


def test_the_command_and_a_hold_by_hand(tmp_path, capsys):
    env = QueueEnv.create(tmp_path, jobs=[mac("a"), mac("b")])
    (tmp_path / "organic/bots").mkdir(parents=True)
    (tmp_path / budget.BOTS).write_text(json.dumps({"mh3": {"bot": "c1"}}))
    assert cli.main(env.argv("budget", "900", "--mac", "10")) == 2                      # nobody said yes
    assert cli.main(env.argv("budget", "900", "--mac", "10", "--bot", "C1", "--by", "approver")) == 2                    # no such bot
    ask = env.argv("budget", "900", "--mac", "10", "--bot", "c1", "--by", "approver, 27 Dec")
    assert cli.main(ask) == 0 and "would approve now: a, b" in capsys.readouterr().out and "experiments" not in load_queue(env.queue)
    assert cli.main([*ask, "--yes"]) == 0
    assert "900: mac 0.0 of 10 h; about c1; approved by approver, 27 Dec" in capsys.readouterr().out
    edit_job(env.queue, "a", {"approved": False})
    assert mutate_queue(env.queue, lambda d: budget.cover(d, [])) == ["b"]
    approve_job(env.queue, "a")
    assert "held_by_hand" not in env.job("a")
    assert cli.main(env.argv("budget", "900", "--remove")) == 0 and not load_queue(env.queue)["experiments"]

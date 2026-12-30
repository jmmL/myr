"""The faults of 25 Dec 2026 that left the Mac idle: wrong memory bookings, jobs skipped after a memory kill, no warning before the work
ran out, a stale copy of the code, inputs that weren't in the job's checkout, and nothing that recorded any of it."""
import json
import subprocess
import time

import pytest

from expq import autopilot, pull, rehearse, store, submit, usage, watch
from expq.interfaces import Capacities
from test_autopilot import EXP, RUN, World, job, kaggle, sh, w  # noqa: F401

T = 1_798_200_000.0           # 25 Dec 2026, 12:00 UTC
CAPS = Capacities(mac_cores=10, kaggle_cpu_sessions=2)


def utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ---- memory bookings -----------------------------------------------------------------------------------------------------
def booked(**kw):
    j = job(**kw)
    return [x for x in submit._mem_from(j)]


@pytest.mark.parametrize("kw, why", [
    ({"mem_from": None}, "has nothing behind it"),
    ({"mem_from": {"guess": 5}}, "must say where"),
    ({"mem_gb": 5, "mem_from": {"measured_gb": 12.2, "how": "Activity Monitor, all ten"}}, "over the 10 GB"),
    ({"mem_gb": 5, "mem_from": {"measured_gb": 6, "how": "ps over a whole run"}}, "book 6.6"),
    ({"mem_gb": 7, "mem_from": {"measured_gb": 6, "how": "ps"}}, "how it was measured"),
    ({"mem_gb": 7, "mem_from": {"measured_gb": True, "how": "ps over a whole run"}}, "needs measured_gb"),
    ({"mem_gb": 5, "mem_from": {"first_run": True}}, "books mem_gb 10"),
    ({"mem_gb": 10, "wall_cap_h": 3, "mem_from": {"first_run": True}}, "at most 0.5 hours"),
    ({"mem_from": {"job": "a"}}, "an earlier job"),
])
def test_a_booking_needs_a_measurement_and_the_refusal_says_what_is_missing(kw, why):
    assert len(booked(**kw)) == 1 and why in booked(**kw)[0]


def test_sound_bookings_pass():
    assert booked(mem_gb=6.6, mem_from={"measured_gb": 6, "how": "ps over a whole run"}) == []
    assert booked(mem_gb=10, mem_from={"measured_gb": 9.6, "how": "ps over a whole run"}) == []      # its margin would pass the cap
    assert booked(mem_gb=10, wall_cap_h=0.5, mem_from={"first_run": True}) == []


def test_an_earlier_job_counts_only_if_it_is_the_same_kind_and_was_measured():
    new = job("b", mem_gb=5, cores=10, mem_from={"job": "a"})
    old = job("a", cores=10, status="done", used_gb=4)
    ask = lambda **kw: submit.mem_short(new, {**old, **kw}, CAPS)
    assert ask() is None
    assert "no job a" in submit.mem_short(new, None, CAPS)
    assert "another kind of job" in ask(command=["bash", "organic/other.sh"]) and "another kind" in ask(resource="mac-gpu")
    assert "no memory figure" in ask(used_gb=None) and "is failed" in ask(status="failed")
    assert "book 9.9" in ask(used_gb=9)
    assert "a used 4 GB on 5 cores and this one asks for 10: book 8.8" in ask(cores=5)
    assert "make it smaller" in ask(used_gb=12.2)                                                  # 334-score, as it was


def test_the_mac_checks_the_named_job(w):  # noqa: F811
    w.put(job("old", status="done", mem_gb=1, used_gb=3.0, observed_peak_gb=2.0))
    w.send("n1", job("n", mem_gb=2, mem_from={"job": "old"}, approved=False))
    assert "mem_gb 2 is too little: old used 3 GB: book 3.3" in w.answer("n1")["why"][0]
    w.send("n2", job("n", mem_gb=3.5, mem_from={"job": "old"}, approved=False))
    assert w.answer("n2")["answer"] == "accepted"
    w.send("n3", job("x", mem_gb=10, wall_cap_h=0.2, mem_from={"first_run": True}, approved=False), job("y", mem_gb=5, mem_from={"job": "x"}))
    assert "must also be in depends_on" in w.answer("n3")["why"][0]
    w.send("n4", job("x", mem_gb=10, wall_cap_h=0.2, mem_from={"first_run": True}, approved=False), job("y", mem_gb=5, mem_from={"job": "x"}, depends_on=["x"]))
    assert w.answer("n4")["answer"] == "accepted"
    y = w.env.job("y")
    assert w.s.auto.short_of_memory(y, [w.env.job("x")]) is None                                  # not known yet
    assert "book 7.7" in w.s.auto.short_of_memory(y, [w.env.job("x") | {"status": "done", "used_gb": 7}])


def test_small_processes_count_in_what_a_job_used(tmp_path):
    """Ten processes of 0.9 GB each were invisible: only those of 1 GB and more were noted."""
    from expq import hostmem
    procs = [hostmem.Proc(i, 1, 1, 0, 0.9, "python", registered=True, job_id="a") for i in range(10)] + [hostmem.Proc(99, 1, 9, 0, 0.5, "python")]
    g = hostmem.MemGuard(root=tmp_path, ram_gb=16.0, swap_fn=lambda: (1.0, 0.1), pressure_fn=lambda: "normal", swapouts_fn=lambda: None,
                         disk_fn=lambda p: (100.0, 0.5), procs_fn=lambda least, pg: [p for p in procs if p.footprint_gb >= least])
    s = g.sample({}, force=True)
    assert s.job_gb == {"a": pytest.approx(9.0)} and s.procs == () and g.verdict.level == "ok"      # the guard itself judges as before


def test_a_second_memory_kill_is_an_alert_with_what_to_do(w):  # noqa: F811
    w.put(job("hog", mem_gb=5, observed_peak_gb=12.2, memguard_kills=1))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s._memguard_kill("hog", "memory")
    e = w.events("held")[0]
    assert "stopped it 2 times (books 5 GB, used 12.2 GB)" in e["text"] and "edit ID mem_gb" in e["text"]
    assert watch.line(e).startswith("TELL: HELD |") and not w.env.job("hog")["approved"]


def test_a_first_kill_that_leaves_the_job_waiting_is_told(w):  # noqa: F811
    w.put(job("hog", mem_gb=5, observed_peak_gb=12.2), job("fine", mem_gb=5, observed_peak_gb=4))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s._memguard_kill("hog", "memory")
    w.s._memguard_kill("fine", "memory")
    assert [e["job"] for e in w.events("held")] == ["hog"] and w.env.job("hog")["approved"]


def test_a_stopped_job_never_approves_itself_again(w):  # noqa: F811
    """308-long1 is approved for a time that has passed by the time the memory guard stops it."""
    when = {"not_before": "2026-01-01T00:00:00Z"}
    w.put(job("paid", approved=True, needs_approval=["Kaggle"], approve_when=when), job("b", approved=False, approve_when=when))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s._memguard_kill("paid", "memory")
    w.s.auto.approvals(json.loads(w.env.queue.read_text()))
    assert not w.env.job("paid")["approved"] and w.env.job("b")["approved"]
    store.approve_job(w.env.queue, "paid", when=when)
    store.approve_job(w.env.queue, "paid")
    assert w.env.job("paid")["approved"] and "approve_when" not in w.env.job("paid")


def test_the_peak_that_got_a_job_stopped_is_in_the_alert(w):  # noqa: F811
    """The guard stops a job in the same tick that measures it, before the peak used to be written down."""
    from types import SimpleNamespace
    w.put(job("hog", mem_gb=5, status="running", attempt_id="x"))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s.memguard = SimpleNamespace(cfg=SimpleNamespace(enabled=True), snapshot=SimpleNamespace(procs=[SimpleNamespace(job_id="hog", footprint_gb=12.2)], job_gb={"hog": 12.4}),
                                   log=lambda *a, **k: None)
    w.s._memguard_kill("hog", "memory")
    assert "used 12.2 GB" in w.events("held")[0]["text"] and w.env.job("hog")["kill_requested"]


def test_a_fault_in_the_telling_never_keeps_a_job_running(w, monkeypatch):  # noqa: F811
    w.put(job("hog", mem_gb=5, status="running", attempt_id="x", memguard_kills=1))
    monkeypatch.setattr(w.s.auto, "event", lambda *a: {}["seq"])
    with pytest.raises(KeyError):
        w.s._memguard_kill("hog", "memory")
    assert w.env.job("hog")["requeue_after_kill"]


def test_a_failures_reason_has_no_part_of_a_name(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(autopilot, "scrub", lambda s: s.replace("somebody", "<name>"))
    log = w.mac / "organic/runs/queue/f.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("error: " + "x" * 289 + "somebody\n")
    assert "some" not in autopilot.why_failed({"id": "f", "fail_reason": "exit_1"}, w.mac)
    log.write_text("somebody broke: error " + "x" * 90 + "\n" + ("y" * 99 + "\n") * 198 + "z" * 95 + "\n")
    assert "body" not in autopilot.why_failed({"id": "f", "fail_reason": "exit_1"}, w.mac)


def ends(w, how):  # noqa: F811
    """A running job with one behind it, asked to stop; `how` it is found."""
    w.put(job("a", status="running", attempt_id="x", pid=999999, pgid=999999, proc_start="never", started_utc=utc(w.clock.t), kill_requested="now memory", requeue_after_kill=True),
          job("b", depends_on=["a"], approved=False))


def test_a_stopped_job_whose_scheduler_went_too_goes_back_without_skipping_others(w):  # noqa: F811
    ends(w, "gone")
    w.start().adopt_all()
    w.s.tick()
    assert w.env.job("a")["status"] in ("pending", "running") and "kill_requested" not in w.env.job("a") and w.env.job("b")["status"] == "pending"


def test_its_leftovers_must_be_gone_first(w, monkeypatch):  # noqa: F811
    from expq import scheduler
    ends(w, "gone")
    monkeypatch.setattr(scheduler, "group_alive", lambda pgid: True)
    w.start().adopt_all()
    assert w.env.job("a")["status"] == "failed"


def test_a_job_that_ended_well_as_the_stop_came_is_done(w):  # noqa: F811
    from types import SimpleNamespace
    ends(w, "done")
    w.s.active["a"] = "x"
    stopped = []
    w.s.local.poll = lambda j: SimpleNamespace(state="exited", runtime={})
    w.s.local.stop = lambda *a, **k: stopped.append(a)
    w.s.local.collect = lambda j: SimpleNamespace(rc=0, reason="ok", runtime={"status": "done", "exit_code": 0})
    w.s.poll_running()
    assert not stopped and w.env.job("a")["status"] == "done"


@pytest.mark.parametrize("kw", [{"mem_gb": None}, {"mem_gb": "much"}, {"mem_from": ["a"]}, {"depends_on": None}])
def test_a_booking_edited_into_nonsense_never_stops_the_scheduler(w, kw):  # noqa: F811
    j = job("y", mem_from={"job": "a"}, depends_on=["a"], submitted={"name": "n"}, approved=True) | kw
    why = w.s.auto.short_of_memory(j, [job("a", status="done", used_gb=3)])
    assert ("can't be checked against a" in why) if "mem_gb" in kw else why is None


def test_a_job_of_the_same_file_must_be_of_the_same_kind(w):  # noqa: F811
    first = job("x", mem_gb=10, wall_cap_h=0.2, mem_from={"first_run": True}, approved=False, resource="mac-gpu")
    w.send("n1", first, job("y", mem_gb=5, mem_from={"job": "x"}, depends_on=["x"]))
    assert "another kind of job" in w.answer("n1")["why"][0]


# ---- the clock -------------------------------------------------------------------------------------------------------------
def shards(*states):
    return {str(i): {"state": s} for i, s in enumerate(states)}


def test_idle_hours_by_machine_and_session(tmp_path):
    c = usage.Clock(tmp_path)
    run = [job("m", status="running"), kaggle("k", status="running", shards_state=shards("running", "collected"))]
    for k in range(121):                                   # an hour with a Mac job and one session of two
        c.tick(run, 2, T + 30 * k)
    for k in range(1, 121):                                # an hour with only a program that watches a cloud machine
        c.tick([job("c", resource="local-light", status="running")], 2, T + 3600 + 30 * k)
    c.tick([], 2, T + 7200 + 5 * 3600)                     # the Mac slept: neither busy nor idle
    assert c.table() == {"2026-12-25": {"watched_h": 2.0, "mac_idle_h": 1.0, "kaggle_idle_h": [1.0, 2.0], "from": "clock"}}


def test_past_days_come_from_the_log_once(tmp_path):
    log = tmp_path / "supervisor.log"
    beat = lambda t, ids: f"[queue {utc(t)}] heartbeat: running {ids}; started now nothing; next nothing booked\n"
    log.write_text("".join(beat(T - 7200 + 600 * k, "m, k" if k < 6 else "nothing") for k in range(12)) + "noise\n" + beat(T + 9999, "m"))
    k = kaggle("k", status="done", shards_state={"0": {"state": "collected", "pushed_utc": utc(T - 7200), "collected_utc": utc(T - 3600)}})
    c = usage.Clock(tmp_path)
    assert not c.wants_past()
    c.tick([], 2, T)
    assert c.wants_past()
    c.keep_past(c.past(log, [job("m"), k], 2))
    assert not c.wants_past()
    assert c.table() == {"2026-12-25": {"watched_h": 1.83, "mac_idle_h": 0.83, "kaggle_idle_h": [0.83, 1.83], "from": "log"}}


def test_the_board_has_times_idle_hours_and_what_is_left(w, capsys):  # noqa: F811
    w.send("n", job(approved=False))
    w.answer("n")
    w.put(job("d", status="done", started_utc="2026-12-25T10:00:00Z", finished_utc="2026-12-25T11:00:00Z", added_utc="2026-12-25T09:00:00Z"))
    w.tick(3)
    b = json.loads(json.dumps(w.s.auto.board())) | {"ts": time.time()}
    assert w.board()["usage"] and b["held"][0]["added"] and b["finished"][0]["started"] == "2026-12-25T10:00:00Z" and b["finished"][0]["added"] == "2026-12-25T09:00:00Z"
    day = next(iter(b["usage"].values()))
    assert day["watched_h"] > 0 and day["mac_idle_h"] == day["watched_h"] and len(day["kaggle_idle_h"]) == Capacities().kaggle_cpu_sessions
    assert b["left"]["mac"] == 0 and b["left"]["could"]["mac"][0]["job"] == "a"
    import sys
    sys.path.insert(0, str(submit.Path(__file__).resolve().parents[1] / "tools"))
    import queue_client
    queue_client.status(b, "")
    queue_client.idle(b)
    out = capsys.readouterr().out
    assert "the Mac has nothing to run. What would give it work: a (1 jobs" in out and "Mac idle" in out


# ---- running dry -------------------------------------------------------------------------------------------------------------
def left(jobs, now=T, notes=(), caps=CAPS):
    times, stuck = usage.Times(jobs), usage.stuck_now(jobs, notes, caps)
    return usage.forecast(jobs, caps, now, times, stuck), usage.openers(jobs, stuck, now, times, lambda j: "why")


def waiting(jid, h=1.0, **kw):
    return job(jid, status="pending", wall_cap_h=h * 2, cores=10, **{"approved": True, **kw})      # with nothing to go by, half the limit


def test_a_broken_clock_file_and_odd_parts_stop_nothing(w):  # noqa: F811
    w.put(kaggle("k", status="done", finished_utc="2026-12-25T10:00:00Z", shards_state=[1]))
    f = w.mac / usage.FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    for bad in ("[1]", '{"days": [3]}', '{"days": {"2026-12-24": {"watched_h": "x"}}, "last": 1}', '{"days": {"2026-12-24": {"watched_h": "1.5", "mac_idle_h": 0, "kaggle_idle_h": []}}}', '{"last": "soon"}'):
        f.write_text(bad)
        w.tick(2)
        assert json.loads(f.read_text())["last"] == w.clock.t
        w.s.auto.usage.table()
    w.send("n1", job("n", approved=False))
    assert w.answer("n1")["answer"] == "accepted"
    assert usage.busy([kaggle("k", status="running", shards_state=[1])]) == (False, 0)


def test_a_name_is_taken_out_before_a_text_is_cut(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(autopilot, "scrub", lambda s: s.replace("somebody", "<name>"))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s.auto.event("copy", {}, "x" * 896 + "somebody")
    assert "some" not in w.events("copy")[0]["text"]


def test_the_forecast_follows_dependencies_and_stops_at_a_job_that_needs_someone():
    jobs = [job("r", status="running", wall_cap_h=2, cores=10, started_utc=utc(T - 1800)), waiting("a", depends_on=["r"]), waiting("b", 0.5),
            waiting("c", approved=False, held_by_author=True, depends_on=["a"]), waiting("d", 5, depends_on=["c"])]
    f, could = left(jobs)
    assert f["mac"] == pytest.approx(2.0) and f["kaggle"] == 0          # half an hour of r, one of a, half of b
    assert could["mac"] == []                                           # c isn't the next thing yet: a must finish first
    jobs[1]["status"] = "done"
    f, could = left(jobs)
    assert f["mac"] == pytest.approx(1.0) and [(x["job"], x["jobs"], x["needs"]) for x in could["mac"]] == [("c", 2, "its own thread to release it")]


def test_jobs_side_by_side_and_a_light_read_between_two_blocks():
    jobs = [job("x", status="running", wall_cap_h=2, cores=4, started_utc=utc(T)), waiting("y", 3, depends_on=["read"])]
    jobs[1]["cores"] = 4
    jobs += [job("read", resource="local-light", status="pending", approved=True, wall_cap_h=0.1, depends_on=["x"]), waiting("z", 1) | {"cores": 4}]
    assert left(jobs)[0]["mac"] == pytest.approx(1 + 0.05 + 3)          # z runs beside x; the three minutes of the read are no gap


def test_kaggle_is_dry_when_a_session_is():
    k = kaggle("k", status="running", shards_state={str(i): {"state": "running", "pushed_utc": utc(T)} for i in range(2)})
    k["kaggle"]["hours"] = 10
    more = kaggle("k2", status="pending", approved=True)
    more["kaggle"] = more["kaggle"] | {"hours": 10, "shards": 3}
    assert left([k])[0]["kaggle"] == pytest.approx(9)
    assert left([k, more])[0]["kaggle"] == pytest.approx(18)            # three parts on two sessions: one of them ends early
    later = waiting("m", depends_on=["k"])
    assert left([k, later])[0]["mac"] == 0                              # a Mac job behind nine hours of Kaggle is no work for now


def test_failed_jobs_wrong_bookings_and_approvals_are_what_someone_could_act_on():
    jobs = [job("bench", status="failed", finished_utc=utc(T - 600)), waiting("leg1", 4, depends_on=["bench"]) | {"status": "skipped"},
            waiting("leg2", 4, depends_on=["leg1"]) | {"status": "skipped"}, job("ancient", status="failed", finished_utc=utc(T - 30 * 86400)),
            waiting("big", 2, mem_gb=5, observed_peak_gb=12.2), waiting("paid", 1, approved=False, needs_approval=["uses colab"]),
            waiting("timed", 9, approved=False, approve_when={"not_before": utc(T + 7200)})]
    f, could = left(jobs)
    assert f["mac"] == 0
    assert [x["job"] for x in could["mac"]] == ["bench", "big", "paid"]           # most work first; `timed` starts by itself
    assert could["mac"][0]["jobs"] == 3 and "a repair" in could["mac"][0]["needs"] and "books mem_gb 5" in could["mac"][1]["needs"]
    assert could["mac"][2]["needs"] == "approval on the Mac (uses colab)"


def test_times_come_from_what_ran_before():
    old = [job(f"o{i}", status="done", wall_s=360, wall_cap_h=1, finished_utc=utc(T - i)) for i in range(3)]
    assert usage.Times(old).hours(job("n", wall_cap_h=10)) == pytest.approx(1.0)


def test_running_dry_is_told_ahead_and_once(w):  # noqa: F811
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    a = w.s.auto
    w.put(job("r", status="running", cores=10, wall_cap_h=12, started_utc=utc(w.clock())), job("next", approved=False, held_by_author=True))
    a.supply()
    assert [e for e in w.events("dry") if "the Mac" in e["text"]] == []           # six hours left
    w.clock.t += 5 * 3600
    for _ in range(3):
        a.supply()
    ev = [e for e in w.events("dry") if "the Mac" in e["text"]]
    assert len(ev) == 1 and "about 1.0 hours of work left" in ev[0]["text"] and "next (1 jobs" in ev[0]["text"]
    assert watch.line(ev[0]).startswith("TELL: RUNNING DRY |")


def test_a_fault_in_the_forecast_doesnt_stop_the_intake(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(usage, "forecast", lambda *a: 1 / 0)
    w.send("n", job(approved=False))
    assert w.answer("n")["answer"] == "accepted" and sum("ZeroDivision" in str(x) for x in w.said) == 1


# ---- the Mac's copy ------------------------------------------------------------------------------------------------------------
HEAD = "exp_id\tstatus\tobserved\n"


def test_the_register_is_merged_field_by_field():
    base = HEAD + "e1\tqueued\t-\ne2\tkeep\tx\n"
    mine = HEAD + "e1\trunning\t-\ne2\tkeep\tx\ne3\trunning\t-\n"
    new = HEAD + "e0\tkeep\tz\ne1\tqueued\tfound\ne2\tdiscard\tx\n"
    assert pull.merge_index(base, mine, new) == HEAD + "e0\tkeep\tz\ne1\trunning\tfound\ne2\tdiscard\tx\ne3\trunning\t-\n"
    # a row the queue added from a job's commit, and the thread has finished since
    done = HEAD + "e1\tqueued\t-\ne2\tkeep\tx\ne3\tkeep\twon\n"
    assert pull.merge_index(base, mine, done, lambda e: "e3\tqueued\t-") == HEAD + "e1\trunning\t-\ne2\tkeep\tx\ne3\tkeep\twon\n"
    for m, n, first in ((mine, done, lambda e: None), (base.replace("e2\tkeep\tx", "e2\tkeep\tmine"), base.replace("e2\tkeep\tx", "e2\tkeep\ttheirs"), lambda e: None),
                        (base.replace("queued", "keep"), base.replace("queued", "discard"), lambda e: None), (base, base.replace("observed", "seen"), lambda e: None)):
        with pytest.raises(pull.Stopped):
            pull.merge_index(base, m, n, first)


REPORT = "experiments/2026-12-24_801_y.md"


@pytest.mark.parametrize("status", ["planned", "running"])
def test_a_row_from_a_branch_not_merged_yet_stays(status):
    """25 Dec: 343's row, added as `planned` and set to `running`, stopped the pull; one still as it was added would have been lost."""
    head, one = "exp_id\tstatus\tidea\n", "e1\tkeep\tx\n"
    mine = head + one + f"e343\t{status}\tx\n"
    assert pull.merge_index(head + one, mine, head + one + "e2\tkeep\ty\n", lambda e: "e343\tplanned\tx") == head + one + "e2\tkeep\ty\n" + f"e343\t{status}\tx\n"


def test_quotes_survive_a_merge():
    row = lambda s, idea: f'exp_id\tstatus\tidea\ne1\t{s}\t{idea}\n'
    assert pull.merge_index(row("planned", "x"), row("running", "x"), row("planned", '"Q" idea')) == row("running", '"Q" idea')


def test_the_row_as_first_added_is_the_earliest_submissions(w, monkeypatch):  # noqa: F811
    w.put(job("late", submitted={"utc": "2026-12-25T20:00:00Z"}, commit="b" * 40), job("early", submitted={"utc": "2026-12-25T10:00:00Z"}, commit="a" * 40))
    monkeypatch.setattr(pull, "git", lambda root, *a, ok=True: f"{EXP}\t{a[1][0]}\n")
    assert pull.first_row(w.mac, w.env.queue, EXP) == f"{EXP}\ta"


class Copy:
    def __init__(self, w):  # noqa: F811
        self.w, self.mac = w, w.mac
        w.put()
        d = json.loads(w.env.queue.read_text())
        d["defaults"]["autopilot"]["pull"] = True
        w.env.queue.write_text(json.dumps(d))
        sh("git", "branch", "-M", "main", cwd=w.mac)
        sh("git", "checkout", "-q", "-B", "top/main", "origin/top/main", cwd=w.cloud)

    def push(self, **files):
        for name, text in files.items():
            p = self.w.cloud / {"data": "organic/data.txt", "index": "experiments/INDEX.tsv", "own": "organic/expq/watch.py", "new": "organic/new.txt",
                                "ignored": "organic/x.log", "report": REPORT}[name]
            p.write_text(text)
            sh("git", "add", "-f", str(p), cwd=self.w.cloud)
        return self.w.commit("update")

    def at(self):
        return sh("git", "rev-parse", "HEAD", cwd=self.mac)

    def text(self, name="organic/data.txt"):
        return (self.mac / name).read_text()


@pytest.fixture
def c(w):  # noqa: F811
    return Copy(w)


def test_the_macs_copy_follows_top_main_and_keeps_the_queues_register(c):
    index = c.mac / "experiments/INDEX.tsv"
    theirs = index.read_text() + "2026-12-24_801_y\t2026-12-24\tClaude\tx\tkeep\n"
    index.write_text(index.read_text() + "2026-12-24_802_z\t2026-12-24\tClaude\tx\trunning\n")           # what blocked it on 25 Dec
    new = c.push(data="v2\n", index=theirs)
    c.w.tick(4)
    assert c.at() == new and c.text() == "v2\n" and "_801_y" in index.read_text() and index.read_text().endswith("_802_z\t2026-12-24\tClaude\tx\trunning\n")
    assert not (c.mac / pull.SAVED).exists() and c.w.events("copy") == []


@pytest.mark.parametrize("what", ["running", "sending", "paid", "cost", "modal"])
def test_nothing_moves_while_a_job_runs_or_starts_or_was_approved_with_todays_files(c, what):
    j = {"running": job("j", status="running", attempt_id="legacy-1"), "paid": job("j", uses=["colab"], depends_on=["never"]),
         "cost": job("j", approved_cost_usd=2.0, depends_on=["never"]), "modal": job("j", resource="modal-cpu", depends_on=["never"]),
         "sending": kaggle("j", status="running", attempt_id="legacy-1", shards_state=shards("pushing"))}[what]
    c.w.put(job("never", approved=False), j)
    old = c.at()
    c.push(data="v2\n")
    c.w.tick(3)
    assert c.at() == old and c.text() == "v1\n" and "j " in c.w.s.auto.code["waits"]


def test_kaggle_work_far_away_is_no_obstacle(c):
    c.w.put(kaggle("j", status="running", attempt_id="legacy-1", shards_state=shards("running", "collected")))
    new = c.push(data="v2\n")
    c.w.tick(4)
    assert c.at() == new


@pytest.mark.parametrize("name, part", [("organic/data.txt", "data"), ("organic/new.txt", "new"), ("organic/x.log", "ignored")])
def test_nothing_local_is_overwritten(c, name, part):
    """A changed file, an untracked one, and an ignored one, which git replaces without a word unless told not to."""
    (c.mac / name).write_text("mine\n")
    index = c.mac / "experiments/INDEX.tsv"
    mine = index.read_text() + "2026-12-24_802_z\t2026-12-24\tClaude\tx\trunning\n"
    index.write_text(mine)
    old = c.at()
    c.push(**{part: "theirs\n"})
    c.w.tick(4)
    assert c.at() == old and c.text(name) == "mine\n" and index.read_text() == mine
    assert len(c.w.events("copy")) == 1 and "stays at" in c.w.events("copy")[0]["text"]


def test_the_queues_own_program_is_left_to_a_person(c):
    first = c.push(data="v2\n")
    c.push(own="# changed\n")
    c.push(data="v3\n")
    c.w.tick(4)
    assert c.at() == first and c.text() == "v2\n" and "changed" not in c.text("organic/expq/watch.py")
    assert "queue's own program" in c.w.events("copy")[0]["text"]


def test_a_person_brings_the_queues_own_program_in(c):
    import sys
    new = c.push(own="# changed\n", data="v2\n")
    def by_hand(*more):
        return subprocess.run([sys.executable, "-m", "expq.pull", "--root", str(c.mac), *more], cwd=submit.Path(__file__).parent, capture_output=True, text=True).stdout
    assert "queue's own program" in by_hand() and c.at() != new
    c.w.put(job("j", status="running", attempt_id="legacy-1"))
    assert "nothing changed: j is running" in by_hand("--with-queue-program")
    c.w.env.queue.write_text(json.dumps({"defaults": {}, "jobs": []}))
    assert new[:10] in by_hand("--with-queue-program") and c.at() == new and "changed" in c.text("organic/expq/watch.py")


def test_a_row_the_queue_added_gives_way_to_the_finished_one(c):
    """The queue adds an experiment's row from the thread's commit and marks it running; top/main then gets it finished."""
    row = "2026-12-24_803_q\t2026-12-24\tClaude\tx\tqueued\n"
    index = c.mac / "experiments/INDEX.tsv"
    start = index.read_text()
    added = c.push(index=start + row)
    sh("git", "push", "-q", "-f", "origin", f"{added}:refs/heads/claude/two", cwd=c.w.cloud)
    sh("git", "fetch", "-q", "private", "claude/two", cwd=c.mac)
    index.write_text(start + row.replace("queued", "running"))
    c.w.put(job("done", exp_id="2026-12-24_803_q", status="done", commit=added, submitted={"name": "n"}))
    c.push(index=start + row.replace("queued", "keep"))
    c.w.tick(4)
    assert index.read_text() == start + row.replace("queued", "keep") and c.w.events("copy") == []


def test_local_commits_and_other_branches_stop_it(c):
    c.push(data="v2\n")
    sh("git", "commit", "-q", "--allow-empty", "-m", "mine", cwd=c.mac)
    c.w.tick(4)
    assert "1 commits that top/main lacks" in c.w.events("copy")[0]["text"] and c.text() == "v1\n"


@pytest.mark.parametrize("moved", [False, True])
def test_a_pull_cut_off_half_way_loses_nothing(c, moved):
    index = c.mac / "experiments/INDEX.tsv"
    base, mine = index.read_text(), index.read_text() + "2026-12-24_802_z\t2026-12-24\tClaude\tx\trunning\n"
    old, new = c.at(), c.push(data="v2\n")
    (c.mac / "organic/runs/queue-v2").mkdir(parents=True, exist_ok=True)
    (c.mac / pull.SAVED).write_text(json.dumps({"from": old, "to": new, "mine": mine, "merged": mine}))
    if moved:
        sh("git", "fetch", "-q", "private", cwd=c.mac)
        sh("git", "merge", "-q", "--ff-only", new, cwd=c.mac)
    assert index.read_text() == base
    pull.put_back(c.mac)
    assert index.read_text() == mine and not (c.mac / pull.SAVED).exists()


def test_off_unless_switched_on(w):  # noqa: F811
    old = sh("git", "rev-parse", "HEAD", cwd=w.mac)
    sh("git", "checkout", "-q", "-B", "top/main", "origin/top/main", cwd=w.cloud)
    (w.cloud / "organic/data.txt").write_text("v2\n")
    w.commit()
    w.tick(3)
    assert sh("git", "rev-parse", "HEAD", cwd=w.mac) == old and w.s.auto.code == {}


def test_a_finished_report_replaces_one_that_only_the_queue_touched(c):
    """The queue adds a run log and its evidence to a report; the thread's finished report then changed the same file."""
    r = c.mac / REPORT
    c.push(report="# Y\n\nPlan.\n")
    c.w.tick(4)
    log = "# Y\n\nPlan.\n\n## Auto run log\n*facts*\n\n- done\n\n## Automated queue evidence\n\n- job a\n"
    r.write_text(log)
    c.push(data="v2\n")
    c.w.tick(4)
    assert c.text() == "v2\n" and r.read_text() == log                 # an update that leaves the report alone leaves it here too
    c.push(report="# Y\n\nPlan.\n\n## Verdict\nkeep\n")
    c.w.tick(4)
    assert "keep" in r.read_text() and not c.w.events("copy")
    assert [p.read_text() for p in (c.mac / pull.KEPT).iterdir()] == [log]
    r.write_text(r.read_text() + "A thought of someone's.\n")
    c.push(report="# Y\n\nOther.\n")
    c.w.tick(4)
    assert "thought" in r.read_text() and REPORT in c.w.events("copy")[0]["text"]


def test_the_queues_line_under_someone_elses_section_is_still_its_own():
    """The queue adds its line at the report's end, also when a section written by hand follows the run log (332, 310, 311)."""
    done = "# Y\n\n## Auto run log\n*facts*\n\n## 8. Mac result\nFaster.\n"
    assert pull.by_hand(done + "\n- 2026-12-25 20:41 UTC: last queue job exited\n") == pull.by_hand(done)
    assert pull.by_hand(done + "- 20% faster\n") != pull.by_hand(done)


def test_a_refused_pull_puts_the_reports_back(c):
    r = c.mac / REPORT
    c.push(report="# Y\n")
    c.w.tick(4)
    r.write_text("# Y\n\n## Auto run log\n- done\n")
    (c.mac / "organic/data.txt").write_text("mine\n")
    c.push(report="# Y\nkeep\n", data="v2\n")
    c.w.tick(4)
    assert "- done" in r.read_text() and c.text() == "mine\n" and "data.txt" in c.w.events("copy")[0]["text"]


def cut_off(c, **kw):
    old, new = c.at(), c.push(data="v2\n", index=c.text("experiments/INDEX.tsv") + "e9\t2026-12-24\tClaude\tx\tkeep\n")
    sh("git", "fetch", "-q", "private", cwd=c.mac)
    base = c.text("experiments/INDEX.tsv")
    (c.mac / "organic/runs/queue-v2").mkdir(parents=True, exist_ok=True)
    (c.mac / pull.SAVED).write_text(json.dumps({"from": old, "to": new, "mine": base + "mine\n", "merged": base + "both\n"}))
    return base, sh("git", "show", f"{new}:experiments/INDEX.tsv", cwd=c.mac) + "\n"


def test_git_cut_off_between_the_files_and_the_commit_is_told(c):
    base, theirs = cut_off(c)
    (c.mac / "experiments/INDEX.tsv").write_text(theirs)
    c.w.s.tick()
    assert c.text("experiments/INDEX.tsv") == base + "both\n" and "git status" in c.w.events("copy")[0]["text"]


def test_a_register_someone_changed_meanwhile_is_left_and_told(c):
    base, _ = cut_off(c)
    (c.mac / "experiments/INDEX.tsv").write_text(base + "a person's row\n")
    c.w.s.tick()
    e = c.w.events("copy")[0]["text"]
    assert "a person's row" in c.text("experiments/INDEX.tsv") and "weren't put back" in e
    assert "both" in next((c.mac / "organic/runs/queue-v2").glob("pull-*.json")).read_text()


def test_a_folder_that_moved_since_the_look_is_left(c):
    new = c.push(data="v2\n")
    look = pull.look(c.mac, "private", {})
    sh("git", "commit", "-q", "--allow-empty", "-m", "mine", cwd=c.mac)
    assert "moved" in pull.pull(c.mac, c.w.env.queue, new, look["at"])
    sh("git", "checkout", "-q", "-b", "other", look["at"], cwd=c.mac)
    with pytest.raises(pull.Stopped, match="is on other"):
        pull.pull(c.mac, c.w.env.queue, new, look["at"])
    assert c.text() == "v1\n"


def test_an_unknown_fault_in_a_pull_is_told_and_nothing_else_stops(c, monkeypatch):
    monkeypatch.setattr(pull, "pull", lambda *a: [][1])
    c.push(data="v2\n")
    sh("git", "checkout", "-q", "claude/one", cwd=c.w.cloud)
    c.w.send("n1", job("n", approved=False))
    c.w.tick(4)
    assert "IndexError" in c.w.events("copy")[0]["text"] and c.w.answer("n1")["answer"] == "accepted"


# ---- the rehearsal ---------------------------------------------------------------------------------------------------------------
def plan(w, script, **kw):  # noqa: F811
    (w.cloud / "organic/r.sh").write_text(script)
    w.commit()
    return w.file(job(command=["bash", "organic/r.sh"], **kw))


def test_a_file_of_another_experiment_is_missed_before_it_is_sent(w):  # noqa: F811
    """338's first jobs: OLD=${OLD:-organic/runs/327-...} was in the full folder, not in a job's checkout."""
    need = lambda x, c: {"path": f"organic/runs/{x}", "sha256": c * 64}
    d = plan(w, "# organic/runs/700-comment/x\nOLD=${OLD:-organic/runs/802-older}\ncat organic/runs/800-old/net.bin runs/801-other/$ARM/final.orgw organic/data.txt\n"
                "python3 organic/demo2.py --out organic/runs/900-demo/out --set $S\n")
    wrong, doubt, note = rehearse.rehearse(w.cloud, d, {}, {})
    assert wrong == note == [] and [x.split(" (")[0] for x in doubt] == [f"a: organic/runs/{x}" for x in ("800-old/net.bin", "801-other", "802-older")]
    second = {**d["jobs"][0], "id": "b", "needs": [need("802-older", "b")]}
    _, doubt, note = rehearse.rehearse(w.cloud, d | {"jobs": [d["jobs"][0], second]}, {"organic/runs/802-older": {"sha256": "b" * 64}}, {})
    assert len(doubt) == 2 and doubt[0].startswith("a, b: ") and [x.split(" (")[0] for x in note] == ["a: organic/runs/802-older"]
    d["jobs"][0]["needs"] = [need("800-old/net.bin", "a"), need("801-other", "b"), need("802-older", "b")]
    have = {n["path"]: {"sha256": n["sha256"]} for n in d["jobs"][0]["needs"]}
    assert rehearse.rehearse(w.cloud, d, have, {}) == ([], [], [])
    assert "another file on the Mac" in rehearse.rehearse(w.cloud, d, have | {"organic/runs/801-other": {"sha256": "c" * 64}}, {})[0][0]
    assert "hasn't confirmed" in rehearse.rehearse(w.cloud, d, {}, {})[1][0]
    assert not (w.cloud / "queue-src").exists() and not (w.cloud / "organic/runs").exists()       # nothing left behind
    assert len(sh("git", "worktree", "list", cwd=w.cloud).splitlines()) == 1


def test_submit_stops_at_a_missed_file_unless_told_otherwise(w, capsys):  # noqa: F811
    import sys
    sys.path.insert(0, str(submit.Path(__file__).resolve().parents[1] / "tools"))
    import queue_client
    w.tick(2)
    d = plan(w, "cat organic/runs/800-old/net.bin\n", approved=False)
    d.pop("commit")
    f = w.t / "late.json" if hasattr(w, "t") else w.cloud.parent / "late.json"
    f.write_text(json.dumps(d))
    assert queue_client.main(["submit", str(f), "--remote", "origin"], w.cloud) == 1
    assert "missing? a: organic/runs/800-old/net.bin" in capsys.readouterr().out and not (w.cloud / submit.DIR / "late.json").exists()
    assert queue_client.main(["submit", str(f), "--anyway", "--remote", "origin"], w.cloud) == 0
    assert (w.cloud / submit.DIR / "late.json").exists()


@pytest.mark.parametrize("old", [True, False])
def test_until_the_mac_has_the_new_program_the_new_field_stays_behind(w, monkeypatch, old):  # noqa: F811
    import sys
    sys.path.insert(0, str(submit.Path(__file__).resolve().parents[1] / "tools"))
    import queue_client
    w.tick(2)
    b = queue_client.board(w.cloud, "origin")
    monkeypatch.setattr(queue_client, "board", lambda *a: {k: v for k, v in b.items() if not (old and k == "usage")})
    f = w.cloud.parent / "gap.json"
    d = w.file(job(approved=False))
    f.write_text(json.dumps(d))
    assert queue_client.main(["submit", str(f), "--anyway", "--remote", "origin"], w.cloud) == 0
    sent = json.loads((w.cloud / submit.DIR / "gap.json").read_text())["jobs"][0]
    assert ("mem_from" in sent) is not old
    del d["jobs"][0]["mem_from"]
    f.write_text(json.dumps(d))
    assert queue_client.main(["submit", str(f), "--anyway", "--remote", "origin"], w.cloud) == 1       # asked for all the same

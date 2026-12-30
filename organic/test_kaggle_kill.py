"""A killed Kaggle job stays killed (27 Dec 2026: parts 2 to 5 of 319 were pushed 3-7 minutes after a kill).
Nothing reaches Kaggle: push.sh is expq/stubs/fake_push.sh."""
import json
import threading
from pathlib import Path

import pytest

from expq import kaggle as kg
from expq import store
from expq.scheduler import Scheduler

STUBS = Path(__file__).resolve().parent / "expq" / "stubs"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    fk = tmp_path / "fakek"
    fk.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_DIR", str(fk))
    monkeypatch.setenv("QUEUE_TEST", "1")
    clock = [1_800_000_000.0]

    def adapter():
        return kg.KaggleAdapter(root=tmp_path, push_script=str(STUBS / "fake_push.sh"), clock=lambda: clock[0],
                                status_poll_s=0.0)
    job = {"id": "319", "attempt_id": "a1", "resource": "kaggle-cpu", "status": "running",
           "kaggle": {"mode": "command", "slug_prefix": "m", "shards": 5, "hours": 8, "out_dir": str(tmp_path / "out")}}

    def step(a, n=3):
        for _ in range(n):
            r = a.poll(job)
            job.update(r.runtime)
            assert a.wait_idle()
            clock[0] += 300
        return r

    def pushed():
        log = fk / "pushes.log"
        return sorted(line.split()[0] for line in log.read_text().splitlines()) if log.exists() else []

    def says(slug, status):
        (fk / f"{slug}.status").write_text(status + "\n")
    return fk, adapter, job, step, pushed, says, clock


def kill(a, job):
    """What the scheduler does: the request is in the queue file first, then stop()."""
    job["kill_requested"] = "2026-12-27T01:18:00Z test"
    a.stop(job, "killed")


def start(a, job, shards):
    job.update(a.start(job, None, shards=shards).runtime)


def test_killed_job_pushes_nothing_more_and_keeps_finished_results(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0, 1))
    step(a, 1)
    says("m-0", "complete")
    says("m-1", "running")
    step(a)                                      # m-0 downloaded, m-1 running
    kill(a, job)
    r = step(a)
    start(a, job, (2, 3, 4))                     # a later tick of the planner must hand nothing out
    r = step(a)
    assert pushed() == ["m-0", "m-1"]
    assert r.state == "running"                  # m-1 is still on Kaggle: not over yet
    assert [job["shards_state"][str(i)]["state"] for i in range(5)] == ["collected", "running"] + ["error"] * 3
    clock[0] += 86400                            # past every time cap: Kaggle still says running
    assert step(a).state == "running"
    says("m-1", "cancel_acknowledged")           # stopped by hand
    r = step(a)
    assert r.state == "exited"
    res = a.collect(job)
    assert (res.rc, res.reason) == (137, "killed")
    assert (Path(job["kaggle"]["out_dir"]) / "m-0" / "result.jsonl").exists()


def test_kill_holds_after_a_scheduler_restart(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0, 1, 2))                     # saved as "pushing", never sent
    job["kill_requested"] = "x"
    b = adapter()
    assert b.adopt(job).adopted
    b.stop(job, "killed")
    r = step(b)
    assert pushed() == [] and r.state == "exited" and b.collect(job).rc == 137


def test_kill_while_a_push_is_checking_sends_nothing(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    gate, inside, real = threading.Event(), threading.Event(), a._run

    def slow(args, env, timeout):
        if args[0] == "status" and not gate.is_set():
            inside.set()
            assert gate.wait(10)
        return real(args, env, timeout)
    a._run = slow
    start(a, job, (0,))
    job.update(a.poll(job).runtime)
    assert inside.wait(10)
    kill(a, job)
    gate.set()
    assert a.wait_idle()
    assert step(a).state == "exited"
    assert pushed() == []


def test_push_already_on_its_way_is_listed_as_running(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0,))
    step(a, 1)                                   # sent; the reply is not taken in yet
    kill(a, job)
    says("m-0", "running")
    r = step(a)
    assert r.state == "running" and job["shards_state"]["0"]["state"] == "running" and pushed() == ["m-0"]


def test_unreachable_kaggle_never_counts_as_ended(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0,))
    job["kill_requested"] = "x"
    (fk / "OFFLINE").write_text("")
    assert step(a).state == "running"
    (fk / "OFFLINE").unlink()
    assert step(a).state == "exited" and pushed() == []


def test_scheduler_says_what_to_stop_by_hand_then_that_it_ended(rig, tmp_path):
    fk, adapter, job, step, pushed, says, clock = rig
    queue = tmp_path / "QUEUE.json"
    queue.write_text(json.dumps({"jobs": []}))
    s = Scheduler.__new__(Scheduler)
    s.by_hand, s.lost_told, told = {}, set(), []
    s.out = lambda *_: None
    s.emit_event = lambda kind, job, **extra: told.append((kind, extra["reason"]))
    job["shards_state"] = {"0": {"state": "running", "slug": "m-0"}, "1": {"state": "collected", "slug": "m-1"}}
    s._tell_by_hand(job)
    s._tell_by_hand(job)
    job["shards_state"]["0"]["state"] = "collected"
    s._tell_by_hand(job)
    assert [k for k, _ in told] == ["stop-by-hand", "by-hand-done"]
    assert "m-0" in told[0][1] and "m-1" not in told[0][1]


def test_exp_queue_kill_through_the_real_scheduler(tmp_path, monkeypatch):
    """The incident: 5 parts, 1 running, `exp_queue.py kill`, then the next parts must never be pushed."""
    from test_scheduler import QueueEnv, kjob, make_sched
    fk = tmp_path / "fakek"
    fk.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_DIR", str(fk))
    monkeypatch.setenv("QUEUE_TEST", "1")
    env = QueueEnv.create(tmp_path, [kjob(tmp_path, shards=5)])
    env_job = lambda: env.jobs()[0]
    s = make_sched(env)
    s.kaggle.status_poll_s = 0.0

    def ticks(n):
        for _ in range(n):
            s.tick()
            assert s.kaggle.wait_idle()
    (fk / "CAP").write_text("1")               # one session: the rest wait their turn
    ticks(4)
    pushes = (fk / "pushes.log").read_text().splitlines()
    assert 1 <= len(pushes) < 5                # the fake's session cap holds the rest back
    assert store.kill_job(env.queue, "k1", "test") == "Kill requested"
    (fk / "CAP").unlink()                      # sessions free up after the kill
    for e in s.kaggle._cache[("k1", env_job()["attempt_id"])].values():
        e["retry_after"] = 0.0
    ticks(6)
    assert (fk / "pushes.log").read_text().splitlines() == pushes
    assert env_job()["status"] == "running"
    for line in pushes:                        # stopped by hand
        (fk / f"{line.split()[0]}.status").write_text("cancel_acknowledged\n")
    ticks(6)
    assert (env_job()["status"], env_job()["fail_reason"]) == ("failed", "killed")
    assert (fk / "pushes.log").read_text().splitlines() == pushes


# ---- with the hourly cloud check (kshare.py / kcloud.py) ----------------------------------------------------------------
from expq import kshare  # noqa: E402
from test_kshare import drive, job, running, w  # noqa: E402,F401  (w: a world with a shared record)


def killed(ad, j):
    j["kill_requested"] = kg._utc(ad._clock()) + " test"
    ad.stop(j, "killed")


def test_parts_the_cloud_started_are_found_not_called_killed(w):
    mac = w.mac()
    j = running("a", 3, given=(0,), ad=mac)
    drive(mac, j)
    w.publish(j)
    w.sleep_mac()
    w.check()                                    # the cloud starts parts 1 and 2
    assert w.pushes() == ["s-a-0", "s-a-1", "s-a-2"]
    mac2 = w.mac()
    mac2.adopt(j)
    for _ in range(200):
        mac2.share.beat()
    killed(mac2, j)
    r = drive(mac2, j)
    assert r.state == "running" and [j["shards_state"][str(i)]["state"] for i in range(3)] == ["running"] * 3
    assert w.pushes() == ["s-a-0", "s-a-1", "s-a-2"]


def test_kill_recorded_by_the_command_stops_a_later_and_a_running_cloud_check(w):
    mac = w.mac()
    j = running("a", 4, given=(0,), ad=mac)
    drive(mac, j)
    w.publish(j)                                 # the Mac's last word: not killed
    w.share("mac", "cli").record_kill("a", "att1")
    w.sleep_mac()
    w.check()
    assert w.pushes() == ["s-a-0"]


def test_cloud_claim_refuses_a_killed_or_departed_job(w):
    w.publish(running("a", 2))
    cloud = w.share("cloud", "c1")
    assert cloud.claim("s-gone-0", job_id="gone") == "killed"
    w.share("mac", "cli").record_kill("a", "att1")
    assert cloud.claim("s-a-0", job_id="a") == "killed"
    w.publish(dict(running("a", 2), attempt_id="att2"))
    assert cloud.claim("s-a-0", job_id="a") == "ours"          # a later attempt is not blocked


def test_kill_during_the_claim_gives_it_back_and_pushes_nothing(w):
    mac = w.mac()
    j = running("a", 1, given=(0,), ad=mac)
    real = mac.share.claim

    def claim_then_kill(*args, **kw):
        got = real(*args, **kw)
        killed(mac, j)
        return got
    mac.share.claim = claim_then_kill
    r = drive(mac, j)
    assert w.pushes() == [] and w.record()["claims"] == {} and r.state == "exited"


def test_finished_part_whose_push_note_was_lost_is_still_downloaded(w):
    mac = w.mac()
    j = running("a", 1, given=(0,), ad=mac)
    drive(mac, j, 1)                             # pushed and claimed; "running" never saved
    assert mac.wait_idle()
    w.set("s-a", "complete")
    mac2 = w.mac()
    mac2.adopt(j)
    for _ in range(200):
        mac2.share.beat()
    killed(mac2, j)
    r = drive(mac2, j, 8)
    assert r.state == "exited" and j["shards_state"]["0"]["state"] == "collected"


def test_queue_file_kill_is_seen_before_the_scheduler_ticks(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    a.kill_asked = lambda j: True
    start(a, job, (0,))
    job.update(a.poll(job).runtime)
    assert a.wait_idle() and pushed() == []


def test_push_that_may_have_landed_is_looked_at_before_it_counts_as_over(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    job["kaggle"]["shards"] = 1
    job["shards_state"] = {"0": {"state": "error", "slug": "m", "error": "push_failed: 502", "maybe_pushed": True}}
    job["kill_requested"] = "x"
    a.adopt(job)
    says("m", "running")
    assert step(a).state == "running" and pushed() == []


def test_a_question_kaggle_never_answers_ends_after_the_time_limit(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0,))
    job["kill_requested"] = "2027-01-15T08:00:00Z x"     # the rig's clock starts there
    (fk / "OFFLINE").write_text("")
    assert step(a).state == "running"
    clock[0] += 86400
    assert step(a, 5).state == "exited"                  # asked once more, then ended and job["shards_state"]["0"]["error"] == "killed_unconfirmed"


def test_the_kill_command_tells_the_cloud_check(w, capsys):
    from expq.cli import tell_cloud
    w.publish(running("a", 2))
    tell_cloud({"defaults": {"kaggle_share": {"remote": "hub"}}}, running("a", 2), root=w.tmp / "mac")
    assert "has been told" in capsys.readouterr().out and w.record()["killed"]["a"]["attempt"] == "att1"
    tell_cloud({"defaults": {"kaggle_share": {"remote": str(w.tmp / "nowhere.git")}}}, running("a", 2), root=w.tmp / "mac")
    assert "could NOT be told" in capsys.readouterr().err


def test_a_push_still_on_its_way_is_waited_for_then_counts_as_killed(w):
    w.share("mac", "att1").claim("s-a", job_id="a")      # claimed, the push not (yet) seen on Kaggle
    mac = w.mac()
    j = running("a", 1, given=(0,), ad=mac)
    for _ in range(200):
        mac.share.beat()
    killed(mac, j)
    r = drive(mac, j)
    assert r.state == "running"
    w.clock.t += kshare.RETAKE_S + 61
    for _ in range(200):
        mac.share.beat()
    assert drive(mac, j).state == "exited" and j["shards_state"]["0"]["error"] == "killed"


@pytest.mark.parametrize("shared", [True, False])
def test_an_earlier_runs_output_never_makes_a_killed_job_done(w, shared):
    mac = w.mac()
    if not shared:
        mac.share = None
    else:                                        # the cloud pushed it in an earlier attempt
        w.share("cloud", "c0").claim("s-a")
        w.clock.t += 3600
    w.set("s-a", "complete")
    j = running("a", 1, given=(0,), ad=mac, started_utc="2030-01-01T00:00:00Z")
    if shared:
        for _ in range(200):
            mac.share.beat()
    killed(mac, j)
    assert drive(mac, j).state == "exited"
    assert mac.collect(j).rc == 137 and j["shards_state"]["0"]["error"] == "killed_unconfirmed"


def test_a_killed_job_takes_no_cloud_session_from_the_next(w):
    w.publish(running("a", 5), job("b", 5))
    w.share("mac", "cli").record_kill("a", "att1")
    w.sleep_mac()
    w.check()
    assert w.pushes() == [f"s-b-{i}" for i in range(5)]


def test_a_kill_newer_than_the_snapshot_counts_before_the_attempt_is_published(w):
    w.publish(job("a", 3))
    w.clock.t += 5
    w.share("mac", "cli").record_kill("a", "att1")
    w.sleep_mac()
    w.check()
    assert w.pushes() == []


def test_time_limit_alone_does_not_end_a_part_without_asking_again(rig):
    fk, adapter, job, step, pushed, says, clock = rig
    a = adapter()
    start(a, job, (0,))
    job["kill_requested"] = "2027-01-15T08:00:00Z x"
    (fk / "OFFLINE").write_text("")
    step(a, 2)
    (fk / "OFFLINE").unlink()
    says("m-0", "running")
    clock[0] += 86400                            # asleep past the limit
    step(a)
    assert job["shards_state"]["0"]["state"] == "running"

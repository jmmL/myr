"""Cloud adapters (exp 171 phase 1): KaggleAdapter shard hand-out, back-off, crash recovery, stale status, legacy
adoption; ModalAdapter refusal and stub run. Everything runs against stub scripts (organic/expq/stubs); nothing reaches
Kaggle or Modal, and the real push.sh / modal are refused in test mode. Simulated clock; worker threads are awaited
with adapter.wait_idle()."""
import json
import os
import shutil
from pathlib import Path

import pytest

from expq import kaggle as kg
from expq import modal as md

STUBS = Path(__file__).resolve().parent / "expq" / "stubs"
T0 = 1_800_000_000.0


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


@pytest.fixture
def fk(tmp_path, monkeypatch):
    d = tmp_path / "fakek"
    d.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_DIR", str(d))
    return d


def set_status(fk, slug, status):
    (fk / f"{slug}.status").write_text(status + "\n")


def pushes(fk):
    p = fk / "pushes.log"
    return p.read_text().splitlines() if p.exists() else []


def make_adapter(tmp_path, clock, **kw):
    kw.setdefault("status_poll_s", 0.0)
    return kg.KaggleAdapter(root=tmp_path, push_script=str(STUBS / "fake_push.sh"), clock=clock, **kw)


def make_job(tmp_path, shards=4, total_pairs=100, prefix="t-job", **kw):
    job = {"id": "j1", "attempt_id": "att1", "resource": "kaggle-cpu", "wall_cap_h": 3.0, "status": "running",
           "kaggle": {"mode": "eval", "slug_prefix": prefix, "shards": shards, "total_pairs": total_pairs,
                      "hours": 2.0, "seed": 5, "out_dir": str(tmp_path / "out")}}
    job.update(kw)
    return job


def apply(job, patch):
    for k, v in patch.items():
        job[k] = v


def step(a, job):
    r = a.poll(job)
    apply(job, r.runtime)
    assert a.wait_idle()
    r = a.poll(job)
    apply(job, r.runtime)
    assert a.wait_idle()
    return r


def settle(a, job, n=4):
    r = None
    for _ in range(n):
        r = step(a, job)
    return r


def hand_out(a, job, sessions=5):
    """What the scheduler does each tick: give free sessions to unstarted shards (saving the patch first)."""
    free = sessions - a.sessions_in_use(job)
    todo = a.unstarted_shards(job)[: max(free, 0)]
    if todo:
        res = a.start(job, None, shards=tuple(todo))
        assert res.ok
        apply(job, res.runtime)
    return todo


def test_real_push_script_refused(tmp_path):
    a = kg.KaggleAdapter(root=tmp_path, push_script=str(kg.KAGGLE_PUSH))
    job = make_job(tmp_path)
    assert not a.start(job, None, shards=(0,)).ok
    job["shards_state"] = {"0": {"state": "pushing", "slug": "x-0", "retry_after": 0.0}}
    a.adopt(job)
    r = a.poll(job)
    assert a.wait_idle()
    r = a.poll(job)
    assert "pushing" == r.runtime["shards_state"]["0"]["state"] or "refuses" in str(r.runtime)


def test_ten_shards_five_sessions(tmp_path, fk):
    (fk / "CAP").write_text("5\n")
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=10, total_pairs=100)
    seen_max = 0
    for tick in range(60):
        hand_out(a, job, sessions=5)
        settle(a, job, 2)
        live = [f.stem for f in fk.glob("*.status") if f.read_text().strip() in ("queued", "running")]
        seen_max = max(seen_max, len(live))
        assert len(live) <= 5
        for slug in live[:3]:                     # kaggle finishes some kernels each tick
            set_status(fk, slug, "running")
        for slug in live[:2]:
            set_status(fk, slug, "complete")
        clock.advance(200)                        # beyond the stale grace
        r = a.poll(job)
        apply(job, r.runtime)
        if r.state == "exited":
            break
    assert r.state == "exited"
    assert seen_max == 5
    pl = pushes(fk)
    assert len(pl) == 10 and len({ln.split()[0] for ln in pl}) == 10      # each shard pushed exactly once
    assert a.collect(job).rc == 0
    assert all(e["state"] == "collected" for e in job["shards_state"].values())
    for i in range(10):
        assert (tmp_path / "out" / f"t-job-{i}" / "result.jsonl").exists()
    # pair ranges split like the legacy dispatcher
    assert "t-job-3 kernel eval t-job-3 2.0 5 30 40" in [ln for ln in pl if ln.startswith("t-job-3 ")][0]


def test_session_cap_is_backoff_not_failure(tmp_path, fk):
    (fk / "CAP").write_text("1\n")
    set_status(fk, "other-kernel", "running")     # someone else holds the only session
    clock = Clock()
    a = make_adapter(tmp_path, clock, backoff_s=120.0)
    job = make_job(tmp_path, shards=2)
    apply(job, a.start(job, None, shards=(0,)).runtime)
    r = settle(a, job, 3)
    assert job["shards_state"]["0"]["state"] == "pushing" and job["shards_state"]["0"]["backoffs"] == 1
    assert "session cap" in r.note and r.state == "running"
    assert pushes(fk) == []
    clock.advance(60)                             # still inside the back-off: no new attempt
    settle(a, job, 2)
    assert len((fk / "cap_hits.log").read_text().splitlines()) == 1
    clock.advance(70)                             # past 120 s: retries, hits the cap again, backs off longer
    settle(a, job, 2)
    assert len((fk / "cap_hits.log").read_text().splitlines()) == 2
    assert job["shards_state"]["0"]["backoffs"] == 2 and job["shards_state"]["0"]["state"] == "pushing"
    set_status(fk, "other-kernel", "complete")    # session frees up
    clock.advance(300)
    settle(a, job, 2)
    assert job["shards_state"]["0"]["state"] == "running" and len(pushes(fk)) == 1


def test_crash_between_pushing_and_push_never_double_pushes(tmp_path, fk):
    clock = Clock()
    a1 = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=2)
    res = a1.start(job, None, shards=(0, 1))
    assert res.ok and {e["state"] for e in res.runtime["shards_state"].values()} == {"pushing"}
    apply(job, res.runtime)                       # scheduler saved "pushing"; then it crashed before any poll
    assert pushes(fk) == []
    a2 = make_adapter(tmp_path, clock)            # restart
    ad = a2.adopt(job)
    assert ad.adopted
    # Meanwhile shard 0's push DID happen before the crash (state file says running); shard 1's did not.
    set_status(fk, "t-job-0", "running")
    settle(a2, job, 3)
    assert [ln.split()[0] for ln in pushes(fk)] == ["t-job-1"]
    assert job["shards_state"]["0"]["state"] == "running" and job["shards_state"]["0"]["seen_live"]
    # a third restart must not push anything either
    a3 = make_adapter(tmp_path, clock)
    a3.adopt(job)
    settle(a3, job, 3)
    assert len(pushes(fk)) == 1


def test_stale_complete_from_slug_reuse_is_ignored(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock, stale_grace_s=180.0)
    set_status(fk, "t-job", "complete")           # an OLD run of the same slug
    (fk / "KEEP_STATUS").write_text("1")          # push does not change the (lagging) status yet
    job = make_job(tmp_path, shards=1, prefix="t-job")
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 3)
    assert len(pushes(fk)) == 1                   # the old complete is not live: a push was made
    e = job["shards_state"]["0"]
    assert e["state"] == "running" and not e["seen_live"]
    clock.advance(60)
    r = settle(a, job, 3)                         # still "complete", but the run predates the push
    assert job["shards_state"]["0"]["state"] == "running" and "stale" in r.note
    assert not (tmp_path / "out" / "t-job").exists() or not list((tmp_path / "out" / "t-job").glob("*"))
    set_status(fk, "t-job", "running")            # kaggle catches up: our run is live
    settle(a, job, 2)
    assert job["shards_state"]["0"]["seen_live"]
    set_status(fk, "t-job", "complete")           # now complete counts, even before the grace ends
    settle(a, job, 4)
    assert job["shards_state"]["0"]["state"] == "collected"
    assert a.collect(job).rc == 0


def test_stale_complete_accepted_after_grace_if_never_seen_live(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock, stale_grace_s=180.0)
    (fk / "KEEP_STATUS").write_text("1")
    set_status(fk, "t-job", "complete")
    job = make_job(tmp_path, shards=1, prefix="t-job")
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 3)
    clock.advance(200)                            # a very short kernel can finish before we ever see it running
    settle(a, job, 4)
    assert job["shards_state"]["0"]["state"] == "collected"


def test_legacy_adoption_mid_flight(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=4, prefix="k162-a3", wall_cap_h=12.0)
    job["started_utc"] = "2027-01-15T07:00:00Z"   # legacy job: no shards_state, no attempt id of ours
    job.pop("attempt_id")
    clock.t = 1_800_000_000.0 + 3 * 3600
    for i, s in enumerate(("complete", "complete", "running", "running")):
        set_status(fk, f"k162-a3-{i}", s)
    ad = a.adopt(job)
    assert ad.adopted and set(ad.runtime["shards_state"]) == {"0", "1", "2", "3"}
    apply(job, ad.runtime)
    settle(a, job, 4)
    st = job["shards_state"]
    assert [st[str(i)]["state"] for i in range(4)] == ["collected", "collected", "running", "running"]
    assert (tmp_path / "out" / "k162-a3-0" / "result.jsonl").exists()
    assert not (tmp_path / "out" / "k162-a3-2").exists()
    assert pushes(fk) == []                       # never re-pushed
    r = a.poll(job)
    assert r.state == "running" and r.live_procs == 2
    set_status(fk, "k162-a3-2", "complete")
    set_status(fk, "k162-a3-3", "complete")
    r = settle(a, job, 4)
    assert r.state == "exited" and a.collect(job).rc == 0
    assert pushes(fk) == []
    # adoption of a fresh adapter instance mid-way works from the saved shards_state too
    b = make_adapter(tmp_path, clock)
    assert b.adopt(job).adopted and b.poll(job).state == "exited"


def test_legacy_adoption_missing_shard_fails_without_push(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=2, prefix="k134-main1")
    job["started_utc"] = "2027-01-15T07:00:00Z"
    clock.t = 1_800_000_000.0 + 3600
    set_status(fk, "k134-main1-0", "complete")    # shard 1 was never pushed by the old runner
    apply(job, a.adopt(job).runtime)
    r = settle(a, job, 6)
    assert r.state == "exited"
    c = a.collect(job)
    assert c.rc == 1 and "k134-main1-1" in c.reason and pushes(fk) == []


def test_shard_wall_cap_counts_from_that_shards_push(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=2, wall_cap_h=1.0)
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 3)
    clock.advance(1800)                           # shard 1 is handed out half an hour later
    apply(job, a.start(job, None, shards=(1,)).runtime)
    settle(a, job, 3)
    set_status(fk, "t-job-0", "running")
    set_status(fk, "t-job-1", "running")
    clock.advance(2000)                           # shard 0: 3800 s since push (over 3600); shard 1: 2000 s
    settle(a, job, 3)
    st = job["shards_state"]
    assert st["0"]["state"] == "error" and st["0"]["error"] == "wall_cap"
    assert st["1"]["state"] == "running"


def test_finished_while_away_is_collected_past_the_wall_cap(tmp_path, fk):
    """22 Dec 2026: the Mac slept past the cap; its finished kernels must be collected, not failed for their age."""
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=2, prefix="t-job", wall_cap_h=3.0)
    apply(job, a.start(job, None, shards=(0, 1)).runtime)
    settle(a, job, 4)
    assert [e["state"] for e in job["shards_state"].values()] == ["running", "running"]
    set_status(fk, "t-job-0", "complete")
    set_status(fk, "t-job-1", "running")
    clock.advance(9 * 3600)
    settle(a, job, 6)
    st = job["shards_state"]
    assert st["0"]["state"] == "collected"
    assert (st["1"]["state"], st["1"]["error"]) == ("error", "wall_cap")   # still running past its cap
    assert len(pushes(fk)) == 2


def test_offline_uses_no_attempts_and_fails_nothing(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock, max_push_attempts=2, max_dl_attempts=2)
    job = make_job(tmp_path, shards=3, prefix="t-job", wall_cap_h=3.0)
    apply(job, a.start(job, None, shards=(0, 1)).runtime)
    settle(a, job, 4)
    set_status(fk, "t-job-0", "complete")
    step(a, job)
    step(a, job)                                  # 0: complete, seen just before the network goes
    apply(job, a.start(job, None, shards=(2,)).runtime)
    (fk / "OFFLINE").write_text("1")
    for _ in range(30):                           # 5 h without a network, past the cap
        clock.advance(600)
        settle(a, job, 2)
    st = job["shards_state"]
    assert "error" not in [e["state"] for e in st.values()]
    assert st["1"]["state"] == "running" and st["2"]["state"] == "pushing"
    (fk / "OFFLINE").unlink()
    set_status(fk, "t-job-1", "complete")
    clock.advance(120)
    settle(a, job, 6)
    assert st is not None and job["shards_state"]["0"]["state"] == job["shards_state"]["1"]["state"] == "collected"
    assert job["shards_state"]["2"]["state"] == "running" and len(pushes(fk)) == 3


def test_refused_push_with_exit_0_waits_for_a_session(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "CAP").write_text("1")
    (fk / "REFUSE_RC0").write_text("1")
    job = make_job(tmp_path, shards=2, prefix="t-job")
    apply(job, a.start(job, None, shards=(0, 1)).runtime)
    settle(a, job, 6)
    states = sorted(e["state"] for e in job["shards_state"].values())
    assert states == ["pushing", "running"]
    live = next(e["slug"] for e in job["shards_state"].values() if e["state"] == "running")
    set_status(fk, live, "complete")
    clock.advance(4000)
    settle(a, job, 6)
    assert len(pushes(fk)) == 2 and "error" not in [e["state"] for e in job["shards_state"].values()]


def test_push_whose_reply_was_lost_is_not_repeated(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "LOSE_REPLY").write_text("1")
    job = make_job(tmp_path, shards=1, prefix="t-job")
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 2)
    assert job["shards_state"]["0"]["maybe_pushed"]
    set_status(fk, "t-job", "complete")           # it ran and finished while this machine slept
    clock.advance(9 * 3600)
    settle(a, job, 6)
    assert job["shards_state"]["0"]["state"] == "collected" and len(pushes(fk)) == 1


def test_useless_answers_before_the_cap_do_not_count_after_it(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=1, prefix="t-job", wall_cap_h=3.0)
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 4)
    (fk / "SERVER_ERROR").write_text("1")
    settle(a, job, 30)
    clock.advance(9 * 3600)
    (fk / "SERVER_ERROR").unlink()
    set_status(fk, "t-job", "complete")
    settle(a, job, 6)
    assert job["shards_state"]["0"]["state"] == "collected"
    # but nobody ever being able to say anything ends
    job2 = dict(make_job(tmp_path, shards=1, prefix="t-two", wall_cap_h=3.0), id="j2")
    apply(job2, a.start(job2, None, shards=(0,)).runtime)
    settle(a, job2, 4)
    (fk / "SERVER_ERROR").write_text("1")
    clock.advance(9 * 3600)
    settle(a, job2, 60)
    assert job2["shards_state"]["0"]["error"] == "wall_cap"


def _start_one(tmp_path, a, **kw):
    job = make_job(tmp_path, shards=1, prefix="t-job", **kw)
    apply(job, a.start(job, None, shards=(0,)).runtime)
    return job


def test_new_name_is_pushed_when_kaggle_says_denied(tmp_path, fk):
    a = make_adapter(tmp_path, Clock())
    (fk / "DENIED").write_text("1")
    job = _start_one(tmp_path, a)
    settle(a, job, 3)
    assert job["shards_state"]["0"]["state"] == "running" and len(pushes(fk)) == 1


@pytest.mark.parametrize("flag", ["LIST_FAILS", "LIST_SHORT"])
def test_denied_waits_without_attempts_while_the_list_fails(tmp_path, fk, flag):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "DENIED").write_text("1")
    (fk / flag).write_text("1")
    job = _start_one(tmp_path, a)
    for _ in range(8):
        settle(a, job, 1)
        clock.advance(120)
    e = job["shards_state"]["0"]
    assert e["state"] == "pushing" and not e.get("push_attempts") and not pushes(fk)
    (fk / flag).unlink()
    settle(a, job, 3)
    assert e["state"] == "running" or job["shards_state"]["0"]["state"] == "running"
    assert len(pushes(fk)) == 1


def test_denied_kernel_that_is_in_our_list_is_never_pushed(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    set_status(fk, "t-job", "running")
    (fk / "t-job.private").write_text("1")
    job = _start_one(tmp_path, a)
    for _ in range(8):
        settle(a, job, 1)
        clock.advance(600)
    assert not pushes(fk) and job["shards_state"]["0"]["state"] == "error"


def test_denied_after_a_lost_push_is_never_pushed_again(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "DENIED").write_text("1")
    (fk / "LOSE_REPLY").write_text("1")
    job = _start_one(tmp_path, a)
    settle(a, job, 1)
    assert job["shards_state"]["0"]["maybe_pushed"] and len(pushes(fk)) == 1
    (fk / "t-job.status").unlink()                # even if the list doesn't show it
    for _ in range(8):
        clock.advance(600)
        settle(a, job, 1)
    assert len(pushes(fk)) == 1 and job["shards_state"]["0"]["state"] == "error"


def test_network_drop_before_a_new_name_is_sent_uses_no_attempts(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "DENIED").write_text("1")
    (fk / "DROP_BEFORE").write_text("1")
    job = _start_one(tmp_path, a)
    settle(a, job, 1)
    e = job["shards_state"]["0"]
    assert e["state"] == "pushing" and not e.get("maybe_pushed") and not e.get("push_attempts")
    clock.advance(120)
    settle(a, job, 3)
    assert job["shards_state"]["0"]["state"] == "running" and len(pushes(fk)) == 1


@pytest.mark.parametrize("flag", ["LOSE_REPLY", "BAD_GATEWAY"])
@pytest.mark.parametrize("private", [True, False])
def test_push_that_landed_without_a_reply_is_adopted(tmp_path, fk, flag, private):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    (fk / "DENIED").write_text("1")
    (fk / flag).write_text("1")
    job = _start_one(tmp_path, a)
    settle(a, job, 1)
    assert job["shards_state"]["0"]["maybe_pushed"]
    if private:                                   # denied, but in our list
        (fk / "t-job.private").write_text("1")
    clock.advance(9 * 3600)
    settle(a, job, 2)
    assert job["shards_state"]["0"]["state"] == "running"
    (fk / "t-job.private").unlink(missing_ok=True)
    set_status(fk, "t-job", "complete")
    settle(a, job, 5)
    assert job["shards_state"]["0"]["state"] == "collected" and len(pushes(fk)) == 1


def test_denied_while_running_is_not_missing(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = _start_one(tmp_path, a)
    settle(a, job, 3)
    (fk / "t-job.private").write_text("1")
    for _ in range(8):
        clock.advance(300)
        settle(a, job, 1)
    assert job["shards_state"]["0"]["state"] == "running" and len(pushes(fk)) == 1
    (fk / "t-job.private").unlink()
    set_status(fk, "t-job", "complete")
    settle(a, job, 5)
    assert job["shards_state"]["0"]["state"] == "collected"


def test_rate_limited_download_waits_without_attempts(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = _start_one(tmp_path, a)
    settle(a, job, 3)
    set_status(fk, "t-job", "complete")
    (fk / "RATE_LIMIT").write_text("1")
    for _ in range(12):
        clock.advance(1000)
        settle(a, job, 1)
    e = job["shards_state"]["0"]
    assert e["state"] == "complete" and not e.get("dl_attempts") and e["dl_waits"] >= 6
    (fk / "RATE_LIMIT").unlink()
    clock.advance(1000)
    settle(a, job, 2)
    assert job["shards_state"]["0"]["state"] == "collected"


@pytest.mark.parametrize("rc,text,want", [
    (1, "Cannot access kernel 'u/s' (Permission 'kernels.get' was denied). The most likely cause is a wrong kernel slug.", "denied"),
    (1, "429 Client Error: Too Many Requests for url", "offline"),
    (124, "timeout after 60s", "offline"),
    (0, 'u/k has status "KernelWorkerStatus.ERROR"', "error"),
    (0, 'Warning: outdated `kaggle` version\nu/k has status "KernelWorkerStatus.RUNNING"', "running"),
    (1, "(Caused by NameResolutionError(\"Failed to resolve 'api.kaggle.com'\"))", "offline"),
    (1, "404 Client Error: Not Found for url", "missing"),
    (1, "500 Server Error: Internal Server Error", "unknown"),
])
def test_only_a_status_line_is_an_error(rc, text, want):
    assert kg.parse_kernel_status(rc, text) == want


def test_download_retry_then_error(tmp_path, fk):
    clock = Clock()
    a = make_adapter(tmp_path, clock, max_dl_attempts=2)
    job = make_job(tmp_path, shards=1, prefix="t-job")
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 2)
    set_status(fk, "t-job", "running")
    settle(a, job, 2)
    set_status(fk, "t-job", "complete")
    (fk / "FAIL_OUTPUT").write_text("1")
    settle(a, job, 3)
    assert job["shards_state"]["0"]["state"] == "complete"      # kept, will retry
    clock.advance(100)
    settle(a, job, 3)
    assert job["shards_state"]["0"]["state"] == "error"
    clock.advance(100)
    assert a.collect(job).rc == 1


def _error_shard(tmp_path, fk, deadline):
    clock = Clock()
    a = make_adapter(tmp_path, clock)
    job = make_job(tmp_path, shards=1, prefix="t-job")
    apply(job, a.start(job, None, shards=(0,)).runtime)
    settle(a, job, 2)
    set_status(fk, "t-job", "running")
    settle(a, job, 2)
    set_status(fk, "t-job", "error")
    if deadline:
        (fk / "DEADLINE_STOP").write_text("1")
    settle(a, job, 4)
    return a, job


def test_deadline_stopped_kernel_error_counts_as_collected(tmp_path, fk):
    a, job = _error_shard(tmp_path, fk, deadline=True)
    assert job["shards_state"]["0"]["state"] == "collected"
    assert a.collect(job).rc == 0


def test_crashed_kernel_error_still_fails(tmp_path, fk):
    a, job = _error_shard(tmp_path, fk, deadline=False)
    assert job["shards_state"]["0"]["state"] == "error"
    assert a.collect(job).rc == 1


# ---------------------------------------------------------------------------------------------------------------------
# Modal
# ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def fm(tmp_path, monkeypatch):
    d = tmp_path / "fakem"
    d.mkdir()
    monkeypatch.setenv("FAKE_MODAL_DIR", str(d))
    monkeypatch.setenv("QUEUE_MODAL_BIN", str(STUBS / "modal"))
    return d


def modal_job(tmp_path, **kw):
    job = {"id": "m1", "attempt_id": "a1", "resource": "modal-cpu", "cost_cap_usd": 5.0, "approved_cost_usd": 5.0,
           "modal": {"app": "app.py", "function": "main", "args": ["--n", "3"], "volume": "vol1",
                     "outputs": ["res/out.json"], "function_timeout_s": 3600, "out_dir": str(tmp_path / "mout"),
                     "done_file": "out.json"}}
    job.update(kw)
    return job


def mstep(a, job, n=4):
    r = None
    for _ in range(n):
        r = a.poll(job)
        apply(job, r.runtime)
        assert a.wait_idle()
    return r


def test_modal_refusals(tmp_path, fm):
    off = md.ModalAdapter(root=tmp_path)                     # disabled by default
    assert "disabled" in off.start(modal_job(tmp_path)).reason
    a = md.ModalAdapter(enabled=True, root=tmp_path)
    assert "approved_cost_usd" in a.start(modal_job(tmp_path, approved_cost_usd=None)).reason
    assert "approved_cost_usd" in a.start(modal_job(tmp_path, approved_cost_usd=2.0)).reason
    assert "cost_cap_usd" in a.start(modal_job(tmp_path, cost_cap_usd=None)).reason
    j = modal_job(tmp_path)
    del j["modal"]["function_timeout_s"]
    assert "function_timeout_s" in a.start(j).reason
    assert not (fm / "launches.log").exists()                # nothing was launched by any refusal


def test_modal_real_binary_refused_in_test_mode(tmp_path, monkeypatch):
    monkeypatch.delenv("QUEUE_MODAL_BIN", raising=False)
    a = md.ModalAdapter(enabled=True, root=tmp_path)
    assert "refuses the real modal" in a.start(modal_job(tmp_path)).reason


def test_modal_stub_run(tmp_path, fm):
    clock = Clock()
    a = md.ModalAdapter(enabled=True, root=tmp_path, clock=clock, status_poll_s=0.0)
    job = modal_job(tmp_path)
    res = a.start(job)
    assert res.ok, res.reason
    apply(job, res.runtime)
    # wait for the stub client to exit, then the app id is parsed from its log
    for _ in range(100):
        r = mstep(a, job, 1)
        if job["shards_state"]["modal"]["app_id"]:
            break
        import time as _t
        _t.sleep(0.05)
    assert job["shards_state"]["modal"]["app_id"] == "ap-fake1" and r.state == "running"
    assert "run --detach app.py::main --n 3" in (fm / "launches.log").read_text()
    # restart: a new adapter adopts from the saved state
    b = md.ModalAdapter(enabled=True, root=tmp_path, clock=clock, status_poll_s=0.0)
    assert b.adopt(job).adopted
    mstep(b, job, 2)
    assert job["shards_state"]["modal"]["state"] == "running"
    (fm / "apps" / "ap-fake1.state").write_text("stopped\n")
    (fm / "volumes" / "vol1" / "res").mkdir(parents=True)
    (fm / "volumes" / "vol1" / "res" / "out.json").write_text("{}")
    r = mstep(b, job, 5)
    assert r.state == "exited"
    assert b.collect(job).rc == 0 and (tmp_path / "mout" / "out.json").exists()


def test_modal_function_timeout_backstop_stops_app(tmp_path, fm):
    clock = Clock()
    a = md.ModalAdapter(enabled=True, root=tmp_path, clock=clock, status_poll_s=0.0, stop_grace_s=100.0)
    job = modal_job(tmp_path)
    apply(job, a.start(job).runtime)
    for _ in range(100):
        mstep(a, job, 1)
        if job["shards_state"]["modal"]["app_id"]:
            break
        import time as _t
        _t.sleep(0.05)
    clock.advance(3800)
    r = mstep(a, job, 3)
    assert r.state == "exited" and a.collect(job).rc == 124
    assert "ap-fake1" in (fm / "stops.log").read_text()

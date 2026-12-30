"""Mac and cloud sharing Kaggle (expq/kshare.py, expq/kcloud.py): one claim per shard, never two pushes, whoever wakes
when. Two clones of a local bare repo stand in for GitHub; the stub push script stands in for Kaggle."""
import json
import subprocess
import threading
from pathlib import Path

import pytest

from expq import kaggle as kg
from expq import kcloud, kshare
from expq.interfaces import Capacities
from expq.scheduler import Scheduler
from expq.testing import QueueEnv

STUBS = Path(__file__).resolve().parent / "expq" / "stubs"
T0 = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


class World:
    def __init__(self, tmp, monkeypatch):
        self.tmp, self.clock, self.fk = tmp, Clock(), tmp / "fakek"
        self.fk.mkdir()
        monkeypatch.setenv("FAKE_KAGGLE_DIR", str(self.fk))
        subprocess.run(["git", "init", "-q", "--bare", str(tmp / "hub.git")], check=True)
        for side in ("mac", "cloud"):
            d = tmp / side
            subprocess.run(["git", "init", "-q", str(d)], check=True)
            subprocess.run(["git", "remote", "add", "hub", str(tmp / "hub.git")], cwd=d, check=True)
            k = d / "organic" / "cloud" / "kaggle"
            k.mkdir(parents=True)
            (k / "push.sh").write_text("same\n")
            (k / "run_kaggle.py").write_text("same\n")
        self.lines = []

    def share(self, side, who=""):
        return kshare.Share(side, root=self.tmp / side, remote="hub", who=who, clock=self.clock)

    def mac(self):
        return kg.KaggleAdapter(root=self.tmp / "mac", push_script=str(STUBS / "fake_push.sh"), clock=self.clock,
                                status_poll_s=0.0, share=self.share("mac"))

    def publish(self, *jobs, caps=None):
        s = self.share("mac")
        s.publish(s.snapshot({"jobs": list(jobs)}, caps or Capacities()))

    def check(self, who="cloud-1", dry=False):
        sh = self.share("cloud", who)
        ad = kcloud.CloudAdapter(root=self.tmp / "cloud", push_script=str(STUBS / "fake_push.sh"), clock=self.clock,
                              share=sh)
        self.lines = []
        return kcloud.Check(sh, ad, self.tmp / "got", clock=self.clock, pause_s=0, dry_run=dry,
                            say=self.lines.append).run()

    def pushes(self):
        p = self.fk / "pushes.log"
        return sorted(ln.split()[0] for ln in p.read_text().splitlines()) if p.exists() else []

    def set(self, slug, status):
        (self.fk / f"{slug}.status").write_text(status + "\n")

    def record(self):
        return self.share("mac").read()

    def sleep_mac(self, h=1.0):
        self.clock.t += h * 3600


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def job(jid="j", shards=2, **kw):
    j = {"id": jid, "resource": "kaggle-cpu", "status": "pending", "approved": True, "wall_cap_h": 9.0,
         "description": "stays home", "log_path": "x.log",
         "kaggle": {"mode": "command", "slug_prefix": f"s-{jid}", "shards": shards, "hours": 8.0, "seed": 1,
                    "out_dir": "out"}}
    j.update(kw)
    return j


def drive(ad, j, n=4):
    for _ in range(n):
        r = ad.poll(j)
        j.update(r.runtime)
        assert ad.wait_idle()
    return r


def running(jid="j", shards=2, given=(), ad=None, **kw):
    j = job(jid, shards, status="running", attempt_id="att1", **kw)
    if ad is not None:
        j.update(ad.start(j, None, shards=tuple(given)).runtime)
    return j


# ---- the record -------------------------------------------------------------------------------------------------------
def test_one_winner_when_many_claim_at_once(w):
    got = {}                                 # the branch itself is created in the same race

    def go(side):
        got[side] = w.share(side, side).claim("s")
    ts = [threading.Thread(target=go, args=(side,)) for side in ("mac", "cloud")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got.values()) == ["ours", "theirs"]


def test_parallel_writers_lose_nothing(w):
    macs = w.share("mac", "a")
    macs.tries = 40
    cloud = w.share("cloud", "c")
    cloud.tries = 40
    ts = [threading.Thread(target=s.claim, args=(f"{n}-{k}",)) for n, s in (("m", macs), ("c", cloud)) for k in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(w.record()["claims"]) == 12
    n = subprocess.run(["git", "rev-list", "--count", "queue-control"], cwd=w.tmp / "hub.git", capture_output=True,
                       text=True).stdout.strip()
    assert n == "1"                          # the branch never grows a history


def test_lost_reply_keeps_our_own_claim(w, monkeypatch):
    s = w.share("cloud", "c1")
    real, hit = s._git, []

    def flaky(*a, **kw):
        r = real(*a, **kw)
        if a[0] == "push" and not hit:
            hit.append(1)
            return 1, "", "connection reset"
        return r
    monkeypatch.setattr(s, "_git", flaky)
    assert s.claim("s") == "ours" and hit


def test_unreachable_or_broken_record_raises(w):
    s = w.share("mac", "a")
    s.remote = str(w.tmp / "nowhere.git")
    with pytest.raises(kshare.ShareError):
        s.claim("s")


def test_snapshot_keeps_private_and_unneeded_fields_home(w):
    dep = {"id": "box", "resource": "local-light", "status": "done", "command": ["x"]}
    w.publish(dep, job(depends_on=["box"]), job("old", status="done"), {"id": "m", "resource": "mac-cpu"})
    jobs = w.record()["mac"]["jobs"]
    assert [j["id"] for j in jobs] == ["box", "j"]
    assert "description" not in jobs[1] and "log_path" not in jobs[1] and "command" not in jobs[0]


# ---- the Mac side -------------------------------------------------------------------------------------------------------
def test_mac_claims_then_pushes_once(w):
    ad = w.mac()
    j = running(given=(0, 1), ad=ad)
    drive(ad, j)
    assert w.pushes() == ["s-j-0", "s-j-1"]
    assert {c["state"] for c in w.record()["claims"].values()} == {"pushed"}


def test_mac_pushes_nothing_without_the_record(w):
    ad = w.mac()
    ad.share.remote = str(w.tmp / "nowhere.git")
    j = running(given=(0,), ad=ad)
    drive(ad, j)
    assert w.pushes() == [] and j["shards_state"]["0"]["state"] == "pushing"
    assert j["shards_state"]["0"]["push_attempts"] == 0
    ad.share.remote = "hub"                  # GitHub is back
    w.clock.t += 61
    drive(ad, j)
    assert w.pushes() == ["s-j-0"]


def test_refused_push_gives_the_claim_back(w):
    (w.fk / "CAP").write_text("0")
    ad = w.mac()
    j = running(given=(0,), ad=ad)
    drive(ad, j)
    assert w.record()["claims"] == {} and w.pushes() == []


def test_reset_on_the_mac_may_replay_its_own_slug(w):
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    drive(ad, j)
    w.set("s-j", "error")
    j2 = dict(job(shards=1), status="running", attempt_id="att2")
    j2.update(ad.start(j2, None, shards=(0,)).runtime)
    drive(ad, j2)
    assert w.pushes() == ["s-j", "s-j"]


def test_reset_after_a_cloud_run_was_taken_over_may_replay(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    w.check()
    w.set("s-j", "complete")
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    drive(ad, j)
    assert j["shards_state"]["0"]["state"] == "collected" and w.pushes() == ["s-j"]
    j2 = dict(job(shards=1), status="running", attempt_id="att2")
    j2.update(ad.start(j2, None, shards=(0,)).runtime)
    drive(ad, j2)
    assert w.pushes() == ["s-j", "s-j"]


# ---- the cloud side -----------------------------------------------------------------------------------------------------
def test_cloud_keeps_out_while_the_mac_is_there(w):
    w.publish(job())
    assert w.check() == 0 and w.pushes() == [] and w.lines[-1] == "RESULT: quiet"


def test_cloud_does_nothing_without_a_record_or_when_switched_off(w):
    assert w.check() == 0 and w.lines[-1] == "RESULT: quiet"
    w.publish(job())
    w.share("mac").update(lambda d: d["mac"].update(enabled=False))
    w.sleep_mac()
    assert w.check() == 0 and w.pushes() == []


def test_cloud_follows_queue_order_and_the_session_limit(w):
    w.publish(job("a", 3), job("b", 4), job("c", 1, approved=False), job("d", 1, depends_on=["a"]))
    w.sleep_mac()
    assert w.check() == 0
    assert w.pushes() == ["s-a-0", "s-a-1", "s-a-2", "s-b-0", "s-b-1"]
    assert w.check("cloud-2") == 0           # the next hour: all five still run
    assert len(w.pushes()) == 5
    w.set("s-a-0", "complete")
    w.check("cloud-3")
    assert w.pushes()[-3:] == ["s-b-0", "s-b-1", "s-b-2"] and (w.tmp / "got" / "s-a-0" / "result.jsonl").exists()


def test_cloud_counts_what_the_mac_left_running(w):
    ad = w.mac()
    j = running("a", 4, given=(0, 1, 2, 3), ad=ad)
    drive(ad, j)
    w.publish(j, job("b", 3))
    w.sleep_mac()
    w.check()
    assert w.pushes() == ["s-a-0", "s-a-1", "s-a-2", "s-a-3", "s-b-0"]


def test_shard_handed_out_but_never_pushed_goes_to_the_cloud(w):
    ad = w.mac()
    w.publish(running(given=(0, 1), ad=ad))   # "pushing" saved, then the Mac slept
    w.sleep_mac()
    w.check()
    assert w.pushes() == ["s-j-0", "s-j-1"]


def test_shard_the_mac_claimed_is_left_alone(w):
    ad = w.mac()
    j = running(given=(0,), ad=ad)
    w.share("mac").claim("s-j-0", "att1")      # claimed, then the Mac slept before the push
    w.publish(j)
    w.sleep_mac()
    w.check()
    assert w.pushes() == ["s-j-1"]
    drive(ad, j)                             # it wakes and finishes its own push
    assert w.pushes() == ["s-j-0", "s-j-1"]


def test_cloud_never_replays_an_existing_slug_and_moves_on(w):
    w.set("s-a-0", "complete")               # an older run under the same name (the job was reset)
    w.publish(job("a", 2), job("b", 5))
    w.sleep_mac()
    assert w.check() == 0
    assert w.pushes() == ["s-a-1", "s-b-0", "s-b-1", "s-b-2", "s-b-3"]
    assert not (w.tmp / "got" / "s-a-0").exists()


def test_stop_requested_and_foreign_jobs_are_left_alone(w):
    ad = w.mac()
    j = running("a", 3, given=(0,), ad=ad)
    drive(ad, j)
    j["kill_requested"] = "now"              # killed after its first part went out (a killed job is handed no part)
    w.publish(j, job("f", 2, status="running"))
    w.sleep_mac()
    w.check()
    assert w.pushes() == ["s-a-0"]


def test_different_scripts_start_nothing(w):
    w.publish(job())
    (w.tmp / "cloud" / "organic" / "cloud" / "kaggle" / "push.sh").write_text("other\n")
    w.sleep_mac()
    assert w.check() == 1 and w.pushes() == []


def test_dry_run_changes_nothing(w):
    w.publish(job())
    w.sleep_mac()
    before = w.record()
    assert w.check(dry=True) == 0 and w.pushes() == [] and w.record() == before
    assert "would start s-j-0" in w.lines


def test_job_finished_is_told_once(w):
    w.publish(job())
    w.sleep_mac()
    w.check()
    w.set("s-j-0", "complete")
    w.set("s-j-1", "complete")
    w.check("cloud-2")
    assert any("JOB FINISHED j " in x for x in w.lines) and w.lines[-1] == "RESULT: news"
    w.check("cloud-3")
    assert w.lines[-1] == "RESULT: quiet"


def test_finished_part_is_told_even_when_the_download_is_refused(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    w.check()
    w.set("s-j", "complete")
    (w.fk / "FAIL_OUTPUT").write_text("")
    w.check("cloud-2")
    assert any("JOB FINISHED" in x for x in w.lines)
    (w.fk / "FAIL_OUTPUT").unlink()
    w.check("cloud-3")
    assert (w.tmp / "got" / "s-j" / "result.jsonl").exists() and w.lines[-1] == "RESULT: quiet"


def test_crashed_part_is_a_problem_but_a_time_limit_is_not(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    w.check()
    w.set("s-j", "error")
    (w.fk / "DEADLINE_STOP").write_text("")
    assert w.check("cloud-2") == 0 and any("time limit" in x for x in w.lines)
    w.publish(job("k", shards=1))
    w.sleep_mac()
    w.check("cloud-3")
    w.set("s-k", "error")
    (w.fk / "DEADLINE_STOP").unlink()
    assert w.check("cloud-4") == 1


def test_no_answer_from_kaggle_starts_nothing_and_says_so(w):
    ad = w.mac()
    j = running(given=(0,), ad=ad)
    drive(ad, j)
    w.publish(j)
    w.sleep_mac()
    (w.fk / "SERVER_ERROR").write_text("")
    assert w.check() == 1 and w.pushes() == ["s-j-0"]


def test_rate_limited_calls_are_repeated_but_pushes_are_not(w, monkeypatch):
    calls = []

    def run(self, args, env, timeout):
        calls.append(args[0])
        return (1, "429 Client Error: Too Many Requests") if len(calls) < 3 else (0, 'has status "COMPLETE"')
    monkeypatch.setattr(kg.KaggleAdapter, "_run", run)
    monkeypatch.setattr(kcloud.CloudAdapter, "RETRY_S", (0, 0, 0))
    ad = kcloud.CloudAdapter(root=w.tmp)
    assert ad._run(["status", "s"], {}, 1)[0] == 0 and len(calls) == 3
    calls.clear()
    assert ad._run(["kernel", "m", "s"], {}, 1)[0] == 1 and len(calls) == 1


def test_denied_means_new_only_when_a_known_kernel_answers(w):
    (w.fk / "DENIED").write_text("")
    (w.fk / "LIST_FAILS").write_text("")     # the cloud never needs the list
    old = job("old", 1, status="done", shards_state={"0": {"state": "collected", "slug": "s-old", "pushed_ts": 1.0}})
    w.publish(old, job(shards=1))
    w.sleep_mac()
    w.check()                                # s-old is denied too: the login is in doubt
    assert w.pushes() == [] and w.record()["claims"] == {}
    w.set("s-old", "complete")
    assert w.check("cloud-2") == 0 and w.pushes() == ["s-j"]
    w.share("cloud", "dead").claim("s-x")
    w.sleep_mac()
    (w.fk / "s-old.private").write_text("")
    w.check("cloud-3")
    assert "s-x" in w.record()["claims"]
    (w.fk / "s-old.private").unlink()
    w.check("cloud-4")
    assert "s-x" not in w.record()["claims"]


def test_push_that_was_never_sent_gives_the_claim_back(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    (w.fk / "DROP_BEFORE").write_text("")
    w.check()
    assert w.pushes() == [] and w.record()["claims"] == {}


# ---- the Mac wakes up ----------------------------------------------------------------------------------------------------
def test_mac_wakes_and_adopts_cloud_parts(w):
    ad = w.mac()
    j = running("a", 3, given=(0,), ad=ad)
    drive(ad, j)
    w.publish(j)
    w.sleep_mac(3)
    w.check()                                # the cloud starts 1 and 2; 2 even finishes before the Mac is back
    w.set("s-a-2", "complete")
    w.sleep_mac(3)
    j.update(ad.start(j, None, shards=(1, 2)).runtime)
    drive(ad, j)
    assert w.pushes() == ["s-a-0", "s-a-1", "s-a-2"]
    assert [j["shards_state"][k]["state"] for k in "012"] == ["running", "running", "collected"]


@pytest.mark.parametrize("moment", ["before_claim", "after_claim", "after_push"])
def test_mac_wakes_in_the_middle_of_a_cloud_check(w, monkeypatch, moment):
    ad = w.mac()
    j = running(shards=1)
    w.publish(job(shards=1))
    w.sleep_mac()

    def wake():
        j.update(ad.start(j, None, shards=(0,)).runtime)
        drive(ad, j, 3)
    real_claim, real_push = kshare.Share.claim, kg.KaggleAdapter._push_now
    state = {"done": False}

    def once(when):
        if when == moment and not state["done"]:
            state["done"] = True
            wake()

    def claim(self, slug, who="", job_id="", absent=False):
        if self.side == "cloud":
            once("before_claim")
        r = real_claim(self, slug, who, job_id, absent)
        if self.side == "cloud":
            once("after_claim")
        return r

    def push(self, *a):
        r = real_push(self, *a)
        if self.share.side == "cloud":
            once("after_push")
        return r
    monkeypatch.setattr(kshare.Share, "claim", claim)
    monkeypatch.setattr(kg.KaggleAdapter, "_push_now", push)
    w.check()
    assert state["done"]
    w.clock.t += 301
    drive(ad, j)
    assert w.pushes() == ["s-j"] and j["shards_state"]["0"]["state"] == "running"


def test_cloud_dies_between_claim_and_push(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    w.share("cloud", "dead").claim("s-j")
    ad = w.mac()                             # the Mac is back, and waits rather than guess
    j = running(shards=1, given=(0,), ad=ad)
    drive(ad, j)
    assert w.pushes() == []
    w.publish(j)
    w.check("cloud-2")                       # too soon to be sure
    assert "s-j" in w.record()["claims"]
    w.clock.t += 3600
    w.publish(j)
    w.check("cloud-3")                       # tidies up even though the Mac is in charge
    assert w.record()["claims"] == {}
    drive(ad, j)
    assert w.pushes() == ["s-j"]


def test_cloud_push_with_a_lost_reply_is_settled_later(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    (w.fk / "LOSE_REPLY").write_text("")
    w.check()
    assert w.record()["claims"]["s-j"]["state"] == "maybe"
    w.sleep_mac()
    w.check("cloud-2")
    assert w.record()["claims"]["s-j"]["state"] == "pushed" and w.pushes() == ["s-j"]


def test_mac_clears_a_dead_cloud_claim_after_three_hours(w):
    w.share("cloud", "dead").claim("s-j", absent=True)
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    w.clock.t += 2.9 * 3600
    drive(ad, j)
    assert w.pushes() == []
    w.clock.t += 0.2 * 3600
    drive(ad, j)
    assert w.pushes() == ["s-j"] and w.record()["claims"]["s-j"]["by"] == "mac"


def test_mac_never_clears_a_cloud_claim_whose_kernel_exists(w):
    w.share("cloud", "dead").claim("s-j", absent=True)
    w.set("s-j", "complete")                 # it did push, and died before saying so
    w.clock.t += 5 * 3600
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    drive(ad, j)
    assert w.pushes() == [] and j["shards_state"]["0"]["state"] == "collected"


def test_scheduler_dies_right_after_a_push_that_then_finishes(w):
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    saved = json.loads(json.dumps(j))        # "pushing" is what the file still says
    drive(ad, j)
    w.set("s-j", "complete")
    ad2 = w.mac()
    ad2.adopt(saved)
    drive(ad2, saved)
    assert w.pushes() == ["s-j"] and saved["shards_state"]["0"]["state"] == "collected"


# ---- the scheduler -------------------------------------------------------------------------------------------------------
def _sched(w, defaults, jobs):
    env = QueueEnv.create(w.tmp / "mac", jobs=jobs, defaults=defaults)
    ad = kg.KaggleAdapter(root=w.tmp / "mac", push_script=str(STUBS / "fake_push.sh"), clock=w.clock)
    return env, ad, Scheduler(env.queue, env.locks, env.audit_lock, env.root, kaggle=ad, clock=w.clock,
                              out=lambda s: None)


def test_scheduler_shares_only_when_switched_on(w):
    env, ad, s = _sched(w, {}, [job()])
    s.tick()
    assert ad.share is None
    r = subprocess.run(["git", "ls-remote", "hub"], cwd=w.tmp / "mac", capture_output=True, text=True)
    assert r.stdout == ""


def test_scheduler_ignores_a_malformed_switch(w):
    env, ad, s = _sched(w, {"kaggle_share": True}, [job(approved=False)])
    said = []
    s.out = said.append
    s.tick()
    s.tick()
    assert ad.share is None and len([x for x in said if "kaggle_share" in x]) == 1


def test_brief_wake_ups_neither_publish_nor_claim(w):
    env, ad, s = _sched(w, {"kaggle_share": {"remote": "hub"}}, [job(shards=1)])

    def ticks(n, gap):
        for _ in range(n):
            s.tick()
            assert ad.wait_idle()
            if ad.share._pub:
                ad.share._pub.join()
            w.clock.t += gap
    for _ in range(4):                       # two brief wake-ups two minutes apart, asleep for 15 minutes
        ticks(2, 15)
        w.clock.t += 120
        ticks(2, 15)
        w.clock.t += 900
    assert w.pushes() == [] and w.record() == {"version": 1, "claims": {}}
    ticks(12, 15)                            # really awake
    assert w.pushes() == ["s-j"] and w.record()["mac"]["enabled"]


def test_a_replay_on_the_mac_clears_what_the_cloud_remembers(w):
    w.publish(job(shards=1))
    w.sleep_mac()
    w.check()
    w.set("s-j", "complete")
    w.check("cloud-2")
    assert w.record()["cloud"]["reported"] == ["j"]
    ad = w.mac()
    j = running(shards=1, given=(0,), ad=ad)
    drive(ad, j)                             # attempt 1 takes the cloud's run over
    j2 = dict(job(shards=1), status="running", attempt_id="att2")
    j2.update(ad.start(j2, None, shards=(0,)).runtime)
    drive(ad, j2)                            # reset on the Mac and played again
    assert w.record()["cloud"] == dict(w.record()["cloud"], finished={}, reported=[])
    w.publish(j2)
    w.sleep_mac()
    w.check("cloud-3")
    assert w.lines[-1] == "RESULT: quiet"    # still running, not finished
    w.set("s-j", "complete")
    w.check("cloud-4")
    assert any("JOB FINISHED" in x for x in w.lines)


def test_kaggle_messages_stay_out_of_the_record(w):
    w.publish(job(status="running", attempt_id="a", shards_state={
        "0": {"state": "error", "slug": "s-j-0", "error": "push_failed: user/s-j-0", "last_status_ts": 1.0}}))
    assert w.record()["mac"]["jobs"][0]["shards_state"] == {"0": {"state": "error", "slug": "s-j-0"}}


def test_scheduler_claims_a_push_kept_over_a_restart(w, monkeypatch):
    monkeypatch.setattr(Scheduler, "SHARE_STEADY_S", 0.0)
    ad0 = w.mac()
    j = running(shards=1, given=(0,), ad=ad0)      # "pushing" was saved, then the scheduler stopped
    w.share("cloud", "c").claim("s-j")             # and the cloud took the shard
    env, ad, s = _sched(w, {"kaggle_share": {"remote": "hub"}}, [j])
    s.adopt_all()
    for _ in range(3):
        s.tick()
        assert ad.wait_idle()
    if ad.share._pub:
        ad.share._pub.join()
    assert w.pushes() == []
    rec = w.record()
    assert rec["mac"]["enabled"] and [x["id"] for x in rec["mac"]["jobs"]] == ["j"]

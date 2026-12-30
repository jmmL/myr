"""Tests for the packing planner `expq.planner.plan` (exp 171 §2.3-2.7, §8; design changes 2026-12-14: pack by
default, `timing_sensitive`, `agent` slot for code jobs). Every test uses a simulated clock: no processes, no sleeps."""
from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expq import planner as P  # noqa: E402
from expq.interfaces import Allocation, Capacities, HostState, JobView, QueueState  # noqa: E402
from expq.store import RUNTIME_FIELDS  # noqa: E402

H = 3600.0
T0 = 1_800_000_000.0  # a fixed epoch time


def J(id, order=0, blocked=(), **fields):
    fields.setdefault("approved", True)
    spec = {k: v for k, v in fields.items() if k not in RUNTIME_FIELDS}
    spec["id"] = id
    runtime = {k: v for k, v in fields.items() if k in RUNTIME_FIELDS}
    return JobView(id=id, order=order, spec=spec, runtime=runtime, blocked=tuple(blocked))


def S(jobs, running=(), foreign=(), caps=None, **kw):
    jobs = [j if j.order or i == 0 else JobView(j.id, i, j.spec, j.runtime, j.est_wall_s, j.blocked)
            for i, j in enumerate(jobs)]
    return QueueState(jobs=tuple(jobs), capacities=caps or Capacities(), running=tuple(running),
                      foreign=tuple(foreign), **kw)


def started(plan):
    return [s.job_id for s in plan.starts]


def note_for(plan, jid):
    hits = [n for n in plan.notes if n.startswith(jid + ":")]
    assert hits, f"no note for {jid}: {plan.notes}"
    return hits[0]


def run_alloc(jid, resource="mac-cpu", cores=2.0, mem=3.0, procs=0, start=T0 - H, cap_h=4.0, **kw):
    return Allocation(job_id=jid, resource=resource, cores=cores, mem_gb=mem, match_procs=procs, started_at=start,
                      cap_end_at=start + cap_h * H if cap_h is not None else None, **kw)


# ---------------------------------------------------------------------------------------------------------------------
# resolve_allocation: the one place sizes are defaulted
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("claim,expect", [
    ("mac-cpu (4 cheap-search processes, nice 5)", (4, True)),
    ("mac-cpu (4-6 cheap-search processes + Core ML server, nice 5)", (6, True)),
    ("mac-cpu (one open_gen process, ~6 cores, nice 5)", (1, False)),
    ("mac-cpu (1 match process, nice 5)", (1, True)),
    ("mac-cpu (two Spellbench games at a time)", (2, False)),
    ("mac-gpu (MPS training, ~1 core, ~4 GB)", None),
    ("none", None),
    (None, None),
])
def test_parse_cpu_claim(claim, expect):
    assert P.parse_cpu_claim(claim) == expect


def test_resolve_allocation_defaults():
    caps = Capacities()
    a = P.resolve_allocation({"id": "x", "wall_cap_h": 1}, caps, T0)
    assert (a.cores, a.mem_gb, a.match_procs, a.exclusive) == (10.0, 3.0, 0, False)   # whole Mac by default
    assert a.cap_end_at == T0 + H and a.started_at == T0
    a = P.resolve_allocation({"id": "x", "cpu_claim": "mac-cpu (4 cheap-search processes, nice 5)"}, caps)
    assert (a.cores, a.match_procs, a.mem_gb) == (4.0, 4, 3.0)
    a = P.resolve_allocation({"id": "x", "cores": 3, "mem_gb": 5, "match_procs": 2,
                              "cpu_claim": "4 cheap-search processes"}, caps)
    assert (a.cores, a.mem_gb, a.match_procs) == (3.0, 5.0, 2)
    a = P.resolve_allocation({"id": "x", "resource": "mac-gpu"}, caps)
    assert (a.cores, a.mem_gb) == (1.0, 3.0)
    for timing in ({"exclusive": True}, {"timing_sensitive": True}):
        a = P.resolve_allocation({"id": "x", **timing}, caps)
        assert a.exclusive and a.cores == caps.mac_cores
    a = P.resolve_allocation({"id": "x", "exclusive": False}, caps)
    assert not a.exclusive and a.cores == caps.mac_cores
    a = P.resolve_allocation({"id": "x", "resource": "local-light"}, caps)
    assert (a.slots, a.cores) == (1, 0.0)        # control jobs count no Mac cores (light_cores_each 0, 2026-12-15)
    a = P.resolve_allocation({"id": "x", "kind": "code", "exclusive": True}, caps)
    assert (a.resource, a.slots, a.cores, a.exclusive) == ("agent", 1, 1.0, False)  # never timing
    a = P.resolve_allocation({"id": "x", "resource": "mac-npu"}, caps)
    assert (a.slots, a.cores) == (1, 0.0)
    assert "more than the Mac has" in P.resolve_allocation({"id": "x", "cores": 12}, caps)
    assert "more than the Mac has" in P.resolve_allocation({"id": "x", "cpu_claim": "9 cheap-search processes"}, caps)
    assert "unknown resource" in P.resolve_allocation({"id": "x", "resource": "tpu"}, caps)
    assert P.resolve_allocation({"id": "x", "wall_cap_h": None}).cap_end_at is None


# ---------------------------------------------------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------------------------------------------------
def test_readiness_filters_and_notes():
    jobs = [
        J("a-unapproved", approved=False, cores=1),
        J("b-dep", depends_on=["c-run"]),
        J("c-run", status="running", attempt_id="x1"),
        J("d-gatefail", depends_on=["e-done"]),
        J("e-done", status="done", gate_result={"passed": False}),
        J("f-blocked", blocked=["LOCKS.tsv: track foo held by Neon"]),
        J("g-missing-dep", depends_on=["nope"]),
        J("h-ok", cores=1),
        J("i-depfailed", depends_on=["j-failed"]),
        J("j-failed", status="failed"),
    ]
    p = P.plan(S(jobs, running=[run_alloc("c-run")]), T0)
    assert started(p) == ["h-ok"]
    assert "not approved" in note_for(p, "a-unapproved")
    assert "waiting for c-run" in note_for(p, "b-dep")
    assert "gate did not pass" in note_for(p, "d-gatefail")
    assert "LOCKS.tsv" in note_for(p, "f-blocked")
    assert "isn't in the queue" in note_for(p, "g-missing-dep")
    assert "j-failed, which is failed" in note_for(p, "i-depfailed")

    p = P.plan(S(jobs, running=[run_alloc("c-run")], run_unapproved=True), T0)
    assert set(started(p)) == {"a-unapproved", "h-ok"}
    p = P.plan(S(jobs, running=[run_alloc("c-run")], only=("h-",)), T0)
    assert started(p) == ["h-ok"]
    assert "another runner" in note_for(p, "a-unapproved")
    p = P.plan(S(jobs, running=[run_alloc("c-run")], draining=True), T0)
    assert started(p) == [] and "draining" in note_for(p, "h-ok")


def test_spec_reread_each_call_and_pure():
    jobs = [J("a", cores=2)]
    st = S(jobs)
    assert P.plan(st, T0) == P.plan(st, T0)
    st2 = S([J("a", cores=20)])  # edited spec -> new plan, nothing cached
    assert started(P.plan(st2, T0)) == [] and "more than the Mac has" in note_for(P.plan(st2, T0), "a")


def test_priority_reorders_only_ready_jobs():
    jobs = [J("a", cores=6), J("b", cores=6, priority=5), J("c", cores=6, approved=False, priority=99)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["b"]
    assert "not approved" in note_for(p, "c")
    assert "booked" in note_for(p, "a")


# ---------------------------------------------------------------------------------------------------------------------
# Mac packing
# ---------------------------------------------------------------------------------------------------------------------
def test_pack_by_default_cores_and_memory():
    jobs = [J(f"j{i}", wall_cap_h=1) for i in range(3)]          # no cores: the whole Mac each
    p = P.plan(S(jobs), T0)
    assert started(p) == ["j0"]                                  # the top job gets every core
    assert "cores" in note_for(p, "j1")
    jobs = [J(f"j{i}", cores=2, wall_cap_h=1) for i in range(6)]  # jobs that can only use 2 cores pack by memory
    p = P.plan(S(jobs), T0)
    assert started(p) == ["j0", "j1", "j2", "j3"]               # 4 x 3 GB = 12 of 13 GB
    assert "GB of memory" in note_for(p, "j4")
    jobs = [J(f"j{i}", cores=2, mem_gb=1, wall_cap_h=1) for i in range(7)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["j0", "j1", "j2", "j3", "j4"]         # 5 x 2 = several cores
    assert "cores" in note_for(p, "j5")
    jobs = [J("big", cores=3, wall_cap_h=2), J("next", wall_cap_h=1), J("tiny", cores=1, wall_cap_h=0.5),
            J("long", cores=1, wall_cap_h=5)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["big", "tiny"]   # tiny fills big's headroom; long would delay next's whole-Mac booking
    assert "booked" in note_for(p, "next") and "queued behind next" in note_for(p, "long")


def test_match_process_cap():
    jobs = [J("a", cpu_claim="mac-cpu (4 cheap-search processes)", mem_gb=2),
            J("b", cpu_claim="mac-cpu (1 match process)", mem_gb=2)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["a"] and "match processes" in note_for(p, "b")


def test_timing_job_runs_alone_and_light_waits():
    jobs = [J("t", timing_sensitive=True, wall_cap_h=2), J("x", cores=1, wall_cap_h=1),
            J("l", resource="local-light", wall_cap_h=0.1), J("n", resource="mac-npu", wall_cap_h=0.5)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["t"]
    p = P.plan(S([J("t", status="running", attempt_id="a", timing_sensitive=True, wall_cap_h=2)] + jobs[1:],
                 running=[run_alloc("t", cores=10, mem=13, procs=4, exclusive=True, cap_h=2)]), T0)
    assert started(p) == []
    assert "the whole Mac" in note_for(p, "x")
    assert "runs alone" in note_for(p, "l") and "runs alone" in note_for(p, "n")


def test_timing_job_waits_for_packed_jobs_then_is_not_jumped():
    # 4 cores running until T0+1h; timing job reserved at T0+1h; a 2h packed job must not jump it, a 0.5 h one may.
    jobs = [J("r", status="running", attempt_id="a", cores=4), J("t", exclusive=True, wall_cap_h=1),
            J("long", cores=1, wall_cap_h=2), J("short", cores=1, wall_cap_h=0.5),
            J("light-long", resource="local-light", wall_cap_h=2), J("light-short", resource="local-light",
                                                                     wall_cap_h=0.25)]
    p = P.plan(S(jobs, running=[run_alloc("r", cores=4, start=T0, cap_h=1)]), T0)
    assert [r.job_id for r in p.reservations] == ["t", "light-long"]
    assert p.reservations[0].at == T0 + H
    assert set(started(p)) == {"short", "light-short"}
    assert "would still hold" in note_for(p, "long")


def test_foreign_jobs_occupy_resources():
    # foreign Mac job with nothing declared = whole Mac; with cores declared, it packs
    jobs = [J("f", status="running", cores=None), J("a", cores=2, wall_cap_h=1)]
    whole = Allocation(job_id="f", resource="mac-cpu", foreign=True, started_at=T0 - H)
    p = P.plan(S(jobs, foreign=[whole]), T0)
    assert started(p) == [] and "the whole Mac" in note_for(p, "a") and "another runner" in note_for(p, "a")
    part = Allocation(job_id="f", resource="mac-cpu", cores=4, mem_gb=4, foreign=True, started_at=T0 - H)
    assert started(P.plan(S(jobs, foreign=[part]), T0)) == ["a"]
    # a whole-Mac LOCKS.tsv claim from another agent
    lock = Allocation(job_id="LOCKS:neon-bench", resource="mac-cpu", exclusive=True, foreign=True)
    p = P.plan(S([J("a", cores=1), J("k", resource="kaggle-cpu", kaggle={"shards": 2})], foreign=[lock]), T0)
    assert started(p) == ["k"]


def test_wall_cap_not_estimate_decides_backfill():
    jobs = [J("r", status="running", attempt_id="a"), J("big", cores=10, mem_gb=1, wall_cap_h=1),
            JobView("small", 2, {"id": "small", "approved": True, "cores": 1, "wall_cap_h": 5}, {}, est_wall_s=60)]
    p = P.plan(S(jobs, running=[run_alloc("r", cores=4, start=T0, cap_h=1)]), T0)
    assert started(p) == [] and "would still hold" in note_for(p, "small")


def test_backfill_reservation_rules():
    jobs = [J("A", status="running", attempt_id="a"), J("B", cores=9, mem_gb=1, wall_cap_h=1),
            J("C", cores=2, mem_gb=1, wall_cap_h=1), J("D", cores=2, mem_gb=1, wall_cap_h=5),
            J("E", cores=1, mem_gb=1, wall_cap_h=5)]
    p = P.plan(S(jobs, running=[run_alloc("A", cores=6, start=T0, cap_h=3)]), T0)
    (res,) = p.reservations
    assert (res.job_id, res.at, res.cores) == ("B", T0 + 3 * H, 9)
    assert started(p) == ["C", "E"]           # C ends before; E leaves the reserved 9 cores free; D would not
    assert "queued behind B" in note_for(p, "D")
    assert "booked to start by" in note_for(p, "B")


def test_overrun_job_still_holds_resources():
    jobs = [J("r", status="running", attempt_id="a"), J("x", cores=8, wall_cap_h=1)]
    p = P.plan(S(jobs, running=[run_alloc("r", cores=4, start=T0 - 5 * H, cap_h=1)]), T0)
    assert started(p) == [] and p.reservations[0].at == T0 + P.OVERRUN_GRACE_S


# ---------------------------------------------------------------------------------------------------------------------
# Straggler release
# ---------------------------------------------------------------------------------------------------------------------
def _straggler_state(live, peak, since, shrinks=True, procs=4):
    jobs = [J("m", status="running", attempt_id="a", shrinks=shrinks, cores_per_proc=2, match_procs=procs,
              cores=8), J("next", cores=6, mem_gb=1, wall_cap_h=1)]
    alloc = run_alloc("m", cores=8, mem=2, procs=procs, start=T0 - H, cap_h=5, live_procs=live, peak_procs=peak,
                      procs_low_since=since)
    return S(jobs, running=[alloc])


def test_straggler_release_after_peak_and_debounce():
    assert started(P.plan(_straggler_state(4, 4, None), T0)) == []
    assert started(P.plan(_straggler_state(1, 4, T0 - 60), T0)) == []        # drop not yet debounced
    p = P.plan(_straggler_state(1, 4, T0 - 130), T0)                         # 3 x 2 = 6 cores back
    assert started(p) == ["next"]
    assert any("6 cores handed back" in n for n in p.notes)
    assert started(P.plan(_straggler_state(1, 4, T0 - 130, shrinks=False), T0)) == []
    assert started(P.plan(_straggler_state(1, 2, T0 - 900), T0)) == []      # peak 2 < declared 4: still ramping
    assert P.straggler_release(Allocation("m", "mac-cpu", cores=8, match_procs=4, live_procs=0, peak_procs=4,
                                          procs_low_since=0), {"shrinks": True, "cores_per_proc": 3}, 1e9) == (8, 4, 4)


# ---------------------------------------------------------------------------------------------------------------------
# Light, side, agent, host guard
# ---------------------------------------------------------------------------------------------------------------------
def test_cloud_watcher_runs_beside_timing_jobs():
    """206-colab (22 Dec): a 32 h watcher of a Colab machine would have held back every whole-Mac job."""
    w = dict(resource="local-light", wall_cap_h=32, mem_gb=0.5)
    held = [run_alloc("m", cores=10.0, cap_h=2)]
    m = J("m", status="running", wall_cap_h=2)
    t = J("t", timing_sensitive=True, wall_cap_h=1)
    assert started(P.plan(S([m, t, J("w", **w)], running=held), T0)) == []                      # an ordinary light job waits
    assert started(P.plan(S([m, t, J("w", beside_timing=True, **w)], running=held), T0)) == ["w"]
    live = [run_alloc("w", resource="local-light", cores=0.0, mem=0.5, cap_h=32, slots=1)]
    on = J("w", status="running", beside_timing=True, **w)
    l = [J(f"l{i}", resource="local-light", wall_cap_h=0.1) for i in range(2)]
    assert started(P.plan(S([on, t, *l], running=live), T0)) == ["t"]                          # the timing job starts, light ones wait
    assert started(P.plan(S([on, *l], running=live), T0)) == ["l0", "l1"]                       # no light slot held
    assert started(P.plan(S([J("w", status="running", **w), t], running=live), T0)) == []
    for bad in (dict(w, mem_gb=2), dict(w, resource="mac-cpu", cores=1)):                       # only small control jobs
        assert started(P.plan(S([m, t, J("w", beside_timing=True, **bad)], running=held), T0)) == []


def test_light_slots():
    jobs = [J(f"l{i}", resource="local-light", wall_cap_h=0.5) for i in range(3)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["l0", "l1"] and "light slots" in note_for(p, "l2")


def test_side_slots_and_gpu():
    jobs = [J("cpu", cores=8, wall_cap_h=1), J("npu", resource="mac-npu", wall_cap_h=1),
            J("gs", resource="mac-gpu-side", wall_cap_h=1), J("npu2", resource="mac-npu", wall_cap_h=1)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["cpu", "npu", "gs"] and "Neural Engine" in note_for(p, "npu2")
    p = P.plan(S([J("g", resource="mac-gpu", wall_cap_h=1), J("gs", resource="mac-gpu-side", wall_cap_h=1)]), T0)
    assert started(p) == ["g"] and "GPU slot" in note_for(p, "gs")
    p = P.plan(S(jobs, host=HostState(swapouts_rising=True)), T0)
    assert started(p) == ["cpu"] and "swap-outs" in note_for(p, "npu")


@pytest.mark.parametrize("host", [HostState(mem_pressure="warn"), HostState(mem_pressure="critical"),
                                  HostState(thermal="serious")])
def test_host_pressure_blocks_mac_starts_not_kaggle(host):
    jobs = [J("a", cores=1), J("l", resource="local-light"), J("k", resource="kaggle-cpu")]
    p = P.plan(S(jobs, host=host), T0)
    if host.mem_pressure == "warn":                  # a tiny control job passes a warn-level hold (2026-12-15)
        assert started(p) == ["l", "k"] and "no new Mac jobs" in note_for(p, "a")
        return
    assert started(p) == ["k"]
    assert "no new Mac jobs" in note_for(p, "a") and "no new Mac jobs" in note_for(p, "l")


def test_agent_code_jobs():
    jobs = [J("c1", kind="code", wall_cap_h=1), J("c2", kind="code", wall_cap_h=1), J("w", cores=9, wall_cap_h=1)]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["w"]
    assert note_for(p, "c1") == "c1: code job: run by hand until phase 2"
    p = P.plan(S(jobs, caps=Capacities(agent_slots=1)), T0)
    assert started(p) == ["c1", "w"]                 # its 1 core leaves 9 for w
    assert "agent (code job) slot" in note_for(p, "c2")
    p = P.plan(S([J("c1", kind="code", wall_cap_h=1), J("w", cores=10, mem_gb=1, wall_cap_h=1)],
                 caps=Capacities(agent_slots=1)), T0)
    assert started(p) == ["c1"] and "cores" in note_for(p, "w")   # the agent's core counts against the Mac


def test_modal_gating():
    job = dict(resource="modal-cpu", wall_cap_h=1)
    p = P.plan(S([J("m", **job, cost_cap_usd=2, approved_cost_usd=2)]), T0)
    assert started(p) == [] and "switched off" in note_for(p, "m")
    on = Capacities(modal_enabled=True, modal_slots=2)
    p = P.plan(S([J("m", **job, cost_cap_usd=3, approved_cost_usd=2)], caps=on), T0)
    assert started(p) == [] and "refused" in note_for(p, "m")
    p = P.plan(S([J("m", **job, cost_cap_usd=3)], caps=on), T0)
    assert started(p) == [] and "refused" in note_for(p, "m")
    p = P.plan(S([J("m", **job, cost_cap_usd=2, approved_cost_usd=2)], caps=on), T0)
    assert started(p) == ["m"]


# ---------------------------------------------------------------------------------------------------------------------
# Kaggle
# ---------------------------------------------------------------------------------------------------------------------
def test_kaggle_two_jobs_share_five_sessions():
    jobs = [J("ka", resource="kaggle-cpu", kaggle={"shards": 3}, wall_cap_h=6),
            J("kb", resource="kaggle-cpu", kaggle={"shards": 5}, wall_cap_h=6)]
    p = P.plan(S(jobs), T0)
    assert [(s.job_id, s.shards, s.alloc.slots) for s in p.starts] == [("ka", (0, 1, 2), 3), ("kb", (0, 1), 2)]
    assert "3 of 5 shards wait" in note_for(p, "kb")
    # later: ka finished, kb holds 2 sessions with shards 0-1 out: it gets the other three
    jobs = [J("ka", resource="kaggle-cpu", status="done", kaggle={"shards": 3}),
            J("kb", resource="kaggle-cpu", status="running", attempt_id="x", kaggle={"shards": 5},
              shards_state={"0": {"state": "running"}, "1": "done", "2": "pending"})]
    p = P.plan(S(jobs, running=[Allocation("kb", "kaggle-cpu", slots=1)]), T0)
    assert [(s.job_id, s.shards) for s in p.starts] == [("kb", (2, 3, 4))]
    # draining still hands out the rest of a started job, but starts nothing new
    p = P.plan(S(jobs + [J("kc", resource="kaggle-cpu")], running=[Allocation("kb", "kaggle-cpu", slots=1)],
                 draining=True), T0)
    assert [s.job_id for s in p.starts] == ["kb"]


def test_kaggle_job_between_shards_holds_no_session():
    # 21 Dec 2026: ka's pushed shards were all collected and the rest not handed out; it was counted as holding all 5
    jobs = [J("ka", resource="kaggle-cpu", status="running", attempt_id="x", kaggle={"shards": 13}, wall_cap_h=6,
              shards_state={str(i): {"state": "collected"} for i in range(6)}),
            J("kb", resource="kaggle-cpu", status="running", attempt_id="y", kaggle={"shards": 7}, wall_cap_h=6,
              shards_state={**{str(i): {"state": "collected"} for i in range(4)},
                            "4": {"state": "running"}, "5": {"state": "running"}})]
    held = [Allocation("ka", "kaggle-cpu", slots=0), Allocation("kb", "kaggle-cpu", slots=2)]
    p = P.plan(S(jobs + [J("kc", resource="kaggle-cpu", kaggle={"shards": 1})], running=held), T0)
    assert sum(len(s.shards) for s in p.starts) == 3


def test_kaggle_gpu_and_unknown_shard_state():
    jobs = [J("g1", resource="kaggle-gpu"), J("g2", resource="kaggle-gpu")]
    p = P.plan(S(jobs), T0)
    assert started(p) == ["g1"] and "Kaggle GPU session" in note_for(p, "g2")
    # running with no shards_state: never re-push
    jobs = [J("kb", resource="kaggle-cpu", status="running", attempt_id="x", kaggle={"shards": 5})]
    assert P.plan(S(jobs, running=[Allocation("kb", "kaggle-cpu", slots=2)]), T0).starts == ()
    assert P.pushed_shards([{"index": 3, "state": "done"}, "pending", "running"]) == {3, 2}
    assert P.pushed_shards({"shards": {"0": "pushing"}}) == {0}


# ---------------------------------------------------------------------------------------------------------------------
# Today's live queue, copied shape (14 Dec ~20:00 UTC)
# ---------------------------------------------------------------------------------------------------------------------
def _live_shape(main_exclusive=True):
    claim4 = "mac-cpu (4 cheap-search processes, nice 5)"
    hand = "none (hand_chain.py beside the main runner's job; sanctioned exception 2026-12-14)"
    jobs = [
        J("161-smoke", status="done", exclusive=True),
        J("161-main", status="running", exclusive=main_exclusive, cpu_claim=claim4, wall_cap_h=6.5,
          depends_on=["161-smoke"]),
        J("128-gen", status="running", exclusive=False, cpu_claim=hand, wall_cap_h=1.2),
        J("128-train", resource="mac-gpu", exclusive=True, depends_on=["128-gen"], wall_cap_h=1.5),
        J("144-eval", status="running", exclusive=False, cpu_claim=hand, wall_cap_h=1.5),
        J("134-select", exclusive=False, depends_on=["144-eval"], wall_cap_h=0.2),
        J("refactor-validation-writeup", resource="local-light", exclusive=False, wall_cap_h=0.1),
        J("158-L", status="running", resource="kaggle-cpu", approved=False, kaggle={"shards": 4}, wall_cap_h=9.5),
        J("162-g011-smoke", exclusive=True, cpu_claim="mac-cpu (1 match process, nice 5)", wall_cap_h=0.5),
        J("162-dz-probe", exclusive=True, cpu_claim="mac-cpu (one Spellbench game at a time)", wall_cap_h=0.5),
        J("k162-box", resource="local-light", approved=False, wall_cap_h=0.75),
        J("k162-a3", resource="kaggle-cpu", approved=True, kaggle={"shards": 5}, wall_cap_h=6),
    ]
    started_at = {"161-main": T0 - 3.5 * H, "128-gen": T0 - 0.5 * H, "144-eval": T0 - 0.2 * H}
    # the legacy runners' jobs have no attempt_id: foreign; none declares cores, so each holds the whole Mac
    foreign = [Allocation(job_id=j, resource="mac-cpu", foreign=True, started_at=t) for j, t in started_at.items()]
    foreign.append(Allocation(job_id="158-L", resource="kaggle-cpu", slots=4, foreign=True))
    return S(jobs, foreign=foreign)


def test_live_shape_nothing_else_mac_starts():
    st = _live_shape()
    p = P.plan(st, T0)
    assert started(p) == ["k162-a3"]                       # only Kaggle: one free session of five
    assert p.starts[0].shards == (0,)
    assert "4 of 5 shards wait" in note_for(p, "k162-a3")
    for jid in ("162-g011-smoke", "162-dz-probe"):
        assert "the whole Mac" in note_for(p, jid)
    assert "161-main (runs alone" in note_for(p, "refactor-validation-writeup")
    assert "waiting for 128-gen" in note_for(p, "128-train")
    assert "not approved" in note_for(p, "k162-box")
    # every pending job that didn't start has a note
    for j in st.jobs:
        if j.status == "pending" and j.id not in started(p):
            note_for(p, j.id)


def test_live_shape_light_starts_when_main_is_not_timing():
    p = P.plan(_live_shape(main_exclusive=False), T0)
    assert "refactor-validation-writeup" in started(p)
    assert "162-g011-smoke" not in started(p)


# ---------------------------------------------------------------------------------------------------------------------
# No starvation (property test, seeded)
# ---------------------------------------------------------------------------------------------------------------------
def _random_jobs(rng, n, deps=True):
    jobs = []
    for i in range(n):
        r = rng.random()
        wall = rng.choice([0.25, 0.5, 1, 2, 3, 4])
        if r < 0.1:
            f = dict(timing_sensitive=True)
        elif r < 0.25:
            f = dict(resource="local-light")
        elif r < 0.3:
            f = dict(resource="mac-npu")
        elif r < 0.4:
            f = dict(resource="kaggle-cpu", kaggle={"shards": rng.randint(1, 7)})
        elif r < 0.45:
            f = dict(resource="mac-gpu")
        else:
            f = dict(cores=rng.choice([1, 2, 4, 6, 8, 10]), mem_gb=rng.choice([1, 2, 4, 8]),
                     match_procs=rng.choice([0, 0, 1, 4]))
        if deps and i > 3 and rng.random() < 0.15:
            f["depends_on"] = [f"j{rng.randrange(i)}"]
        jobs.append(dict(id=f"j{i:02d}", wall_cap_h=wall, runtime_frac=rng.uniform(0.2, 1.0), **f))
    for j in jobs:
        if "depends_on" in j:
            j["depends_on"] = [f"j{int(d[1:]):02d}" for d in j["depends_on"]]
    return jobs


def _check_capacity(caps, live):
    mac = [a for a in live if a.resource in ("mac-cpu", "mac-gpu")]
    whole = [a for a in mac if a.exclusive]
    assert len(whole) <= 1 and (not whole or len(mac) == 1)
    cores = sum(a.cores for a in mac if not a.exclusive) + sum(a.cores for a in live if a.resource == "local-light")
    assert cores <= caps.mac_cores + 1e-9
    assert sum(a.mem_gb for a in mac if not a.exclusive) <= caps.mac_mem_gb + 1e-9
    assert sum(a.match_procs for a in mac if not a.exclusive) <= caps.match_procs
    assert sum(1 for a in live if a.resource == "local-light") <= caps.light_slots
    assert sum(1 for a in live if a.resource == "mac-npu") <= caps.npu_slots
    assert sum(a.slots for a in live if a.resource == "kaggle-cpu") <= caps.kaggle_cpu_sessions
    assert sum(1 for a in live if a.resource in ("mac-gpu", "mac-gpu-side")) <= 1


@pytest.mark.parametrize("trial,deps", [(t, d) for t in range(5) for d in (False, True)])
def test_no_starvation_random(trial, deps):
    """Seeded random queues (seed 21710 + trial) on a simulated clock. Always: capacities never exceeded, every job
    finishes. A job's first reservation is never pushed back by a job later in the queue: if it starts after that time,
    a job earlier in file order started in between (one that became ready later, or the head of another resource
    family whose booking overlaps, e.g. a timing job's claim on the light slots)."""
    rng = random.Random(21710 + trial)
    specs = _random_jobs(rng, 40, deps=deps)
    order = {s["id"]: i for i, s in enumerate(specs)}
    caps = Capacities()
    status = {s["id"]: "pending" for s in specs}
    shards_out: dict[str, set] = {s["id"]: set() for s in specs}
    live: list[tuple[float, Allocation, str]] = []      # (actual end, alloc, kind)
    first_res: dict[str, float] = {}
    start_t: dict[str, float] = {}
    now = T0
    for _ in range(2000):
        jobs = []
        for i, s in enumerate(specs):
            f = {k: v for k, v in s.items() if k != "runtime_frac"}
            st = status[s["id"]]
            f["status"] = st
            if st == "running":
                f["attempt_id"] = "x"
                if s.get("resource") == "kaggle-cpu":
                    f["shards_state"] = {str(k): "running" for k in shards_out[s["id"]]}
            jobs.append(J(order=i, **f))
        running = [a for _, a, _ in live]
        plan = P.plan(QueueState(jobs=tuple(jobs), capacities=caps, running=tuple(running), foreign=()), now)
        for r in plan.reservations:
            first_res.setdefault(r.job_id, (r.at, now))
        spec_by = {s["id"]: s for s in specs}
        for s in plan.starts:
            sp = spec_by[s.job_id]
            if sp.get("resource") == "kaggle-cpu":
                for k in s.shards:
                    assert k not in shards_out[s.job_id]
                    shards_out[s.job_id].add(k)
                    end = now + sp["wall_cap_h"] * H * sp["runtime_frac"]
                    live.append((end, Allocation(s.job_id, "kaggle-cpu", slots=1, started_at=now,
                                                 cap_end_at=now + sp["wall_cap_h"] * H), "shard"))
            else:
                assert status[s.job_id] == "pending"
                live.append((now + sp["wall_cap_h"] * H * sp["runtime_frac"], s.alloc, "job"))
            start_t.setdefault(s.job_id, now)
            status[s.job_id] = "running"
        _check_capacity(caps, [a for _, a, _ in live])
        # job starts honour the first reservation it got (conservative backfill: never pushed back)
        for jid, (at, made) in first_res.items():
            if jid in start_t and start_t[jid] > at + 1e-6:
                jumped = [k for k, t in start_t.items() if order[k] < order[jid] and made <= t <= start_t[jid]
                          and spec_by[k].get("resource") != "kaggle-cpu"]
                assert jumped, (jid, start_t[jid] - at)
        if not live:
            break
        # advance to the next finish
        live.sort(key=lambda x: x[0])
        now = live[0][0]
        done_now = [x for x in live if x[0] <= now]
        live = [x for x in live if x[0] > now]
        for _, a, kind in done_now:
            jid = a.job_id
            sp = spec_by[jid]
            if kind == "shard":
                nsh = sp["kaggle"]["shards"]
                if len(shards_out[jid]) == nsh and not any(b.job_id == jid for _, b, _ in live):
                    status[jid] = "done"
            else:
                status[jid] = "done"
    assert all(v == "done" for v in status.values()), {k: v for k, v in status.items() if v != "done"}

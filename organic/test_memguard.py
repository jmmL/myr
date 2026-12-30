"""Tests for the whole-Mac memory/disk guard (expq.hostmem), the planner's memory accounting for side jobs, and the
heavy-script guard (heavy_guard). 2026-12-15 kernel-panic post-mortem. No real processes are signalled."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy_guard as HG  # noqa: E402
from expq import hostmem as M  # noqa: E402
from expq import planner as P  # noqa: E402
from expq.interfaces import Allocation, Capacities, HostState, JobView, QueueState  # noqa: E402

T0 = 1_800_000_000.0
CFG = M.GuardConfig()
DISTILL = "/Users/x/Projects/mtg-rl/draft-zero/.venv/bin/python organic/train_distill.py --device mps"


def snap(t=T0, pressure="normal", swap=0.5, disk=100.0, frac=0.5, procs=(), ram=16.0, out=None):
    return M.Snapshot(t=t, ram_gb=ram, pressure=pressure, swap_used_gb=swap, disk_free_gb=disk, disk_free_frac=frac,
                      procs=tuple(procs), swapout_mb_s=out)


def proc(pid, gb, cmd=DISTILL, job=None):
    return M.Proc(pid=pid, ppid=1, pgid=pid, uid=501, footprint_gb=gb, command=cmd, registered=job is not None,
                  job_id=job)


# ---- probes -----------------------------------------------------------------------------------------------------------
def test_parse_swapusage():
    t = "vm.swapusage: total = 5120.00M  used = 4506.69M  free = 613.31M  (encrypted)"
    total, used = M.parse_swapusage(t)
    assert total == pytest.approx(5.0) and used == pytest.approx(4.401, abs=0.01)
    assert M.parse_swapusage("garbage") is None


def test_list_procs_marks_registered_and_filters_by_size_and_user():
    ps = ("  100     1   100   501 python organic/train_distill.py\n"
          "  200     1   200   501 python organic/playout_eval.py\n"
          "  201   200   200   501 python organic/playout_eval.py worker\n"
          "  300     1   300     0 /usr/sbin/root-thing\n"
          "  400     1   400   501 tiny\n")
    fp = {100: 11 * M.GB, 200: 2 * M.GB, 201: 1.5 * M.GB, 300: 9 * M.GB, 400: 0.1 * M.GB}
    rows = M.list_procs(1.0, {200: "128-match-a"}, uid=501, ps_text=ps, footprint_fn=fp.get)
    assert [r.pid for r in rows] == [100, 200, 201]
    assert not rows[0].registered and rows[1].job_id == "128-match-a" and rows[2].registered


def test_list_procs_registers_queue_job_descendants_outside_its_group():
    """2026-12-19: 208-train's trainer (pid 24893) under run_logged.sh/run_208.sh (job pid/pgid 24879) showed as
    UNQUEUED. A descendant that left the job's process group (setsid) must still count as the job's."""
    ps = ("24879     1 24879   501 bash organic/run_208.sh train\n"
          "24880 24879 24879   501 bash organic/expq/run_logged.sh\n"
          "24893 24880 24893   501 python organic/train_a4.py --run x\n"
          "24900 24893 24900   501 python organic/train_a4.py worker\n"
          "  100     1   100   501 python organic/train_distill.py\n")
    fp = {24879: 0, 24880: 0, 24893: 10 * M.GB, 24900: 2 * M.GB, 100: 3 * M.GB}
    rows = {r.pid: r for r in M.list_procs(1.0, {24879: "208-train"}, uid=501, ps_text=ps, footprint_fn=fp.get)}
    assert rows[24893].registered and rows[24893].job_id == "208-train"
    assert rows[24900].job_id == "208-train"
    assert not rows[100].registered
    assert M.job_of(M.parse_ps(ps), {}) == {}


def test_job_of_survives_ppid_cycles_and_missing_parents():
    rows = [(5, 6, 5, 501, "a"), (6, 5, 6, 501, "b"), (7, 999, 7, 501, "c")]
    assert M.job_of(rows, {42: "x"}) == {}


def test_cli_reads_running_local_jobs_from_queue(tmp_path):
    import json
    q = tmp_path / "QUEUE.json"
    q.write_text(json.dumps({"jobs": [
        {"id": "208-train", "status": "running", "pgid": 24879, "resource": "mac-cpu"},
        {"id": "k", "status": "running", "pgid": 7, "resource": "kaggle-cpu"},
        {"id": "m", "status": "running", "pgid": 8, "resource": "modal-cpu"},
        {"id": "p", "status": "pending", "pgid": None}]}))
    assert M.running_job_pgids(q) == {24879: "208-train"}
    assert M.running_job_pgids(tmp_path / "missing.json") == {}


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS footprint")
def test_footprint_of_self_is_readable():
    fp = M.footprint_bytes(os.getpid())
    assert fp is not None and fp > 10 * 1024 ** 2


# ---- assess ---------------------------------------------------------------------------------------------------------
def test_assess_levels():
    assert M.assess(snap(), CFG).level == "ok"
    assert M.assess(snap(pressure="warn"), CFG).level == "hold"
    assert M.assess(snap(swap=3.5), CFG).level == "ok"                   # stale swap at normal pressure (2026-12-15 19:31)
    assert M.assess(snap(swap=5.9), CFG).level == "ok"
    assert M.assess(snap(disk=19, frac=19 / 228), CFG).level == "hold"        # under the 20 GB line
    assert M.assess(snap(procs=[proc(1, 11.5)]), CFG).level == "hold"          # over the 11 GB budget
    assert M.assess(snap(pressure="critical"), CFG).level == "shed"
    assert M.assess(snap(swap=6.5), CFG).level == "shed"
    assert M.assess(snap(pressure="warn", swap=4.4), CFG).level == "shed"      # 09:25 today: 4.4 GB, warn
    assert M.assess(snap(disk=8), CFG).level == "shed"
    # the 03:11 panic: 10 GB unqueued distill + ~16 GB of queue jobs
    panic = [proc(4729, 10.2), proc(83106, 3.6, job="166-s1-p0"), proc(85685, 3.5, job="166-s1-p1"),
             proc(3043, 3.2, job="166-s1-p2")]
    v = M.assess(snap(procs=panic, swap=4.9, pressure="warn"), CFG)
    assert v.level == "shed" and any("heavy processes" in r for r in v.reasons)


def test_config_overrides_from_queue_defaults():
    cfg = M.GuardConfig.from_dict({"hold_disk_gb": 15, "bogus": 1})
    assert cfg.hold_disk_gb == 15 and M.assess(snap(disk=21, frac=0.2), cfg).level == "ok"


def test_disk_line_is_20_gb_and_scripts_read_the_queues_setting(tmp_path, monkeypatch):
    assert M.assess(snap(disk=25, frac=25 / 228), CFG).level == "ok"       # 333's restart: 25 GB free
    assert M.assess(snap(disk=19, frac=19 / 228), CFG).level == "hold"
    q = tmp_path / "experiments" / "QUEUE.json"
    q.parent.mkdir()
    monkeypatch.setattr(M, "__file__", str(tmp_path / "organic" / "expq" / "hostmem.py"))
    monkeypatch.setattr(M, "probe_disk", lambda _p: (25.0, 25 / 228))
    assert M.main(["--disk-check"]) == 0                                   # no queue file: the default, 20
    q.write_text('{"defaults": {"memguard": {"hold_disk_gb": 26}}}')
    assert M.GuardConfig.from_queue(q).hold_disk_gb == 26 and M.main(["--disk-check"]) == 1


# ---- decide -----------------------------------------------------------------------------------------------------------
def alive_all(_pid):
    return True


def test_shed_pauses_unregistered_first_then_terminates_then_kills():
    st = M.GuardState()
    s = snap(pressure="critical", procs=[proc(4729, 10.2), proc(83106, 3.6, job="166-p0")])
    v = M.assess(s, CFG)
    acts = M.decide(s, v, CFG, st, ["166-p0"], alive=alive_all)
    assert [(a.kind, a.pid) for a in acts] == [("stop", 4729)]
    st.paused[4729] = M.Paused(4729, DISTILL, 10.2, stopped_at=T0)
    st.last_action_t = T0
    # within the action interval: nothing new
    s2 = snap(t=T0 + 10, pressure="critical", procs=s.procs)
    assert M.decide(s2, v, CFG, st, ["166-p0"], alive=alive_all) == []
    # still shedding after term_after_s: SIGTERM the paused process
    s3 = snap(t=T0 + CFG.term_after_s, pressure="critical", procs=s.procs)
    assert [(a.kind, a.pid) for a in M.decide(s3, v, CFG, st, ["166-p0"], alive=alive_all)] == [("term", 4729)]
    st.paused[4729].term_at = T0 + CFG.term_after_s
    s4 = snap(t=T0 + CFG.term_after_s + CFG.kill_after_s, pressure="critical", procs=s.procs)
    assert [(a.kind, a.pid) for a in M.decide(s4, v, CFG, st, ["166-p0"], alive=alive_all)] == [("kill", 4729)]


def test_shed_kills_newest_queue_job_when_no_unregistered_process():
    st = M.GuardState()
    s = snap(swap=7, procs=[proc(10, 3.0, job="old"), proc(20, 3.0, job="new")])
    acts = M.decide(s, M.assess(s, CFG), CFG, st, ["new", "old"], alive=alive_all)
    assert [(a.kind, a.job_id) for a in acts] == [("kill_job", "new")]
    st.killed_runs.add(("new", None))
    st.last_action_t = None
    acts = M.decide(s, M.assess(s, CFG), CFG, st, ["new", "old"], alive=alive_all)
    assert [(a.kind, a.job_id) for a in acts] == [("kill_job", "old")]


def test_requeued_run_is_policed_again():
    """16 Dec: 181-profile was killed (run a1), requeued, and its new run (a2) grew to 41.8 GB untouched."""
    st = M.GuardState()
    s = snap(swap=7, procs=[proc(10, 9.0, job="181")])
    acts = M.decide(s, M.assess(s, CFG), CFG, st, ["181"], alive=alive_all, attempts={"181": "a1"})
    assert [(a.kind, a.job_id, a.attempt) for a in acts] == [("kill_job", "181", "a1")]
    st.killed_runs.add(("181", "a1"))
    st.last_action_t = None
    assert M.decide(s, M.assess(s, CFG), CFG, st, ["181"], alive=alive_all, attempts={"181": "a1"}) == []
    acts = M.decide(s, M.assess(s, CFG), CFG, st, ["181"], alive=alive_all, attempts={"181": "a2"})
    assert [(a.kind, a.job_id, a.attempt) for a in acts] == [("kill_job", "181", "a2")]


def test_cloud_watcher_is_killed_only_when_it_is_heavy_itself():
    """22 Dec: 206-colab, the newest job, would go first. That frees nothing and cuts off the machine it watches."""
    s = snap(swap=7, procs=[proc(10, 9.0, job="train")])
    kw = dict(alive=alive_all, watchers={"watch"})
    acts = M.decide(s, M.assess(s, CFG), CFG, M.GuardState(), ["watch", "train"], **kw)
    assert [(a.kind, a.job_id) for a in acts] == [("kill_job", "train")]
    assert M.decide(s, M.assess(s, CFG), CFG, M.GuardState(), ["watch"], **kw) == []
    grown = snap(swap=7, procs=[*s.procs, proc(20, 3.0, job="watch")])
    acts = M.decide(grown, M.assess(grown, CFG), CFG, M.GuardState(), ["watch", "train"], **kw)
    assert [(a.kind, a.job_id) for a in acts] == [("kill_job", "watch")]


def test_hold_takes_no_action_and_ok_resumes_after_a_while():
    st = M.GuardState()
    st.paused[7] = M.Paused(7, DISTILL, 5, stopped_at=T0)
    s = snap(swap=3.5)
    assert M.decide(s, M.assess(s, CFG), CFG, st, ["j"], alive=alive_all) == []
    ok = snap(t=T0 + 1)
    assert M.decide(ok, M.assess(ok, CFG), CFG, st, [], alive=alive_all) == []
    ok2 = snap(t=T0 + 1 + CFG.resume_after_s)
    assert [(a.kind, a.pid) for a in M.decide(ok2, M.assess(ok2, CFG), CFG, st, [], alive=alive_all)] == [("resume", 7)]


def test_never_touches_apps_small_or_protected_processes():
    apps = proc(1, 5.0, cmd="/Applications/Claude.app/Contents/MacOS/Claude")
    small = proc(2, 1.2)
    me = proc(3, 4.0, cmd="python3 organic/exp_queue.py run")
    other = proc(4, 4.0, cmd="/usr/local/bin/some-tool")
    prot = proc(5, 4.0)
    for p in (apps, small, me, other):
        assert not M.actionable(p, CFG)
    assert not M.actionable(prot, CFG, protect=[5])
    assert M.actionable(proc(6, 4.0), CFG)
    s = snap(pressure="critical", procs=[apps, me, other])
    assert M.decide(s, M.assess(s, CFG), CFG, M.GuardState(), [], alive=alive_all) == []


def test_memguard_step_signals_and_kills_job_and_logs(tmp_path):
    sent, killed, events, lines = [], [], [], []
    procs = [proc(4729, 10.2)]
    g = M.MemGuard(root=tmp_path, log_path=tmp_path / "memguard.jsonl", out=lines.append,
                   kill_job=lambda jid, why: killed.append((jid, why)), event=events.append,
                   swap_fn=lambda: (5.0, 4.6), pressure_fn=lambda: "warn", disk_fn=lambda _p: (21.0, 0.09),
                   procs_fn=lambda _min, _pg: procs, ram_gb=16.0, signal_fn=lambda pid, sig: sent.append((pid, sig)),
                   alive_fn=alive_all, clock=lambda: T0)
    done = g.step({}, ["183-S"])
    assert [(a.kind, a.pid) for a in done] == [("stop", 4729)] and sent == [(4729, signal.SIGSTOP)]
    assert g.hold_reason() and "swap used 4.6 GB" in g.hold_reason()
    assert any("PAUSED" in ln for ln in lines) and events and events[0]["action"] == "stop"
    assert (tmp_path / "memguard.jsonl").read_text().count("\n") == 1
    # once the unregistered process is gone, the newest queue job goes next
    procs.clear()
    g.clock = lambda: T0 + CFG.act_interval_s
    done = g.step({}, ["183-S"])
    assert [(a.kind, a.job_id) for a in done] == [("kill_job", "183-S")] and killed[0][0] == "183-S"


def test_memguard_disabled_does_nothing(tmp_path):
    g = M.MemGuard(root=tmp_path, cfg=M.GuardConfig(enabled=False), swap_fn=lambda: (5, 5), pressure_fn=lambda: "critical",
                   disk_fn=lambda _p: (1.0, 0.01), procs_fn=lambda *_: [proc(1, 12)], ram_gb=16,
                   signal_fn=lambda *_: pytest.fail("signalled"))
    assert g.step({}, ["x"]) == [] and g.hold_reason() is None


# ---- planner: side jobs hold memory; the guard blocks starts ----------------------------------------------------------
def J(id, order=0, **spec):
    spec.setdefault("approved", True)
    return JobView(id=id, order=order, spec=dict(spec, id=id), runtime={}, blocked=())


def started(plan):
    return [s.job_id for s in plan.starts]


def test_side_job_memory_counts_against_mac_mem():
    caps = Capacities(mac_cores=10, mac_mem_gb=11)
    side = Allocation(job_id="183-S", resource="mac-gpu-side", slots=1, mem_gb=11, started_at=T0)
    jobs = (J("cpu", resource="mac-cpu", cores=2, mem_gb=3),)
    plan = P.plan(QueueState(jobs=jobs, capacities=caps, running=(side,), foreign=()), T0)
    assert started(plan) == []
    alloc = P.resolve_allocation({"id": "s", "resource": "mac-gpu-side", "mem_gb": 6}, caps, T0)
    assert alloc.mem_gb == 6
    assert isinstance(P.resolve_allocation({"id": "s", "resource": "mac-npu", "mem_gb": 13}, caps, T0), str)


def test_guard_block_stops_new_mac_starts_but_not_kaggle():
    jobs = (J("cpu", order=0, resource="mac-cpu", cores=2, mem_gb=3),
            J("kg", order=1, resource="kaggle-cpu"))
    plan = P.plan(QueueState(jobs=jobs, capacities=Capacities(), running=(), foreign=(),
                             host=HostState(guard_block="memory guard (hold): x")),
                  T0)
    assert "cpu" not in started(plan)


def test_unregistered_process_as_foreign_allocation_takes_memory():
    caps = Capacities(mac_cores=10, mac_mem_gb=11)
    fa = Allocation(job_id="unqueued:4729", resource="mac-cpu", cores=1.0, mem_gb=10.2, started_at=T0, foreign=True)
    plan = P.plan(QueueState(jobs=(J("cpu", resource="mac-cpu", cores=2, mem_gb=3),), capacities=caps,
                             running=(), foreign=(fa,)), T0)
    assert started(plan) == []


# ---- heavy_guard ----------------------------------------------------------------------------------------------------
def test_refusal_only_for_heavy_unqueued_non_smoke():
    assert HG.refusal("train_distill.py", {}, False)
    assert HG.refusal("train_distill.py", {}, True) is None
    assert HG.refusal("train_distill.py", {"MTG_SMOKE": "1"}, False) is None
    assert HG.refusal("pytest", {}, False) is None


def test_queued_by_env_or_queue_wrapper_ancestor():
    assert HG.queued({"QUEUE_JOB_ID": "183-S"}, ancestors=[])
    assert HG.queued({}, ancestors=["bash organic/run_183.sh S", "bash -c ... queue-rc /x.rc att"])
    assert HG.queued({}, ancestors=["bash experiments/run_logged.sh 183 fit-S -- bash organic/run_183.sh S"])
    assert not HG.queued({}, ancestors=["/bin/zsh -c nice -n 19 python organic/train_distill.py", "claude"])


def test_mps_cap():
    env = HG.mps_cap(6.0, env={})
    hi = float(env["PYTORCH_MPS_HIGH_WATERMARK_RATIO"])
    assert 0.3 < hi < 0.8 and float(env["PYTORCH_MPS_LOW_WATERMARK_RATIO"]) < hi
    assert HG.mps_cap(6.0, env={"PYTORCH_MPS_HIGH_WATERMARK_RATIO": "0.5"}) == {}
    assert HG.mps_cap(0, env={}) == {}
    assert float(HG.mps_cap(100, env={})["PYTORCH_MPS_HIGH_WATERMARK_RATIO"]) == 1.0


def test_smoke_violation():
    assert HG.smoke_violation(1.0, 3, "normal", 0.5, 50) is None
    assert "smoke cap" in HG.smoke_violation(3.5, 3, "normal", 0.5, 50)
    assert HG.smoke_violation(1.0, 3, "critical", 0.5, 50)
    assert HG.smoke_violation(1.0, 3, "normal", 4.5, 50)
    assert HG.smoke_violation(1.0, 3, "normal", 0.5, 5)


def test_tiny_light_job_passes_warn_hold_only():
    """2026-12-15: a local-light job declaring <= 0.5 GB starts under a warn-level memory hold; a bigger one, or any
    job under a shed / critical pressure / swap hold, waits."""
    from expq import planner
    from expq.interfaces import Capacities, HostState, JobView, QueueState

    def plan_with(host, mem):
        spec = {"id": "j", "resource": "local-light", "approved": True, "mem_gb": mem, "command": ["true"]}
        jv = JobView(id="j", order=0, spec=spec, runtime={"status": "pending"})
        st = QueueState(jobs=(jv,), capacities=Capacities(), running=(), foreign=(), host=host)
        return [s.job_id for s in planner.plan(st, 0.0).starts]

    warn = HostState(mem_pressure="warn", guard_block="memory guard (hold): memory pressure warn")
    assert plan_with(warn, 0.3) == ["j"]
    assert plan_with(warn, 2.0) == []
    assert plan_with(HostState(mem_pressure="critical", guard_block="memory guard (shed): x"), 0.3) == []
    assert plan_with(HostState(mem_pressure="warn", guard_block="memory guard (hold): swap used 3.5 GB >= 3"), 0.3) == []


def test_planner_budget_skips_system_processes(tmp_path):
    """The Claude app's VM shares our user but isn't ours: the guard counts it, the planner doesn't reserve it."""
    from expq import hostmem
    g = hostmem.MemGuard(root=tmp_path, cfg=hostmem.GuardConfig())
    vm = hostmem.Proc(38835, 1, 38835, 501, 4.1,
                      "/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/com.apple.Virtualization.VirtualMachine.xpc/Contents/MacOS/com.apple.Virtualization.VirtualMachine")
    smoke = hostmem.Proc(4242, 1, 4242, 501, 3.0, "/Users/x/mtg-rl/draft-zero/.venv/bin/python organic/searchgen.py --out x")

    class S:
        unregistered = (vm, smoke)
    g.snapshot = S()
    assert [pid for pid, _, _ in g.unregistered_gb()] == [4242]


def test_guard_never_acts_on_system_or_app_processes():
    """2026-12-15: the Claude app's Virtualization VM (biggest unregistered process) must never be paused or killed,
    even when its command line would otherwise look like ours; the guard acts on our own python/Go only."""
    from expq import hostmem as H
    cfg = H.GuardConfig()
    vm_cmd = ("/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/"
              "com.apple.Virtualization.VirtualMachine.xpc/Contents/MacOS/com.apple.Virtualization.VirtualMachine")
    vm = H.Proc(38835, 1, 38835, 501, 4.1, vm_cmd)
    vm_py = H.Proc(38836, 1, 38836, 501, 4.1, vm_cmd + " python organic/x")      # worst case: 'ours' words inside
    app = H.Proc(900, 1, 900, 501, 3.0, "/Applications/Claude.app/Contents/MacOS/Claude")
    ours = H.Proc(4242, 1, 4242, 501, 3.0, "/Users/x/mtg-rl/draft-zero/.venv/bin/python organic/searchgen.py --out x")
    assert not H.actionable(vm, cfg) and not H.actionable(vm_py, cfg) and not H.actionable(app, cfg)
    assert H.actionable(ours, cfg)


# ---- swap-out rate (2026-12-15: hold on real pressure, not on sticky swap used) ---------------------------
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                     5426.
Swapins:                                     1180332.
Swapouts:                                    1563550.
"""


def test_parse_vm_stat_swapouts():
    assert M.parse_vm_stat_swapouts(VM_STAT) == 1563550 * 16384
    assert M.parse_vm_stat_swapouts("nonsense") is None


def test_assess_swapout_rate_holds():
    assert M.assess(snap(out=10), CFG).level == "ok"
    v = M.assess(snap(swap=3.5, out=80), CFG)
    assert v.level == "hold" and any("swapping out 80 MB/s" in r for r in v.reasons)


def test_memguard_swapout_rate_over_the_window(tmp_path):
    clock = [T0]
    total = [1e12]
    g = M.MemGuard(root=tmp_path, swap_fn=lambda: (5.0, 3.5), pressure_fn=lambda: "normal",
                   disk_fn=lambda _p: (60.0, 0.4), procs_fn=lambda *_: [], ram_gb=16.0,
                   swapouts_fn=lambda: total[0], clock=lambda: clock[0])
    s = g.sample({}, force=True)
    assert s.swapout_mb_s is None and g.hold_reason() is None             # stale 3.5 GB swap alone: no hold
    for _ in range(4):                                                     # 1 MB/s: idle swap
        clock[0] += 15; total[0] += 15e6
        s = g.sample({}, force=True)
    assert abs(s.swapout_mb_s - 1.0) < 1e-6 and g.hold_reason() is None
    for _ in range(4):                                                     # 100 MB/s for a minute: hold
        clock[0] += 15; total[0] += 1500e6
        s = g.sample({}, force=True)
    assert s.swapout_mb_s > 50 and "swapping out" in g.hold_reason()
    for _ in range(5):                                                     # quiet again: the window forgets it
        clock[0] += 15
        s = g.sample({}, force=True)
    assert s.swapout_mb_s == 0 and g.hold_reason() is None
    total[0] = 0                                                           # counter reset (reboot): no negative rate
    clock[0] += 15
    assert g.sample({}, force=True).swapout_mb_s is None


# ---- observed peaks (17 Dec: 191-confirm-mac, 181 and 201-s2 were all booked below what they used) ------------------
def test_planner_holds_job_booked_below_its_observed_peak():
    def plan_for(**kw):
        return P.plan(QueueState(jobs=(J("s2", resource="mac-cpu", cores=8, **kw),), capacities=Capacities(),
                                 running=(), foreign=()), T0)
    p = plan_for(mem_gb=7, observed_peak_gb=8.88, observed_peak_utc="2026-12-17T02:31:53Z")
    assert started(p) == []
    note = [n for n in p.notes if n.startswith("s2:")][0]
    assert "8.88 GB" in note and "mem_gb >= 10" in note
    assert started(plan_for(mem_gb=10, observed_peak_gb=8.88)) == ["s2"]
    assert started(plan_for(mem_gb=7)) == ["s2"]
    # timing jobs hold the whole Mac anyway
    assert started(plan_for(mem_gb=1, observed_peak_gb=8.88, timing_sensitive=True)) == ["s2"]


def test_log_peaks_sums_a_jobs_processes(tmp_path):
    import json
    log = tmp_path / "memguard.jsonl"
    recs = [{"utc": "a", "procs": [{"gb": 2.0, "job": "x"}, {"gb": 2.5, "job": "x"}, {"gb": 2.1, "job": None}]},
            {"utc": "b", "procs": [{"gb": 4.0, "job": "x"}, {"gb": 6.0, "job": "y"}]}, "not json"]
    log.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in recs) + "\n")
    assert M.log_peaks(log) == {"x": (4.5, "a"), "y": (6.0, "b")}
    assert M.log_peaks(tmp_path / "missing.jsonl") == {}


def test_needs_no_vm_waits_for_device_vm():
    def go(host, **extra):
        jobs = (J("big", resource="mac-cpu", cores=2, mem_gb=3, needs_no_vm=True, **extra),
                J("small", order=1, resource="mac-cpu", cores=2, mem_gb=3))
        return started(P.plan(QueueState(jobs=jobs, capacities=Capacities(), running=(), foreign=(), host=host), T0))
    assert go(HostState(vm_gb=4.16)) == ["small"]
    assert go(HostState(vm_gb=None)) == ["small"]          # not measured: fail closed
    assert set(go(HostState(vm_gb=0.0))) == {"big", "small"}
    assert set(go(HostState(vm_gb=0.8))) == {"big", "small"}
    assert "big" in go(HostState(vm_gb=4.16), no_vm_max_gb=5)


def test_memguard_vm_gb_sums_vm_processes():
    vm = "/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/com.apple.Virtualization.VirtualMachine.xpc/x"
    g = M.MemGuard(Path("."), cfg=M.GuardConfig())
    assert g.vm_gb() is None
    g.snapshot = M.Snapshot(t=0, ram_gb=16, pressure="normal", swap_used_gb=0, disk_free_gb=100, disk_free_frac=0.5,
                            procs=(M.Proc(1, 1, 1, 501, 4.16, vm), M.Proc(2, 1, 2, 501, 9.0, "python3 train_a4.py")))
    assert g.vm_gb() == 4.16


def test_shed_line_tighter_under_pressure_warn():
    cfg = M.GuardConfig(shed_mem_frac=0.91, shed_mem_frac_warn=0.85, mem_budget_gb=14.0)
    snap = lambda pr: M.Snapshot(t=0, ram_gb=16, pressure=pr, swap_used_gb=1.8, disk_free_gb=100, disk_free_frac=0.5,
                                 procs=(M.Proc(1, 1, 1, 501, 14.0, "python3 train_a4.py"),))
    assert M.assess(snap("normal"), cfg).level == "ok"          # a lone ~14 GB trainer under normal pressure
    assert M.assess(snap("warn"), cfg).level == "shed"          # the old 85% line under warn
    assert M.assess(snap("normal"), M.GuardConfig()).level == "shed"   # defaults unchanged


# ---- Battlesphere's server: idle it only holds memory, with a game on it keeps the Mac busy ------------------------
def _sphere(root, port=8081, name="playaline", data=None):
    data = data or root / "play" / "data-aline"
    return (f"{root}/play/bin/{name} -root {root} -aline a10-po=net.pt,label=a10 = a9 + a search -addr 127.0.0.1:{port} "
            f"-dir {data} -decks {root}/play/decks-aline -tables 0")


def _table(root, age_s, now, folder="data-aline"):
    f = root / "play" / folder / "g1" / "1.events"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("x")
    os.utime(f, (now - age_s, now - age_s))


def test_battlesphere_server_is_recognised_exactly(tmp_path):
    (tmp_path / "play" / "data-aline").mkdir(parents=True)
    state = lambda cmd: M.battlesphere_state(cmd, tmp_path, T0)
    assert state(_sphere(tmp_path)) == "idle"                      # no game yet
    assert state(_sphere(tmp_path, name="playaline-next")) == "idle"
    for other in (_sphere(tmp_path, port=8091), _sphere(tmp_path, name="playaline-test"),
                  _sphere(tmp_path / "elsewhere"), "python3 train.py " + _sphere(tmp_path), DISTILL):
        assert state(other) is None, other
    _table(tmp_path, 30, T0)
    assert state(_sphere(tmp_path)) == "live"
    _table(tmp_path, M.BATTLESPHERE_IDLE_S + 1, T0)
    assert state(_sphere(tmp_path)) == "idle"
    _table(tmp_path, 30, T0, folder="other")                       # switch-arena.sh appends a second -dir
    assert state(_sphere(tmp_path) + f" -dir {tmp_path}/play/other") == "live"
    assert state(_sphere(tmp_path, data=tmp_path / "gone")) == "unknown"
    assert state(_sphere(tmp_path, data=Path("play/data-aline"))) == "unknown"


# ---- shedding with a game live: queue jobs go before Battlesphere's server ---------------------------------------------
def _decide(spare, jobs, procs, st=None, t=T0):
    s = snap(t=t, pressure="critical", procs=procs)
    return M.decide(s, M.assess(s, CFG), CFG, st or M.GuardState(), jobs, alive=alive_all, spare=spare)


def test_live_game_goes_after_other_processes_and_queue_jobs():
    server = proc(7, 2.4, "/r/mtg-rl/play/bin/playaline -addr 127.0.0.1:8081")
    stray, job = proc(8, 2.0), proc(9, 9.0, job="train")
    kinds = lambda acts: [(a.kind, a.pid, a.job_id) for a in acts]
    assert kinds(_decide({7}, ["train"], [job, server, stray])) == [("stop", 8, None)]   # other strays still first
    assert kinds(_decide({7}, ["train"], [job, server])) == [("kill_job", None, "train")]
    assert kinds(_decide({7}, [], [server])) == [("stop", 7, None)]                      # nothing else left
    assert kinds(_decide((), ["train"], [job, server])) == [("stop", 7, None)]           # no game: as before
    # once paused it escalates on the usual clocks
    st = M.GuardState()
    st.paused[7] = M.Paused(7, server.command, 2.4, stopped_at=T0)
    assert kinds(_decide({7}, [], [server], st, T0 + CFG.term_after_s)) == [("term", 7, None)]


def _state(pid):
    return subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1]


def _paused(pid):
    """Whether our child stops: SIGSTOP is only sent when kill returns, and a busy machine takes a moment over it."""
    end = time.time() + 10
    while time.time() < end:
        if _state(pid) == "T":
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("age_s,spare,first", [(30, True, "kill_job"), (30, False, "stop"), (3600, True, "stop")])
def test_guard_with_stand_in_programs(tmp_path, age_s, spare, first):
    """A sleeping stand-in under the server's command line, a real ps and real signals; only the sizes are made up."""
    now = time.time()
    (tmp_path / "play" / "data-aline").mkdir(parents=True)
    _table(tmp_path, age_s, now)
    argv = [f"{tmp_path}/play/bin/playaline", "-c", "import time; time.sleep(60)", "-addr", "127.0.0.1:8081",
            "-dir", f"{tmp_path}/play/data-aline"]
    server = subprocess.Popen(argv, executable=sys.executable)
    job = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        sizes = {server.pid: 2.4, job.pid: 9.0}

        def procs(min_gb, pgids):
            return M.list_procs(min_gb, pgids, footprint_fn=lambda pid: int(sizes.get(pid, 0) * M.GB))

        def kill_job(jid, why):     # as the scheduler's: only a request, carried out a tick or two later
            pass

        clock = [now]
        g = M.MemGuard(root=tmp_path, out=lambda _l: None, kill_job=kill_job, cfg=M.GuardConfig(spare_live_game=spare),
                       swap_fn=lambda: (1.0, 0.1), pressure_fn=lambda: "critical", swapouts_fn=lambda: None,
                       disk_fn=lambda _p: (100.0, 0.5), procs_fn=procs, ram_gb=16.0, clock=lambda: clock[0])
        done = g.step({job.pid: "train"}, ["train"])
        assert [a.kind for a in done] == [first]
        if first == "stop":
            assert done[0].pid == server.pid and _paused(server.pid) and job.poll() is None
            return
        clock[0] += CFG.act_interval_s
        assert g.step({job.pid: "train"}, ["train"]) == [] and _state(server.pid) != "T"   # still dying: wait
        job.kill()
        job.wait()
        clock[0] += CFG.act_interval_s
        done = g.step({}, [])
        assert [(a.kind, a.pid) for a in done] == [("stop", server.pid)] and _paused(server.pid)
    finally:
        for p in (server, job):
            p.kill()
            p.wait()


@pytest.mark.parametrize("fails", [True, False])
def test_live_game_is_not_spared_for_a_job_that_cannot_be_stopped(tmp_path, fails):
    """The kill raises (a full disk): the server is paused at once, as before. The job never exits: paused after
    game_wait_s."""
    now = time.time()
    (tmp_path / "play" / "data-aline").mkdir(parents=True)
    _table(tmp_path, 30, now)
    server = M.Proc(7, 1, 7, 501, 2.4, f"{tmp_path}/play/bin/playaline -addr 127.0.0.1:8081 "
                                       f"-dir {tmp_path}/play/data-aline")
    sent, clock = [], [now]

    def kill_job(jid, why):
        if fails:
            raise OSError("no space left on device")

    g = M.MemGuard(root=tmp_path, out=lambda _l: None, kill_job=kill_job, swap_fn=lambda: (1.0, 0.1),
                   pressure_fn=lambda: "critical", swapouts_fn=lambda: None, disk_fn=lambda _p: (100.0, 0.5),
                   procs_fn=lambda *_: [server], ram_gb=16.0, signal_fn=lambda pid, sig: sent.append((pid, sig)),
                   alive_fn=alive_all, clock=lambda: clock[0])
    paused_after = None
    for tick in range(5):
        clock[0] = now + 30 * tick
        g.step({}, ["train"])
        if sent and paused_after is None:
            paused_after = 30 * tick
    assert sent[0] == (7, signal.SIGSTOP) and paused_after == (0 if fails else CFG.game_wait_s)


def test_live_game_never_costs_a_cloud_watcher():
    server = proc(7, 2.4, "/r/mtg-rl/play/bin/playaline -addr 127.0.0.1:8081")
    train, heavy_watcher = proc(9, 9.0, job="train"), proc(10, 1.2, job="colab")
    for watcher in ([], [heavy_watcher]):                  # small (not measured) or heavy itself
        st = M.GuardState()
        def act(t, running, procs):
            s = snap(t=t, pressure="critical", procs=procs)
            return [(a.kind, a.pid, a.job_id) for a in M.decide(s, M.assess(s, CFG), CFG, st, running,
                    alive=alive_all, watchers={"colab"}, spare={7})]
        assert act(T0, ["colab", "train"], [train, server] + watcher) == [("kill_job", None, "train")]
        st2_time = T0 + CFG.game_wait_s
        assert act(st2_time, ["colab"], [server] + watcher) == [("stop", 7, None)]


@pytest.mark.parametrize("later", [dict(procs_extra=1.0), dict(swap=1.5), dict(pressure="critical")])
def test_live_game_is_paused_at_once_if_memory_gets_worse(later):
    server = proc(7, 2.4, "/r/mtg-rl/play/bin/playaline -addr 127.0.0.1:8081")
    st = M.GuardState()

    def act(t, job_gb=12.0, pressure="warn", swap=0.5):
        s = snap(t=t, pressure=pressure, swap=swap, procs=[proc(9, job_gb, job="train"), server])
        cfg = M.GuardConfig(shed_mem_frac=0.8)
        return [(a.kind, a.pid, a.job_id) for a in M.decide(s, M.assess(s, cfg), cfg, st, ["train"], alive=alive_all,
                                                            spare={7})]
    assert act(T0) == [("kill_job", None, "train")]
    st.killed_runs.add(("train", None))
    st.job_killed_t = st.last_action_t = T0
    assert act(T0 + 15) == []                               # same memory: wait for the job to exit
    worse = dict(later)
    extra = worse.pop("procs_extra", 0.0)
    assert act(T0 + 15, job_gb=12.0 + extra, **worse) == [("stop", 7, None)]     # ahead of the 30 s spacing too


def test_worse_is_judged_from_the_lowest_point_and_survives_a_hold():
    server = proc(7, 2.4, "/r/mtg-rl/play/bin/playaline -addr 127.0.0.1:8081")
    st, cfg = M.GuardState(), M.GuardConfig(shed_mem_frac=0.8)

    def act(t, pressure="warn", swap=2.0, job_gb=12.0, procs=None):
        procs = [proc(9, job_gb, job="train"), server] if procs is None else procs
        s = snap(t=t, pressure=pressure, swap=swap, procs=procs)
        done = M.decide(s, M.assess(s, cfg), cfg, st, ["train"], alive=alive_all, spare={7})
        if done and done[0].kind == "kill_job":
            st.killed_runs.add(("train", None))
            st.job_killed_t = st.last_action_t = t
        return [(a.kind, a.pid) for a in done]
    assert act(T0, swap=4.5) == [("kill_job", None)]        # warn + swap over 4: shed
    assert act(T0 + 15, "normal", 2.0) == []                # dips out of shed ...
    assert act(T0 + 30, "warn", 4.2) == [("stop", 7)]       # ... and comes back worse than that
    st = M.GuardState()
    assert act(T0, swap=None) == [("kill_job", None)]
    assert act(T0 + 15, swap=5.0) == []                     # an unreadable swap is not a rise


def test_marks_from_an_old_episode_do_not_cost_the_game():
    """A job stopped hours ago, memory held since: the next shed still stops the next job first."""
    server = proc(7, 2.4, "/r/mtg-rl/play/bin/playaline -addr 127.0.0.1:8081")
    st = M.GuardState(low_marks=(0, 0.5, 8.0), job_killed_t=T0 - 7200)
    s = snap(pressure="critical", swap=2.0, procs=[proc(9, 12.0, job="B"), server])
    done = M.decide(s, M.assess(s, CFG), CFG, st, ["B"], alive=alive_all, spare={7})
    assert [(a.kind, a.job_id) for a in done] == [("kill_job", "B")] and st.low_marks == M.memory_marks(s)

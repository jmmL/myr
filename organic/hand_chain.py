"""Run a short chain of queued jobs beside the main runner's job (sanctioned exception, coordinator mandate
2026-12-14, to fill idle Mac cores; COORDINATION.md §3).

Uses exp_queue.py's own execute_job (status, run_logged, LOCKS row, watchdog, gate). The only difference: each job
runs with exclusive=false and cpu_claim "none", so it does not wait for the running job's CPU lock. Those spec edits
are written to QUEUE.json under the queue lock first (store.edit_job), then the job is reloaded and claimed: the
claim compares the job with the file, so an edit made only in memory would make it refuse to start (exp 171).
Its attempt id is tagged legacy-, so the packing scheduler treats the running job as foreign and the chain's
remaining ids as reserved while this process lives. Jobs run in the order given; the chain stops at the first job
that does not end done (or whose gate fails, or that could not be claimed).

  python3 organic/hand_chain.py 128-gen 128-train 128-check
  python3 organic/hand_chain.py --queue /tmp/q/QUEUE.json --locks-file ... --audit-lock ... --root ... ID ...
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402
from expq.store import edit_job  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--queue", type=Path, default=q.DEFAULT_QUEUE)
    ap.add_argument("--locks-file", type=Path, default=q.DEFAULT_LOCKS)
    ap.add_argument("--audit-lock", type=Path, default=q.DEFAULT_AUDIT_LOCK)
    ap.add_argument("--root", type=Path, default=q.ROOT)
    ap.add_argument("--poll-s", type=float, default=15.0)
    a = ap.parse_args(argv)
    for p, what in ((a.queue, "queue"), (a.locks_file, "locks"), (a.audit_lock, "audit lock"), (a.root, "root")):
        q.guard_test_path(p, what)
    for jid in a.ids:
        data = q.load_queue(a.queue)
        by = {j["id"]: j for j in data["jobs"]}
        job = by[jid]
        if job.get("status") != "pending" or not q.deps_satisfied(job, by):
            print(f"[hand] {jid}: status {job.get('status')}, deps ok {q.deps_satisfied(job, by)}: stop", flush=True)
            return 1
        # beside the main runner's job: must not block it (sanctioned exception 2026-12-14); written under the lock
        edit_job(a.queue, jid, {"exclusive": False, "acquire_lock": True, "cpu_claim": "none"})
        data = q.load_queue(a.queue)
        job = {j["id"]: j for j in data["jobs"]}[jid]
        did_run, _ = q.execute_job(job, data, queue_path=a.queue, locks_path=a.locks_file, audit_lock=a.audit_lock,
                                   poll_s=a.poll_s, root=a.root)
        after = {j["id"]: j for j in q.load_queue(a.queue)["jobs"]}[jid]
        gr = after.get("gate_result") or {}
        print(f"[hand] {jid}: {'ran' if did_run else 'NOT started (claim refused)'}, {after.get('status')} "
              f"gate {gr.get('passed', '-')}", flush=True)
        if not did_run or after.get("status") != "done" or gr.get("passed") is False:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

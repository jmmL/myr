"""Add jobs from a spec file to the experiment queue, skipping any whose id is already there (safe to rerun).

  python3 organic/queue_add.py experiments/queue_specs/134_144.json

Appends under the queue's file lock (exp_queue.save_job's lock), in the spec's order, after the jobs already queued.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_queue as q  # noqa: E402


def main():
    spec = json.loads(Path(sys.argv[1]).read_text())
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else q.ROOT / "experiments" / "QUEUE.json"
    added: list = []

    def change(data):
        have = {j["id"] for j in data["jobs"]}
        new = [j for j in spec["jobs"] if j["id"] not in have]
        data["jobs"] += new
        added.extend(j["id"] for j in new)

    q.mutate_queue(path, change)  # reload under the lock, append, atomic replace
    print(f"queue_add: added {added or 'nothing'} to {path}", flush=True)


if __name__ == "__main__":
    main()

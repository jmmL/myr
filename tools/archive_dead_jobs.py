#!/usr/bin/env python3
"""Move the dead queue rows listed below to QUEUE.archive.json (30 Dec 2026).

    python3 tools/archive_dead_jobs.py PROJECT_FOLDER [--apply]

Only a row that is still failed or skipped, and that no other live job depends on, is moved. Without --apply it
only says what it would do. Bring one back: python3 organic/exp_queue.py archive --restore ID
"""
import sys
from pathlib import Path

IDS = """
284-c1-build 355-crown-pack 355-crown-box 355-crown-verify 355-crown-fdn-0 355-crown-fdn-250
355-crown-fdn-500 355-crown-fdn-750 355-crown-mh3-0 355-crown-mh3-250 355-crown-mh3-500 355-crown-mh3-750
355-crown-read-1000 355-crown-fdn-1000 355-crown-fdn-1250 355-crown-fdn-1500 355-crown-fdn-1750
355-crown-mh3-1000 355-crown-mh3-1250 355-crown-mh3-1500 355-crown-mh3-1750 355-crown-read-2000
357-instinct-half-fdn-1000 357-instinct-half-fdn-1250 357-instinct-half-fdn-1500 357-instinct-half-fdn-1750
357-instinct-half-mh3-1000 357-instinct-half-mh3-1250 357-instinct-half-mh3-1500 357-instinct-half-mh3-1750
357-instinct-half-read-2000 367-mad-read 355m-e3-lib 355m-e3-verify 378-cpu-box 355m-fdn50p-leg16
355m-fdn50q-leg17 355m-fdn50q-leg18 355m-fdn50q-match 355m-fdn50q-match-look 355-speed-29dec-3 355-m4-probe1
355-m4-ab1 355-m4-fused 355-m4-fused-learn 355-m4-slowwin 355-m4-train1632
""".split()


def main(argv):
    root = Path(argv[0]).resolve()
    sys.path.insert(0, str(root / "organic"))
    from expq.store import archived_jobs, load_queue, mutate_queue, save_archive

    queue = root / "experiments" / "QUEUE.json"
    apply = "--apply" in argv

    def change(data):
        jobs = data["jobs"]
        dead = {j["id"] for j in jobs if j["id"] in IDS and j.get("status") in ("failed", "skipped")}
        while True:
            needed = {d for j in jobs if j["id"] not in dead for d in j.get("depends_on") or []}
            if not dead & needed:
                break
            dead -= needed
        print(f"{'moving' if apply else 'would move'} {len(dead)} of {len(IDS)} listed rows; left: "
              f"{' '.join(sorted(set(IDS) - dead)) or 'none'}")
        if apply and dead:
            old = {j["id"]: j for j in archived_jobs(queue)}
            old.update((j["id"], j) for j in jobs if j["id"] in dead)
            save_archive(queue, list(old.values()))
            data["jobs"] = [j for j in jobs if j["id"] not in dead]

    if apply:
        mutate_queue(queue, change)
    else:
        change(load_queue(queue))


if __name__ == "__main__":
    main(sys.argv[1:])

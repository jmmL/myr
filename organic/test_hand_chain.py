"""hand_chain.py after the exp 171 split: spec edits go under the lock first, so the claim matches and jobs run."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hand_chain  # noqa: E402
from expq import store  # noqa: E402
from expq.testing import QueueEnv  # noqa: E402


def test_hand_chain_runs_jobs_in_order_with_legacy_attempts(tmp_path):
    jobs = [{"id": "h1", "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu", "exclusive": True,
             "command": ["true"], "wall_cap_h": 0.01},
            {"id": "h2", "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu", "exclusive": True,
             "command": ["true"], "wall_cap_h": 0.01, "depends_on": ["h1"]},
            {"id": "h3", "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu",
             "command": ["false"], "wall_cap_h": 0.01},
            {"id": "h4", "exp_id": "x", "approved": True, "status": "pending", "resource": "mac-cpu",
             "command": ["true"], "wall_cap_h": 0.01}]
    # an external CPU lock: with exclusive=false / cpu_claim none the chain still runs beside it
    ext = ["other", "x", "ACTIVE", "e", "-", "2026-12-14T00:00:00Z", "2026-12-14T00:00:00Z", "organic/runs/other",
           "mac-cpu (whole Mac)", "n"]
    env = QueueEnv.create(tmp_path, jobs=jobs, locks_rows=[ext])
    args = ["--queue", str(env.queue), "--locks-file", str(env.locks), "--audit-lock", str(env.audit_lock),
            "--root", str(env.root), "--poll-s", "0.05"]
    assert hand_chain.main([*args, "h1", "h2", "h3", "h4"]) == 1     # stops at h3's failure
    j = {x["id"]: x for x in env.jobs()}
    assert (j["h1"]["status"], j["h2"]["status"], j["h3"]["status"], j["h4"]["status"]) == \
        ("done", "done", "failed", "pending")
    assert j["h1"]["exclusive"] is False and j["h1"]["cpu_claim"] == "none"
    assert j["h1"]["attempt_id"].startswith(store.LEGACY_ATTEMPT_PREFIX)
    assert "exclusive" not in j["h4"]                                # untouched after the stop

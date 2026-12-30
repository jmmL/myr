"""Exp 209 analysis on synthetic anatomy logs: planted gains by kind and confidence are recovered, fork sums agree
with the planted total, and the fitted skip rule drops the work that carries no gain."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look_209 as T  # noqa: E402


def make_anat(root, pairs=10000, seed=1):
    """Look-ahead games: priority decisions at low confidence gain (a forks' win_a - win_b of +1 w.p. 0.6, -1 w.p.
    0.2), everything else is luck only (+-1 equally) or the same move."""
    rng = np.random.default_rng(seed)
    d = root / "anat" / "shards" / "full"
    d.mkdir(parents=True)
    (root / "anat" / "logs").mkdir(parents=True)
    planted = 0.0
    for sh in range(2):
        a, b = sh * pairs // 2, (sh + 1) * pairs // 2
        stem = f"s22090_{a:06d}_{b:06d}"
        lines = []
        for g in range(2 * (b - a)):
            for step in range(20):
                kind = int(rng.choice([1, 2, 3, 4, 6], p=[0.6, 0.1, 0.1, 0.1, 0.1]))
                ptop = float(rng.choice([0.4, 0.8, 0.995]))
                gainy = kind == 1 and ptop < 0.5
                same = rng.random() < (0.5 if gainy else 0.8)
                r = {"game": 1000 + g, "dkind": kind, "sub": 3 if kind == 6 else 0, "turn": int(rng.integers(1, 15)),
                     "nopt": int(rng.integers(2, 12)), "p_top": ptop, "tv": 0.1, "over": not same,
                     "evals": int(rng.integers(4, 40)), "look_us": 100, "same": bool(same)}
                if not same:
                    if gainy:
                        x = rng.choice([1.0, -1.0, 0.0], p=[0.6, 0.2, 0.2])
                        planted += 0.4
                    else:
                        x = rng.choice([1.0, -1.0, 0.0], p=[0.1, 0.1, 0.8])
                    r["win_a"], r["win_b"] = (1.0, 0.0) if x > 0 else ((0.0, 1.0) if x < 0 else (0.5, 0.5))
                lines.append(json.dumps(r))
        (root / "anat" / "logs" / f"{stem}.jsonl").write_text("\n".join(lines) + "\n")
        np.save(d / f"{stem}.npy", np.full(b - a, 0.55))
        (d / f"{stem}.json").write_text(json.dumps({"cpu_s": 1, "look_s": 1, "look_dec": 1, "look_evals": 1}))
    return planted / (2 * pairs)


def test_analyse(tmp_path):
    want = make_anat(tmp_path)

    class A:
        out = str(tmp_path)
        fork_p = 1.0
        budget = 0.3
        se_mult = 1.0

    T.mode_analyse(A)
    res = json.loads((tmp_path / "anatomy.json").read_text())
    tot = res["fork_total_pts"]
    assert abs(tot - 100 * want) < res["fork_total_ci95"] + 0.5, (tot, 100 * want)
    kinds = res["tables"]["kind"]
    assert kinds["priority"]["gain_pts"] > 4 * kinds["priority"]["ci95"] / 1.96
    for k in ("attackers", "blockers", "target", "choose"):
        assert abs(kinds[k]["gain_pts"]) < kinds[k]["ci95"] + 0.5
    cell = res["tables"]["kind_x_ptop"]
    assert cell["priority | [0, 0.5)"]["gain_pts"] > 10
    rule = json.loads((tmp_path / "rule.json").read_text())
    assert rule["rule"].get("priority", 2) >= 0.5  # the gaining cell keeps looking
    assert rule["saved_eval_share"] > 0.5
    assert rule["pred_lost_pts"] + rule["pred_lost_ci95"] / 1.96 <= 0.3 + 1e-3
    md = (tmp_path / "anatomy.md").read_text()
    assert "By decision kind" in md and "priority" in md


def test_rule_kinds_match_go():
    # look209.go LookKinds[1:8]
    assert T.RULE_KINDS == ["priority", "attackers", "blockers", "target", "modes", "choose", "trig-order"]

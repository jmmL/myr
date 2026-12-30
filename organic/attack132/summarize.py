"""Recount the open-board split, position interventions and matched endings."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "basilisk130"))
from recount import basilisk_play, rows

RUNS = Path(__file__).resolve().parents[1] / "runs"
RUN = RUNS / "132-a5-open-attacks"


def by_board(positions, probabilities):
    out = {}
    for label, has_enemy in [("empty", False), ("tapped", True)]:
        p = [value for row, value in zip(positions, probabilities, strict=True)
             if bool(row["enemy_creatures"]) == has_enemy]
        out[label] = dict(menus=len(p), mean=float(np.mean(p)), favourite=sum(x > .5 for x in p))
    return out


def ending_stats(holds):
    ends = defaultdict(dict)
    for row in rows(RUN / "endings.jsonl"):
        pair = ends[row["case"], row["rep"]]
        assert row["forced_attack"] not in pair
        pair[row["forced_attack"]] = row["score"]
        assert row["deal"] == holds[row["case"]]["deal"]
    assert set(ends) == {(case, rep) for case in range(len(holds)) for rep in range(4)}
    games = defaultdict(list)
    contrast = Counter()
    for (case, _), pair in ends.items():
        d = pair[True] - pair[False]
        contrast[d] += 1
        games[holds[case]["deal"]].append(d)
    stats = np.array([(sum(x), len(x)) for x in games.values()])
    pick = np.random.default_rng(23200).integers(len(stats), size=(5000, len(stats)))
    totals = stats[pick].sum(1)
    improvements = sum(n for delta, n in contrast.items() if delta > 0)
    regressions = sum(n for delta, n in contrast.items() if delta < 0)
    return dict(pairs=len(ends), games=len(games), improve_same_worse=[improvements, contrast[0], regressions],
                attack_score=sum(x[True] for x in ends.values()) / len(ends),
                hold_score=sum(x[False] for x in ends.values()) / len(ends),
                delta=sum(k*v for k, v in contrast.items())/len(ends),
                interval_95=np.quantile(totals[:, 0]/totals[:, 1], [.025, .975]).tolist())


def edits(group):
    out = {}
    for label in sorted({k for row in group for k in row["edits"]}):
        eligible = [row for row in group if label in row["edits"]]
        original = [row["a5"]["attack"] for row in eligible]
        edited = [row["edits"][label]["attack"] for row in eligible]
        delta = [row["edits"][label]["margin"] - row["a5"]["margin"] for row in eligible]
        out[label] = dict(menus=len(eligible), new_favourite=sum(p > .5 for p in edited),
                          median_probability_before=float(np.median(original)),
                          median_probability_after=float(np.median(edited)),
                          median_log_odds_change=float(np.median(delta)))
    return out


def main():
    a5 = json.loads((RUN / "positions.json").read_text())
    holds = [row for row in a5 if row["a5"]["attack"] < .5]
    attacks = [row for row in a5 if row["a5"]["attack"] > .5]
    b3 = [row for row in basilisk_play(RUNS / "130-basilisk-behavior/basilisk.jsonl")
          if row["family"] == "unblocked-attack"]
    assert len(a5) == len(holds) + len(attacks) == 50 and len(b3) == 54
    assert all(x["enemy"] for x in holds)
    print(json.dumps({
        "a5": by_board([dict(enemy_creatures=len(x["enemy"])) for x in a5],
                       [x["a5"]["attack"] for x in a5]),
        "Basilisk 3": by_board(b3, [x["p"] for x in b3]),
        "actual-holds": sum(not row["played_attack"] for row in a5),
        "sampled-holds-when-attack-favourite": sum(not row["played_attack"] for row in attacks),
        "a4-also-holds": sum(row["a4"]["attack"] < .5 for row in holds),
        "hold-edits": edits(holds), "attack-edits": edits(attacks),
        "paired-endings": ending_stats(holds),
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

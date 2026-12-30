"""Exp 340's measurement: reads the lines of TestProbe340 (organic/patches/340-budget-probe.patch), where the bot searched the
same positions with more imagined games.  python organic/read_340.py FILE.jsonl [...]  (several files are one sample)

  x1     today's search            cap4, cap16   its limits 4 and 16 times as high, every rule for stopping unchanged
  all4, all16   every stage 4 and 16 times as long: worlds before each test, before the first drop, and both limits
Gain: where a longer search picks another move, a referee played both moves in new deals that no search saw. It imagines the
rest of the game as the search does, so it measures the luck taken out of the search, not whether its picture of the game is
right: only a match can say that. In points of win chance, per 100 searched moves. Ranges resample whole games.
"""
import json
import sys
from collections import Counter

import numpy as np

ARMS = ("cap4", "cap16", "all4", "all16")


def main():
    r = [json.loads(ln) for f in sys.argv[1:] for ln in open(f) if ln.endswith("\n")]
    r = [x for x in r if x["turn"] > 1]   # the match has opening rules, the measurement none
    names = np.array([x["game"] for x in r])
    ids, at = np.unique(names, return_inverse=True)
    boot = np.random.default_rng(0).integers(len(ids), size=(4000, len(ids)))

    def per(v):
        return np.bincount(at, np.asarray(v, float), len(ids))

    def rng(num, den, k=1.0):
        a, b = per(num), per(den)
        lo, hi = np.quantile(a[boot].sum(1) / b[boot].sum(1), (0.025, 0.975))
        return f"{k * a.sum() / b.sum():.2f} ({k * lo:.2f} to {k * hi:.2f})"
    one = np.ones(len(r))
    ms = {a: np.array([x[a][0] for x in r]) for a in ("x1", *ARMS)}
    print(f"{len(r)} positions, {len(ids)} games; today {ms['x1'].mean():.0f} ms a move, longest {ms['x1'].max() / 1000:.1f} s")
    why = Counter(x["x1"][3] for x in r)
    for w, n in why.most_common():
        k = np.array([x["x1"][3] == w for x in r])
        print(f"  today's search ends by '{w}': {n / len(r):.1%} of moves, {ms['x1'][k].sum() / ms['x1'].sum():.1%} of the time")
    first = np.array([x["x1"][1] == 8 for x in r])
    print(f"  after the first 8 games an option: {first.mean():.1%} of moves, {ms['x1'][first].sum() / ms['x1'].sum():.1%} of the time")
    for a in ARMS:
        new = [x[a][2] != x["x1"][2] for x in r]
        d, dp = np.zeros(len(r)), np.zeros(len(r))
        for i, x in enumerate(r):
            if new[i]:
                p, q = x["q"][x[a][2]], x["q"][x["x1"][2]]
                d[i], dp[i] = p[0] - q[0], p[0] + p[2] - q[0] - q[2]
        s = np.array(new) & first
        print(f"{a:6}time {rng(ms[a], ms['x1'])}x, longest {ms[a].max() / 1000:.0f} s; {np.mean(new):.1%} of moves change; "
              f"gain {rng(d, one, 1e4)} points per 100 moves ({1e4 * dp.mean():.2f} with the network's odds counted); "
              f"{d[s].sum() / d.sum() if d.sum() else 0:.0%} of it where today stops after 8")


if __name__ == "__main__":
    main()

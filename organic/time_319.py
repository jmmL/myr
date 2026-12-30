"""Exp 319's timing: reads the lines of TestProbe319 (organic/patches/319-time-probe.patch), where every rule searched the same
positions with the same imagined deals.  python organic/time_319.py FILE.jsonl [...]  (several files are one sample)

  today  rounds of 8 worlds, no option dropped (the crowned setting)     r310   the same, beaten options dropped from 16 worlds
  quick  rounds of 4, beaten options dropped from 8 (the first version)     new  the same, with 3 standard errors to stop after 4
Times: all time together, whole games resampled for the 95% range, and the typical position (geometric mean). Cost of a
changed move: by the choice score of today's full search, which leans towards its own choices, so it overstates.
"""
import json
import sys

import numpy as np

ARMS = ("r310", "quick", "new")


def main():
    r = [json.loads(ln) for f in sys.argv[1:] for ln in open(f) if ln.endswith("\n")]
    names = np.array([x["game"] for x in r])
    ms = {a: np.array([x[a][0] for x in r]) for a in ("today", *ARMS)}
    games = [np.nonzero(names == g)[0] for g in sorted(set(names))]
    per = {a: np.array([m[i].sum() for i in games]) for a, m in ms.items()}
    rng = np.random.default_rng(0)
    boot = rng.integers(len(games), size=(4000, len(games)))

    def ratio(a, b):
        lo, hi = np.quantile(per[a][boot].sum(1) / per[b][boot].sum(1), (0.025, 0.975))
        return f"{per[a].sum() / per[b].sum():.3f} ({lo:.3f} to {hi:.3f}), typical {np.exp(np.log(ms[a] / ms[b]).mean()):.3f}"
    print(f"{len(r)} positions, {len(games)} games; today {ms['today'].mean():.0f} ms a move, longest {ms['today'].max():.0f}")
    for a in ARMS:
        cost = [100 * (x["q"][x["today"][2]] - x["q"][x[a][2]]) for x in r if x[a][2] != x["today"][2]]
        print(f"{a:6} time over today {ratio(a, 'today')}; over r310 {ratio(a, 'r310')}; longest {ms[a].max():.0f} ms; "
              f"{len(cost)} moves changed ({100 * len(cost) / len(r):.2f}%), {sum(cost) / len(r):.4f} points a move, worst {max(cost, default=0):.2f}")


if __name__ == "__main__":
    main()

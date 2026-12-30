"""How much a whole training leg gains from the faster gae() and land-drop count (exps 325 and 333).

A leg with train_a4.py --time-loops runs half of its updates with the row-by-row loops from before, in blocks of five updates, in the
order new, old, old, new. A block's first update isn't counted: most of its games were played while the update before it learned.
The numbers are the same either way, so the leg trains as it would have. Then:

  python organic/loops_325.py RUN/log.jsonl        # seconds an update, old and new, with a 95% range for the difference
"""
import json
import sys

import numpy as np

END_NATURAL, PLAY_LAND = 1, 1   # env.END_NATURAL, rollout.AK_PLAY_LAND (test_variety_setup.py checks them)


BLOCK = 5
T95 = (0, 12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20)   # Student's t by rounds - 1; the last one also for more rounds, a little wide


def is_old(update):
    return update // BLOCK % 4 in (1, 2)


def old_see(lands, rows, act):
    """LandDrops.see(), row by row as before exp 325, for rows in the packed form of --rounds."""
    opt, turn, end = rows["opt_i"], np.rint(rows["glo_f"][:, 0] * 20).astype(int), 0
    for j in range(len(act)):
        at, end = end, end + int(rows["nopt"][j])
        kinds = opt[at:end, 0]
        if (kinds == PLAY_LAND).any():
            k = (int(rows["game"][j]), int(rows["seat"][j]), int(turn[j]))
            t = lands.turns.setdefault(k, [1, 0])
            if kinds[act[j]] == PLAY_LAND:
                t[1] = 1


def old_gae(a, results, lam):
    """train_a4.gae as it was before exp 333, for the timing only."""
    v = a["value"].astype(np.float64)
    key = a["game"].astype(np.int64) * 2 + a["seat"].astype(np.int64)
    order = np.argsort(key, kind="stable")
    n = len(v)
    adv = np.zeros(n)
    ks, vs = key[order], v[order]
    run = 0.0
    for j in range(n - 1, -1, -1):
        g, s = divmod(int(ks[j]), 2)
        if j == n - 1 or ks[j + 1] != ks[j]:
            w, code, _ = results[g]
            R = 0.0 if (code != END_NATURAL or w < 0) else (1.0 if w == s else -1.0)
            run = R - vs[j]
        else:
            run = vs[j + 1] - vs[j] + lam * run
        adv[order[j]] = run
    return adv.astype(np.float32), (adv + v).astype(np.float32)


def read(rows):
    """Rounds of four blocks (new, old, old, new), so that a drift over the run falls on both. The first round compiles and warms up. Seconds are
    per 1,000 rows times the mean rows, since updates differ in size."""
    rows = [r for r in rows if "loops" in r and r["update"] >= 4 * BLOCK and r["update"] % BLOCK]
    if not rows:
        return {}
    size = float(np.mean([r["rows"] for r in rows]))
    seconds = lambda rs: float(np.mean([r["loops"]["update_s"] / r["rows"] for r in rs])) * size   # noqa: E731
    out, diff, blocks = {}, [], {}
    for r in rows:
        blocks.setdefault(r["update"] // BLOCK, []).append(r)
    for b in sorted({k // 4 for k in blocks}):
        four = [blocks.get(4 * b + k, []) for k in range(4)]
        if all(len(x) == BLOCK - 1 for x in four):
            t = [seconds(x) for x in four]
            diff.append((t[1] + t[2] - t[0] - t[3]) / 2)
    for name, old in (("old", True), ("new", False)):
        x = [r for r in rows if r["loops"]["old"] == old]
        if x:
            out[name] = {"updates": len(x), "update_s": round(seconds(x), 3), "gae_s": round(float(np.mean([r["loops"]["gae_s"] for r in x])), 3)}
    if len(diff) > 1:
        half = T95[min(len(diff) - 1, len(T95) - 1)] * float(np.std(diff, ddof=1)) / len(diff) ** 0.5
        out["saved_s"], out["rounds"] = [round(float(np.mean(diff)), 3), round(half, 3)], len(diff)
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(json.dumps(read([json.loads(x) for x in open(sys.argv[1]) if x.startswith('{"update"')]), indent=1))

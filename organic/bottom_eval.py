"""Exp 117 Stage A raw screen: does BottomNet put back a better card than a5 after a London mulligan?

Model 0 sits at the deal's learner seat and is forced to take one mulligan and keep (Deal.Open = OpenRedraw; the
engine forces only the learner seat). Model 1 (a5) plays its own opening freely. Every seat-swapped deal is played
twice: with BottomNet choosing model 0's bottom card, then without it (a5's raw choice). DealRng makes both plays share
the opponent's hand, shuffles and random streams, so a deal where both bottom the same card repeats exactly and only
the bottom choice differs. Paired-difference score (open_eval.py's convention): 0.5 + mean over pairs of the
per-deal score change. Also reported: model 0's win rate after the forced mulligan with and without BottomNet.

(Fixed 2026-12-13: the first version played only the BottomNet leg against an unforced a5, which measures a mulligan
to 6 against a kept 7, not one bottoming choice against the other.)

  ORGANIC_LIB=organic/liborganic-117.dylib python organic/bottom_eval.py \
      --bottom organic/runs/117-mulligan-and-bottoming/bottom_fit/bottom_p12.json \
      --pairs 5000 --seed 21173 --out organic/runs/117-mulligan-and-bottoming/eval --tag bottom-p12
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A5 = ROOT / "organic/runs/080-a5/L/final.orgw"


def split_decks(split, pool_tsv=POOL_TSV):
    import deck_lists
    deck_lists.check_pool(pool_tsv)
    rows = [ln.split("\t") for ln in Path(pool_tsv).read_text().splitlines()[1:]]
    return [Path(pool_tsv).parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def paired_ci(pair_scores):
    n = len(pair_scores)
    m = float(pair_scores.mean())
    se = float(pair_scores.std(ddof=1) / math.sqrt(n)) if n > 1 else 0.0
    return m, 1.96 * se


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bottom", required=True)
    ap.add_argument("--net", default=str(A5))
    ap.add_argument("--split", default="eval")
    ap.add_argument("--pool", default=str(POOL_TSV))
    ap.add_argument("--pairs", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=21173)
    ap.add_argument("--games", type=int, default=256)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="bottom")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.split, a.pool)
    rng = np.random.default_rng(a.seed)
    deals = []
    for k in range(a.pairs):
        da, db = int(rng.integers(len(decks))), int(rng.integers(len(decks)))
        sd = int(rng.integers(1, 2**62))
        deals.append((da, db, sd, 0, 2))
        deals.append((da, db, sd, 1, 2))

    t0 = time.monotonic()
    sB, stB = play(decks, deals, a, a.bottom)
    sA, stA = play(decks, deals, a, "")
    n = len(deals)
    tB = np.array([sB[d] for d in range(n)])
    tA = np.array([sA[d] for d in range(n)])
    diff = (tB - tA).reshape(-1, 2).mean(1)
    m, ci = paired_ci(diff)
    pairB = tB.reshape(-1, 2).mean(1)
    res = {"tag": a.tag, "pairs": a.pairs, "seed": a.seed,
           "paired_diff_score": round(0.5 + m, 4), "paired_diff_ci95": round(ci, 4),
           "redraw_win_bottomnet": round(float(tB.mean()), 4), "redraw_win_a5": round(float(tA.mean()), 4),
           "deals_changed": int((tB != tA).sum()), "deals": n,
           "changed_better_worse": [int((tB > tA).sum()), int((tB < tA).sum())],
           "bottomnet_pairs_sweep_split_loss": [int((pairB == 1).sum()), int(((pairB > 0) & (pairB < 1)).sum()),
                                                int((pairB == 0).sum())],
           "bottom_dec": stB.get("BottomDec", 0), "bottom_dec_without": stA.get("BottomDec", 0),
           "natural_share": round((stB["Natural"] + stA["Natural"]) / max(stB["Games"] + stA["Games"], 1), 5),
           "wall_s": round(time.monotonic() - t0, 1)}
    (out / f"{a.tag}.json").write_text(json.dumps(res, indent=1))
    np.savez(out / f"{a.tag}_deals.npz", with_bottomnet=tB, without=tA)
    print(json.dumps(res), flush=True)


def play(decks, deals, a, bottom):
    """Play deals; returns {deal: learner-seat score}, stats."""
    extra = {"search": True, "go_net": [str(a.net), str(a.net)], "deal_rng": True}
    if bottom:
        extra["bottom_net"] = [str(bottom)]
    env = Env(decks, batch=min(a.games, len(deals)), opp=OPP_SELF, deals=deals, extra=extra)
    env.bind_search()
    obs = env.search_reset()
    score = {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            score[d] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    missing = [d for d in range(len(deals)) if d not in score]
    if missing:
        raise RuntimeError(f"{len(missing)} deals reported no end (first {missing[:5]})")
    return score, st


if __name__ == "__main__":
    main()

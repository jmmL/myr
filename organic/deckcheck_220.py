"""Exp 220: find deck-pool decks whose games the engine refuses to build, and drop them from the pool.

  ORGANIC_LIB=organic/liborganic-217.dylib ORGANIC_SET=fdnblb python organic/deckcheck_220.py \
      draft-zero/data/gorge-blb/pool.tsv [--cross 20000] [--apply]

A matchup is refused when the two decks together hold a card combination the game build guards against (cardset's
layer / room-name / ability-cost guards), or a card it will not play. Training redraws such a deal silently; a fixed
match deal is skipped and the match then fails ("deals reported no end"). Every deck is first dealt against itself;
those refused alone are listed. Then --cross random pairs of the remaining decks measure how often two good decks
still clash. Deals are only set up (Env reset), never played: a slot that holds no deal after reset was refused.
With --apply the self-refused decks are removed from pool.tsv (old file kept as pool.tsv.pre220) and the result goes
to <pool dir>/deckcheck.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import OPP_SELF, Env  # noqa: E402

CHUNK = 128  # 512 peaked at 10 GB (matchup tables + buffers)


def refused(decks, deals) -> list[int]:
    """Indexes of deals whose matchup was refused, set up CHUNK at a time."""
    bad = []
    for lo in range(0, len(deals), CHUNK):
        part = deals[lo: lo + CHUNK]
        env = Env(decks, batch=len(part), opp=OPP_SELF, deals=part, mulligans=2)
        obs = env.reset()
        held = set(int(d) for d in obs["deal"][obs["active"] > 0])
        held |= set(int(d) for d in obs["end_deal"][obs["end_game"] >= 0])
        bad += [lo + i for i in range(len(part)) if i not in held]
        env.close()
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pool")
    ap.add_argument("--cross", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=22005)
    ap.add_argument("--apply", action="store_true")
    o = ap.parse_args()
    pool = Path(o.pool)
    lines = pool.read_text().splitlines()
    rows = [ln.split("\t") for ln in lines[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows]
    self_bad = refused(decks, [(i, i, 1 + i, 0) for i in range(len(decks))])
    bad_names = {rows[i][0] for i in self_bad}
    cards = Counter()
    for i in self_bad:
        for c in json.loads(decks[i].read_text())["cards"]:
            cards[c["name"]] += 1
    good = [i for i in range(len(decks)) if i not in set(self_bad)]
    rng = np.random.default_rng(o.seed)
    pairs = [(int(good[a]), int(good[b]), int(rng.integers(1, 2**62)), 0)
             for a, b in rng.integers(0, len(good), size=(o.cross, 2))] if o.cross and good else []
    cross_bad = refused(decks, pairs) if pairs else []
    res = {"pool": str(pool), "decks": len(decks), "refused_alone": len(self_bad),
           "refused_alone_split": dict(Counter(rows[i][1] for i in self_bad)),
           "cards_in_refused_decks": cards.most_common(15), "cross_pairs": len(pairs), "cross_refused": len(cross_bad),
           "cross_examples": [[rows[pairs[k][0]][0], rows[pairs[k][1]][0]] for k in cross_bad[:10]],
           "applied": False}
    if o.apply and self_bad:
        shutil.copy(pool, str(pool) + ".pre220")
        pool.write_text("\n".join([lines[0]] + [ln for ln in lines[1:] if ln.split("\t")[0] not in bad_names]) + "\n")
        res["applied"] = True
    (pool.parent / "deckcheck.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


if __name__ == "__main__":
    main()

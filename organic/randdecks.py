"""Exp 056 test B: FDN decks built without any corpus statistics.

  python organic/randdecks.py --out organic/runs/056-guesser/randdecks [--per-pair 50] [--seed 1]

Each deck: one of FDN's 10 two-colour pairs; 23 spells drawn uniformly at random (at most 3 copies each) from the
pool's non-land, non-token cards whose colours (dirac's belief colours: colours, pips, mana made) lie inside the pair,
colourless included; 17 basic lands split as evenly as the two colours allow. No ratings, no deck lists, no win rates.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, sample_decks  # noqa: E402

COLS = "WUBRG"
BASIC = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-pair", type=int, default=50)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    env = Env(sample_decks(2), batch=1)
    names = env.spec["names"]
    cf = env.cards()["card_f"]
    col = env.pool_colours(len(names))[1:]
    env.close()
    land, token = cf[:, 0] > 0, cf[:, 13] > 0
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pairs = [(i, j) for i in range(5) for j in range(i + 1, 5)]
    n = 0
    for i, j in pairs:
        mask = (1 << i) | (1 << j)
        ok = np.nonzero(~land & ~token & ((col & ~mask) == 0))[0]
        for k in range(a.per_pair):
            counts = {}
            while sum(counts.values()) < 23:
                c = int(rng.choice(ok))
                if counts.get(c, 0) < 3:
                    counts[c] = counts.get(c, 0) + 1
            first = int(rng.integers(2))
            ni = 9 if first == 0 else 8
            cards = [{"name": names[c], "count": v} for c, v in sorted(counts.items())]
            cards += [{"name": BASIC[COLS[i]], "count": ni}, {"name": BASIC[COLS[j]], "count": 17 - ni}]
            d = {"name": f"rand_{COLS[i]}{COLS[j]}_{k:03d}", "format": "limited",
                 "notes": "exp 056 test B: random FDN deck (organic/randdecks.py), no corpus statistics", "cards": cards}
            (out / f"{d['name']}.json").write_text(json.dumps(d, indent=1))
            n += 1
    print(f"{n} decks in {out}; spells per pair: " +
          ", ".join(f"{COLS[i]}{COLS[j]} {int(((col & ~((1 << i) | (1 << j))) == 0)[~land & ~token].sum())}" for i, j in pairs))


if __name__ == "__main__":
    main()

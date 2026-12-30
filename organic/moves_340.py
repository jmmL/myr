"""Exp 340's cheaper test: the engine settings for organic/patches/340-changed-moves.patch.

  python3 organic/moves_340.py cfg --set fdn|mh3 --out cfg.json     # run from an unpacked match package or the repository

The settings are the match's own (match_sets.config of the plan, today's limits): one bot on both seats, held-out decks."""
import argparse
import json
from pathlib import Path

import match_sets as ms
import search_248 as s248

ap = argparse.ArgumentParser()
ap.add_argument("do", choices=("cfg",))
ap.add_argument("--set", choices=("fdn", "mh3"), required=True)
ap.add_argument("--plan", type=Path, default=ms.ROOT / "organic/matches/340-c1-limits-16x.json")
ap.add_argument("--out", type=Path, required=True)
a = ap.parse_args()
p = {**ms.load(a.plan), "budget": 0}   # the engine test raises the limits itself
ex = ms.config(p, a.set, a.out.resolve().parent)
# one game at a time, one imagined game at a time: only model 1 plays here
c = {"batch": 2, "tokens": 96, "options": 128, "seed": 1, "mulligans": 2, "opp": 0, "max_decisions": 4000, "workers": 1,
     "cards_dir": str(ms.ROOT / "gorge-organic/.cards"), "set": "fdnblbmh3", "plctr": True, "cards_compat": "fdn,fdnblb", **ex,
     "playout_rows": 1, "opp_playout_turns": ex["playout_turns"], "opp_playout_depth": ex["playout_depth"],
     "decks": [str(d) for d in ms.eval_decks(a.set, p["sets"][a.set]["decks"])]}
c.pop("panic_stop_frac", None)
a.out.write_text(json.dumps(c))
print(a.set, len(c["decks"]), "decks", a.out)

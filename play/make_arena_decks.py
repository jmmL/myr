#!/usr/bin/env python3
"""Build the a-line arena's lobby decks (play/decks-aline/): half trophy decks, no 0-win decks.

Arena only (since 2026-12-07): training and the bot's deck guesses are unchanged.

A deck's run record is rebuilt from the 17lands FDN Premier Draft game log: its draft's logged wins (a trophy is
7 wins; a run otherwise ends at 3 losses). Starting from the 128 dirac bench decks
(gorge-organic/dirac/testdata/bench/fdn):
  - decks whose draft logged 0 wins are dropped;
  - the bench's trophy decks are renamed Trophy_<name>;
  - more trophy decks are drawn (seeded) from the DraftZero pool (draft-zero/data/gorge/decks), only drafts with one
    build so the trophy belongs to that deck, until trophies equal the rest. They are named Trophy_<pool name>.

MH3 (format toggle, 21 Dec 2026): since 25 Dec 128 decks (MH3_all_*.json) from held-out drafts of players of every level, so
that rares and mythics come up about as often as in real drafts; they are drawn elsewhere, and --mh3 FOLDER puts them here.
Changing the lobby's decks changes what a saved game's seed deals: play/test_battlesphere.py says what else to do.

Then `ROUNDS=12 play/battlesphere.sh decks`, and take out the decks it names: the engine must be able to play and finish every game.

Usage: python3 play/make_arena_decks.py   (re-running rebuilds the folder the same way; then --mh3 again)
       python3 play/make_arena_decks.py --mh3 FOLDER   (replaces only the MH3 decks)
"""
import collections
import csv
import gzip
import json
import random
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "gorge-organic/dirac/testdata/bench/fdn"
POOL = ROOT / "draft-zero/data/gorge/decks"
GAMES = ROOT / "draft-zero/data/17lands/game_data_public.FDN.PremierDraft.csv.gz"
OUT = ROOT / "play/decks-aline"
SEED = 20261207


def deck_key(path):
    m = re.search(r"deck ([0-9a-f]+):(\d+)", json.loads(path.read_text()).get("notes", ""))
    return (m.group(1), int(m.group(2))) if m else None


def trophy_copy(src, out):
    """Copies a deck as Trophy_<file>, its shown name Trophy_<name> too (the lobby lists the name field)."""
    d = json.loads(src.read_text())
    d["name"] = "Trophy_" + d.get("name", src.stem)
    (out / ("Trophy_" + src.name)).write_text(json.dumps(d, indent=2) + "\n")


def main():
    bench = {p: deck_key(p) for p in sorted(BENCH.glob("*.json"))}
    pool = {p: deck_key(p) for p in sorted(POOL.glob("*.json"))}
    builds = collections.defaultdict(set)
    for k in pool.values():
        if k:
            builds[k[0]].add(k[1])

    wins, losses = collections.Counter(), collections.Counter()
    csv.field_size_limit(10**7)
    with gzip.open(GAMES, "rt") as f:
        r = csv.reader(f)
        h = next(r)
        i_d, i_w = h.index("draft_id"), h.index("won")
        for row in r:
            if row[i_w] == "True":
                wins[row[i_d]] += 1
            else:
                losses[row[i_d]] += 1

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    trophies, rest, dropped = [], [], []
    for p, k in bench.items():
        w = wins[k[0]]
        if w == 0:
            dropped.append(p.stem)
        elif w >= 7:
            trophies.append(p)
            trophy_copy(p, OUT)
        else:
            rest.append(p)
            shutil.copy(p, OUT / p.name)

    used = {k[0] for k in bench.values()}
    cands = [p for p, k in pool.items()
             if k and k[0] not in used and wins[k[0]] >= 7 and len(builds[k[0]]) == 1]
    extra = random.Random(SEED).sample(cands, len(rest) - len(trophies))
    for p in extra:
        trophy_copy(p, OUT)

    print(f"bench: {len(trophies)} trophy, {len(rest)} other, {len(dropped)} dropped (0 wins: {', '.join(dropped)})")
    print(f"added {len(extra)} trophy decks from {len(cands):,} single-build trophy drafts in the pool")
    print(f"{OUT}: {len(trophies) + len(extra)} Trophy_ decks + {len(rest)} others")


def add_mh3(src):
    decks = sorted(src.glob("MH3_*.json"))
    if not decks:
        sys.exit(f"no MH3_*.json in {src}")
    for p in OUT.glob("MH3_*.json"):
        p.unlink()
    for p in decks:
        shutil.copy(p, OUT / p.name)
    print(f"{OUT}: {len(decks)} MH3 decks from {src}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--mh3"] and len(sys.argv) == 3:
        add_mh3(Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        main()
    else:
        sys.exit(__doc__)

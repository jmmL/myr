#!/usr/bin/env python3
"""Battlesphere's MH3 decks, a plain random sample of real ones: the lobby's, and the list its bot imagines opponents from.

    make_mh3_decks.py --lists FOLDER --data DATA [--lobby 200] [--imagined 6000] [--min-wr 0.58]

FOLDER holds organic/deck_lists.py's mh3.tsv.gz (17Lands Premier Draft, CC BY 4.0). Both are drawn from decks of players who win MIN_WR of
their games or more (17Lands' win-rate bucket of the player, not of the deck), each deck as likely as any other, one a draft, the colours
in their real shares: nothing is picked for its cards or strength. The lobby's come from the held-out half, which no network has trained on, the
imagined ones from the training half, so the bot never has a lobby deck in its list. The imagined list has no
deck with Disruptor Flute (39 of 147,085 training decks, 27 Dec 2026): all its cards share one table, which the engine refuses with it.
Writes play/decks-aline/MH3_*.json (the ones there go to webapp/decks-before/mh3) and DATA/draft-zero/data/gorge-mh3-58/.
Then: DECKS in webapp/js/app.js, LOBBY in test_battlesphere.py, `belief` in battlesphere.json. Standard library only.
"""
import argparse
import collections
import csv
import gzip
import json
import random
import shutil
from pathlib import Path

PLAY = Path(__file__).resolve().parent
OFF_LIST = ("Disruptor Flute",)
POOL = "draft-zero/data/gorge-mh3-58"


def sample(rows, split, min_wr, n, seed, without=()):
    """n decks of a half, one a draft."""
    rows = [r for r in rows if r["split"] == split and float(r["wr"] or 0) >= min_wr]
    rows = sorted((r for r in rows if not any(f" {c}|" in f"{r['cards']}|" for c in without)), key=lambda r: r["deck"])
    random.Random(seed).shuffle(rows)
    one = list({r["draft"]: r for r in reversed(rows)}.values())  # a draft's first in the shuffled order
    if n > len(one):
        raise SystemExit(f"only {len(one)} drafts in {split}")
    one.sort(key=lambda r: r["main_colors"])  # stays shuffled within the colours: every k-th deck has each pair of them in its real share
    k = len(one) / n
    start = random.Random(seed).random() * k
    return sorted((one[int(start + i * k)] for i in range(n)), key=lambda r: r["deck"]), one


def write(path, r):
    cards = [c.split(" ", 1) for c in r["cards"].split("|")]
    path.write_text(json.dumps({"name": r["deck"], "format": "limited", "notes": f"17lands MH3 PremierDraft deck {r['draft']}:{r['build']} (CC BY 4.0)",
                                "cards": [{"name": n, "count": int(k)} for k, n in cards]}))


def look(rows):
    of = collections.Counter(r["main_colors"] for r in rows)
    copies = collections.Counter()
    for r in rows:
        for c in r["cards"].split("|"):
            copies[c.split(" ", 1)[1]] += 1
    top = ", ".join(f"{c} {100 * n / len(rows):.0f}%" for c, n in of.most_common(10))
    return f"{len(rows)} decks, {len(copies)} cards, mean win rate {sum(float(r['wr']) for r in rows) / len(rows):.3f}; {top}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lists", type=Path, required=True)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--lobby", type=int, default=200)
    p.add_argument("--imagined", type=int, default=6000)
    p.add_argument("--min-wr", type=float, default=0.58)
    p.add_argument("--seed", type=int, default=20261229)
    a = p.parse_args()
    with gzip.open(a.lists / "mh3.tsv.gz", "rt") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    lobby, all_lobby = sample(rows, "held", a.min_wr, a.lobby, a.seed)
    imagined, all_imagined = sample(rows, "train", a.min_wr, a.imagined, a.seed, OFF_LIST)
    assert not {r["draft"] for r in lobby} & {r["draft"] for r in imagined}

    here, before = PLAY / "decks-aline", PLAY / "webapp/decks-before/mh3"
    shutil.rmtree(before, ignore_errors=True)
    before.mkdir()
    for f in here.glob("MH3_*.json"):
        f.rename(before / f.name)
    for r in lobby:
        write(here / f"{r['deck']}.json", r)

    pool = a.data / POOL
    if pool.exists():
        shutil.rmtree(pool)
    (pool / "decks").mkdir(parents=True)
    for r in imagined:
        write(pool / f"decks/{r['deck']}.json", r)
    (pool / "pool.tsv").write_text("deck\tsplit\tcolors\tmain_colors\tcards\n" + "".join(
        f"{r['deck']}\ttrain\t{r['colors']}\t{r['main_colors']}\t{r['size']}\n" for r in imagined))
    for name, some, every in (("lobby", lobby, all_lobby), ("imagined", imagined, all_imagined)):
        print(f"{name}: {look(some)}\n  drawn from: {look(every)}")


if __name__ == "__main__":
    main()

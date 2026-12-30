#!/usr/bin/env python3
"""dirac-offers-summary.py <dir>... [--pools p1,p2] [--focus-dir <scenarios>] [--out <tsv>]

Sums the kfuzz -offers files of an evidence batch (scripts/dirac-evidence.sh
writes <pool>.<surface>.m<k>.offers beside each run's .coverage) and lists, per
card that some slice cast or played (its .coverage row):

  never-offered         an owed key (the card's Forge script says the engine must
                        offer it) that no clean game of any slice offered: a
                        suspect for both engines at once, which the lockstep's
                        option comparison cannot see (exp 281)
  offered-never-chosen  offered at least once and never applied: a fuzzing gap,
                        not an engine bug

Several directories are summed (an evidence batch and a forced-start run,
kfuzz -scenario <dir> -offers <out>). A scripted start credits no plays (its
.coverage has no casts, by design), so --focus-dir names the scenario files
whose "focus" cards count as played.

Exit 0 always (reporting only). --out writes every (card, key) row with the
batch totals: card, key, owed, offered, chosen, slices_offered, status.
"""
import argparse
import collections
import glob
import os
import sys


def read_tsv(path):
    with open(path, encoding="utf-8") as f:
        head = f.readline().rstrip("\n").split("\t")
        for line in f:
            yield dict(zip(head, line.rstrip("\n").split("\t")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--focus-dir", default="")
    ap.add_argument("--pools", default="", help="comma-separated pool prefixes (default: every .offers file)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    files = sorted(f for d in a.dirs for f in glob.glob(os.path.join(d, "*.offers")))
    if a.pools:
        want = tuple(p + "." for p in a.pools.split(",")) + tuple("sc-" + p for p in a.pools.split(","))
        files = [f for f in files if os.path.basename(f).startswith(want)]
    if not files:
        print(f"offers: no .offers files under {' '.join(a.dirs)}")
        return 0
    owed = collections.defaultdict(set)
    offered = collections.Counter()
    chosen = collections.Counter()
    slices = collections.Counter()
    played = collections.Counter()
    for f in files:
        for r in read_tsv(f):
            k = (r["card"], r["key"])
            if r["owed"] == "1":
                owed[r["card"]].add(r["key"])
            o, c = int(r["offered"]), int(r["chosen"])
            offered[k] += o
            chosen[k] += c
            if o:
                slices[k] += 1
        cov = f[: -len(".offers")] + ".coverage"
        if os.path.exists(cov):
            for r in read_tsv(cov):
                played[r["card"]] += int(r["cast"]) + int(r["land"])
    if a.focus_dir:
        import json
        for f in glob.glob(os.path.join(a.focus_dir, "*.json")):
            with open(f, encoding="utf-8") as fh:
                focus = json.load(fh).get("focus", "")
            if focus:
                played[focus] += 1
    rows = []
    for card in sorted(set(owed) | {c for c, _ in offered}):
        keys = owed.get(card, set()) | {k for c, k in offered if c == card}
        for key in sorted(keys):
            k = (card, key)
            is_owed = key in owed.get(card, set())
            if not played[card]:
                status = "unplayed"
            elif is_owed and offered[k] == 0:
                status = "never-offered"
            elif offered[k] and chosen[k] == 0:
                status = "offered-never-chosen"
            elif not is_owed:
                status = "offered-not-owed"
            else:
                status = "ok"
            rows.append((card, key, int(is_owed), offered[k], chosen[k], slices[k], status))
    never = [r for r in rows if r[6] == "never-offered"]
    unchosen = [r for r in rows if r[6] == "offered-never-chosen"]
    n_owed = sum(1 for r in rows if r[2] and r[6] != "unplayed")
    print(f"offers: {len(files)} slices, {len({r[0] for r in rows if r[6] != 'unplayed'})} played cards, "
          f"{n_owed} owed keys of played cards: {len(never)} never offered, {len(unchosen)} offered but never chosen")
    for r in never:
        print(f"never-offered\t{r[0]}\t{r[1]}")
    for r in unchosen:
        print(f"offered-never-chosen\t{r[0]}\t{r[1]}\t{r[3]}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as w:
            w.write("card\tkey\towed\toffered\tchosen\tslices_offered\tstatus\n")
            for r in rows:
                w.write("\t".join(str(x) for x in r) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Rank what keeps a set's cards from evidence, from a dirac-evidence.sh output directory.

  dirac-addset-triage.py <out> [--pool std-mh3] [--top 30]

Reads every <pool>.<surface>.m<N>.out (kfuzz -implicates-all bad-game lines and refused-pair lines)
and .reach file, and prints:
  - divergences by class (what disagreed first),
  - cards ranked by the bad games they are named first in (the likeliest cause), with their classes
    and a repro to start from (run.pair),
  - refused-pair reasons ranked by pairs lost (a card that refuses many partners costs the most),
  - reach: how many of the list's cards are at each status (evidence, few-plays, not-lowered, ...).

This is the "what to fix next" step of the add-a-set procedure (dirac/docs/add-a-set.md).
"""
import argparse
import collections
import glob
import os
import re


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--pool", default="")
    ap.add_argument("--top", type=int, default=30)
    a = ap.parse_args()
    outs = sorted(glob.glob(os.path.join(a.out, f"{a.pool}*.out")))
    first = collections.Counter()
    anyimp = collections.Counter()
    classes = collections.defaultdict(collections.Counter)
    example = {}
    byclass = collections.Counter()
    refused = collections.Counter()
    games = collections.Counter()
    for f in outs:
        run = os.path.basename(f)[:-4]
        for line in open(f, errors="replace"):
            line = line.rstrip("\n")
            if line.startswith("bad-game\t"):
                p = line.split("\t")
                pair, outcome, cls, imp = p[1], p[3], p[4], p[5]
                names = [n for n in imp.split("|") if n] or [n for n in p[6].split("|") if n][:1]
                byclass[f"{outcome} {cls}"] += 1
                if names:
                    first[names[0]] += 1
                    classes[names[0]][f"{outcome} {cls}"] += 1
                    example.setdefault(names[0], f"{run} pair {pair}")
                for n in set(names):
                    anyimp[n] += 1
            elif line.startswith("skips:") and "refused-pair" in line:
                m = re.match(r"skips: (\d+) refused-pair: interaction (\S+): (.*)", line)
                if m:
                    cards = m.group(3).split(":")[0]
                    refused[f"{m.group(2)}: {cards.split(',')[0].strip()}"] += int(m.group(1))
            m = re.match(r"^(\S+): (\d+) games \(.*\), (\d+) clean, (\d+) divergent", line)
            if m:
                games[run] = (int(m.group(2)), int(m.group(3)), int(m.group(4)))
    print("runs:")
    for r, (g, c, d) in sorted(games.items()):
        print(f"  {r}: {g} games, {c} clean, {d} divergent ({100.0 * d / max(g, 1):.1f}%)")
    print("\nbad games by class:")
    for k, v in byclass.most_common():
        print(f"  {v:5d}  {k}")
    print(f"\ncards named first in bad games (top {a.top}): count, also-named count, classes, a repro")
    for n, v in first.most_common(a.top):
        cl = ", ".join(f"{k} {c}" for k, c in classes[n].most_common(3))
        print(f"  {v:5d} {anyimp[n]:5d}  {n}  [{cl}]  {example[n]}")
    print("\nrefused pairs by reason and first card (pairs lost over all runs):")
    for k, v in refused.most_common(a.top):
        print(f"  {v:5d}  {k}")
    status = collections.Counter()
    seen = set()
    for f in sorted(glob.glob(os.path.join(a.out, f"{a.pool}*.reach"))):
        for line in open(f):
            p = line.rstrip("\n").split("\t")
            if len(p) >= 2 and p[0] not in seen and p[0] != "card" and not p[0].startswith("#"):
                seen.add(p[0])
                status[p[1]] += 1
        break  # one run's reach: the statuses are per run; evidence is the floor over runs
    if status:
        print("\nreach (first run): " + ", ".join(f"{k} {v}" for k, v in status.most_common()))


if __name__ == "__main__":
    main()

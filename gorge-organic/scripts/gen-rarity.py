#!/usr/bin/env python3
"""Writes web/src/lib/rarity-table.ts from booster lists (columns: card, set, number, rarity).

    python3 -I scripts/gen-rarity.py <myr>/organic/boosters/{FDN,MH3}.tsv

Give the lists of the sets Battlesphere deals. Where two lists disagree, the first wins.
"""
import csv
import pathlib
import sys

LETTERS = {"basic": "C", "common": "C", "uncommon": "U", "rare": "R", "mythic": "M"}

cards = {}
for path in sys.argv[1:]:
    with open(path, newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            cards.setdefault(row["card"], LETTERS[row["rarity"]])
if not cards:
    sys.exit(__doc__)

out = ["// Made by scripts/gen-rarity.py. Do not edit.",
       "// Names by rarity, separated by '|'.",
       "export const BY_RARITY = {"]
for letter in "CURM":
    names = "|".join(sorted(n for n, r in cards.items() if r == letter))
    quoted = names.replace("\\", "\\\\").replace("'", "\\'")
    out.append(f"  {letter}: '{quoted}',")
out.append("} as const;")
(pathlib.Path(__file__).parent.parent / "web/src/lib/rarity-table.ts").write_text("\n".join(out) + "\n")
print(len(cards), "cards")

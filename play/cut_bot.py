#!/usr/bin/env python3
"""Cuts a network made for the joint card set (fdnblbmh3) down to Foundations' cards, for Battlesphere's Foundations seat.

    cut_bot.py --engine GORGE --net NET.orgw --out NET-fdn.orgw

Battlesphere deals a bot the decks of its network's card set. c1 is one network for both sets, so for Foundations games
it gets a copy without the other sets' cards: each card's rows are taken from the joint network by the card's name, so
every number it reads in a Foundations game is the one it read
in its matches, where it played Foundations decks on the joint set. (A fresh export on the Foundations tables is not the
same: the joint set keeps some cards' rows as exp 334's engine read them, organic/card_rows.py.)
"""
import argparse
import hashlib
from pathlib import Path

import widen_bots as w


def pool(engine, name):
    ids = (engine / f"dirac/cardset/pools/{name}/ids.tsv").read_text().splitlines()
    return [tuple(s.split("\t")[1:3]) for s in ids if s and not s.startswith("#")]  # (kind, name)


def rows(fdn, joint):
    """The joint network's card rows for fdn's cards, by name, in fdn's order (row 0 is "no card")."""
    at = {name: i for i, name in enumerate(joint, 1)}
    missing = [name for name in fdn if name not in at]
    if missing:
        raise SystemExit(f"not in the joint card set: {missing}")
    return [0] + [at[name] for name in fdn]


def cut(tables, keep):
    """tables with only the card rows in keep (ab has several rows a card)."""
    had = len(tables["card"])

    def pick(v):
        per = len(v) // had
        return v[[r * per + i for r in keep for i in range(per)]]

    return {k: pick(v) if k in w.GROWS else v for k, v in tables.items()}


def main():
    p = argparse.ArgumentParser()
    for a in ("--engine", "--net", "--out"):
        p.add_argument(a, required=True, type=Path)
    a = p.parse_args()
    fdn, joint = pool(a.engine, "fdn"), pool(a.engine, "fdnblbmh3")
    magic, head, tables = w.read(a.net)
    if len(tables["card"]) != len(joint) + 1:
        raise SystemExit("the network is not one for the joint set of this engine")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    w.write(a.out, magic, head["cfg"], cut(tables, rows(fdn, joint)))
    print(f"{a.out}: {len(fdn)} of {len(joint)} cards, sha256 {hashlib.sha256(a.out.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()

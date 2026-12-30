#!/usr/bin/env python3
"""Draws decks from a compact deck list (fdn.tsv.gz, mh3.tsv.gz: every best-of-one draft deck, one a line) into a folder with pool.tsv and
decks/*.json, the form the trainer and the matches read.

  draw_decks.py LIST.tsv.gz train|held N SEED OUT [OLD_POOL]

N decks of that split, all with equal chances (0: every one); the same seed draws the same decks. Rows marked old_eval are left out: the old
held-out decks keep their own list. OLD_POOL (an old pool.tsv) adds its held-out decks, which the trainer needs for its own test games.
"""
import gzip
import json
import random
import re
import shutil
import sys
from pathlib import Path


def key(cards):
    """A deck's contents, whatever its name."""
    return tuple(sorted((c["name"], c["count"]) for c in cards))


def decks(src, split, n, seed, out, old=None):
    if Path(src).name.endswith(".all.tsv.gz"):
        raise SystemExit(f"[decks] {src}: holds decks the engine can't play; build a list without --all-decks")
    out = Path(out)
    with gzip.open(src, "rt", encoding="utf-8") as f:
        head = f.readline().rstrip("\n").split("\t")
        rows = [dict(zip(head, ln.rstrip("\n").split("\t"))) for ln in f]
    if any(r["split"] not in ("train", "held") or r.get("old_eval") not in ("0", "1") for r in rows):
        raise SystemExit(f"[decks] {src}: every row needs split train or held, and old_eval 0 or 1")
    code = Path(src).name.split(".")[0].upper()
    if code in ("FDN", "MH3"):
        import deck_lists
        deck_lists.require_complete(code, {x.split(" ", 1)[1] for r in rows for x in r["cards"].split("|")}, Path(src))
    rows = [r for r in rows if r["split"] == split and r["old_eval"] == "0"]
    if not rows or len({r["deck"] for r in rows}) != len(rows):
        raise SystemExit(f"[decks] {src}: no {split} decks, or a name twice")
    if 0 < n < len(rows):
        rows = random.Random(seed).sample(rows, n)
    shutil.rmtree(out, ignore_errors=True)      # what a cut-off draw left
    (out / "decks").mkdir(parents=True)
    names, same = {r["deck"] for r in rows}, set()
    for r in rows:
        cards = [{"name": name, "count": int(c)} for c, name in (x.split(" ", 1) for x in r["cards"].split("|"))]
        if sum(c["count"] for c in cards) < 40 or not re.fullmatch(r"[\w.-]+", r["deck"]):
            raise SystemExit(f"[decks] {src}: deck {r['deck']} has under 40 cards or an odd name")
        same.add(key(cards))
        (out / "decks" / f"{r['deck']}.json").write_text(json.dumps({"name": r["deck"], "format": "limited", "cards": cards}, ensure_ascii=False))
    kind = "train" if split == "train" else "eval"      # what the trainer and the matches look for
    lines = ["\t".join((r["deck"], kind, r["colors"], r["main_colors"], r["size"])) for r in rows]
    for ln in Path(old).read_text(encoding="utf-8").splitlines()[1:] if old else ():
        name, k = ln.split("\t")[:2]
        if k == "eval":
            if name in names or key(json.loads((Path(old).parent / "decks" / f"{name}.json").read_text(encoding="utf-8"))["cards"]) in same:
                raise SystemExit(f"[decks] {name} is held out in {old} and in {src}'s {split} decks")
            shutil.copy(Path(old).parent / "decks" / f"{name}.json", out / "decks")
            lines.append(ln)
    (out / "pool.tsv").write_text("\n".join(["deck\tsplit\tcolors\tmain_colors\tcards", *lines]) + "\n")
    print(f"[decks] {src}: {len(rows)} {split} decks in {out}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) not in (5, 6) or a[1] not in ("train", "held"):
        raise SystemExit(__doc__)
    decks(a[0], a[1], int(a[2]), int(a[3]), *a[4:])

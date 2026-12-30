"""Scores by the colours and the speed of the decks (match_sets.py read, ladder_sets.py). They are for finding where a
result comes from, or a loss that the whole-set score hides; no verdict uses them. With many slices some will stand out by
luck.

A deck's colours are the main colours 17Lands gives it (the pool's table, or the sealed decks' file). Its speed is the mean
mana value of its cards that aren't lands, ranked among the decks of the same list: the lowest third is "fast", the highest
"slow". Mana values: organic/boosters/mana.tsv.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import formats as F

MANA = F.ROOT / "organic/boosters/mana.tsv"


def mana() -> dict[str, tuple[float, bool]]:
    """card -> (mana value, is a land)"""
    return {r["card"]: (float(r["mana_value"]), r["land"] == "1") for r in F.table(MANA)}


def colours(s: str, decks: list[Path]) -> dict[str, str]:
    """deck name -> main colours"""
    spec = F.FORMATS[s].get("sealed", {})
    out = {}
    if "lists" in spec and (F.ROOT / spec["lists"]).exists():
        out.update({r["deck"]: r["main_colors"] for r in F.table(F.ROOT / spec["lists"])})
    if any(d.stem not in out for d in decks):
        out.update({r["deck"]: r["main_colors"] for r in F.table(F.pool(s))})
    return out


def speeds(decks: list[Path], values: dict | None = None) -> dict[str, str]:
    values = values or mana()
    mean = {}
    for d in decks:
        cards = [(c["name"], c["count"]) for c in json.loads(d.read_text())["cards"]]
        spells = [(values[n][0], k) for n, k in cards if not values[n][1]]
        mean[d.stem] = sum(v * k for v, k in spells) / max(sum(k for _, k in spells), 1)
    order = sorted(mean, key=lambda n: (mean[n], n))
    return {n: ("fast", "middle", "slow")[3 * i // len(order)] for i, n in enumerate(order)}


def score(x: list[float]) -> dict:
    m = sum(x) / len(x)
    var = sum((v - m) ** 2 for v in x) / (len(x) - 1) if len(x) > 1 else 0.0
    return {"pairs": len(x), "score": round(m, 4), "ci95": round(1.96 * math.sqrt(var / len(x)), 4)}


def group(rows: list[tuple], of: dict[str, str]) -> dict:
    """rows: (pair score, deck, deck). Both seats play both decks of a pair, so it counts under each deck's group, once
    when the two share it."""
    got: dict[str, list] = {}
    for s, a, b in rows:
        for g in {of[a.stem], of[b.stem]}:
            got.setdefault(g, []).append(s)
    return {g: score(v) for g, v in sorted(got.items(), key=lambda x: (-len(x[1]), x[0]))}


def cut(s: str, decks: list[Path], rows: list[tuple]) -> dict:
    """One set. decks: the list the pairs were dealt from (the speed thirds are its own)."""
    out = {}
    for name, of in (("colours", lambda: colours(s, decks)), ("speed", lambda: speeds(decks))):
        try:
            out[name] = group(rows, of())
        except (OSError, KeyError, ValueError) as e:
            out[name] = {"skipped": f"{type(e).__name__}: {e}"}
    return out


def show(by_set: dict, least: int = 100) -> None:
    """Groups of fewer than `least` pairs are in the result file only."""
    for s, x in by_set.items():
        if "skipped" in x:
            print(f"{s.upper()} slices: {x['skipped']}")
            continue
        for name, groups in x.items():
            if "skipped" in groups:
                print(f"{s.upper()} by {name}: {groups['skipped']}")
                continue
            line = ", ".join(f"{g or 'none'} {v['score']:.3f}+-{v['ci95']:.3f} ({v['pairs']})" for g, v in groups.items() if v["pairs"] >= least)
            print(f"{s.upper()} by {name}: {line or 'no group has ' + str(least) + ' pairs'}")

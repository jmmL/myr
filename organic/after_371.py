"""Exp 371 (cast before or after combat): the card list for organic/patches/371-after-combat.patch, with how often each kind is played on.

  python3 organic/after_371.py kinds --out kinds.json [--all]     # --all: every position (tests, trials)

The kinds of organic/after_371_kinds.json were fixed on 28 Dec 2026, before any result: every card of the held-out decks that is cast at
sorcery speed, without instants, flash and haste. "bestow" is the kind when the card is cast as an Aura."""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = {"creature": "creatures", "creature-help": "creatures that help the attack at once", "help": "removal and other cards that help the attack",
         "draw": "card draw", "rest": "the rest", "raid": "cards that want an attack first"}
OFTEN = {"creature": 0.6}   # the commonest kind gives up time to the others; its sums are divided by this

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("do", choices=("kinds",))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    p = lambda k: 1.0 if a.all else OFTEN.get(k, 1.0)   # noqa: E731
    cards = {n: {**r, "p": p(r["kind"]), **({"bestow_p": p(r["bestow"])} if "bestow" in r else {})}
             for n, r in json.loads((HERE / "after_371_kinds.json").read_text()).items()}
    a.out.write_text(json.dumps(cards))
    print(len(cards), "cards", a.out)

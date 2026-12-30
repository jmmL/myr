"""Which legal plays is a bot offered, and what becomes of those it picks? Diagnostic games only; no network reads any of this.

  offer_counts.py games POOL.tsv NET.orgw OUT.jsonl [--games 1000] [--all-options]
        plays the network against itself without search, by the engine in ORGANIC_LIB, and records every move. all_options is
        the bot's own switch: off for a10 and K2, on for exp 345's candidate
  offer_counts.py count GORGE_TREE GAMES.jsonl OUT.json     replays them in the same engine (engine_cost/offers_test.go.txt)
  offer_counts.py read OUT.json [--cards CARDS.txt]         rows to look at; the cards (one a line) that no row covers

"Legal" is what tapping mana by hand reaches under the engine's own rules (its limits: the head of the test file). A play that is legal and not offered is an engine matter; one offered and never picked is the bot's choice. A card or a way
to play it with no legal opportunity is unobserved, which says nothing: force a small position for it.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
# dirac's ActionKind, for the kinds seen on a menu with priority
KIND = {"1": "land", "2": "cast", "3": "activate", "13": "turn face up", "14": "plot", "15": "unlock", "16": "casualty", "17": "sneak",
        "18": "bestow", "19": "web-sling", "20": "with flash or emerge", "21": "conspire", "22": "mutate"}


def games(a):
    sys.path.insert(0, str(HERE))
    from env import OPP_SELF, Env
    decks = [a.pool.resolve().parent / "decks" / f"{r.split(chr(9))[0]}.json" for r in a.pool.read_text().splitlines()[1:]
             if r.split("\t")[1] == "train"]
    rng = np.random.default_rng(a.seed)
    deals = [(int(rng.integers(len(decks))), int(rng.integers(len(decks))), int(rng.integers(1, 2**60)), i % 2) for i in range(a.games)]
    trace = a.out.resolve().with_suffix(".trace")
    trace.unlink(missing_ok=True)
    ex = {"search": True, "go_net": [str(a.net.resolve())] * 2, "deal_rng": True, "move_trace": str(trace), "playout_rows": 0}
    if a.all_options:
        ex.update(all_options=True, opp_all_options=True)
    env = Env(decks, batch=min(128, a.games), seed=1, opp=OPP_SELF, deals=deals, mulligans=2, max_decisions=4000, extra=ex)
    env.bind_search()
    obs, done = env.search_reset(), 0
    while True:
        done += int((obs["end_game"] >= 0).sum())
        if done + env.stats()["BadDeals"] >= len(deals):
            break
        obs = env.search_step()
    env.close()
    rows = sorted(map(json.loads, trace.read_text().splitlines()), key=lambda r: r["deal"])
    trace.unlink()
    whole = [r for r in rows if r["code"] == 1]
    with a.out.open("w") as f:
        for r in whole:
            x, y, seed, _ = deals[r["deal"]]
            f.write(json.dumps({"decks": [str(decks[x]), str(decks[y])], "seed": seed, "offer": 3 if a.all_options else 0, "moves": r["moves"]}) + "\n")
    print(json.dumps({"games": len(whole), "left_out": a.games - len(whole)}))


def count(a):
    test = a.tree.resolve() / "dirac/offercounts_test.go"
    if test.exists():
        raise SystemExit(f"{test} is already there")
    try:
        test.write_text((HERE / "engine_cost/offers_test.go.txt").read_text())
        r = subprocess.run(["go", "test", "-count=1", "-timeout", "60m", "-run", "TestOfferCounts$", "./dirac"], cwd=a.tree, env={
            **os.environ, "OFFER_GAMES": str(a.games.resolve()), "OFFER_OUT": str(a.out.resolve()), "OFFER_WORKERS": str(os.cpu_count())})
    finally:
        test.unlink()
    raise SystemExit(r.returncode)


def read(a):
    d = json.loads(a.out.read_text())
    rows = list(d["rows"].values())
    tot = {k: sum(r[k] for r in rows) for k in ("Legal", "Offered", "Picked", "Reversed", "Resolved", "Countered", "Cut")}
    print(json.dumps({"games": d["games"], "decisions": d["decisions"], "rows": len(rows), "cards": len({r["Card"] for r in rows}), **tot}))

    def show(title, key, keep):
        got = sorted(filter(keep, rows), key=key, reverse=True)
        print(f"\n{title}: {len(got)}")
        for r in got[:a.top]:
            print(f"  {r['Card']} | {KIND.get(r['Kind'], r['Kind'])} {r['Mode']}: legal {r['Legal']}, offered {r['Offered']}, picked {r['Picked']}, "
                  f"reversed {r['Reversed']}, resolved {r['Resolved']}, countered {r['Countered']}")
    show("legal but not always offered (engine)", lambda r: r["Legal"] - r["Offered"], lambda r: r["Offered"] < r["Legal"])
    show("picked, then taken back unpaid (engine)", lambda r: r["Reversed"], lambda r: r["Reversed"])
    show(f"offered {a.often} times or more, never picked (the bot's choice)", lambda r: r["Offered"], lambda r: r["Offered"] >= a.often and not r["Picked"])
    if a.cards:
        want = {x.strip() for x in a.cards.read_text().splitlines() if x.strip()}
        no = sorted(want - {r["Card"] for r in rows})
        print(f"\nunobserved, no legal play in these games: {len(no)} of {len(want)}\n  " + "; ".join(no))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("games")
    for k in ("pool", "net", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--games", type=int, default=1000)
    p.add_argument("--seed", type=int, default=349)
    p.add_argument("--all-options", action="store_true")
    p = sub.add_parser("count")
    for k in ("tree", "games", "out"):
        p.add_argument(k, type=Path)
    p = sub.add_parser("read")
    p.add_argument("out", type=Path)
    p.add_argument("--cards", type=Path)
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--often", type=int, default=30)
    a = ap.parse_args()
    {"games": games, "count": count, "read": read}[a.mode](a)


if __name__ == "__main__":
    main()

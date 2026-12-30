#!/usr/bin/env python3
"""Records the evaluator's side of the parity check: one game of the bot against itself, both seats with search, as
organic/match_sets.py plays a match, with the exact arithmetic (ORGANIC_GONET=cloop).

    ORGANIC_GONET=cloop ORGANIC_LIB=<library of the engine that play/battlesphere.json names> play/parity/record.py --set mh3 --out play/parity/mh3.json

Build the library in that engine's folder: go build -trimpath -buildvcs=false -buildmode=c-shared -o LIB ./organic/cmd/liborganic
The game's decks are two of Battlesphere's lobby decks, so that the web page has them. Then play/aline's
TestParity with PARITY=mark adds what is compared. Record again when the engine, the bot or one of the two decks changes.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if os.environ.get("ORGANIC_GONET") != "cloop":  # the library reads the environment Python was started with: set here, it would play the slow Go arithmetic
    raise SystemExit("run with ORGANIC_GONET=cloop")
os.environ.update(ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1", DECK_RESULTS="0")
sys.path.insert(0, str(ROOT / "organic"))
import match_sets as M  # noqa: E402
import search_248 as s248  # noqa: E402

GAMES = {  # set: the two seats' decks in play/decks-aline, and the table's seed
    "fdn": (["004_FDN_top_15839_BR", "008_FDN_top_00161_WR"], 12),
    "mh3": (["MH3_all_ab4efb3d3210b0_RGpB", "MH3_all_cbf707005da6b0_WU"], 2026122901),
}
CUR = json.loads((ROOT / "organic/bots/current.json").read_text())
BOTS = {k: CUR[s].get("battlesphere", CUR[s])["file"] for k, s in (("fdn", "foundations"), ("mh3", "mh3"))}  # Battlesphere's bot
LISTS = {b["options"]["set"]: b["options"] for b in json.loads((ROOT / "play/battlesphere.json").read_text())["bots"]}
U64 = 2**64 - 1


def match_seed(table, k=1):
    """The seed of a table's k-th game (the server's host.MatchSeed)."""
    z = table ^ (k * 0x9E3779B97F4A7C15 & U64)
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9 & U64
    z = (z ^ (z >> 27)) * 0x94D049BB133111EB & U64
    return z ^ (z >> 31)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--set", choices=M.SETS, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--decks", nargs=2)
    p.add_argument("--seed", type=int)
    a = p.parse_args()
    decks, table = a.decks or GAMES[a.set][0], a.seed or GAMES[a.set][1]
    bot = BOTS[a.set]
    plan = {"new": bot, "old": {a.set: bot}, "mode": "search", "opening_rules": True, "extra": {}, "change": {}, "budget": 0}
    with tempfile.TemporaryDirectory() as tmp:
        ex = M.config(plan, a.set, Path(tmp))
        if a.set == "mh3":  # Battlesphere's own list, of the lobby's kind of decks (make_mh3_decks.py), in the match's place
            ex["opp_belief_pools"] = [str(ROOT / LISTS["fdnblbmh3"]["pool"])]
        trace = Path(tmp) / "game.jsonl"
        files = [ROOT / f"play/decks-aline/{d}.json" for d in decks]
        s248.play_chunk(files, [(0, 1, match_seed(table), 0)], {**ex, "move_trace": str(trace)}, 1)
        game = json.loads(trace.read_text())
    a.out.write_text(json.dumps({"set": a.set, "games": [{"decks": decks, "table_seed": str(table), "moves": game["moves"]}]}) + "\n")
    print(f"{a.set}: {len(game['moves'])} moves, {game['turns']} turns, winner {game['winner']}, end {game['code']}")


if __name__ == "__main__":
    main()

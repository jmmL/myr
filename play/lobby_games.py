#!/usr/bin/env python3
"""Every pairing of a lobby's decks starts and ends: plays them all, in the engine alone, and names the decks at fault.

    lobby_games.py --engine GORGE [--rounds 1] [--decks play/decks-aline]      (play/battlesphere.sh decks)

A deck is at fault when a game with it is refused, or stops because the engine can't go on. The list is the fewest decks that
explain all such games. Rule, 25 Dec 2026: no decks the engine can't play. --rounds 12 for new decks: some
games stop once in thousands (then about 16 minutes; 1 takes 80 s). Players: the engine's own quick bot, and random.
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SETS = {"fdnblbmh3": "MH3_*.json", "fdn": "*FDN_*.json"}
PART = 2500  # pairings one dplay plays
PLAYERS = (("hbot", "hbot"), ("random", "random"), ("hbot", "random"))


def pairings(names, k):
    """Each pairing once, a deck with itself too. The seed goes by the names, so other decks leaving the lobby changes no game."""
    for i, a in enumerate(names):
        for b in names[i:]:
            seed = zlib.crc32(f"{a} {b} {k}".encode())
            yield (a, b, seed) if seed % 2 else (b, a, seed)


def at_fault(games):
    """The fewest decks (greedy) that every game of games has one of, with the number of games each explains."""
    left, out = [set(g) for g in games], []
    while left:
        count = collections.Counter(d for g in left for d in g)
        d = min(count, key=lambda d: (-count[d], d))
        out.append((d, count[d]))
        left = [g for g in left if d not in g]
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--engine", required=True, type=Path)
    p.add_argument("--decks", type=Path, default=Path(__file__).resolve().parent / "decks-aline")
    p.add_argument("--rounds", type=int, default=1)
    a = p.parse_args()
    decks, engine, bad = a.decks.resolve(), a.engine.resolve(), False
    env = {**os.environ, "GORGE_CARDS": str(engine / ".cards")}
    seen = {f.name for f in decks.glob("*.json")}
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        subprocess.run(["go", "build", "-o", t / "dplay", "./dirac/cmd/dplay"], cwd=engine, check=True)
        for s, glob in SETS.items():
            names = sorted(f.stem for f in decks.glob(glob))
            seen -= {n + ".json" for n in names}
            if not names:
                sys.exit(f"no {glob} in {decks}")
            want = len(names) * (len(names) + 1) // 2
            # dplay keeps the card table of every pairing it has played: 20,000 pairings (200 decks) took 4 GB
            runs = [(x, y, k, i) for k in range(a.rounds) for x, y in PLAYERS for i in range(0, want, PART)]

            def run(r):
                x, y, k, i = r
                part = list(pairings(names, f"{x} {y} {k}"))[i:i + PART]
                at = t / f"{s}-{x}-{y}-{k}-{i}"
                at.with_suffix(".tsv").write_text("".join(f"{p}\t{q}\t{seed}\n" for p, q, seed in part))
                subprocess.run([t / "dplay", "-set", s, "-decks", decks, "-pairs-file", at.with_suffix(".tsv"), "-pairs", str(len(part)), "-a", x, "-b", y,
                                "-config", "lockstep-full", "-mulligans", "2", "-skip-refused", "-out", at.with_suffix(".jsonl"), "-summary", at.with_suffix(".json")],
                               env=env, check=True, stdout=subprocess.DEVNULL)
                games = [json.loads(line) for line in at.with_suffix(".jsonl").read_text().splitlines()]
                refused = json.loads(at.with_suffix(".json").read_text()).get("refused_pairs", 0)
                if len(games) + refused != len(part):
                    sys.exit(f"{s}: {len(games)} games and {refused} refused of {len(part)}")
                played = {(tuple(g["decks"])) for g in games}
                return ([g["decks"] for g in games if "stall" in g or "error" in g], collections.Counter(g.get("stall") or g.get("error") for g in games),
                        [(p, q) for p, q, _ in part if (p, q) not in played] if refused else [])

            with ThreadPoolExecutor(os.cpu_count()) as pool:
                out = list(pool.map(run, runs))
            stopped, refused = [g for o in out for g in o[0]], [g for o in out for g in o[2]]
            why = sum((o[1] for o in out), collections.Counter())
            del why[None]
            print(f"{s}: {len(names)} decks, {want * a.rounds * len(PLAYERS):,} games: {len(stopped)} the engine couldn't finish {dict(why) or ''}, {len(refused)} refused")
            for d, n in at_fault(stopped + refused):
                bad = True
                print(f"  take out {d}: {n} games")
    if seen:
        sys.exit(f"decks of no known set: {sorted(seen)}")
    sys.exit(bad)


if __name__ == "__main__":
    main()

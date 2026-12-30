"""Summarise the per-game deck results that matches collect as they go (organic/deck_results.py).

    python3 organic/deck_report.py [--min-games 20] [--top 15] [--arena] [--json out.json] [files...]

With no files it reads every deck_results.jsonl under runs/ and organic/runs/ (Kaggle outputs land there when
downloaded); a batch seen in two files counts once.

Prints:
  - per deck: games, win rate for whoever plays it (95% interval), and deck sweeps (seat-swapped pairs this deck won
    both games of, i.e. won whichever bot played it) against deck-sweep losses;
  - lopsided pairings: deck pairs whose seat-swapped pairs most often went to the same deck both times.
--arena keeps only decks in play/decks-aline/ (the arena lobby), named as the lobby names them.
A deck's win rate mixes in which bots played it; within a seat-swapped pair both bots play both decks, so deck sweeps
are the cleaner signal.
"""
import argparse
import collections
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def norm(name):
    """Pool, bench and lobby files name the same deck differently (Trophy_, NNN_ prefixes)."""
    return re.sub(r"^(Trophy_)?(\d{3}_)?", "", name)


def wilson(w, n, z=1.96):
    if n == 0:
        return 0.0, 1.0
    p = w / n
    c = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    m = (p + z * z / (2 * n)) / (1 + z * z / n)
    return m - c, m + c


def load(files):
    seen, rows = set(), []
    for f in files:
        for ln in Path(f).read_text().splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue  # a line cut short by a timeout
            k = (r["batch"], r["deal"])
            if k not in seen:
                seen.add(k)
                rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--min-games", type=int, default=20)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    files = a.files or sorted({*ROOT.glob("runs/**/deck_results.jsonl"), *ROOT.glob("organic/runs/**/deck_results.jsonl")})
    rows = load(files)
    lobby = {norm(p.stem): p.stem for p in (ROOT / "play/decks-aline").glob("*.json")}
    show = (lambda d: lobby.get(norm(d))) if a.arena else (lambda d: norm(d))

    games, wins = collections.Counter(), collections.Counter()
    pairs = collections.defaultdict(dict)  # (batch, d0, d1, seed) -> {learner: winner}
    for r in rows:
        d0, d1, w = show(r["d0"]), show(r["d1"]), r["winner"]
        if d0 is None or d1 is None:
            continue
        for seat, d in ((0, d0), (1, d1)):
            games[d] += 1
            wins[d] += 1.0 if w == seat else 0.5 if w < 0 else 0.0
        pairs[(r["batch"], d0, d1, r["seed"])][r["learner"]] = w

    sweep_w, sweep_l, n_pairs = collections.Counter(), collections.Counter(), collections.Counter()
    matchup = collections.defaultdict(lambda: [0, 0, 0])  # (x, y) sorted -> [x swept, y swept, other]
    for (_, d0, d1, _), g in pairs.items():
        if len(g) != 2 or d0 == d1:
            continue
        n_pairs[d0] += 1
        n_pairs[d1] += 1
        x, y = sorted((d0, d1))
        same = g[0] == g[1] and g[0] >= 0
        winner = (d0 if g[0] == 0 else d1) if same else None
        if winner:
            sweep_w[winner] += 1
            sweep_l[d1 if winner == d0 else d0] += 1
        matchup[(x, y)][0 if winner == x else 1 if winner == y else 2] += 1

    print(f"{len(rows):,} games from {len(files)} file(s); {sum(len(g) == 2 for g in pairs.values()):,} seat-swapped pairs")
    deck_rows = []
    for d, n in games.items():
        if n < a.min_games:
            continue
        lo, hi = wilson(wins[d], n)
        deck_rows.append({"deck": d, "games": n, "win": wins[d] / n, "lo": lo, "hi": hi, "pairs": n_pairs[d],
                          "deck_sweeps": sweep_w[d], "swept_by_other": sweep_l[d]})
    deck_rows.sort(key=lambda r: -r["win"])
    hdr = f"{'deck':34} {'games':>6} {'win':>6} {'95% interval':>14} {'pairs':>6} {'swept':>6} {'swept by':>9}"
    for title, sel in (("Strongest decks", deck_rows[:a.top]), ("Weakest decks", deck_rows[::-1][:a.top])):
        print(f"\n{title} (at least {a.min_games} games; swept = won both games of a seat-swapped pair)")
        print(hdr)
        for r in sel:
            print(f"{r['deck'][:34]:34} {r['games']:6} {r['win']:6.3f}   [{r['lo']:.2f}, {r['hi']:.2f}] {r['pairs']:6} "
                  f"{r['deck_sweeps']:6} {r['swept_by_other']:9}")

    lop = []
    for (x, y), (sx, sy, other) in matchup.items():
        n = sx + sy + other
        if n >= 2 and sx != sy:
            fav, dog, s = (x, y, sx) if sx > sy else (y, x, sy)
            lop.append({"favoured": fav, "against": dog, "pairs": n, "favoured_swept": s, "other_swept": min(sx, sy)})
    lop.sort(key=lambda r: (-(r["favoured_swept"] - r["other_swept"]), -r["pairs"]))
    print("\nMost lopsided pairings (pairs where one deck won both games, i.e. whichever bot had it)")
    print(f"{'favoured deck':34} {'against':34} {'pairs':>5} {'fav swept':>9} {'other swept':>11}")
    for r in lop[:a.top]:
        print(f"{r['favoured'][:34]:34} {r['against'][:34]:34} {r['pairs']:5} {r['favoured_swept']:9} {r['other_swept']:11}")
    if a.json:
        Path(a.json).write_text(json.dumps({"decks": deck_rows, "lopsided": lop}, indent=1))


if __name__ == "__main__":
    main()

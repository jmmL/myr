#!/usr/bin/env python3
"""Shared rating ladder on the managym engine (meta review 2026-12-05, §4.9; exp 2026-12-05_038).

Every lane's players meet the same fixed anchors on one engine, through Spellbench's live-validated arena
(managym-pilot/spellbench/arena_smoke.py). Results are stored per game in tools/ladder/games.jsonl and fitted with a
Bradley-Terry model. Ratings are Elo-scaled (400 / ln 10 per logit) with managym's native heuristic `mheur` fixed at
0 (the best-connected anchor; `--anchor uniform` for absolute strength), and the 95% intervals come from a bootstrap
over seat-swapped pairs.

  python3 tools/ladder/ladder.py players
  python3 tools/ladder/ladder.py play A B --pairs 50 [--seed 40] [--out runs/ladder/A-v-B]
  python3 tools/ladder/ladder.py rate NEW --vs uniform,tact,mheur --pairs 50 [--jobs 3]
  python3 tools/ladder/ladder.py ingest RUN_DIR --map ARENA_NAME=PLAYER ... [--engine managym --seed 34]
  python3 tools/ladder/ladder.py fit [--boot 300] [--anchor mheur]

Players live in tools/ladder/players.tsv (player, kind, spec, anchor, note):
  builtin  spec uniform | heuristic | first        Spellbench builtins
  dzgw     spec PATH,MODE[,FLAG...]                 a .dzgw checkpoint through tools/draftzero-eval's agent
  mheur    spec -                                   managym's native Heuristic, answered inside the engine
  mpol     spec PATH[,greedy]                       a manabot checkpoint, answered inside the engine
A game may seat at most one engine-native player (mheur / mpol), and never against `first`.

`play` and `rate` are CPU-heavy: check experiments/LOCKS.tsv and register the experiment first.
"""
import argparse
import concurrent.futures as cf
import csv
import json
import math
import os
import random
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARENA = ROOT / "managym-pilot/spellbench/arena_smoke.py"
PY = ROOT / "draft-zero/.venv/bin/python"
GAMES = HERE / "games.jsonl"
PLAYERS = HERE / "players.tsv"
ELO = 400 / math.log(10)


def load_players():
    with PLAYERS.open() as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if r["player"] and not r["player"].startswith("#")]
    return {r["player"]: r for r in rows}


def seat_args(player, spec, arena_name):
    """Arena arguments that seat `player` under `arena_name` (or a builtin / native placeholder name)."""
    kind, s = spec["kind"], spec["spec"]
    if kind == "builtin":
        return s, []
    if kind == "dzgw":
        return arena_name, ["--dzgw-seat", f"{arena_name}={s}"]
    if kind == "mheur":
        return "mheur", []
    if kind == "mpol":
        path, *opt = s.split(",")
        path = os.path.expanduser(path)
        return "mpol", ["--manabot-checkpoint", path] + (["--manabot-greedy"] if "greedy" in opt else [])
    raise ValueError(f"{player}: unknown kind {kind}")


def arena_label(name):
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


def play(a, b, pairs, seed, out, engine="managym"):
    players = load_players()
    names, args = {}, []
    for p, tag in ((a, "l"), (b, "r")):
        spec = players[p]
        label = arena_label(p) if spec["kind"] == "dzgw" else None
        if label and label in names.values():
            label += "-" + tag
        n, extra = seat_args(p, spec, label)
        names[p] = n
        args += extra
    native = [p for p in (a, b) if players[p]["kind"] in ("mheur", "mpol")]
    if len(native) > 1 or (native and "first" in names.values()):
        raise SystemExit(f"{a} v {b}: at most one engine-native seat per game, and never against `first`")
    out = Path(out)
    cmd = ["nice", "-n", "10", str(PY), str(ARENA), "--out", str(out), "--engine", engine, "--pairs", str(pairs),
           "--seed", str(seed), "--matchups", f"{names[a]}:{names[b]}", *args]
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(str(out) + ".log", "w") as log:
        rc = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        raise SystemExit(f"arena failed ({rc}): see {out}.log")
    arena_names = {}
    for p in (a, b):
        n = names[p]
        if players[p]["kind"] == "dzgw":
            mode = players[p]["spec"].split(",")[1]
            arena_names[f"gorge-dzgw-{mode}-{n}"] = p
        elif players[p]["kind"] in ("mheur", "mpol"):
            arena_names["first"] = p
        else:
            arena_names[n] = p
    return ingest(out, arena_names, engine, seed)


def ingest(run, mapping, engine, seed):
    run = Path(run).resolve()
    rel = str(run.relative_to(ROOT)) if run.is_relative_to(ROOT) else str(run)
    seen = set()
    if GAMES.exists():
        for line in GAMES.open():
            g = json.loads(line)
            seen.add((g["run"], g["game_index"]))
    added = skipped = 0
    with GAMES.open("a") as out:
        for line in (run / "games.jsonl").open():
            row = json.loads(line)
            if (rel, row["game_index"]) in seen:
                continue
            seats = {s["seat"]: mapping.get(s["name"]) for s in row["seats"]}
            if None in seats.values() or row.get("classification") != "natural":
                skipped += 1
                continue
            (sa, pa), (sb, pb) = sorted(seats.items())
            score = 0.5 if row["outcome"] == "draw" else float(row["winner"] == sa)
            out.write(json.dumps({"run": rel, "engine": engine, "seed": seed, "game_index": row["game_index"],
                                  "matchup": row.get("matchup_index", 0), "pair": row["pair_index"],
                                  "a": pa, "b": pb, "score_a": score}) + "\n")
            added += 1
    print(f"ingest {rel}: {added} games added, {skipped} skipped (unmapped or not natural)")
    return added


def load_games(engine):
    return [g for g in map(json.loads, GAMES.open()) if g["engine"] == engine] if GAMES.exists() else []


def bt_fit(games, anchor, iters=3000):
    players = sorted({g["a"] for g in games} | {g["b"] for g in games})
    idx = {p: i for i, p in enumerate(players)}
    r = [0.0] * len(players)
    lr = 0.5
    for _ in range(iters):
        grad = [0.0] * len(players)
        n = [0] * len(players)
        for g in games:
            i, j = idx[g["a"]], idx[g["b"]]
            pr = 1 / (1 + math.exp(r[j] - r[i]))
            d = g["score_a"] - pr
            grad[i] += d
            grad[j] -= d
            n[i] += 1
            n[j] += 1
        step = 0.0
        for k in range(len(r)):
            gk = grad[k] / max(n[k], 1) - 1e-3 * r[k]  # weak prior keeps unbeaten players finite
            r[k] += lr * 4 * gk
            step = max(step, abs(gk))
        if step < 1e-7:
            break
    base = r[idx[anchor]] if anchor in idx else 0.0
    return {p: (r[idx[p]] - base) * ELO for p in players}


def components(games):
    adj = defaultdict(set)
    for g in games:
        adj[g["a"]].add(g["b"])
        adj[g["b"]].add(g["a"])
    left, comps = set(adj), []
    while left:
        stack, comp = [left.pop()], set()
        while stack:
            x = stack.pop()
            comp.add(x)
            for y in adj[x]:
                if y in left:
                    left.remove(y)
                    stack.append(y)
        comps.append(comp)
    return comps


def fit(engine, anchor, boot, seed=0):
    games = load_games(engine)
    if not games:
        print("no games")
        return
    comps = components(games)
    if len(comps) > 1:
        print(f"warning: {len(comps)} disconnected groups; ratings are comparable only within the anchor's group")
        games = [g for g in games if any(anchor in c and g["a"] in c for c in comps)]
    est = bt_fit(games, anchor)
    units = defaultdict(list)
    for g in games:
        units[(g["run"], g["matchup"], g["pair"])].append(g)
    keys = list(units)
    rng = random.Random(seed)
    draws = defaultdict(list)
    for _ in range(boot):
        sample = [g for k in rng.choices(keys, k=len(keys)) for g in units[k]]
        if anchor not in {x for g in sample for x in (g["a"], g["b"])}:
            continue
        for p, v in bt_fit(sample, anchor, iters=800).items():
            draws[p].append(v)
    stats = defaultdict(lambda: [0, 0.0])
    for g in games:
        for p, s in ((g["a"], g["score_a"]), (g["b"], 1 - g["score_a"])):
            stats[p][0] += 1
            stats[p][1] += s
    print(f"engine {engine}, anchor {anchor} = 0, {len(games)} games, {len(keys)} pairs, {boot} bootstrap draws")
    print(f"{'player':<28}{'elo':>7}  {'95% CI':<17}{'games':>6}{'score':>7}")
    for p, v in sorted(est.items(), key=lambda kv: -kv[1]):
        d = sorted(draws[p])
        ci = f"[{d[int(0.025 * len(d))]:+.0f}, {d[int(0.975 * len(d)) - 1]:+.0f}]" if len(d) >= 20 else "-"
        n, s = stats[p]
        print(f"{p:<28}{v:+7.0f}  {ci:<17}{n:>6}{s / n:>7.3f}")
    h2h = defaultdict(lambda: [0, 0.0])
    for g in games:
        x, y, s = (g["a"], g["b"], g["score_a"]) if g["a"] < g["b"] else (g["b"], g["a"], 1 - g["score_a"])
        h2h[(x, y)][0] += 1
        h2h[(x, y)][1] += s
    print("\nhead-to-head (games, score of the first):")
    for (x, y), (n, s) in sorted(h2h.items()):
        print(f"  {x} v {y}: {n} games, {s / n:.3f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("players")
    pp = sub.add_parser("play")
    pp.add_argument("a")
    pp.add_argument("b")
    pp.add_argument("--pairs", type=int, default=50)
    pp.add_argument("--seed", type=int, default=40)
    pp.add_argument("--out", type=Path)
    pp.add_argument("--engine", default="managym")
    rp = sub.add_parser("rate")
    rp.add_argument("player")
    rp.add_argument("--vs", required=True)
    rp.add_argument("--pairs", type=int, default=50)
    rp.add_argument("--seed", type=int, default=40)
    rp.add_argument("--jobs", type=int, default=3)
    rp.add_argument("--outdir", type=Path, default=ROOT / "runs/ladder")
    ip = sub.add_parser("ingest")
    ip.add_argument("run", type=Path)
    ip.add_argument("--map", action="append", default=[], metavar="ARENA_NAME=PLAYER")
    ip.add_argument("--engine", default="managym")
    ip.add_argument("--seed", type=int, required=True)
    fp = sub.add_parser("fit")
    fp.add_argument("--engine", default="managym")
    fp.add_argument("--anchor", default="mheur")
    fp.add_argument("--boot", type=int, default=300)
    x = ap.parse_args()
    if x.cmd == "players":
        for p, r in load_players().items():
            print(f"{p:<28}{r['kind']:<8}{'anchor' if r['anchor'] == 'yes' else '':<8}{r['spec']}")
    elif x.cmd == "play":
        out = x.out or ROOT / f"runs/ladder/{arena_label(x.a)}-v-{arena_label(x.b)}-s{x.seed}-p{x.pairs}"
        play(x.a, x.b, x.pairs, x.seed, out, x.engine)
    elif x.cmd == "rate":
        opps = [o for o in x.vs.split(",") if o]
        with cf.ThreadPoolExecutor(x.jobs) as pool:
            futs = {pool.submit(play, x.player, o, x.pairs, x.seed,
                                x.outdir / f"{arena_label(x.player)}-v-{arena_label(o)}-s{x.seed}-p{x.pairs}"): o
                    for o in opps}
            for f in cf.as_completed(futs):
                f.result()
    elif x.cmd == "ingest":
        mapping = dict(m.split("=", 1) for m in x.map)
        unknown = set(mapping.values()) - set(load_players())
        if unknown:
            raise SystemExit(f"unknown players: {', '.join(sorted(unknown))}")
        ingest(x.run, mapping, x.engine, x.seed)
    elif x.cmd == "fit":
        fit(x.engine, x.anchor, x.boot)


if __name__ == "__main__":
    main()

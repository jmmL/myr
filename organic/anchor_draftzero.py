"""DraftZero anchor of the fixed-anchor ladder (organic/anchor_ladder.py; first run exp 162 for a6).

A crowned a-line bot with the cheap play-out search plays DraftZero's public FDN GNN at 100 simulations on the
Spellbench Foundations panel: the published 16 decks, 64 seat-swapped pairs, XMage rules, the panel's clocks and
information rules. It reuses the local reference runtime that exp 088 built and validated
(runs/a4-spellbench/reference; tools/a4-spellbench/), with a Spellbench agent built from gorge-organic's
organic/cmd/a4-spellbench at the ladder's revision (its -stop-z/-stop-eq/-stop-step/-name flags give the cheap search
and the bot's name).

  draft-zero/.venv/bin/python organic/anchor_draftzero.py probe --exp EXP --bot a6 --model PATH   (one pair)
  draft-zero/.venv/bin/python organic/anchor_draftzero.py play  --exp EXP --bot a6 --model PATH   (64 pairs)
  draft-zero/.venv/bin/python organic/anchor_draftzero.py summary --exp EXP --bot a6

Resumable: completed games are kept in the ledger and skipped; the configuration and runtime must not change.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/a4-spellbench"))
sys.path.insert(0, str(ROOT / "organic"))
from reference_panel import coverage, cpu_seconds, dump, rows  # noqa: E402
from reference_runtime import GNN, GNN_VERSION, python_paths, sha  # noqa: E402
import anchor_ladder  # noqa: E402

REFERENCE = ROOT / "runs/a4-spellbench/reference"
ANCHOR_DECK = ROOT / "draft-zero/data/gorge/decks/FDN_top_02581_UR.json"
PRIOR_SIZE = 28366
GAMES = 2 * anchor_ladder.DZ["pairs"]
WALL_H, CPU_H = 4.0, 8.0


def agent_path(out):
    return out / "agent"


def build_agent(out):
    """Build the Spellbench agent at gorge-organic's current HEAD; record the revision. Compiling is not a job."""
    gorge = ROOT / "gorge-organic"
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=gorge, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "organic", "dirac"],
                                    cwd=gorge, text=True).strip()
    if dirty:
        raise SystemExit(f"gorge-organic has uncommitted engine changes; commit them first:\n{dirty}")
    subprocess.run(["go", "build", "-o", str(agent_path(out)), "./organic/cmd/a4-spellbench"], cwd=gorge, check=True)
    dump(out / "agent.json", {"gorge_organic": rev, "sha256": sha(agent_path(out))})


def setup_config(a, out, workers):
    config = json.loads((REFERENCE / "published-config.json").read_text())
    if GNN not in config["opponent_panel"] or config["pairs_per_matchup"] != anchor_ladder.DZ["pairs"] \
            or len(config["deck_pool"]) != 16:
        raise ValueError("unexpected published Foundations panel")
    runtime = [sys.executable, str(ROOT / "tools/a4-spellbench/reference_runtime.py")]
    bots = []
    for bot in config["bots"]:
        if bot["type"] == "builtin":
            bots.append(bot)
        elif bot["name"] == GNN:
            for key in ("evaluation_identity", "evaluation_inputs", "best_effort_isolation"):
                bot.pop(key, None)
            bot.update(command=[*runtime, "gnn", "--reference", str(REFERENCE), "--work", str(out / "work")],
                       version=GNN_VERSION + "-macos", checkpoint=str(REFERENCE / "native-model/model.safetensors"))
            bots.append(bot)
    weights = a.model + ".orgw"
    name = f"{a.bot}-playout"
    cmd = [str(agent_path(out)), "-weights", str(ROOT / weights), "-deck", str(ANCHOR_DECK),
           "-cards", str(ROOT / "gorge-organic/.cards"), "-audit", str(out / f"{name}.jsonl"),
           "-playouts", "144", "-threads", "1", "-belief-decks", str(PRIOR_SIZE),
           "-belief-pool", str(ROOT / "draft-zero/data/gorge/pool.tsv"),
           "-stop-z", "2", "-stop-eq", "0.005", "-stop-step", "8", "-name", a.bot]
    bots.append({"name": name, "version": f"0.1.0/k144-t1-b{PRIOR_SIZE}-gfalse-z2-eq0.005-s8", "type": "subprocess",
                 "command": cmd, "checkpoint": str(ROOT / weights)})
    config["bots"] = bots
    config.pop("evaluation_engine_identity", None)
    config["opponent_panel"] = [GNN]  # only the DraftZero anchor; the other published opponents are not anchors
    config.update(engine={"command": [*runtime, "engine", "--reference", str(REFERENCE), "--work", str(out / "work")]},
                  tournament_dir=str(out), workers=workers, matchups=[[name, GNN]],
                  evaluation_version="fdn-panel-v1.0.0-local-macos-anchor")
    return config


def play(a, probe):
    from spellbench.arena import runner, schedule
    from spellbench.arena.config import TournamentConfig
    from spellbench.run_secret import RunSecret

    out = anchor_ladder.out_dir(a.exp) / ("draftzero-probe" if probe else "draftzero")
    out.mkdir(parents=True, exist_ok=True)
    if not agent_path(out).exists():
        build_agent(out)
    ledger = out / "games.jsonl"
    old = list(rows(ledger))
    doc = setup_config(a, out, 1 if probe else 2)
    if old and json.loads((out / "config.json").read_text()) != doc:
        raise ValueError("resumed configuration differs from the recorded run")
    dump(out / "config.json", doc)
    config = TournamentConfig.from_json(doc)
    secret = RunSecret(hashlib.sha256(f"{a.exp}/{doc['stats_seed']}/draftzero".encode()).digest())
    contexts = schedule.schedule(config, secret)
    if len(contexts) != GAMES:
        raise ValueError(f"expected {GAMES} games on the panel, got {len(contexts)}")
    if probe:
        contexts = [g for g in contexts if g.pair_index == 0]
    completed = {r["game"]["game_index"]: r for r in old}
    setup = schedule.preflight(config, secret)
    published = json.loads((REFERENCE / "published-manifest.json").read_text())
    info = published["information_rules"]
    checks = {"engine": (setup.engine.to_json(), published["engine"]),
              "information rules": (setup.rules.to_json(), info["rules"]),
              "observations": (setup.profile.to_json()["observation"], info["observation"])}
    for label, (actual, wanted) in checks.items():
        if actual != wanted:
            raise ValueError(f"local preflight differs from the published {label}")
    preflight = {"run_secret": secret.hex(), "agent": json.loads((out / "agent.json").read_text()),
                 "agent_sha256_now": sha(agent_path(out)), "weights_sha256": sha(ROOT / (a.model + ".orgw")),
                 "local_runtime": json.loads((REFERENCE / "local-runtime.json").read_text())}
    if old and preflight != json.loads((out / "preflight.json").read_text()):
        raise ValueError("the agent, weights or runtime changed since the last game")
    dump(out / "preflight.json", preflight)
    entries = {e.name: e for e in runner.registry_entries(config, config)}
    pending = iter(sorted((g for g in contexts if g.game_index not in completed),
                          key=lambda g: (g.pair_index, g.pair_slot)))
    pin = setup.engine.to_json()
    t0, c0, error = time.monotonic(), cpu_seconds(), None
    prior = list(rows(out / "segments.jsonl"))
    prior_wall, prior_cpu = sum(r["wall_seconds"] for r in prior), sum(r["cpu_seconds"] for r in prior)
    print(f"Preflight passed. Resuming at {len(completed)}/{len(contexts)} games.", flush=True)
    workers = doc["workers"]
    try:
        with ledger.open("a", buffering=1) as stream, ThreadPoolExecutor(max_workers=workers) as pool:
            live = set()

            def submit():
                g = next(pending, None)
                if g is not None:
                    live.add(pool.submit(runner.play_one, config, setup, g, secret.hex(), entries, recording=None))

            for _ in range(workers):
                submit()
            while live:
                done, live = wait(live, return_when=FIRST_COMPLETED)
                for fut in done:
                    result = fut.result()
                    game = result.row.to_json()
                    if result.engine != pin or result.violation:
                        error = "engine identity changed or validator reported a violation"
                    if game["classification"] == "halted" and game["step_count"] == 0:
                        error = "engine or launch failed before the game began"
                    stream.write(json.dumps({"game": game, "violation": result.violation,
                                             "diagnostics": result.diagnostics}) + "\n")
                    os.fsync(stream.fileno())
                    completed[game["game_index"]] = game
                    print(f"{len(completed)}/{len(contexts)} {game['game_id']} {game['classification']} "
                          f"{game['reason']}", flush=True)
                    if (time.monotonic() - t0 + prior_wall > WALL_H * 3600
                            or cpu_seconds() - c0 + prior_cpu > CPU_H * 3600):
                        error = "registered compute budget reached"
                    if not error:
                        submit()
        if error:
            raise RuntimeError(error)
    finally:
        with (out / "segments.jsonl").open("a") as s:
            print(json.dumps({"wall_seconds": time.monotonic() - t0, "cpu_seconds": cpu_seconds() - c0}), file=s)
        summary = summarize(out, f"{a.bot}-playout")
        if probe:
            ok = summary["games"] == 2 and summary["validation_violations"] == 0 and \
                summary["coverage"]["search"] > 0 and all(c == "natural" for c in summary["classes"])
            print(json.dumps(summary, indent=1))
            if not ok:
                raise SystemExit("probe: both games must finish naturally, with the bot searching")
        else:
            anchor_ladder.record(a)


def summarize(out, bot):
    from spellbench.arena import ratings, store
    from spellbench.arena.leaderboard import rating_bootstrap_seed

    config = json.loads((out / "config.json").read_text())
    games = [r["game"] for r in rows(out / "games.jsonl")]
    keys = sorted({store.canonical_bytes(g["decks"][0]) for g in games})
    deck_index = {k: i for i, k in enumerate(keys)}
    pairs, deck_of = defaultdict(list), {}
    for g in games:
        if g["classification"] not in ("natural", "forfeit"):
            continue
        won = next(s["seat"] for s in g["seats"] if s["name"] == bot) == g["winner"]
        pairs[g["pair_index"]].append(0.5 if g["outcome"] == "draw" else int(won))
        deck_of[g["pair_index"]] = store.canonical_bytes(g["decks"][0])
    paired = [k for k, v in pairs.items() if len(v) == 2]
    breakdown = Counter(sum(pairs[k]) / 2 for k in paired)
    score = sum(sum(pairs[k]) / 2 for k in paired) / len(paired) if paired else None
    interval = None
    if len(keys) > 1 and paired:
        draws = ratings.deck_block_draws(len(keys), rating_bootstrap_seed(config["stats_seed"]),
                                         config["bootstrap_replicates"])
        sample = ratings.MatchupPairs(a_id=bot, b_id=GNN, pair_totals=tuple(round(sum(pairs[k]) * 2) for k in paired),
                                      pair_blocks=tuple(deck_index[deck_of[k]] for k in paired))
        ci = ratings.deck_block_score_interval(sample, draws, len(keys))
        if ci.lower is not None:
            interval = [float(ci.lower), float(ci.upper)]
    audit = {r["game_id"]: r for r in rows(out / f"{bot}.jsonl")}
    segs = list(rows(out / "segments.jsonl"))
    summary = {"games": len(games), "classes": [g["classification"] for g in games],
               "validation_violations": sum(bool(r["violation"]) for r in rows(out / "games.jsonl")),
               "wall_seconds": sum(s["wall_seconds"] for s in segs), "cpu_seconds": sum(s["cpu_seconds"] for s in segs),
               "matchups": [{"bot": bot, "opponent": GNN, "pairs": len(paired), "score": score, "ci95": interval,
                             "pair_breakdown": [breakdown[x] for x in (1, 0.75, 0.5, 0.25, 0)]}],
               "coverage": coverage([audit[g["game_id"]] for g in games if g["game_id"] in audit])}
    dump(out / "summary.json", summary)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["probe", "play", "summary"])
    ap.add_argument("--exp", required=True)
    ap.add_argument("--bot", required=True)
    ap.add_argument("--model")
    a = ap.parse_args()
    sys.path[:0] = python_paths(REFERENCE, host=True)
    if a.mode == "summary":
        print(json.dumps(summarize(anchor_ladder.out_dir(a.exp) / "draftzero", f"{a.bot}-playout"), indent=2))
        return 0
    play(a, a.mode == "probe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

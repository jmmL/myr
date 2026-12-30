"""Play a validated, local XMage pair between a4 raw and a4 with play-out search."""

import argparse
import hashlib
import json
from pathlib import Path
import resource
import time

from spellbench.arena import runner, schedule
from spellbench.arena.config import TournamentConfig
from spellbench.host.agent_process import AgentProcess
from spellbench.run_secret import RunSecret


ROOT = Path(__file__).resolve().parents[2]
POOL = ROOT / "draft-zero/data/gorge"
WEIGHTS = ROOT / "organic/runs/074-a4/A/final.orgw"


def bot_spec(binary, deck, playouts, out):
    command = [str(binary), "-weights", str(WEIGHTS), "-deck", str(deck),
               "-cards", str(ROOT / "gorge-organic/.cards"),
               "-audit", str(out / ("playout.jsonl" if playouts else "raw.jsonl"))]
    if playouts:
        command.extend(["-playouts", str(playouts), "-belief-decks", "28366",
                        "-belief-pool", str(POOL / "pool.tsv")])
    process = AgentProcess(command, startup_timeout_s=120)
    try:
        identity = process.hello().bot
    finally:
        process.close()
    return {"name": identity.name, "version": identity.version, "type": "subprocess",
            "command": command, "checkpoint": str(WEIGHTS)}


def cpu_seconds():
    usage = [resource.getrusage(kind) for kind in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    return sum(item.ru_utime + item.ru_stime for item in usage)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--engine-command", type=json.loads, required=True,
                        help="JSON array containing the local XMage executable and arguments")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--deck", default="FDN_top_02581_UR")
    parser.add_argument("--playouts", type=int, default=4)
    parser.add_argument("--seed", type=int, default=46011)
    parser.add_argument("--opponent-decklist", choices=("hidden", "visible"), default="visible")
    args = parser.parse_args()
    if args.playouts < 1:
        parser.error("--playouts must be positive")
    t0, c0 = time.monotonic(), cpu_seconds()
    deck = POOL / "decks" / f"{args.deck}.json"
    deck_spec = {"name": args.deck, "decklist": json.loads(deck.read_text())["cards"]}
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    pair_config = {
        "schema": "spellbench-tournament-config/v2",
        "tournament_dir": str(args.out.resolve()),
        "format": "fdn-limited-bo1",
        "decks": [deck_spec, deck_spec],
        "engine": {"command": args.engine_command},
        "bots": [bot_spec(args.agent.resolve(), deck, k, args.out) for k in (0, args.playouts)],
        "pairs_per_matchup": 1,
        "stats_seed": args.seed,
        "workers": 1,
        "rules": {"opponent_decklist": args.opponent_decklist, "mulligan": "london"},
        "extensions": [],
        "include_self_play": False,
        "time_control": {"startup_ms": 120000, "game_start_ms": 120000, "engine_step_ms": 120000,
                         "bank_ms": 600000, "increment_ms": 2000, "max_decision_ms": 30000},
    }
    config = TournamentConfig.from_json(pair_config)
    (args.out / "config.json").write_text(json.dumps(pair_config, indent=2) + "\n")
    run_secret = RunSecret(hashlib.sha256(f"mtg-rl/a4-spellbench/{args.seed}".encode()).digest())
    entries = {entry.name: entry for entry in runner.registry_entries(config, config)}
    setup = schedule.preflight(config, run_secret)
    games = []
    violations = 0
    with (args.out / "games.jsonl").open("x", buffering=1) as ledger:
        for context in schedule.schedule(config, run_secret):
            result = runner.play_one(config, setup, context, run_secret.hex(), entries, recording=None)
            row = {"game": result.row.to_json(), "violation": result.violation,
                   "diagnostics": result.diagnostics}
            print(json.dumps(row), file=ledger)
            games.append(result.row.classification)
            violations += result.violation is not None
            print(f"Game {len(games)}: {result.row.classification} {result.row.outcome}", flush=True)
    receipts = {}
    for mode in ("raw", "playout"):
        path = args.out / f"{mode}.jsonl"
        receipts[mode] = [json.loads(line) for line in path.read_text().splitlines()]
    summary = {"classifications": games, "violations": violations, "wall_seconds": time.monotonic() - t0,
               "cpu_seconds": cpu_seconds() - c0, "receipts": receipts}
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    valid = (games == ["natural", "natural"] and not violations and all(len(items) == 2 for items in receipts.values())
             and all(item["raw"] > 0 for item in receipts["raw"])
             and all(item["search"] > 0 and item["simulations"] > 0 for item in receipts["playout"]))
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())

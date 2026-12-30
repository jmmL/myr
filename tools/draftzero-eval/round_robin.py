"""Play frozen sampled .dzgw policies and the DraftZero GNN in a local Spellbench round robin."""
import argparse
import csv
import hashlib
from itertools import combinations
import json
import math
from dataclasses import replace
from pathlib import Path
import resource
import sys
import time

import evaluate as ev

from spellbench import digests
from spellbench.arena import runner, schedule
from spellbench.arena.config import DeckSpec, TournamentConfig
from spellbench.host.agent_process import AgentProcess
from spellbench.messages import CardNameDomain
from spellbench.run_secret import RunSecret


def cpu_seconds():
    return sum(sum(getattr(resource.getrusage(who), k) for k in ("ru_utime", "ru_stime"))
               for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))


def read_registry(path):
    with path.open() as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def authorize(args):
    registrations = read_registry(ev.ROOT / "experiments/INDEX.tsv")
    if not any(row["exp_id"] == args.experiment and row["status"] in {"planned", "running"}
               for row in registrations):
        raise ValueError("the experiment must be registered before launch")
    locks = read_registry(ev.ROOT / "experiments/LOCKS.tsv")
    conflicts = [row["track"] for row in locks if row["status"] == "ACTIVE"
                 and row["cpu_claim"].startswith("exclusive")
                 and row["active_exp"] not in {args.experiment, args.coordinated_with}]
    if conflicts:
        raise ValueError(f"active exclusive CPU claims: {', '.join(conflicts)}")


def checkpoint_entry(label, net, out):
    ev.closed_list_checkpoint(net)
    cmd = [str(ev.SETUP / "dzgw-agent"), "-net", str(net), "-corpus", str(ev.CORPUS),
           "-mode", "sample", "-tag", label, "-audit", str(out / f"{label}-audit.jsonl")]
    with AgentProcess(cmd, startup_timeout_s=60) as agent:
        identity = agent.hello().bot
    return {"name": identity.name, "version": identity.version, "type": "subprocess",
            "command": cmd, "checkpoint": str(net)}


def results_for(rows, first, second, seed, match):
    played = [row for i, row in rows if i == match]
    paired = ev.pair_statistics(played, first["name"], seed)
    # For two pairs an empirical bootstrap can report a spuriously exact
    # result. A bounded-score Hoeffding interval stays conservative.
    n, score = paired["complete_pairs"], paired["score"]
    if n:
        radius = math.sqrt(math.log(40) / (2 * n))
        paired["ci95"] = [max(0.0, score - radius), min(1.0, score + radius)]
    natural = [row for row in played if row.classification == "natural"]
    first_wins = sum(row.winner is not None and any(
        seat.seat == row.winner and seat.name == first["name"] for seat in row.seats) for row in natural)
    draws = sum(row.winner is None for row in natural)
    return {"left": first["name"], "right": second["name"], **paired, "played": len(played),
            "natural_games": len(natural), "left_wins": first_wins, "draws": draws,
            "right_wins": len(natural) - first_wins - draws}


def run(args):
    authorize(args)
    ev.verify_release()
    start, cpu = time.monotonic(), cpu_seconds()
    args.out.mkdir()
    work = args.out / "work"
    work.mkdir()
    bots = [checkpoint_entry(label, net, args.out) for label, net in args.checkpoints]
    python = [sys.executable, str(Path(ev.__file__).resolve())]
    audit = args.out / "draftzero-audit.jsonl"
    bots.append({
        "name": "draftzero-fdn-gnn", "version": f"{ev.REVISION[:12]}-pimc{args.sims}-local",
        "type": "subprocess", "checkpoint": str(ev.MODEL / "model.safetensors"),
        "command": [*python, "_gnn", "--sims", str(args.sims), "--work", str(work), "--audit", str(audit)],
    })
    deck_names = ev.schedule_decks(ev.deck_pool(), args.pairs, args.seed)
    decks = {name: ev.deck_input(name) for pair in deck_names for name in pair}
    domain = ev.public_names()
    missing = {row["name"] for deck in decks.values() for row in deck["decklist"]} - domain
    if missing:
        raise ValueError(f"cards missing from fixed public FDN domain: {sorted(missing)}")
    domain = CardNameDomain.from_json(digests.card_name_domain(domain))
    clock = {"startup_ms": 120000, "game_start_ms": 120000, "bank_ms": 3600000,
             "increment_ms": 2000, "max_decision_ms": 600000, "engine_step_ms": 120000}
    config_json = {
        "schema": "spellbench-tournament-config/v2", "tournament_dir": str(args.out),
        "format": "fdn-limited-bo1", "decks": [decks[name] for name in deck_names[0]], "bots": bots,
        "engine": {"command": [*python, "_engine", "--work", str(work)]},
        "pairs_per_matchup": args.pairs, "stats_seed": args.seed, "workers": 1,
        "rules": {"opponent_decklist": "hidden", "mulligan": "none"},
        "extensions": [], "include_self_play": False, "time_control": clock,
    }
    config = TournamentConfig.from_json(config_json)
    entries = {entry.name: entry for entry in runner.registry_entries(config, config)}
    seed = RunSecret(hashlib.sha256(f"mtg-rl/dz-robin/{args.seed}".encode()).digest())
    matchups = sorted(combinations(bots, 2), key=lambda pair: pair[1]["name"] != "draftzero-fdn-gnn")
    specs = {bot.name: bot for bot in config.bots}
    ev.write_json(args.out / "config.json", {
        "command": sys.argv, "config": config_json, "split": "confirm", "seed": args.seed,
        "cpu_coordination": args.coordinated_with, "deck_schedule": deck_names, "decks": decks,
        "domain": domain.to_json(), "checkpoint_sha256": {bot["name"]: ev.sha(Path(bot["checkpoint"])) for bot in bots},
        "runtime_sha256": {
            str(path): ev.sha(path) for path in (
                Path(__file__), Path(ev.__file__), ev.POOL, ev.ENGINE / "BUILD-MANIFEST.json", ev.JAVA,
                ev.MODEL_BUILD / "BUILD.json", ev.DATABASE, ev.BELIEF, ev.SETUP / "dzgw-agent",
                ev.SETUP / "local-classes/mage/cards/repository/DatabaseUtils.class")
        },
        "draftzero_simulations": args.sims, "draftzero_revision": ev.REVISION, "challenger_mode": "sample",
    })
    rows = []
    target_games = len(matchups) * args.pairs * 2

    def write_summary():
        table = [results_for(rows, first, second, args.seed, i) for i, (first, second) in enumerate(matchups)]
        graph = ev.read_audit(audit)
        counts = {}
        for event in graph:
            for flag in event.get("world_flags", ()):
                key = ":".join(flag.split(":")[:2])
                counts[key] = counts.get(key, 0) + 1
        ev.write_json(args.out / "summary.json", {
            "requested_games": target_games, "played": len(rows),
            "natural_games": sum(row.classification == "natural" for _, row in rows),
            "decisions": sum(row.decision_count for _, row in rows),
            "wall_s": time.monotonic() - start, "cpu_s": cpu_seconds() - cpu,
            "rows": table, "draftzero_inferences": sum(event["calls"] for event in graph
                                                    if event.get("event") == "native_graph_calls"),
            "draftzero_world_flags": counts,
            "checkpoint_audits": {label: ev.read_audit(args.out / f"{label}-audit.jsonl")
                                  for label, _ in args.checkpoints},
        })

    prepared = {}
    engine_pin = schedule.EnginePin()
    with (args.out / "games.jsonl").open("x", buffering=1) as ledger, \
            (args.out / "diagnostics.jsonl").open("x", buffering=1) as diagnostics:
        try:
            for pair_index, names in enumerate(deck_names):
                authorize(args)
                pair = tuple(DeckSpec.from_json(decks[name], name) for name in names)
                key = frozenset(pair)
                if key not in prepared:
                    setup = schedule.preflight(replace(config, decks=pair), seed, pin=engine_pin)
                    prepared[key] = replace(setup, rules=replace(setup.rules, card_name_domain=domain))
                for index, (first, second) in enumerate(matchups):
                    for leg, (a, b) in enumerate(((first, second), (second, first))):
                        game = len(rows)
                        context = schedule.GameContext(
                            game_index=game, game_id=seed.game_id(game), matchup_index=index,
                            pair_index=pair_index, pair_slot=leg, decks=pair,
                            seat_specs=(("p0", specs[a["name"]]), ("p1", specs[b["name"]])),
                        )
                        t0, c0 = time.monotonic(), cpu_seconds()
                        outcome = runner.play_one(config, prepared[key], context, seed.hex(), entries, recording=None)
                        rows.append((index, outcome.row))
                        print(json.dumps(outcome.row.to_json()), file=ledger)
                        print(json.dumps({"game": game, "violation": outcome.violation, "diagnostics": outcome.diagnostics,
                                          "wall_s": time.monotonic() - t0, "cpu_s": cpu_seconds() - c0}), file=diagnostics)
                        print(f"{game + 1}/{target_games} {a['name']} vs {b['name']} "
                              f"{outcome.row.classification} {outcome.row.outcome}", flush=True)
                    write_summary()
        finally:
            write_summary()
    return 0 if all(row.classification == "natural" for _, row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", action="append", required=True, metavar="LABEL=FILE")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--coordinated-with", help="active experiment ID authorized for concurrent evaluation")
    parser.add_argument("--pairs", type=int, default=2)
    parser.add_argument("--seed", type=int, default=46044)
    parser.add_argument("--sims", type=int, default=8)
    args = parser.parse_args()
    args.out = args.out.resolve()
    if not args.out.is_relative_to(ev.ROOT / "runs") or args.pairs < 1 or not 2 <= args.sims <= 1000:
        parser.error("expected an output under runs/, positive pair count and 2–1000 simulations")
    parts = [value.partition("=") for value in args.checkpoint]
    if any(not name or not sep or not path for name, sep, path in parts) or len({p[0] for p in parts}) != len(parts):
        parser.error("use distinct checkpoint labels as LABEL=FILE")
    args.checkpoints = [(name, Path(path).resolve()) for name, _, path in parts]
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

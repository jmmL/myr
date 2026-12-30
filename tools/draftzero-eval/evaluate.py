#!/usr/bin/env python3
"""Run a local closed-list FDN matchup against DraftZero's pinned public GNN."""

import argparse
import csv
import hashlib
import json
import math
import os
import random
import resource
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / "runs/draftzero-gnn/setup"
MODEL = SETUP / "model"
SPELLBENCH = SETUP / "spellbench"
ENGINE = SETUP / "ci-build/xmage-build"
JAVA = SETUP / "jdk/jdk-23.0.1+11/Contents/Home/bin/java"
MODEL_BUILD = SETUP / "model-build"
DATABASE = SETUP / "cards.h2.mv.db"
BELIEF = SETUP / "fdn-belief.json"
POOL = ROOT / "gym/pools/confirm-eval.tsv"
DOMAIN = ROOT / "draft-zero/assets/cards/FDN_cards.tsv"
CORPUS = ROOT / "gorge-up/.cards"
REVISION = "a8351e8b43572fe262a2ae93c5dac745ea3a2e7b"
WEIGHTS = "d5ee8323ccca11f18b1667bc2312407d9d5696b6dacf7243d9a30461cdc29b56"
ENGINE_MANIFEST = "49a6b34f712c8b77b482d6a5c4f1ce1d6e7a4469d4d093ee31f6f685f361d7f9"

for path in (SETUP / "python-deps", SPELLBENCH / "python", SPELLBENCH / "python/tools"):
    sys.path.insert(0, str(path))

from spellbench import digests, wire
from spellbench.arena import runner, schedule
from spellbench.arena.config import DeckSpec, TournamentConfig, TournamentError
from spellbench.bot import serve
from spellbench.host.agent_process import AgentProcess
from spellbench.messages import CardNameDomain
from spellbench.run_secret import RunSecret
from xmage_gnn_model import validate_graph, validate_heads
from xmage_gnn_search import BridgeSession, GraphAgent, played_settings
from xmage_kit_deck_pool import deck_pool as build_kit_pool
from xmage_verified_entry import verify_build


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_release():
    source = SPELLBENCH / "engines/xmage/releases.json"
    release = json.loads(source.read_text())
    if release["sources"]["draftzero_gnn_weights"]["revision"] != REVISION:
        raise ValueError("unexpected DraftZero GNN release revision")
    assets = {asset["id"]: asset for asset in release["assets"]}
    names = {
        "model.safetensors": assets["draftzero-gnn-model"]["sha256"],
        "vocab.json": assets["draftzero-gnn-vocab"]["sha256"],
        "config.json": assets["draftzero-gnn-config"]["sha256"],
        "graph_net.py": assets["draftzero-gnn-graph-net"]["sha256"],
    }
    if names["model.safetensors"] != WEIGHTS:
        raise ValueError("unexpected DraftZero weight pin")
    names["gnn_release.py"] = assets["draftzero-gnn-loader"]["sha256"]
    for name, expected in names.items():
        if sha(MODEL / name) != expected:
            raise ValueError(f"DraftZero release hash mismatch: {name}")


def java_command(main, *, graph=False):
    manifest = ENGINE / "BUILD-MANIFEST.json"
    jars = verify_build(ENGINE, manifest, ENGINE_MANIFEST)
    classpath = [MODEL_BUILD / "kit", *jars]
    if graph:
        classpath = [MODEL_BUILD / "model", MODEL_BUILD / "core", *classpath,
                     SETUP / "java-inputs/commons-math3-3.6.1.jar"]
    classpath.insert(0, SETUP / "local-classes")
    return [str(JAVA), "-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC",
            "-Xmx1g", "-Dspellbench.stackText=true",
            "-cp", os.pathsep.join(map(str, classpath)), main]


class NativeGraphInference:
    architecture = "draftzero-gnn"
    checkpoint = "draftzero-gnn-model"
    input_field = "graph"

    def __init__(self, audit):
        import torch

        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
        torch.use_deterministic_algorithms(True)
        sys.path.insert(0, str(MODEL))
        import gnn_release

        self.release = gnn_release
        self.model, self.leaves, self.edges, _ = gnn_release.load(MODEL)
        self.audit = audit
        self.calls = 0

    def score(self, graph, *, timeout_s):
        start = time.monotonic()
        nodes = validate_graph(graph)
        scored = self.release.evaluate(self.model, [graph], self.leaves, self.edges)[0]
        heads = {name: [float(x) if math.isfinite(x) else None for x in scored[name]]
                 for name in ("priority", "target")}
        heads.update(use=scored["use"].tolist(), value=scored["value"])
        validate_heads(heads, nodes)
        if time.monotonic() - start >= timeout_s:
            raise TimeoutError("native DraftZero inference exceeded the decision clock")
        self.calls += 1
        return heads

    def close(self):
        self.audit({"event": "native_graph_calls", "calls": self.calls})


class ClosedListGraphSession(BridgeSession):
    def __init__(self, peer, model, prior):
        super().__init__(peer, model)
        self.prior = prior

    def exchange(self, request, **kwargs):
        start = request["game_start"]
        if start["rules"]["opponent_decklist"] != "hidden" or start.get("opponent_deck") is not None:
            raise ValueError("DraftZero evaluator expected a closed-list game")
        # This is a private input to the sampled-world builder. The host
        # sends the same seat-only v2 view to both agents as usual.
        request["game_start"] = {**start, "kit_deck_pool": self.prior}
        return super().exchange(request, **kwargs)


def graph_bot(args):
    verify_release()
    prior = json.loads(BELIEF.read_text())["decks"]
    # Keep the protocol handle on stdout and diagnostics in an owned run file.
    with args.audit.open("a", buffering=1) as log, tempfile.TemporaryDirectory(prefix="graph-", dir=args.work) as tmp:
        copy_database(Path(tmp))
        old_dir = os.getcwd()
        os.chdir(tmp)
        try:
            def audit(event):
                print(json.dumps(event), file=log)

            def factory():
                model = NativeGraphInference(audit)
                command = java_command("spellbench.kit.xmage.GnnBridgeMain", graph=True)
                peer = wire.SubprocessPeer(command, timeout_s=90)
                return ClosedListGraphSession(peer, model, prior)

            bot = GraphAgent(factory, checkpoint=NativeGraphInference.checkpoint,
                             settings=played_settings(args.sims), audit=audit)
            return serve(bot, name="draftzero-fdn-gnn", version=f"{REVISION[:12]}-pimc{args.sims}-local",
                         requires_observation=("passed_seats", "keywords"))
        finally:
            os.chdir(old_dir)


def engine(args):
    with tempfile.TemporaryDirectory(prefix="engine-", dir=args.work) as tmp:
        copy_database(Path(tmp))
        command = java_command("mage.player.spellbench.server.EngineServer")
        return subprocess.call(command, cwd=tmp)


def prepare_database():
    if DATABASE.exists():
        return 0
    with tempfile.TemporaryDirectory(prefix="card-database-", dir=SETUP) as tmp:
        command = java_command("mage.player.spellbench.server.EngineServer")
        subprocess.run(command, stdin=subprocess.DEVNULL, cwd=tmp, check=True, timeout=120)
        (Path(tmp) / "db/cards.h2.mv.db").replace(DATABASE)
    return 0


def prepare_belief():
    if BELIEF.exists():
        return 0
    with POOL.open() as stream:
        training = [row["deck"] for row in csv.DictReader(stream, delimiter="\t") if row["split"] == "train"]
    chosen = sorted(random.Random(17204).sample(training, 256))
    inputs = {"deck_pool": [deck_input(name) for name in chosen]}
    pool = build_kit_pool(inputs, [])
    with tempfile.NamedTemporaryFile(dir=SETUP, mode="w", delete=False) as target:
        json.dump(pool, target, separators=(",", ":"))
    Path(target.name).replace(BELIEF)
    return 0


def copy_database(directory):
    local = directory / "db"
    local.mkdir()
    shutil.copyfile(DATABASE, local / DATABASE.name)


def deck_pool():
    with POOL.open() as stream:
        rows = csv.DictReader(stream, delimiter="\t")
        return [row["deck"] for row in rows if row["split"] == "eval"]


def deck_input(name):
    path = ROOT / "draft-zero/data/gorge/decks" / f"{name}.json"
    return {"name": name, "decklist": json.loads(path.read_text())["cards"]}


def public_names():
    with DOMAIN.open() as stream:
        names = {row["name"] for row in csv.DictReader(
            (line for line in stream if not line.startswith("#")), delimiter="\t")}
    return names | {"Plains", "Island", "Swamp", "Mountain", "Forest"}


def schedule_decks(pool, pairs, seed):
    rng = random.Random(seed)
    matchups = []
    while len(matchups) < pairs:
        first, second = rng.sample(pool, 2)
        matchups.extend(((first, second), (second, first)))
    return matchups[:pairs]


def closed_list_checkpoint(path):
    with path.open("rb") as f:
        if f.read(8) != b"DZGW0001":
            raise ValueError("expected a .dzgw checkpoint")
        size, = struct.unpack("<Q", f.read(8))
        if not 0 < size < 1_000_000:
            raise ValueError("invalid .dzgw header")
        header = json.loads(f.read(size))
    if (header["arch"] != "mlp" or any("ext" in t["name"] for t in header["tensors"]) or
            tuple(header["consts"][name] for name in ("DENSE_W", "RAW_W", "OPT_DENSE_W")) != (92, 100, 28)):
        raise ValueError("expected the gym's redacted 92/100/28 entity MLP")


def check_lock(args):
    with (ROOT / "experiments/LOCKS.tsv").open() as stream:
        claims = list(csv.DictReader(stream, delimiter="\t"))
    active = [row["track"] for row in claims if row["status"] == "ACTIVE"
              and row["cpu_claim"].startswith("exclusive") and row["active_exp"] != args.experiment]
    if active and not args.smoke:
        raise ValueError(f"CPU claimed by {', '.join(active)}. Run the standard evaluation after release.")


def pair_statistics(rows, challenger, seed):
    pairs = {}
    for row in rows:
        if row.classification != "natural":
            continue
        seat = next(item.seat for item in row.seats if item.name == challenger)
        score = 0.5 if row.winner is None else float(row.winner == seat)
        pairs.setdefault(row.pair_index, []).append(score)
    complete = [statistics.mean(scores) for scores in pairs.values() if len(scores) == 2]
    if not complete:
        return {"complete_pairs": 0, "score": None, "ci95": None}
    rng = random.Random(seed)
    draws = sorted(statistics.mean(rng.choices(complete, k=len(complete))) for _ in range(2000)) if len(complete) >= 2 else None
    counts = Counter(complete)
    return {"complete_pairs": len(complete), "score": statistics.mean(complete),
            "ci95": [draws[50], draws[1949]] if draws else None,
            "pentanomial_loss_to_win": [counts[i / 4] for i in range(5)]}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def run(args):
    check_lock(args)
    verify_release()
    if not DATABASE.is_file() or not BELIEF.is_file():
        raise ValueError("XMage card database or DraftZero public belief pool missing. Run tools/draftzero-eval/setup.sh.")
    args.out = args.out.resolve()
    args.checkpoint = args.checkpoint.resolve()
    closed_list_checkpoint(args.checkpoint)
    challenger_log = args.out / "checkpoint-audit.jsonl"
    challenger = [str(SETUP / "dzgw-agent"), "-net", str(args.checkpoint), "-corpus", str(CORPUS),
                  "-mode", args.mode, "-audit", str(challenger_log)] + (["-dirac-lands"] if args.dirac_lands else []) \
        + (["-policy-casts"] if args.policy_casts else [])
    agent = AgentProcess(challenger, startup_timeout_s=60)
    try:
        identity = agent.hello().bot
    finally:
        agent.close()
    args.out.mkdir()
    work = args.out / "work"
    work.mkdir()
    rows = []
    audit = args.out / "draftzero-audit.jsonl"
    clock = {"startup_ms": 120000, "game_start_ms": 120000, "bank_ms": 3600000,
             "increment_ms": 2000, "max_decision_ms": 600000, "engine_step_ms": 120000}
    exe = [sys.executable, str(Path(__file__).resolve())]
    decks = schedule_decks(deck_pool(), args.pairs, args.seed)
    selected = {name: deck_input(name) for pair in decks for name in pair}
    names = public_names()
    missing = {row["name"] for deck in selected.values() for row in deck["decklist"]} - names
    if missing:
        raise ValueError(f"cards missing from fixed public FDN domain: {sorted(missing)}")
    config_json = {
        "schema": "spellbench-tournament-config/v2", "tournament_dir": str(args.out),
        "format": "fdn-limited-bo1", "decks": [selected[name] for name in decks[0]],
        "engine": {"command": [*exe, "_engine", "--work", str(work)]},
        "bots": [
            {"name": identity.name, "version": identity.version, "type": "subprocess",
             "command": challenger, "checkpoint": str(args.checkpoint)},
            {"name": "draftzero-fdn-gnn", "version": f"{REVISION[:12]}-pimc{args.sims}-local",
             "type": "subprocess", "checkpoint": str(MODEL / "model.safetensors"),
             "command": [*exe, "_gnn", "--sims", str(args.sims), "--work", str(work), "--audit", str(audit)]},
        ],
        "pairs_per_matchup": args.pairs, "stats_seed": args.seed, "workers": 1,
        "rules": {"opponent_decklist": "hidden", "mulligan": "none"},
        "extensions": [], "include_self_play": False, "time_control": clock,
    }
    config = TournamentConfig.from_json(config_json)
    fixed_domain = CardNameDomain.from_json(digests.card_name_domain(names))
    receipt = {
        "experiment": args.experiment, "command": sys.argv, "seed": args.seed, "smoke": args.smoke,
        "checkpoint_sha256": sha(args.checkpoint), "draftzero_revision": REVISION,
        "draftzero_sha256": WEIGHTS, "challenger_mode": args.mode, "challenger_dirac_lands": args.dirac_lands, "challenger_policy_casts": args.policy_casts, "skip_invalid": args.skip_invalid, "draftzero_simulations": args.sims,
        "challenger_binary_sha256": sha(SETUP / "dzgw-agent"),
        "arena_commit": subprocess.check_output(["git", "-C", SPELLBENCH, "rev-parse", "HEAD"], text=True).strip(),
        "java_sha256": sha(JAVA), "engine_manifest_sha256": sha(ENGINE / "BUILD-MANIFEST.json"),
        "card_database_sha256": sha(DATABASE),
        "draftzero_belief_sha256": sha(BELIEF),
        "embedded_h2_class_sha256": sha(SETUP / "local-classes/mage/cards/repository/DatabaseUtils.class"),
        "model_build_manifest_sha256": sha(MODEL_BUILD / "BUILD.json"), "tools_sha256": sha(Path(__file__)),
        "split": "confirm", "pool_sha256": sha(POOL), "domain": fixed_domain.to_json(),
        "deck_schedule": decks, "decks": selected, "config": config_json,
    }
    write_json(args.out / "config.json", receipt)
    t0 = time.monotonic()
    seed = RunSecret(hashlib.sha256(f"mtg-rl/draftzero/{args.seed}".encode()).digest())
    entries = {entry.name: entry for entry in runner.registry_entries(config, config)}
    end_error = None
    invalid = []
    try:
        with (args.out / "games.jsonl").open("x", buffering=1) as ledger:
            with (args.out / "diagnostics.jsonl").open("x", buffering=1) as diagnostics:
                engine_pin = schedule.EnginePin()
                # Validate selected decks before their first game. The matcher
                # always exposes the same public FDN domain, regardless of pairing.
                for pair_index, deck_names in enumerate(decks):
                    pair = tuple(DeckSpec.from_json(selected[name], name) for name in deck_names)
                    pair_config = replace(config, decks=pair, pairs_per_matchup=1)
                    setup = schedule.preflight(pair_config, seed, pin=engine_pin)
                    setup = replace(setup, rules=replace(setup.rules, card_name_domain=fixed_domain))
                    for context in schedule.schedule(pair_config, seed):
                        index = pair_index * 2 + context.pair_slot
                        context = replace(context, game_index=index, game_id=seed.game_id(index), pair_index=pair_index)
                        outcome = runner.play_one(config, setup, context, seed.hex(), entries, recording=None)
                        rows.append(outcome.row)
                        print(json.dumps(outcome.row.to_json()), file=ledger)
                        print(json.dumps({"game": index, "diagnostics": outcome.diagnostics,
                                          "violation": outcome.violation,
                                          "remaining_bank_ms": outcome.remaining_bank_ms}), file=diagnostics)
                        print(f"game {index + 1}/{2 * args.pairs}: {outcome.row.classification} {outcome.row.outcome}",
                              flush=True)
                        if outcome.violation is not None or outcome.row.classification != "natural":
                            if not args.skip_invalid:
                                raise RuntimeError(f"game {index + 1} invalid: {outcome.row.reason}")
                            # exp 039: the DraftZero search can fail inside XMage (a Java NullPointerException in
                            # its neural search, a forfeit by agent_error). pair_statistics already scores only
                            # natural games in complete pairs, so the pair is dropped and the run goes on.
                            invalid.append(index)
    except BaseException as exc:
        end_error = str(exc) or type(exc).__name__
        raise
    finally:
        graph_calls = [event["calls"] for event in read_audit(audit) if event.get("event") == "native_graph_calls"]
        checkpoint_games = read_audit(challenger_log)
        cpu = sum(sum(getattr(resource.getrusage(who), key) for key in ("ru_utime", "ru_stime"))
                  for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
        complete = (end_error is None and len(rows) == len(graph_calls) == len(checkpoint_games) == 2 * args.pairs
                    and all(graph_calls) and all(game["scored"] for game in checkpoint_games))
        if args.skip_invalid and end_error is None and len(rows) == 2 * args.pairs:
            complete = True  # receipts can be missing for a game the opponent forfeited; counted below
        if end_error is None and not complete:
            end_error = "one or more games lacked a scoring receipt from both models"
        summary = {
            "complete": complete, "error": end_error, "games": len(rows), "natural_games": sum(
                row.classification == "natural" for row in rows), "draftzero_inferences": sum(graph_calls),
            "checkpoint_decisions_scored": sum(game["scored"] for game in checkpoint_games),
            "checkpoint_translation_fallbacks": sum(game["translation_fallbacks"] for game in checkpoint_games),
            "decisions": sum(row.decision_count for row in rows), "wall_hours": (time.monotonic() - t0) / 3600,
            "cpu_hours": cpu / 3600, "hidden_information": "closed lists and fixed public card domain",
            "invalid_games": invalid, "invalid_reasons": [rows[i].reason for i in invalid if i < len(rows)],
            **pair_statistics(rows, identity.name, args.seed),
        }
        write_json(args.out / "summary.json", summary)
    return 0 if complete else 1


def read_audit(path):
    if not path.exists():
        return []
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser("run", help="evaluate a .dzgw policy against the frozen DraftZero GNN")
    report.add_argument("checkpoint", type=Path)
    report.add_argument("--out", type=Path, required=True, help="new directory under runs/")
    report.add_argument("--experiment", required=True, help="pre-registered experiment ID")
    report.add_argument("--pairs", type=int, default=12)
    report.add_argument("--seed", type=int, default=46004)
    report.add_argument("--sims", type=int, default=100)
    report.add_argument("--mode", choices=("greedy", "sample"), default="greedy")
    report.add_argument("--dirac-lands", action=argparse.BooleanOptionalAction, default=True,
                        help="play the fallback's land drops unasked, as dirac does (exp 030). Default ON since exp "
                             "2026-12-05_039 (g011 greedy 0.538 with vs 0.000 without, paired); --no-dirac-lands "
                             "reproduces pre-039 panels, which understate gym nets")
    report.add_argument("--policy-casts", action="store_true",
                        help="let the checkpoint choose casts offered as payment actions (exp 2026-12-05_038); not comparable with panels run without it")
    report.add_argument("--skip-invalid", action="store_true",
                        help="exp 039: drop a pair with an invalid game (e.g. a DraftZero search crash) and continue")
    report.add_argument("--smoke", action="store_true", help="one pair at two simulations as a setup check")
    commands.add_parser("prepare-database", help="prepare the local XMage card database for setup")
    commands.add_parser("prepare-belief", help="prepare DraftZero's fixed public training-deck prior")
    child = commands.add_parser("_engine", help=argparse.SUPPRESS)
    child.add_argument("--work", type=Path, required=True)
    child = commands.add_parser("_gnn", help=argparse.SUPPRESS)
    child.add_argument("--work", type=Path, required=True)
    child.add_argument("--audit", type=Path, required=True)
    child.add_argument("--sims", type=int, required=True)
    args = parser.parse_args()
    if args.command == "_engine":
        return engine(args)
    if args.command == "_gnn":
        return graph_bot(args)
    if args.command == "prepare-database":
        return prepare_database()
    if args.command == "prepare-belief":
        return prepare_belief()
    if args.smoke:
        args.pairs, args.sims = 1, 2
    if args.pairs < 1 or not 2 <= args.sims <= 1000 or args.seed < 0:
        parser.error("expected at least one pair, 2–1000 simulations and a nonnegative seed")
    if not args.out.resolve().is_relative_to(ROOT / "runs"):
        parser.error("--out must be under this workspace's runs directory")
    with (ROOT / "experiments/INDEX.tsv").open() as stream:
        registrations = {row["exp_id"]: row for row in csv.DictReader(stream, delimiter="\t")}
    if registrations.get(args.experiment, {}).get("status") not in {"planned", "running"}:
        parser.error("--experiment must be a planned or running experiment in experiments/INDEX.tsv")
    try:
        return run(args)
    except (OSError, ValueError, RuntimeError, TournamentError) as exc:
        parser.exit(1, f"DraftZero evaluation: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())

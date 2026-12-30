"""Play or summarize the full local Spellbench Foundations reference panel for a4."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

from reference_runtime import GNN, GNN_VERSION, MAD, python_paths, sha


ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "runs/a4-spellbench/reference"
EXPERIMENT = "2026-12-11_088_a4-fdn-reference-panel"
MODES = ("a4-raw", "a4-playout")
REFERENCES = ("heuristic", GNN, MAD)
WEIGHTS = ROOT / "organic/runs/074-a4/A/final.orgw"
ANCHOR_DECK = ROOT / "draft-zero/data/gorge/decks/FDN_top_02581_UR.json"
PLAYOUTS = 144
PRIOR_SIZE = 28366
WALL_HOURS = 48
CPU_HOURS = 96


def dump(path, doc):
    temporary = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(doc, indent=2) + "\n")
    temporary.replace(path)


def rows(path):
    if path.exists():
        with path.open() as stream:
            yield from (json.loads(line) for line in stream if line.endswith("\n"))


def setup_config(ref, out, workers):
    config = json.loads((ref / "published-config.json").read_text())
    if config["opponent_panel"] != list(REFERENCES) or config["pairs_per_matchup"] != 64 or len(config["deck_pool"]) != 16:
        raise ValueError("unexpected published Foundations panel")
    if sha(WEIGHTS) != "5737a34818349237a71b2ba5a88c368da142d0d1c365b1fcb0172081d597052c":
        raise ValueError("wrong a4 checkpoint")
    runtime = [sys.executable, str(Path(__file__).with_name("reference_runtime.py"))]

    def command(mode):
        return [*runtime, mode, "--reference", str(ref), "--work", str(out / "work")]

    for bot in config["bots"]:
        if bot["type"] == "builtin":
            continue
        for key in ("evaluation_identity", "evaluation_inputs", "best_effort_isolation"):
            bot.pop(key, None)
        if bot["name"] == GNN:
            bot.update(command=command("gnn"), version=GNN_VERSION + "-macos",
                       checkpoint=str(ref / "native-model/model.safetensors"))
        elif bot["name"] == MAD:
            bot.update(command=command("mad"))
        else:
            raise ValueError(f"unexpected reference {bot['name']}")

    for bot, playouts in zip(MODES, (0, PLAYOUTS)):
        belief = PRIOR_SIZE if playouts else 0
        cmd = [str(ref.parent / "agent"), "-weights", str(WEIGHTS), "-deck", str(ANCHOR_DECK),
               "-cards", str(ROOT / "gorge-organic/.cards"), "-audit", str(out / f"{bot}.jsonl"),
               "-playouts", str(playouts), "-threads", "1", "-belief-decks", str(belief)]
        if playouts:
            cmd.extend(("-belief-pool", str(ROOT / "draft-zero/data/gorge/pool.tsv")))
        config["bots"].append({"name": bot, "version": f"0.1.0/k{playouts}-t1-b{belief}-gfalse",
                               "type": "subprocess", "command": cmd, "checkpoint": str(WEIGHTS)})
    config.pop("evaluation_engine_identity")
    config.update(engine={"command": command("engine")}, tournament_dir=str(out), workers=workers,
                  matchups=[[bot, reference] for bot in MODES for reference in REFERENCES],
                  evaluation_version="fdn-panel-v1.0.0-local-macos")
    return config


def cpu_seconds():
    usage = [resource.getrusage(kind) for kind in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    return sum(item.ru_utime + item.ru_stime for item in usage)


def play(args):
    from spellbench.arena import runner, schedule
    from spellbench.arena.config import TournamentConfig
    from spellbench.run_secret import RunSecret

    out, ref = args.out, args.reference
    out.mkdir(parents=True, exist_ok=True)
    ledger = out / "games.jsonl"
    old = list(rows(ledger))
    doc = setup_config(ref, out, args.workers)
    if old and json.loads((out / "config.json").read_text()) != doc:
        raise ValueError("resumed configuration differs from the recorded run")
    dump(out / "config.json", doc)
    config = TournamentConfig.from_json(doc)
    secret = RunSecret(hashlib.sha256(f"{EXPERIMENT}/{doc['stats_seed']}/{args.mode}".encode()).digest())
    t0, c0 = time.monotonic(), cpu_seconds()
    previous = list(rows(out / "segments.jsonl"))
    prior_wall = sum(item["wall_seconds"] for item in previous)
    prior_cpu = sum(item["cpu_seconds"] for item in previous)
    contexts = schedule.schedule(config, secret)
    scheduled = Counter((game.matchup_index, game.decks[0].catalog_id) for game in contexts)
    if len(contexts) != 768 or len(scheduled) != 96 or set(scheduled.values()) != {8}:
        raise ValueError("expected eight games per deck per matchup on the published panel")
    if args.mode == "probe":
        contexts = [game for game in contexts if game.pair_index == 0 and game.pair_slot == 0]

    completed = {receipt["game"]["game_index"]: receipt for receipt in old}
    if len(completed) != len(old) or any(receipt["violation"] for receipt in old):
        raise ValueError("duplicate ledger entry or a prior validator violation")
    expected = {game.game_index: game.game_id for game in contexts}
    if any(expected.get(index) != receipt["game"]["game_id"] for index, receipt in completed.items()):
        raise ValueError("resumed schedule does not match completed games")

    setup = schedule.preflight(config, secret)
    published = json.loads((ref / "published-manifest.json").read_text())
    information = published["information_rules"]
    checks = {"engine": (setup.engine.to_json(), published["engine"]),
              "decks": ([deck.ledger().to_json() for deck in setup.decks.values()], published["resolved_decks"]),
              "information rules": (setup.rules.to_json(), information["rules"]),
              "observations": (setup.profile.to_json()["observation"], information["observation"])}
    for label, (actual, wanted) in checks.items():
        if actual != wanted:
            raise ValueError(f"local preflight differs from the published {label}: {actual!r}")
    preflight = {"run_secret": secret.hex(), **{k: a for k, (a, _) in checks.items()},
                 "a4_executable_sha256": sha(ref.parent / "agent"),
                 "local_runtime": json.loads((ref / "local-runtime.json").read_text())}
    if old and preflight != json.loads((out / "preflight.json").read_text()):
        raise ValueError("the local runtime changed since the last game")
    dump(out / "preflight.json", preflight)
    entries = {entry.name: entry for entry in runner.registry_entries(config, config)}
    # Spread the first and last results across the six matchups. Spellbench still assigns all seeds and seats.
    pending = iter(sorted((g for g in contexts if g.game_index not in completed),
                          key=lambda g: (g.pair_index, g.matchup_index, g.pair_slot)))
    pin = setup.engine.to_json()
    error = None
    print(f"Preflight passed. Resuming at {len(completed)}/{len(contexts)} games.", flush=True)
    try:
        with ledger.open("a", buffering=1) as stream, ThreadPoolExecutor(max_workers=args.workers) as pool:
            live = set()

            def submit():
                game = next(pending, None)
                if game is not None:
                    live.add(pool.submit(runner.play_one, config, setup, game, secret.hex(), entries, recording=None))

            for _ in range(args.workers):
                submit()
            while live:
                done, live = wait(live, return_when=FIRST_COMPLETED)
                for future in done:
                    result = future.result()
                    game = result.row.to_json()
                    if result.engine != pin or result.violation:
                        error = "engine identity changed or validator reported a violation"
                    if game["classification"] == "halted" and game["step_count"] == 0:
                        error = "engine or launch failed before the game began"
                    record = {"game": game, "violation": result.violation, "diagnostics": result.diagnostics}
                    stream.write(json.dumps(record) + "\n")
                    os.fsync(stream.fileno())
                    completed[game["game_index"]] = record
                    print(f"{len(completed)}/{len(contexts)} {game['game_id']} "
                          f"{game['classification']} {game['reason']}", flush=True)
                    if time.monotonic() - t0 + prior_wall > WALL_HOURS * 3600 or cpu_seconds() - c0 + prior_cpu > CPU_HOURS * 3600:
                        error = "registered compute budget reached"
                    if not error:
                        submit()
            if error:
                raise RuntimeError(error)
    finally:
        with (out / "segments.jsonl").open("a") as stream:
            print(json.dumps({"wall_seconds": time.monotonic() - t0, "cpu_seconds": cpu_seconds() - c0}), file=stream)
        summarize(out)


def coverage(receipts):
    counts = {field: sum(row[field] for row in receipts) for field in ("search", "raw", "forced", "simulations")}
    fallbacks = Counter()
    for row in receipts:
        fallbacks.update(row.get("search_fallbacks", {}))
    choices = counts["search"] + counts["raw"]
    return {**counts, "receipts": len(receipts), "fallbacks": dict(fallbacks),
            "search_share_of_choices": counts["search"] / choices if choices else None,
            "search_share_of_all": counts["search"] / (choices + counts["forced"]) if choices + counts["forced"] else None}


def summarize(out):
    from spellbench.arena import ratings, store
    from spellbench.arena.leaderboard import rating_bootstrap_seed

    config = json.loads((out / "config.json").read_text())
    games = list(rows(out / "games.jsonl"))
    keys = sorted({store.canonical_bytes(row["game"]["decks"][0]) for row in games})
    deck_index = {key: index for index, key in enumerate(keys)}
    draws = ratings.deck_block_draws(len(keys), rating_bootstrap_seed(config["stats_seed"]),
                                    config["bootstrap_replicates"]) if len(keys) > 1 else None
    audit = {bot: {row["game_id"]: row for row in rows(out / f"{bot}.jsonl")} for bot in MODES}
    result = []
    for index, (bot, opponent) in enumerate(config["matchups"]):
        match = [record["game"] for record in games if record["game"]["matchup_index"] == index]
        scores, pairs, deck_of = Counter(), defaultdict(list), {}
        for game in match:
            if game["classification"] not in ("natural", "forfeit"):
                continue
            won = next(seat["seat"] for seat in game["seats"] if seat["name"] == bot) == game["winner"]
            score = 0.5 if game["outcome"] == "draw" else int(won)
            scores[score] += 1
            pairs[game["pair_index"]].append(score)
            deck_of[game["pair_index"]] = store.canonical_bytes(game["decks"][0])
        paired = [key for key, scores_for_pair in pairs.items() if len(scores_for_pair) == 2]
        by_deck = defaultdict(list)
        breakdown = Counter()
        for key in paired:
            score = sum(pairs[key]) / 2
            by_deck[deck_of[key]].append(score)
            breakdown[score] += 1
        paired_score = sum(sum(by_deck[deck]) for deck in by_deck) / len(paired) if paired else None
        interval = None
        if draws and paired:
            sample = ratings.MatchupPairs(a_id=bot, b_id=opponent,
                                         pair_totals=tuple(round(sum(pairs[key]) * 2) for key in paired),
                                         pair_blocks=tuple(deck_index[deck_of[key]] for key in paired))
            ci = ratings.deck_block_score_interval(sample, draws, len(keys))
            if ci.lower is not None:
                interval = [float(ci.lower), float(ci.upper)]
        result.append({"bot": bot, "opponent": opponent, "games": len(match), "pairs": len(paired),
                       "games_by_class": dict(Counter(game["classification"] for game in match)),
                       "wins": scores[1], "draws": scores[0.5], "losses": scores[0], "score": paired_score,
                       "ci95": interval,
                       "pair_breakdown": [breakdown[score] for score in (1, 0.75, 0.5, 0.25, 0)],
                       "a4": coverage([audit[bot][game["game_id"]] for game in match if game["game_id"] in audit[bot]])})
    segments = list(rows(out / "segments.jsonl"))
    complete = len(games) == 768
    summary = {"complete": complete, "games": len(games), "validation_violations": sum(bool(row["violation"]) for row in games),
               "wall_seconds": sum(row["wall_seconds"] for row in segments),
               "cpu_seconds": sum(row["cpu_seconds"] for row in segments), "matchups": result,
               "coverage": {bot: coverage([audit[bot][row["game"]["game_id"]] for row in games
                                            if row["game"]["game_id"] in audit[bot]]) for bot in MODES}}
    if complete:
        from spellbench.arena import schedule, validity
        from spellbench.arena.config import TournamentConfig
        from spellbench.arena.ledger import LedgerRow
        from spellbench.run_secret import RunSecret

        parsed = TournamentConfig.from_json(config)
        secret = RunSecret.from_hex(json.loads((out / "preflight.json").read_text())["run_secret"])
        summary["validity"] = validity.evaluate(parsed, schedule.schedule(parsed, secret),
                                                [LedgerRow.from_json(row["game"]) for row in games], run_label=EXPERIMENT)
    dump(out / "summary.json", summary)
    return summary


def record_result(out, exit_code):
    """Leave a write-up even if the long local run finishes outside the chat."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import audit

    path = ROOT / "experiments" / f"{EXPERIMENT}.md"
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {"games": 0, "complete": False}
    valid = summary.get("validity", {}).get("verdict") == "pass"
    status = "crash" if exit_code else "diagnostic" if summary["complete"] and valid else "inconclusive"
    report = ["", "## Local panel result", "",
              f"Recorded {summary['games']}/768 games. Process exit code {exit_code}."]
    if "wall_seconds" in summary:
        report.extend([f"Elapsed {summary['wall_seconds'] / 3600:.2f} wall-hours and "
                       f"{summary['cpu_seconds'] / 3600:.2f} CPU-hours. Validator violations {summary['validation_violations']}.",
                       "", f"Published panel completion thresholds: {'pass' if valid else 'unmet'}.",
                       "", "| a4 setting | Opponent | Games | Pairs | W–D–L | Score (95% CI) | Pair breakdown | "
                       "Search / choices | Search / all | Play-outs | Audited games |",
                       "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for item in summary["matchups"]:
            cov = item["a4"]
            score = f"{item['score']:.1%}" if item["score"] is not None else "—"
            if item["ci95"]:
                score += " (" + " to ".join(f"{p:.1%}" for p in item["ci95"]) + ")"
            report.append(f"| {item['bot']} | {item['opponent']} | {item['games']} | {item['pairs']} | "
                          f"{item['wins']}–{item['draws']}–{item['losses']} | {score} | {item['pair_breakdown']} | "
                          f"{cov['search']}/{cov['raw'] + cov['search']} | "
                          f"{cov['search']}/{cov['forced'] + cov['raw'] + cov['search']} | "
                          f"{cov['simulations']} | {cov['receipts']} |")
        report.extend(["", "Pair breakdown orders the two-game scores as 2, 1.5, 1, 0.5, 0 points. "
                       "Forfeits count as losses, as on the published panel. The machine-readable summary includes "
                       "game classifications and fallback reasons for each matchup."])
    report.extend(["", f"Verdict `{status}`. See `panel/summary.json` and `panel/games.jsonl` for the per-matchup and per-game record.", ""])
    with audit.registry_lock():
        original = path.read_text()
        sections = original.split("\n## Local panel result\n", 1)
        path.write_text(sections[0].rstrip() + "\n" + "\n".join(report))
    observed = f"{summary['games']}/768 games"
    if summary.get("complete") and valid:
        draftzero = [row for row in summary["matchups"] if row["opponent"] == GNN]
        observed += f", DraftZero raw {draftzero[0]['score']:.1%}, search {draftzero[1]['score']:.1%}"
        rate = summary["coverage"]["a4-playout"]["search_share_of_choices"]
        if rate is not None:
            observed += f", search ran on {rate:.1%} of non-forced decisions"
    subprocess.run([sys.executable, str(ROOT / "experiments/audit.py"), "set", EXPERIMENT,
                    f"status={status}", f"games={summary['games']}", f"observed={observed}"], check=True)


def reservation(action):
    """Use the experiment registry lock when reading or changing the shared CPU table."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import audit

    path = ROOT / "experiments/LOCKS.tsv"
    track = "eval-a4-fdn-reference"
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with audit.registry_lock():
        header, locks = audit.read_tsv(path)
        active = [row for row in locks if row[2] == "ACTIVE"]
        if action == "claim":
            if active:
                return ", ".join(f"{row[0]} ({row[3]})" for row in active)
            locks.append([track, "Codex", "ACTIVE", EXPERIMENT, "-", now, now,
                          "runs/a4-spellbench/reference/panel/", "machine (two local Spellbench games at a time)",
                          f"Panel queue PID {os.getpid()}"])
        else:
            row, = [r for r in active if r[0] == track]
            row[6] = now
            if action == "release":
                row[2] = "RELEASED"
                row[-1] = "Panel process exited. See its experiment report and summary."
        audit.write_tsv(path, header, locks)
    return None


def queue(args):
    probe = json.loads((args.reference / "probe/summary.json").read_text())
    if (probe["validation_violations"]
            or not all(row["games_by_class"] == {"natural": 1} and row["a4"]["receipts"] == 1
                       for row in probe["matchups"])
            or probe["coverage"]["a4-playout"]["search"] == 0):
        raise ValueError("the six-matchup preflight probe must finish naturally with evidence of a4 search")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / ".queue.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        last = None
        while blockers := reservation("claim"):
            if blockers != last:
                print(f"Waiting for the CPU reservation held by {blockers}", flush=True)
                last = blockers
            time.sleep(30)
        command = [str(ROOT / "experiments/run_logged.sh"), EXPERIMENT, "panel", "--", sys.executable,
                   str(Path(__file__).resolve()), "play", "--out", str(args.out), "--reference", str(args.reference),
                   "--workers", str(args.workers)]
        try:
            with subprocess.Popen(command) as child:
                while True:
                    try:
                        exit_code = child.wait(timeout=1800)
                        break
                    except subprocess.TimeoutExpired:
                        reservation("heartbeat")
            record_result(args.out, exit_code)
            return exit_code
        finally:
            reservation("release")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("probe", "play", "queue", "summary"))
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    args.reference = args.reference.resolve()
    args.out = (args.out or args.reference / ("probe" if args.mode == "probe" else "panel")).resolve()
    sys.path[:0] = python_paths(args.reference, host=True)
    if args.mode == "summary":
        print(json.dumps(summarize(args.out), indent=2))
        return 0
    if args.mode == "queue":
        return queue(args)
    return play(args)


if __name__ == "__main__":
    raise SystemExit(main())

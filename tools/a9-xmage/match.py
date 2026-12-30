"""One of our bots against XMage's minimax bot "Mad", in XMage, on Foundations: a9 (exp 329), c1 (exp 367).

  match.py play --runtime RT --agent BIN --root DIR --out OUT --work TMP --arm raw|search [--bot c1] [--from I --to J] [--workers N] [--hours H]
  match.py read --out OUT [OUT ...] [--against OUT ...]     --against: the other arm, for the difference

A private local match with Spellbench's open-source host: nothing is submitted anywhere. XMage's engine is the
referee, the host asks each bot through its v2 protocol, and its validator checks every game. The decks are the 16 of
the public panel fdn-panel-v1, mirrored; a pair is one deck pairing played twice with the seats swapped. The host shuffles every game afresh, so a pair
does not cancel the luck of the draw as our own matches do. The panel's rules,
clocks and decision limits are kept, so that Mad plays as it was published. Pair i's deck, deal and seeds follow from
the run secret alone, so shards of any size make up one match. A game that is cut off by --hours is not recorded, and
a pair counts only when both its games are in the ledger.

Game k has the same shuffles in both arms, so their difference is read pair by pair.

arms: raw = the bot's network and opening rules without search; search = the bot as crowned. a9's settings are below; a
later bot's come from its settings file, organic/bots/resolved/NAME.json. Both bots play the same deals (SEED).
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

MAD = "xmage-mad7-fair-s5"
SEED = 32921
MAX_BAD = 15  # games a part that broke off or broke a rule check before it stops itself. Exp 329 had 3: ten of a9's 1,933
#               searched games ran into the host's ten minutes a choice, which count here and stopped a part
PAIRS = 1008  # planned for each arm: 63 deals of each deck
DECKS = 16
HERE = Path(__file__).resolve().parent
NET = "organic/runs/305-crown-206/final/net.orgw"
OPEN = "organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json"
BOTTOM = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
NET_SHA = "b4455248"
POOL = "draft-zero/data/gorge/pool.tsv"
DECK = "draft-zero/data/gorge/decks/FDN_top_02581_UR.json"
BELIEF = 28366
SEARCH = ["-playouts", "56", "-stop-z", "2", "-stop-eq", "0.005", "-stop-step", "8", "-playout-tau", "0.0067",
          "-look-tau", "0.03", "-look-k", "1", "-cache-mb", "4", "-look-cache-mb", "4"]
RESOLVED = "organic/bots/resolved/{}.json"
CUT = {"organic/bots/345/avg5.orgw": ("organic/bots/345/fdn/avg5-fdn.orgw", "121662f4")}  # a joint network cut to
#                                                             Foundations (the same moves; play/battlesphere.json)
# The settings file's names -> organic.ArenaConfig's, for the adapter's -bundle. A name in neither list stops the match.
FIELDS = {"playout": "Playout", "playout_stop_z": "StopZ", "playout_stop_eq": "StopEq", "playout_stop_step": "StopStep",
          "playout_tau": "PlayoutTau", "playout_look_tau": "LookTau", "playout_look_k": "LookK", "look_ext": "LookExt",
          "look_ext_combat_cap": "LookExtCombatCap", "look_ext_rule": "LookExtRule", "playout_drop_z": "DropZ",
          "playout_max_asks": "MaxAsks", "cache_key128": "CacheKey128", "unbiased_deal": "UnbiasedDeal",
          "seen_worlds": "SeenWorlds", "stall_skip": "StallSkip", "opp_belief": "Belief",
          "all_options": "AllOptions", "keep_hand": "KeepHand"}
FIXED = {"playout_turns": 2, "playout_depth": 40, "playout_cap": 16}  # what the adapter's search always uses


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def rows(path):
    if path.exists():
        with path.open() as f:
            yield from (json.loads(line) for line in f if line.endswith("\n"))


def bot(a):
    """The bot's files, and for a later bot than a9 the adapter's settings for this arm."""
    if a.bot == "a9":
        return {"net": NET, "net_sha": NET_SHA, "open": OPEN, "bottom": BOTTOM}, None
    doc = json.loads((a.root / RESOLVED.format(a.bot)).read_text())["sets"]["fdn"]
    lists = doc["imagined_opponents"]["lists"]
    if lists != [POOL]:
        raise SystemExit(f"{a.bot} imagines decks of {lists}, not {POOL}")
    net, sha_ = CUT[doc["files"]["net"]["path"]]
    for f in ("open_rule", "bottom_rule"):
        if sha(a.root / doc["files"][f]["path"]) != doc["files"][f]["sha256"]:
            raise SystemExit(f"not {a.bot}'s {f}")
    full = doc["settings"]
    for k, v in FIXED.items():
        if full[k] != v:
            raise SystemExit(f"{a.bot} has {k} {full[k]}; the adapter's search uses {v}")
    use = {k: v for k, v in full.items() if k not in FIXED} if a.arm == "search" else doc["without_search"]
    more = {"PlCtr": True} | {FIELDS[k]: v for k, v in use.items()}  # PlCtr: a joint network reads the counters on players
    if a.arm == "search":
        more.update(CacheMB=4, LookCacheMB=4, BeliefPool=str(a.root / POOL))  # caches: speed only
    return {"net": net, "net_sha": sha_, "open": doc["files"]["open_rule"]["path"],
            "bottom": doc["files"]["bottom_rule"]["path"]}, more


def settings(a):
    """One hash of the bot's rule files and settings, without this machine's paths."""
    use, more = bot(a)
    doc = [{k: v for k, v in (more or {}).items() if k != "BeliefPool"}, *(sha(a.root / use[k]) for k in ("open", "bottom"))]
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def config(a, out):
    doc = json.loads((a.runtime / "panel/config.json").read_text())
    if len(doc["deck_pool"]) != DECKS:
        raise SystemExit("not the published Foundations panel")
    mad, = (b for b in doc["bots"] if b["name"] == MAD)
    for key in ("evaluation_identity", "evaluation_inputs", "best_effort_isolation"):
        mad.pop(key, None)
    launch = [sys.executable, str(HERE / "launch.py")]
    where = ["--runtime", str(a.runtime), "--work", str(a.work.resolve())]
    mad["command"] = [*launch, "mad", *where]
    root = a.root.resolve()
    use, more = bot(a)
    if not sha(root / use["net"]).startswith(use["net_sha"]):
        raise SystemExit(f"not {a.bot}'s network")
    cmd = [str(a.agent), "-name", a.bot, "-weights", str(root / use["net"]), "-deck", str(root / DECK),
           "-cards", str(root / "gorge-organic/.cards"), "-audit", str(out / "audit.jsonl"), "-threads", "1",
           "-open-rule", str(root / use["open"]), "-bottom-rule", str(root / use["bottom"])]
    if more is not None:
        (out / "bundle.json").write_text(json.dumps(more, indent=1) + "\n")
        cmd += ["-bundle", str(out / "bundle.json")]
    elif a.arm == "search":
        cmd += [*SEARCH, "-belief-decks", str(BELIEF), "-belief-pool", str(root / POOL)]
    version = "0.1.0/k0-t1-b0-gfalse-tau0-look0.0-opentrue-bottomtrue" if a.arm == "raw" else \
        f"0.1.0/k56-t1-b{BELIEF}-gfalse-z2-eq0.005-s8-tau0.0067-look0.03.1-opentrue-bottomtrue"
    if more is not None:
        version = hello(cmd)
    name = a.bot + ("-raw" if a.arm == "raw" else "-playout")
    me = {"name": name, "version": version, "type": "subprocess", "command": cmd,
          "checkpoint": str(root / use["net"])}
    doc.pop("evaluation_engine_identity")
    doc.update(engine={"command": [*launch, "engine", *where]}, tournament_dir=str(out), workers=a.workers,
               bots=[me, mad], opponent_panel=[MAD], matchups=[[name, MAD]], rating_anchor=MAD, pairs_per_matchup=PAIRS,
               stats_seed=SEED, evaluation_version="myr-329-local")
    return doc


def hello(cmd):
    """The version the adapter says it is; the host wants it in the bot's entry."""
    ask = json.dumps({"request_type": "hello", "protocol": "spellbench/v2", "request_id": "1"}) + "\n"
    got = subprocess.run(cmd, input=ask, text=True, stdout=subprocess.PIPE, check=True).stdout
    return json.loads(got.splitlines()[0])["bot"]["version"]


def play(a):
    from spellbench.arena import runner, schedule
    from spellbench.arena.config import TournamentConfig
    from spellbench.run_secret import RunSecret

    t0 = time.monotonic()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    doc = config(a, out)
    cfg = TournamentConfig.from_json(doc)
    if a.quick:
        first = cfg.preflight_deck_pairs()[:1]
        type(cfg).preflight_deck_pairs = lambda self: first
    seed = SEED + a.quick  # a trial never plays the match's own deals
    secret = RunSecret(hashlib.sha256(f"myr/329/{seed}".encode()).digest())
    games = [g for g in schedule.schedule(cfg, secret) if a.first <= g.pair_index < a.last]
    if len(games) != 2 * (a.last - a.first):
        raise SystemExit("the schedule does not hold those pairs")
    setup = schedule.preflight(cfg, secret)
    published = json.loads((a.runtime / "panel/manifest.json").read_text())
    want = {json.dumps(d, sort_keys=True) for r in rows(a.runtime / "panel/matches.jsonl") for d in r["decks"]}
    if {json.dumps(d.ledger().to_json(), sort_keys=True) for d in setup.decks.values()} != want:
        raise SystemExit("the decks differ from the published panel's")
    if setup.engine.to_json() != published["engine"]:
        raise SystemExit("the engine is not the published panel's")
    info = published["information_rules"]
    if setup.rules.to_json() != info["rules"] or setup.profile.to_json()["observation"] != info["observation"]:
        raise SystemExit("the information rules differ from the published panel's")
    meta = {"arm": a.arm, "seed": seed, "settings_sha256": settings(a), "agent_sha256": sha(a.agent), "net_sha256": sha(a.root / bot(a)[0]["net"]),
            "engine": setup.engine.to_json(),
            "db_sha256": sha(a.runtime / "cards.h2.mv.db"), "python": sys.version.split()[0]}
    ledger = out / "games.jsonl"
    done = {r["game"]["game_index"] for r in rows(ledger)}
    if (out / "meta.json").exists() and json.loads((out / "meta.json").read_text()) != meta:
        raise SystemExit("the bots or the engine changed since this folder's first games")
    (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    entries = {e.name: e for e in runner.registry_entries(cfg, cfg)}
    todo = iter([g for g in games if g.game_index not in done])  # both games of a pair follow each other
    pin, bad, n = setup.engine.to_json(), 0, len(done)
    print(f"329 {a.arm}: {len(done)}/{len(games)} games done, ready after {time.monotonic() - t0:.0f} s", flush=True)

    def one(g):
        t = time.monotonic()
        return runner.play_one(cfg, setup, g, secret.hex(), entries, recording=None), time.monotonic() - t

    with ledger.open("a", buffering=1) as f, ThreadPoolExecutor(a.workers) as pool:
        live = set()

        def submit():
            if time.monotonic() - t0 > a.hours * 3600 or bad > MAX_BAD:
                return
            g = next(todo, None)
            if g is not None:
                live.add(pool.submit(one, g))

        for _ in range(a.workers):
            submit()
        while live:
            ready, live_ = wait(live, return_when=FIRST_COMPLETED)
            live = set(live_)
            for fut in ready:
                try:
                    r, secs = fut.result()
                except Exception:  # one game's failure to start or stop must not cost the shard; a rerun plays it
                    traceback.print_exc()
                    bad += 1
                    submit()
                    continue
                g = r.row.to_json()
                if r.engine != pin or r.violation or g["classification"] != "natural":
                    bad += 1
                f.write(json.dumps({"game": g, "violation": r.violation, "diagnostics": r.diagnostics,
                                    "seconds": round(secs, 1)}) + "\n")
                f.flush()
                os.fsync(f.fileno())
                n += 1
                print(f"{n}/{len(games)} {g['game_id']} {g['classification']} {g['reason']} {secs:.0f} s", flush=True)
                submit()
    summary = read([out])
    (out / "result.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("decks", "pair_scores")}, indent=1), flush=True)
    if bad > MAX_BAD:
        raise SystemExit(f"stopped: more than {MAX_BAD} games were not natural or broke a rule check")


def difference(x, y):
    """x's score less y's on the pairs both played: (pairs, mean, 95% half-width)."""
    d = [x[i] - y[i] for i in x if i in y]
    m = sum(d) / len(d)
    return {"pairs": len(d), "difference": m, "ci95": 1.96 * math.sqrt(sum((v - m) ** 2 for v in d) / (len(d) - 1) / len(d))}


def read(outs):
    """The match so far over any number of shard folders of one arm. Unnatural games count as the host scored them."""
    games, audit, metas = {}, {}, []
    for out in outs:
        metas.append(json.loads((out / "meta.json").read_text()))
        for r in rows(out / "games.jsonl"):
            if r["game"]["game_id"] in games:
                raise SystemExit("one game twice")
            games[r["game"]["game_id"]] = r
        for r in rows(out / "audit.jsonl"):
            audit[r["game_id"]] = r
    if len({json.dumps([m["arm"], m["seed"], m.get("settings_sha256"), m["agent_sha256"], m["net_sha256"], m["engine"]]) for m in metas}) != 1:
        raise SystemExit("the folders are not one match")
    pairs, deck, classes, outcomes = defaultdict(dict), {}, Counter(), Counter()
    for r in games.values():
        g = r["game"]
        classes[g["classification"]] += 1
        if g["classification"] not in ("natural", "forfeit"):
            continue
        me, = (s["seat"] for s in g["seats"] if s["name"] != MAD)
        score = 0.5 if g["outcome"] == "draw" else float(g["winner"] == me)
        outcomes[score] += 1
        pairs[g["pair_index"]][me] = score
        deck[g["pair_index"]] = g["decks"][0]["catalog_id"] if "catalog_id" in g["decks"][0] else json.dumps(g["decks"][0])
    full = {i: sum(p.values()) / 2 for i, p in pairs.items() if len(p) == 2}
    n = len(full)
    mean = sum(full.values()) / n if n else None
    sd = math.sqrt(sum((x - mean) ** 2 for x in full.values()) / (n - 1)) if n > 1 else None
    by = defaultdict(list)
    for i, x in full.items():
        by[deck[i]].append(x)
    kinds, why, tot = Counter(), Counter(), Counter()
    for r in audit.values():
        kinds.update(r.get("kinds") or {})
        why.update(r.get("search_fallbacks") or {})
        tot.update({k: r[k] for k in ("forced", "raw", "native", "search", "simulations")})
    choices = tot["raw"] + tot["native"] + tot["search"]
    secs = [r["seconds"] for r in games.values()]
    return {"arm": metas[0]["arm"], "games": len(games), "classes": dict(classes),
            "violations": sum(bool(r["violation"]) for r in games.values()), "pairs": n, "score": mean, "pair_sd": sd,
            "ci95": [mean - 1.96 * sd / math.sqrt(n), mean + 1.96 * sd / math.sqrt(n)] if sd is not None else None,
            "wins_draws_losses": [outcomes[1.0], outcomes[0.5], outcomes[0.0]],
            "seconds_per_game": sum(secs) / len(secs) if secs else None,
            "coverage": {**tot, "audited_games": len(audit), "native_share": (choices - tot["raw"]) / choices if choices else None,
                         "search_share": tot["search"] / choices if choices else None,
                         "kinds": dict(sorted(kinds.items())), "fallbacks": dict(why.most_common(40))},
            "pair_scores": {str(i): full[i] for i in sorted(full)},
            "decks": {d: [round(sum(v) / len(v), 3), len(v)] for d, v in sorted(by.items())}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("play")
    p.add_argument("--runtime", type=Path, required=True)
    p.add_argument("--agent", type=Path, required=True)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True, help="scratch: a 270 MB card database per process, and Mad's logs")
    p.add_argument("--arm", choices=("raw", "search"), required=True)
    p.add_argument("--bot", choices=("a9", "c1"), default="a9")
    p.add_argument("--from", dest="first", type=int, default=0)
    p.add_argument("--to", dest="last", type=int, default=16)
    p.add_argument("--workers", type=int, default=os.cpu_count())
    p.add_argument("--quick", action="store_true", help="a trial: start the engine for one deck, not all 16, first")
    p.add_argument("--hours", type=float, default=11)
    r = sub.add_parser("read")
    r.add_argument("--out", type=Path, nargs="+", required=True)
    r.add_argument("--against", type=Path, nargs="+")
    a = ap.parse_args()
    if a.mode == "read":
        got = read(a.out)
        if a.against:
            other = read(a.against)
            got[f"minus_{other['arm']}"] = difference(got["pair_scores"], other["pair_scores"])
        got.pop("pair_scores")
        got["verdict"] = "a measurement: nothing is adopted or dropped on it"  # the queue asks every reading for one
        print(json.dumps(got, indent=1))
        return
    a.runtime, a.agent = a.runtime.resolve(), a.agent.resolve()
    sys.path[:0] = [str(a.runtime / "host/python"), str(a.runtime / "host/python/tools")]
    play(a)


if __name__ == "__main__":
    main()

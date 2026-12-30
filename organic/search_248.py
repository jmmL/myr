"""Exp 248: does search work on MH3? (experiments/2026-12-20_248_mh3-search-readiness.md)

Library: gorge claude/248 (organic/run_248.sh build -> organic/liborganic-248.dylib) = 245's merged engine (MH3 union
pool, card inputs, panic stop) + 268's patch + per-set closed lists (belief248.go, Config opp_belief_pools).

Match: model 0 = the MH3 model (239's J2 unless --net) with a8's cheap search (cap 64 worlds, stop rule z 2 / eq
0.005, tau 0.0067, 2 turns / 40 decisions, 202's look-ahead imagined games tau 0.03 k 1, answer cache) vs the same
model raw (model 1), seat-swapped pairs on MH3 held-out decks (random pairs). 200's opening rules are left out: they
were fitted on a7's FDN openings (CROWNED_BOT.md), so both seats open raw. The search deals its imagined opponents
from per-set closed lists (--pools: MH3 then FDN), so an MH3 game deals MH3 lists.

A pair the engine refuses to build never ends and is dropped and counted. The card table of a searched matchup also holds
every imagined opponent deck, so MH3's full closed list, which has card pairs with unverified rules, got every pair refused
(first smoke: 8 of 8). belief_pool leaves those decks out, as exp 294 does. About 1 real pair in 6 is still refused. The
run fails when more pairs are refused than played, checked after every chunk.
Reports: paired score + 95% range, [sweep, split, loss], refused pairs, engine panics per game (gate < 0.2%), the
searched seat's mean / p95 / p99 ms per searched move (per-move histogram, 50 ms bins), cores used.

  search_248.py match --pairs 500 [--hours H] [--out DIR]   resumable chunks of --chunk pairs -> DIR/result.json
  search_248.py read [--out DIR]
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
MH3 = ROOT / "draft-zero/data/gorge-mh3/pool.tsv"
FDN = ROOT / "draft-zero/data/gorge/pool.tsv"
J2 = ROOT / "organic/runs/239-mh3-joint/J2/final.orgw"
Z95 = 1.96
ENDS = ("Draws", "RuleStops", "CapStops", "Truncated", "PoStalls", "PoPlayouts", "LookStalls", "LookEvals", "LookEnds")   # Stats keys kept per chunk (exp 298)
PANIC_GATE = 0.002
BELIEF_DROP = {"Party Thrasher", "Archway of Innovation", "Cursed Mirror", "Reiterating Bolt"}  # exp 294: MH3_BELIEF_DROP


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def eval_decks(pool):
    import deck_lists
    deck_lists.check_pool(pool)
    rows = [ln.split("\t") for ln in Path(pool).read_text().splitlines()[1:]]
    return [Path(pool).parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"]


def belief_pool(pool, out):
    """The pool table without the decks that hold a BELIEF_DROP card; the pool itself when it has none (FDN). The same
    list for every game, so it tells the searcher nothing about the real opponent."""
    pool = Path(pool).resolve()
    head, *rows = pool.read_text().splitlines()
    train = [r for r in rows if r.split("\t")[1] == "train"]
    keep = [r for r in train if not BELIEF_DROP & {
        c["name"] for c in json.loads((pool.parent / "decks" / f"{r.split(chr(9))[0]}.json").read_text())["cards"]}]
    if len(keep) == len(train):
        return str(pool)
    d = out / "belief" / pool.parent.name
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"pool.{os.getpid()}.tmp"   # --stripe: several processes write the same list here
    tmp.write_text("\n".join([head, *keep]) + "\n")
    tmp.replace(d / "pool.tsv")
    try:
        (d / "decks").symlink_to(pool.parent / "decks")
    except FileExistsError:
        pass
    print(f"imagined opponents from {pool.parent.name}: {len(keep)} of {len(train)} decks", flush=True)
    return str((d / "pool.tsv").resolve())


def a8_search_keys(a):
    """Model 0 plays a8's search (CROWNED_BOT.md / crown_a8.json, opening rules aside); model 1 raw."""
    ex = {"playout": 64, "playout_tau": 0.0067, "playout_stop_z": 2.0, "playout_stop_eq": 0.005,
          "playout_stop_step": 8, "playout_rows": a.rows, "playout_turns": 2, "playout_depth": 40, "playout_cap": 16,
          "playout_look_tau": [0.03, 0.0], "playout_look_k": 1, "playout_cache_mb": 4, "go_threads": a.go_threads}
    if sys.platform == "darwin" and os.environ.get("ORGANIC_SPEED", "1") == "1":  # crown_a8_speed.json (Mac only)
        ex.update(playout_batch=True, look_cache_mb=4)
    return ex


def check_lib():
    lib = Path(os.environ.get("ORGANIC_LIB", ""))
    if not lib.exists() or b"opp_belief_pools" not in lib.read_bytes():
        raise SystemExit(f"ORGANIC_LIB={lib} lacks exp 248's per-set closed lists: run organic/run_248.sh build")
    if os.environ.get("ORGANIC_SET") != "fdnblbmh3":
        raise SystemExit("ORGANIC_SET=fdnblbmh3 (and ORGANIC_PLCTR=1) are needed for the MH3 model")


def play_chunk(decks, deals, ex, parallel):
    from env import END_DRAW, END_NATURAL, OPP_SELF, Env  # noqa: E402
    env = Env(decks, batch=min(len(deals), parallel) * (1 + ex["playout_rows"]), opp=OPP_SELF, deals=deals,
              max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    scores, cut = {}, []
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, st = (int(obs[x][i]) for x in ("end_deal", "end_winner", "end_code", "end_seat"))
            scores[d] = (1.0 if w == st else 0.0) if c == END_NATURAL else 0.5
            if c not in (END_NATURAL, END_DRAW):
                cut.append(d)   # crashed, or over the move limit
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    st["cut_deals"] = cut
    env.close()
    return scores, st


def stopped_games(trace, st, scores):
    """{deal: reason} for the chunk's real games the engine had to stop (exp 298), from the move trace. Checked against
    the library's own count: a library before 298 counts none and gives an empty dict."""
    if st.get("RuleStops") is None:
        return {}
    rows = [json.loads(ln) for ln in trace.read_text().splitlines() if ln.strip()] if trace.exists() else []
    out = {r["deal"]: r["stop"] for r in rows if r.get("stop")}
    if len(out) != st["RuleStops"] + st["CapStops"] or not set(out) <= set(scores):
        raise RuntimeError(f"trace has {len(out)} stopped games, the library counted {st['RuleStops']} + {st['CapStops']}")
    return out


def summarise(out, quiet=False):
    out = Path(out)
    pairs, refused, games, panics, po_dec, po_ns = [], 0, 0, 0, 0, 0
    worst, stop_pairs, why = [], 0, {}
    ends = dict.fromkeys(ENDS, 0)
    counted = True   # exp 298: False when a chunk comes from a library or script that doesn't count stopped games
    hist = None
    wall = cpu_s = 0.0
    for p in sorted(glob.glob(str(out / "c[0-9]*.json"))):
        r = json.loads(Path(p).read_text())
        stop = {int(g) // 2 for g in r.get("stopped") or {}}   # pairs with a stopped game stay out of the score
        pairs += [x for k, x in enumerate(r["pairs"]) if x is not None and k not in stop]
        worst += [x for x in r.get("worst") or r["pairs"] if x is not None]
        stop_pairs += len(stop)
        for x in (r.get("stopped") or {}).values():
            why[x] = why.get(x, 0) + 1
        refused += sum(x is None for x in r["pairs"])
        games += r["games"]
        panics += r["panics"]
        po_dec += r["po_dec"]
        counted = counted and r.get("ends") is not None and r["ends"].get("RuleStops") is not None
        for k, v in (r.get("ends") or {}).items():
            ends[k] += v or 0
        po_ns += r["po_ns"]
        h = np.array(r["po_ms_hist"], dtype=float)
        hist = h if hist is None else hist + h
        wall += r["wall_s"]
        cpu_s += r["cpu_s"]
    x = np.array(pairs)
    s = {"dir": str(out), "pairs": len(x), "refused": refused, "games": games}
    if len(x):
        m, se = float(x.mean()), float(x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 1 else float("nan")
        s.update(score=round(m, 4), ci95=round(Z95 * se, 4), low95=round(m - Z95 * se, 4),
                 breakdown=[int((x == 1).sum()), int(((x > 0) & (x < 1)).sum()), int((x == 0).sum())])
    if counted and games:   # stopped games are in Draws too
        stops = ends["RuleStops"] + ends["CapStops"]
        s.update(draws=ends["Draws"] - stops, stops_rule=ends["RuleStops"], stops_limit=ends["CapStops"],
                 stop_rate=round(stops / games, 5), over_cap=ends["Truncated"] - panics, imagined_stops=ends["PoStalls"], look_stops=ends["LookStalls"], looks=ends["LookEvals"] + ends["LookEnds"],
                 imagined_games=ends["PoPlayouts"])
        s.update(pairs_left_out=stop_pairs, stop_reasons=why)
        if len(worst) > 1:   # every pair kept, each stopped, crashed or over-long game a loss for the searching side
            w = np.array(worst)
            s["low95_worst_case"] = round(float(w.mean() - Z95 * w.std(ddof=1) / math.sqrt(len(w))), 4)
    s["panics"] = panics
    s["panic_rate"] = round(panics / max(games, 1), 5)
    s["panic_gate_pass"] = bool(panics / max(games, 1) < PANIC_GATE)
    if po_dec:
        s["searched_moves"] = po_dec
        s["mean_ms"] = round(po_ns / po_dec / 1e6, 1)
        cum = np.cumsum(hist) / hist.sum()
        s["p95_ms_le"] = int(50 * (np.searchsorted(cum, 0.95) + 1))
        s["p99_ms_le"] = int(50 * (np.searchsorted(cum, 0.99) + 1))
        s["over_1s"] = round(float(hist[20:].sum() / hist.sum()), 4) if len(hist) > 20 else None
    s["wall_h"], s["cpu_h"] = round(wall / 3600, 3), round(cpu_s / 3600, 3)
    s["cores_used"] = round(cpu_s / max(wall, 1e-9), 2)
    s["predicted"] = "0.57 (0.53 to 0.61; 0.60 before moderation: FDN search adds ~+10 points over raw)"
    if not quiet:
        (out / "result.json").write_text(json.dumps(s, indent=1))
        print(json.dumps(s), flush=True)
    return s


def match(a):
    check_lib()
    from rollout import paired_deals  # noqa: E402
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = eval_decks(a.decks)
    net = str(Path(a.net).resolve())
    opp = str(Path(a.opp_net).resolve()) if a.opp_net else net   # exp 298; imagined opponents always use --net
    ex = {"search": True, "go_net": [net, opp], "deal_rng": True, "opp_belief": a.belief,
          "opp_belief_pools": [belief_pool(p, out) for p in a.pools.split(",")],
          "panic_stop_frac": 0.02}  # the rate is measured here (gate 0.2%); 245's stop only ends a broken engine
    ex.update(a8_search_keys(a))
    if a.extra:
        ex.update(json.loads(a.extra))
    if ex.get("stall_skip") and b"stall_skip" not in Path(os.environ["ORGANIC_LIB"]).read_bytes():
        raise SystemExit("stall_skip is set but the library lacks it (gorge claude/298-build)")   # it would be ignored
    (out / "config.json").write_text(json.dumps({"extra": ex, "lib": os.environ.get("ORGANIC_LIB"), "seed": a.seed,
                                                 "pairs": a.pairs, "decks": str(a.decks)}, indent=1))
    deals = paired_deals(a.pairs, len(decks), a.seed, None)
    if a.pick:   # replay single pairs of a run: same decks and seeds, numbered from 0 here
        deals = [d for k in map(int, a.pick.split(",")) for d in deals[2 * k:2 * k + 2]]
    t0 = time.time()
    part_i, parts = (int(x) for x in a.stripe.split("/"))
    for k in range(0, len(deals), 2 * a.chunk):
        f = out / f"c{k // 2:06d}.json"
        if f.exists() or k // (2 * a.chunk) % parts != part_i:
            continue
        if time.time() - t0 > a.hours * 3600:
            print(json.dumps({"stop": "hours"}), flush=True)
            break
        part = deals[k:k + 2 * a.chunk]
        tc, cc = time.time(), cpu()
        trace = Path(ex.get("move_trace") or out / "trace" / f"c{k // 2:06d}.jsonl")
        trace.parent.mkdir(parents=True, exist_ok=True)
        trace.unlink(missing_ok=True)
        scores, st = play_chunk(decks, part, {**ex, "move_trace": str(trace)}, a.parallel)
        stopped = stopped_games(trace, st, scores)
        pairs, worst = [], []
        for j in range(0, len(part), 2):
            if j in scores and j + 1 in scores:
                pairs.append((scores[j] + scores[j + 1]) / 2)
                worst.append(sum(0.0 if g in stopped or g in st["cut_deals"] else scores[g] for g in (j, j + 1)) / 2)
            else:
                pairs.append(None)  # a refused deck pairing (or a game that never ended)
                worst.append(None)
        rec = {"chunk": k // 2, "pairs": pairs, "games": len(scores), "panics": st.get("Panics", 0),
               "ends": {k: st.get(k) for k in ENDS}, "worst": worst,
               "stopped": {str(g): why for g, why in sorted(stopped.items())},
               "po_dec": st["PoDecisions"], "po_ns": st["PoNanos"], "po_ms_hist": list(st.get("PoMsHist", [0])),
               "wall_s": round(time.time() - tc, 1), "cpu_s": round(cpu() - cc, 1)}
        tmp = f.with_suffix(".partial")   # whole or not at all: other processes and a restart read these
        tmp.write_text(json.dumps(rec))
        tmp.replace(f)
        s = summarise(out, quiet=True)
        print(f"PROGRESS pairs={s['pairs']}/{a.pairs} score={s.get('score', float('nan')):.4f} "
              f"ci95={s.get('ci95', float('nan')):.4f} refused={s['refused']} panics={s['panics']} stops={s.get('stops_rule', '?')}+{s.get('stops_limit', '?')} "
              f"ms={s.get('mean_ms', 0)} wall_h={(time.time() - t0) / 3600:.2f} "
              f"cores={rec['cpu_s'] / max(rec['wall_s'], 1e-9):.2f}", flush=True)
        if s["refused"] > s["pairs"]:
            break
    s = summarise(out)
    if s["refused"] >= s["pairs"]:
        raise SystemExit(f"failed: {s['refused']} pairs refused, {s['pairs']} played")
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["match", "read"])
    ap.add_argument("--out", default="organic/runs/248-mh3-search-readiness/match")
    ap.add_argument("--net", default=str(J2), help="the MH3 model's Go export (.orgw)")
    ap.add_argument("--opp-net", default="", help="the raw opponent's network, if not --net")
    ap.add_argument("--decks", default=str(MH3), help="pool table whose eval split is played")
    ap.add_argument("--pools", default=f"{MH3},{FDN}", help="per-set closed lists, comma-separated")
    ap.add_argument("--belief", type=int, default=28366, help="decks per closed list (at most)")
    ap.add_argument("--pairs", type=int, default=500)
    ap.add_argument("--pick", default="", help="play only these pairs of the --pairs/--seed deal list, e.g. 171,540")
    ap.add_argument("--seed", type=int, default=24801)
    ap.add_argument("--chunk", type=int, default=25, help="pairs per resumable chunk")
    ap.add_argument("--parallel", type=int, default=int(os.environ.get("CORES", "8").split(".")[0]),
                    help="games played at once (one Go thread each)")
    ap.add_argument("--go-threads", type=int, default=1)
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--stripe", default="0/1", help="i/n: this process plays every n-th chunk, from chunk i")
    ap.add_argument("--extra", default="", help="JSON Config keys merged last")
    a = ap.parse_args()
    if a.mode == "read":
        summarise(a.out)
        return
    match(a)


if __name__ == "__main__":
    main()

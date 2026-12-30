"""Exp 202: the look-ahead player (experiments/2026-12-17_202_lookahead-player.md), everything in Go (liborganic-202).

A move samples from logits + V(o) / tau, V(o) a7's value one decision after option o on re-dealt worlds
(gorge organic/look202.go). Model 0 (the deal's learner seat) is the look-ahead player, model 1 a7.

  s0      tau calibration on 167's stage-0 search log (a6, 6,894 searched decisions with every option's one-step value
          on 4 re-dealt worlds): the tau at which argmax(log p + v / tau) overrules a6's favourite as often as search
          does, and the share of its overrules that are search's pick (stop if < 25%). Free.
  raw     one shard of a raw match, look-ahead player (LookTau, LookK 4) vs a7 raw: --deck-split train|eval,
          --pairs N --seed S --start K --end M; per-pair scores to OUT/shards/<tag>/.
  merge   per-arm score from the shards; pick (stage-1 tau grid on training decks: best tau -> pick.json);
          result (held-out replay: go on at >= 0.525, stop under 0.510).
  timing  ms per searched move on this machine: crowned search vs look-ahead imagined games at caps 64 and 32
          (same slots, threads, deals); picks the cap (64 if under --budget-ms, else 32).
  search  stage 2 deciding match, pairs [--from, --to) of --pairs held-out pairs: model 0 = crowned search whose
          imagined games are played by the look-ahead player (PlayoutLookTau, 1 re-dealt world per option), model 1
          = the crown at its recorded settings; resumable 10-pair chunks; PROGRESS lines.
  read    gather search chunks: interim (look at 750: stop only on a 99% range clear of 0.50) or final (keep: low 95%
          end above 0.50).
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env  # noqa: E402
from rollout import paired_deals  # noqa: E402
import stoprule  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
RISK167 = ROOT / "organic/runs/167-hard-restarts/stage0/search/risk_a0.jsonl"
BELIEF = 28366
NET0 = A7  # model 0's network (--net0; exp 201's search check plays its winner here with the look off)
NET1 = A7  # model 1's network (--net1; exp 193: arm K in the raw match)
GO_ON, STOP = 0.525, 0.510
Z99, Z95 = 2.576, 1.96


def split_decks(split):
    rows = [ln.split("\t") for ln in POOL_TSV.read_text().splitlines()[1:]]
    out = [POOL_TSV.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]
    if split == "eval":  # exp 280: never the sealed crowning decks
        import sealed
        out = sealed.drop(out)
    return out


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


# ---------------------------------------------------------------- stage 0

def s0_rows(path):
    rows = []
    for ln in Path(path).read_text().splitlines():
        r = json.loads(ln)
        if r.get("mode") != "search" or r["best"] < 0 or r["top"] < 0:
            continue
        v, p = np.array(r["v"], float), np.array(r["p"], float)
        ok = v >= 0
        if ok.sum() < 2 or not ok[r["top"]]:
            continue
        rows.append((v, np.log(np.maximum(p, 1e-30)), ok, r["best"], r["top"]))
    return rows


def s0_stats(rows, tau):
    over = agree = 0
    for v, lp, ok, best, top in rows:
        sc = np.where(ok, lp + v / tau, -np.inf)
        pick = int(np.argmax(sc))
        if pick != top:
            over += 1
            agree += int(pick == best)
    return over / len(rows), agree / max(over, 1), over


def mode_s0(a):
    rows = s0_rows(a.log)
    search_over = float(np.mean([best != top for *_, best, top in rows]))
    grid = {}
    for tau in (0.003, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.3, 1.0):
        r, ag, n = s0_stats(rows, tau)
        grid[str(tau)] = {"overrule": round(r, 4), "agree_with_search": round(ag, 4), "overrules": n}
    lo, hi = math.log(1e-3), math.log(10.0)  # overrule rate falls as tau grows
    for _ in range(40):
        mid = (lo + hi) / 2
        if s0_stats(rows, math.exp(mid))[0] > search_over:
            lo = mid
        else:
            hi = mid
    tau_m = math.exp((lo + hi) / 2)
    r, ag, n = s0_stats(rows, tau_m)
    res = {"log": str(a.log), "net": "a6 (167's run)", "decisions": len(rows), "search_overrule": round(search_over, 4),
           "tau_matched": round(tau_m, 5), "look_overrule_at_tau": round(r, 4), "agree_with_search_at_tau": round(ag, 4),
           "overrules_at_tau": n, "grid": grid, "pass": int(ag >= 0.25),
           "rule": "stop if under 25% of look-ahead overrules (at the matched tau) are search's pick"}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "s0.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


# ---------------------------------------------------------------- matches

def play(decks, deals, extra, games=64, search=False, rows=0):
    ex = {"search": True, "go_net": [str(NET0), str(NET1)], "deal_rng": True, "opp_belief": BELIEF,
          "opp_belief_pool": str(POOL_TSV)}
    ex.update(extra)
    g = max(1, min(games, len(deals)))
    env = Env(decks, batch=g * (1 + rows), opp=OPP_SELF, deals=deals, max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    score = {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            score[d] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    if len(score) != len(deals):
        raise RuntimeError(f"{len(deals) - len(score)} deals reported no end")
    return np.array([score[d] for d in range(len(deals))]).reshape(-1, 2).mean(1), st


def seat_extra(a):
    """exp 193: per-model input layouts (--inputs I0,I1) and model 1 dealing search worlds the pre-193 way."""
    ex = {}
    if a.inputs or a.opp_old_worlds:  # an older library would ignore both keys and play layout 1 / old worlds
        import os
        if b"opp_old_worlds" not in Path(os.environ.get("ORGANIC_LIB", "")).read_bytes():
            raise SystemExit("--inputs / --opp-old-worlds need exp 193's library (inputs layouts, seen-card worlds)")
    if a.inputs:
        i0, i1 = (int(x) for x in a.inputs.split(","))
        ex.update(inputs=i0, opp_inputs=i1)
    if a.opp_old_worlds:
        ex["opp_old_worlds"] = True
    return ex


def mode_raw(a):
    decks = split_decks(a.deck_split)
    deals = paired_deals(a.pairs, len(decks), a.seed, None)[2 * a.start:2 * a.end]
    t0, c0 = time.time(), cpu()
    ex = {"look_tau": [a.tau, a.opp_tau], "look_k": a.look_k} if a.tau > 0 or a.opp_tau > 0 else {}
    ex.update(seat_extra(a))
    if a.extra:  # e.g. the a8 crown's opening rules for model 1 (organic/crown_a8.json; exp 205's eval)
        import os
        lib = Path(os.environ.get("ORGANIC_LIB", "")).read_bytes()
        for k in json.loads(a.extra):  # an older library would silently ignore unknown keys
            if k.encode() not in lib:
                raise SystemExit(f"--extra {k}: {os.environ.get('ORGANIC_LIB')} does not know this Config key")
        ex.update(json.loads(a.extra))
    pair, st = play(decks, deals, ex, games=a.games)
    d = Path(a.out) / "shards" / a.tag
    d.mkdir(parents=True, exist_ok=True)
    stem = f"s{a.seed}_{a.start:06d}_{a.end:06d}"
    np.save(d / f"{stem}.tmp.npy", pair)
    (d / f"{stem}.tmp.npy").rename(d / f"{stem}.npy")
    w = time.time() - t0
    info = {"tag": a.tag, "tau": a.tau, "opp_tau": a.opp_tau, "net0": str(NET0), "net1": str(NET1), "inputs": a.inputs, "split": a.deck_split, "seed": a.seed, "start": a.start, "end": a.end,
            "score": round(float(pair.mean()), 5), "wall_s": round(w, 1), "cores_used": round((cpu() - c0) / w, 2),
            "look_dec": st.get("LookDec", 0), "look_ms": round(st.get("LookNanos", 0) / max(st.get("LookDec", 0), 1) / 1e6, 2),
            "look_miss": st.get("LookMiss", 0), "look_evals": st.get("LookEvals", 0)}
    (d / f"{stem}.json").write_text(json.dumps(info))
    print(json.dumps(info), flush=True)


def load_arm(out, tag, seed, n_pairs):
    d = Path(out) / "shards" / tag
    parts = []
    for f in sorted(d.glob(f"s{seed}_*.npy")):
        if ".tmp" in f.name:
            continue
        s, e = (int(x) for x in f.stem.split("_")[1:3])
        parts.append((s, e, np.load(f)))
    parts.sort()
    cov = 0
    for s, e, p in parts:
        if s != cov or len(p) != e - s:
            raise RuntimeError(f"{tag} seed {seed}: shards not contiguous at pair {cov}")
        cov = e
    if cov != n_pairs:
        raise RuntimeError(f"{tag} seed {seed}: {cov} of {n_pairs} pairs present")
    return np.concatenate([p for _, _, p in parts])


def summary(p):
    n = len(p)
    sd = float(p.std(ddof=1)) if n > 1 else float("nan")
    return {"pairs": n, "score": round(float(p.mean()), 5), "ci95": round(Z95 * sd / math.sqrt(n), 5),
            "pair_sd": round(sd, 5)}


def mode_merge(a):
    out = Path(a.out)
    tags = a.tags.split(",")
    arms = {t: load_arm(out, t, a.seed, a.pairs) for t in tags}
    res = {t: {"seed": a.seed, **summary(p)} for t, p in arms.items()}
    for t in tags:  # look counters from the shards
        infos = [json.loads(f.read_text()) for f in (out / "shards" / t).glob(f"s{a.seed}_*.json")]
        res[t]["look_ms"] = round(float(np.mean([i["look_ms"] for i in infos])), 2) if infos else None
        res[t]["tau"] = infos[0]["tau"] if infos else None
    if a.stage == "pick":
        best = max(tags, key=lambda t: res[t]["score"])
        pick = {"arms": res, "pick": best, "tau": res[best]["tau"],
                "rule": "best tau on training decks; only the held-out replay counts"}
        (out / "pick.json").write_text(json.dumps(pick, indent=1))
        print(json.dumps(pick), flush=True)
    else:
        r = res[tags[0]]
        low = r["score"] - r["ci95"]
        result = {**r, "low95": round(low, 5), "go_on": int(r["score"] >= GO_ON), "stop": int(r["score"] < STOP),
                  "gain_points": round(100 * (r["score"] - 0.5), 2),
                  "rule": "go on at >= 0.525; under 0.510 stops 202 and 205 and lowers 203; 203 needs >= 1 point"}
        result["pass"] = result["go_on"]
        result["student_gate"] = int(r["score"] >= 0.51)
        (out / "result.json").write_text(json.dumps(result, indent=1))
        print(json.dumps(result), flush=True)


def search_extra(a, look_tau, cap0, cap1):
    ex = dict(playout=cap0, opp_playout=cap1, playout_rows=a.rows, playout_turns=2, playout_depth=40,
              playout_tau=a.root_tau, opp_playout_tau=a.root_tau, playout_cap=16, go_threads=a.go_threads)
    if getattr(a, "turns0", 0) and a.turns0 != 2:  # exp 204: model 0's imagined games T turns, 20 x T decisions
        ex.update(playout_turns=a.turns0, playout_depth=20 * a.turns0, opp_playout_turns=2, opp_playout_depth=40)
    ex.update(stoprule.config(a, opp=True))
    if look_tau and look_tau > 0:
        ex.update(playout_look_tau=[look_tau, 0.0], playout_look_k=1)
    return ex


def mode_timing(a):
    decks = split_decks("eval")
    deals = paired_deals(a.timing_pairs, len(decks), a.seed + 7, None)
    tau = json.loads(Path(a.pick).read_text())["tau"] if a.pick else a.tau
    res = {"tau": tau, "pairs": a.timing_pairs, "games": a.games, "go_threads": a.go_threads, "budget_ms": a.budget_ms}
    hi, lo = (int(x) for x in a.look_caps.split(","))
    for name, lt, cap in (("crown", 0.0, a.crown_cap), ("look_hi", tau, hi), ("look_lo", tau, lo)):
        t0 = time.time()
        ex = search_extra(a, lt, cap, cap)
        if lt > 0:
            ex["playout_look_tau"] = [lt, lt]  # both seats look, so every searched move is a look-ahead search
        _, st = play(decks, deals, ex, games=a.games, rows=a.rows)
        res[name] = {"ms_per_searched_move": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1),
                     "searched_moves": st["PoDecisions"], "look_dec": st.get("LookDec", 0),
                     "wall_s": round(time.time() - t0, 1)}
        print(json.dumps({name: res[name]}), flush=True)
    res["cap"] = hi if res["look_hi"]["ms_per_searched_move"] <= a.budget_ms else lo
    res["over_budget"] = int(res["look_lo"]["ms_per_searched_move"] > a.budget_ms)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "timing.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def mode_search(a):
    if a.keyed0:  # a library without the switch would silently play ordinary draws
        import os
        lib = Path(os.environ.get("ORGANIC_LIB", "")).read_bytes()
        if b"playout_keyed" not in lib or b"PoSideDec" not in lib:
            raise SystemExit("--keyed0 needs exp 207's stage-2 library (playout_keyed + PoSideDec)")
    if a.extra and "playout_cache" in a.extra:  # an older library would ignore the switches
        import os
        if b"playout_cache_mb" not in Path(os.environ.get("ORGANIC_LIB", "")).read_bytes():
            raise SystemExit("--extra playout_cache_*: needs exp 142's library")
    decks = split_decks(a.split)
    deals = paired_deals(a.pairs, len(decks), a.seed, None)
    tau = json.loads(Path(a.pick).read_text())["tau"] if a.pick else a.tau
    cap = json.loads(Path(a.timing).read_text())["cap"] if a.timing else a.cap
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        done = {json.loads(ln)["chunk_from"] for ln in out.read_text().splitlines() if ln.strip()}
    t0 = time.time()
    to = a.to or a.pairs
    for c0 in range(a.from_, to, a.chunk):
        if c0 in done:
            continue
        if time.time() - t0 > a.hours * 3600:
            print(json.dumps({"stop": "hours"}), flush=True)
            break
        c1 = min(c0 + a.chunk, to)
        tc, cc = time.time(), cpu()
        ex = search_extra(a, tau, cap, a.crown_cap)
        if a.keyed0:  # exp 207 stage 2: model 0's imagined games draw position-keyed random numbers
            ex["playout_keyed"] = True
        ex.update(seat_extra(a))
        if a.extra:  # exp 142: further Env config keys, e.g. {"playout_cache_mb": 4}
            ex.update(json.loads(a.extra))
        pair, st = play(decks, deals[2 * c0:2 * c1], ex, games=2 * (c1 - c0), rows=a.rows)
        rec = {"chunk_from": c0, "n": c1 - c0, "pair_scores": pair.tolist(), "tau": tau, "cap": cap, "net0": str(NET0),
               "turns0": a.turns0 or 2,
               "crown_cap": a.crown_cap, "wall_s": round(time.time() - tc, 1), "cpu_s": round(cpu() - cc, 1),
               "po_ms_per_decision": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1),
               "look_dec": st.get("LookDec", 0), "keyed0": int(a.keyed0),
               "net1": str(NET1), "inputs": a.inputs, "opp_old_worlds": int(a.opp_old_worlds)}
        if "Pc142Calls" in st and a.extra:  # exp 142: probe / cache counters
            rec["c142"] = {k[5:]: v for k, v in st.items() if k.startswith("Pc142")}
            rec["c142"].update(po_dec=st["PoDecisions"], po_nanos=st["PoNanos"], po_playouts=st["PoPlayouts"],
                               po_worlds=st["PoStopWorlds"], look_evals=st.get("LookEvals", 0), extra=json.loads(a.extra))
            if "B252Calls" in st:  # exp 252: batched play-out network calls, rows they answered
                rec["c142"].update(b252_calls=st["B252Calls"], b252_rows=st["B252Rows"])
            if "X261Calls" in st:  # exp 261: look positions batched across a worker's imagined games
                rec["c142"].update(x261_calls=st["X261Calls"], x261_rows=st["X261Rows"])
            if "Lc251Calls" in st:  # exp 251: look-call cache
                rec["c142"].update(lc251_calls=st["Lc251Calls"], lc251_hits=st["Lc251Hits"], lc251_fwd=st["Lc251Fwd"])
            if "Lb252Calls" in st:  # exp 252: batched look calls, positions they scored
                rec["c142"].update(lb252_calls=st["Lb252Calls"], lb252_rows=st["Lb252Rows"])
        if st.get("OpenDec") or st.get("BottomDec"):  # exp 225: 200's opening rules (model 0 only)
            rec["open"] = {"dec": st.get("OpenDec", 0), "mull": st.get("OpenMull", 0), "bottom": st.get("BottomDec", 0)}
        if "PoSideDec" in st:  # exp 207 stage 2: per model: searched moves, stop-rule worlds, network calls, ns
            rec["side"] = {k: st[f"PoSide{k.capitalize()}"] for k in ("dec", "worlds", "calls", "nanos")}
        with out.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
        allp = [s for ln in out.read_text().splitlines() if ln.strip() for s in json.loads(ln)["pair_scores"]]
        sc = float(np.mean(allp))
        ci = Z95 * float(np.std(allp, ddof=1) / np.sqrt(len(allp))) if len(allp) > 1 else float("nan")
        print(f"PROGRESS pairs={len(allp)}/{to - a.from_} score={sc:.4f} ci95={ci:.4f} range={a.from_}-{to} "
              f"wall_h={(time.time() - t0) / 3600:.2f} cores={rec['cpu_s'] / max(rec['wall_s'], 1e-9):.2f}", flush=True)


def mode_read(a):
    recs = {}
    for p in glob.glob(f"{a.kaggle_dir}/**/search_*.jsonl", recursive=True):
        for ln in Path(p).read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                recs[r["chunk_from"]] = r  # a chunk copied twice counts once
    played = [s for _, r in sorted(recs.items()) for s in r["pair_scores"]]
    n = len(played)
    m = float(np.mean(played)) if n else float("nan")
    se = float(np.std(played, ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    res = {"look": a.look, "pairs": n, "score": m, "se": se, "low95": m - Z95 * se, "high95": m + Z95 * se,
           "low99": m - Z99 * se, "high99": m + Z99 * se,
           "breakdown": [int(np.sum(np.array(played) == 1)), int(np.sum(np.array(played) == 0.5)),
                         int(np.sum(np.array(played) == 0))],
           "ms_per_searched_move": float(np.mean([r["po_ms_per_decision"] for r in recs.values()])) if recs else None}
    if a.look == "interim":
        res["stop_keep"] = bool(n >= a.min_pairs and res["low99"] > 0.5)
        res["stop_drop"] = bool(n >= a.min_pairs and res["high99"] < 0.5)
        res["continue"] = int(n >= a.min_pairs and not (res["stop_keep"] or res["stop_drop"]))
    else:
        res["keep"] = bool(n >= a.min_pairs and res["low95"] > 0.5)
        res["verdict"] = "keep" if res["keep"] else ("inconclusive" if m > 0.5 else "discard")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["s0", "raw", "merge", "timing", "search", "read"])
    ap.add_argument("--out", default="organic/runs/202-lookahead-player")
    ap.add_argument("--log", default=str(RISK167))
    ap.add_argument("--tag", default="")
    ap.add_argument("--tags", default="")
    ap.add_argument("--stage", choices=["pick", "result"], default="pick")
    ap.add_argument("--tau", type=float, default=0.03)
    ap.add_argument("--look-k", type=int, default=4)
    ap.add_argument("--opp-tau", type=float, default=0.0, help="raw: model 1 (a7) is a look-ahead player too (exp 205)")
    ap.add_argument("--deck-split", default="train")
    ap.add_argument("--pairs", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=22020)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=0)
    ap.add_argument("--games", type=int, default=32)
    ap.add_argument("--pick", default="")
    ap.add_argument("--timing", default="")
    ap.add_argument("--timing-pairs", type=int, default=10)
    ap.add_argument("--budget-ms", type=float, default=1000.0)
    ap.add_argument("--look-caps", default="64,32", help="timing: the two world caps tried for the look-ahead search")
    ap.add_argument("--cap", type=int, default=64)
    ap.add_argument("--crown-cap", type=int, default=144)
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--root-tau", type=float, default=0.0067)
    ap.add_argument("--go-threads", type=int, default=2)
    stoprule.add_args(ap, opp=True)
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--hours", type=float, default=5.5)
    ap.add_argument("--kaggle-dir", default="")
    ap.add_argument("--look", choices=["interim", "final"], default="interim")
    ap.add_argument("--min-pairs", type=int, default=0)
    ap.add_argument("--net0", default="", help="model 0's .orgw (default a7)")
    ap.add_argument("--net1", default="", help="model 1's .orgw (default a7; exp 193)")
    ap.add_argument("--inputs", default="", help="exp 193: input layouts of model 0 and model 1, e.g. 2,1 (library 193)")
    ap.add_argument("--opp-old-worlds", action="store_true", help="exp 193: model 1's search deals worlds as before 193")
    ap.add_argument("--extra", default="", help="search/raw: JSON of further Env config keys (exp 142's cache switches; a8's opening rules)")
    ap.add_argument("--split", default="eval", help="search: deck split of the deals (exp 142 benches on train)")
    ap.add_argument("--keyed0", action="store_true", help="search: model 0's imagined games draw position-keyed "
                    "random numbers (exp 207 stage 2; library with playout_keyed and per-side counters)")
    ap.add_argument("--turns0", type=int, default=0, help="search: model 0's imagined-game turns (exp 204; 0 or 2: "
                    "the crown's 2 turns / 40 decisions; else T turns / 20 x T decisions; model 1 keeps 2 / 40)")
    a = ap.parse_args()
    global NET0, NET1
    if a.net1:
        NET1 = Path(a.net1)
    if a.net0:
        NET0 = Path(a.net0)
    {"s0": mode_s0, "raw": mode_raw, "merge": mode_merge, "timing": mode_timing, "search": mode_search,
     "read": mode_read}[a.mode](a)


if __name__ == "__main__":
    main()

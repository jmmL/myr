"""Exp 268: coupled-fork gate for searched players (experiments/2026-12-21_268_coupled-fork-gate.md).

Library: a build with gorge fork268.go (Config fork_log; organic/build_268.sh -> organic/liborganic-268.dylib).

Model 1 (the baseline; a8 unless --base says otherwise) plays source games on both seats. At a share --p of the
eligible decisions, model 0 (the candidate: a8 + the arm's Config keys) chooses on the same worlds and model 1 again
on fresh worlds (the noise control); where the moves differ each is finished --reps times by 209's selective
look-ahead player (or raw, --finish raw) with position-keyed luck. Per seat-game the candidate's gain is the sum over
its sampled decisions of F(cand) - F(source), divided by p (performance-difference identity); the estimate is its mean
over seat-games in points (100 x score), 95% range clustered by game.

Modes
  run       one arm: --arm NAME [--cand JSON] [--base JSON] -> OUT/NAME/c*.jsonl, resumable chunks of --chunk games,
            stops at --games or --hours; then writes OUT/NAME/summary.json
  read      OUT/NAME -> summary.json (estimate, control, per kind, timing, gate)
  timing    per-move wall time of the candidate vs a8 on the same positions, one game at a time with every thread
            (--go-threads): every eligible decision forked, no control -> OUT/NAME/timing.json (mean, p50, p99 ms)
  raw       raw-policy diagnostic: model 0 = a7 raw + --cand keys vs a7 raw, --pairs held-out seat-swapped pairs
            -> OUT/NAME/raw.json (paired score, 95% range, [sweep, split, loss])
  validate  the two calibration pairs whose matches are already logged (no new match is played):
              v214: a8 vs the a7 crown given a8's time (cap 51, stop rule off): logged 0.553 (+5.3 points)
              v191: a7 crown at cap 64 vs cap 144 (both stop rule):            logged 0.4977 (-0.2 points)
            -> OUT/validate.json (pass: both within 1.5 points of the logged result)

Gate is PASS-ONLY (21 Dec 2026, meta-review decision 2): a pass books a deciding match early; a non-pass never
drops an idea (it continues to its own planned match or screen). Pass rule (AGENTS.md once validate passes): estimate >= +1.0 point, 95% low end
> +0.3, and the noise control's 95% range covers 0 (an estimator that is off at a null cannot pass anything); plus the
arm's timing check (mean <= 500 ms, p99 <= 1 s) where it changes time per move.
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
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
OR = "organic/runs/200-mulligan/open_fit/open_rule.json"
BR = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
RULE209 = ROOT / "organic/runs/209-lookahead-anatomy/rule.json"
BELIEF = 28366
Z95 = 1.96
GATE_EST, GATE_LO = 1.0, 0.3
VALID_TOL = 1.5
LOGGED = {"v214": 5.3, "v191": -0.23}  # points: 214 0.553 [0.535, 0.571]; 191-confirm 0.4977 +- 0.0057


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def split_decks(split):
    import deck_lists
    deck_lists.check_pool(POOL_TSV)
    rows = [ln.split("\t") for ln in POOL_TSV.read_text().splitlines()[1:]]
    out = [POOL_TSV.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]
    if split == "eval":  # exp 280: never the sealed crowning decks
        import sealed
        out = sealed.drop(out)
    return out


def finish_rule():
    """209's selective look rule ({kind: top-probability threshold}); its built-in values if the file is missing."""
    if RULE209.exists():
        return json.loads(RULE209.read_text())["rule"]
    return {"priority": 0.95, "blockers": 0.95, "target": 0.95, "choose": 0.95, "attackers": 0, "modes": 0,
            "trig-order": 0}


def a8_seat_keys(model):
    """Config keys that make `model` (0 or 1) play a8 (CROWNED_BOT.md): cap 64 worlds, stop rule z 2 / eq 0.005,
    tau 0.0067, 2 turns / 40 decisions, 200's opening rules, look-ahead imagined games tau 0.03 k 1."""
    if model == 0:
        return {"playout": 64, "playout_tau": 0.0067, "playout_stop_z": 2.0, "playout_stop_eq": 0.005}
    return {"opp_playout": 64, "opp_playout_tau": 0.0067, "opp_playout_stop_z": 2.0, "opp_playout_stop_eq": 0.005}


def a8_vs_a8(rows, go_threads):
    """Both models a8 (the default fork screen: model 0 = a8 + the arm's keys)."""
    ex = {"playout_rows": rows, "playout_turns": 2, "playout_depth": 40, "playout_cap": 16, "playout_stop_step": 8,
          "go_threads": go_threads, "playout_look_tau": [0.03, 0.03], "playout_look_k": 1, "open_rule": [OR, OR],
          "bottom_rule": [BR, BR], "playout_cache_mb": 4}
    ex.update(a8_seat_keys(0))
    ex.update(a8_seat_keys(1))
    if os.environ.get("ORGANIC_SPEED", "1") == "1" and sys.platform == "darwin":  # crown_a8_speed.json (Mac only)
        ex.update(playout_batch=True, look_cache_mb=4)
    return ex


def calib_arm(name, rows, go_threads):
    """The calibration pairs: (base config, logged points)."""
    ex = a8_vs_a8(rows, go_threads)
    if name == "v214":  # model 0 = a8; model 1 = the a7 crown given a8's time: 51 worlds, stop rule off, no look/rules
        ex.update(opp_playout=51, opp_playout_stop_z=0.0, opp_playout_stop_eq=0.0, playout_look_tau=[0.03, 0.0],
                  open_rule=[OR, ""], bottom_rule=[BR, ""])
    elif name == "v191":  # the a7 crown both seats (no look, no rules), model 0 cap 64, model 1 cap 144
        ex.update(playout=64, opp_playout=144, playout_look_tau=[0.0, 0.0], open_rule=["", ""], bottom_rule=["", ""])
    else:
        raise SystemExit(f"unknown calibration arm {name}")
    return ex


def play_chunk(decks, deals, extra, games):
    from env import OPP_SELF, Env  # noqa: E402  (ORGANIC_LIB chosen by the caller)
    import numpy as np
    ex = {"search": True, "go_net": [str(A7), str(A7)], "deal_rng": True, "opp_belief": BELIEF,
          "opp_belief_pool": str(POOL_TSV)}
    ex.update(extra)
    rows = ex["playout_rows"]
    env = Env(decks, batch=games * (1 + rows), opp=OPP_SELF, deals=deals, max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    ended = 0
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        ended += len(e)
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    return ended, st


def check_lib():
    lib = Path(os.environ.get("ORGANIC_LIB", ""))
    if not lib.exists() or b"fork_finish_look_rule" not in lib.read_bytes():
        raise SystemExit(f"ORGANIC_LIB={lib} lacks exp 268's fork screen (fork_log): run organic/run_268.sh build")


def run_arm(a, name, extra, logged=None):
    check_lib()
    out = Path(a.out) / name
    out.mkdir(parents=True, exist_ok=True)
    rule = finish_rule()
    ex = dict(extra)
    ex.update(fork_p=a.p, fork_reps=a.reps, fork_kinds=[k for k in a.kinds.split(",") if k],
              fork_no_control=bool(a.no_control))
    if a.finish == "look":
        ex.update(fork_finish_look_tau=0.03, fork_finish_look_k=1, fork_finish_look_rule=rule)
    if a.cand:
        ex.update(json.loads(a.cand))
    (out / "config.json").write_text(json.dumps({"arm": name, "extra": ex, "lib": os.environ.get("ORGANIC_LIB"),
                                                 "seed": a.seed, "games": a.games, "logged": logged}, indent=1))
    from rollout import paired_deals  # noqa: E402
    decks = split_decks(a.split)
    deals = paired_deals(a.games, len(decks), a.seed, None)[::2]  # one deal per source game (both seats sampled)
    t0 = time.time()
    for c0 in range(0, a.games, a.chunk):
        log = out / f"c{c0:06d}.jsonl"
        meta = out / f"c{c0:06d}.done"
        if meta.exists():
            continue
        if time.time() - t0 > a.hours * 3600:
            print(json.dumps({"stop": "hours", "arm": name}), flush=True)
            break
        log.unlink(missing_ok=True)
        c1 = min(c0 + a.chunk, a.games)
        tc, cc = time.time(), cpu()
        ex["fork_log"] = str(log)
        n, st = play_chunk(decks, deals[c0:c1], ex, games=min(a.parallel, c1 - c0))
        rec = {"chunk": c0, "games": n, "wall_s": round(time.time() - tc, 1), "cpu_s": round(cpu() - cc, 1),
               "po_dec": st["PoDecisions"], "po_ms": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1),
               "fork_dec": st.get("ForkDec", 0), "fork_diff": st.get("ForkDiff", 0),
               "fork_ctrl_diff": st.get("ForkCtrlDiff", 0), "fork_fins": st.get("ForkFins", 0),
               "fork_s": round(st.get("ForkNanos", 0) / 1e9, 1), "panics": st.get("Panics", 0)}
        meta.write_text(json.dumps(rec))
        s = summarise(out, quiet=True)
        print(f"PROGRESS arm={name} games={s['games']}/{a.games} est={s['est']:+.2f} ci95={s['ci95']:.2f} "
              f"ctrl={s['ctrl']['est']:+.2f}±{s['ctrl']['ci95']:.2f} forks={s['forks']} "
              f"wall_h={(time.time() - t0) / 3600:.2f} cores={rec['cpu_s'] / max(rec['wall_s'], 1e-9):.2f}", flush=True)
    return summarise(out, logged=logged)


def clustered_total(per_game):
    """per_game: {game: total gain over its sampled decisions / p}. Mean per seat-game and 95% half-width (game
    clusters; each game holds two seat-games)."""
    g = len(per_game)
    if g == 0:
        return float("nan"), float("nan")
    m = sum(per_game.values()) / (2 * g)
    v = sum((x / 2 - m) ** 2 for x in per_game.values()) / max(g - 1, 1)
    return m, Z95 * math.sqrt(v / g)


def summarise(out, logged=None, quiet=False):
    out = Path(out)
    recs, games = [], {}
    for p in sorted(glob.glob(str(out / "c*.jsonl"))):
        if not Path(p[:-6] + ".done").exists():
            continue  # an unfinished chunk's games are not all logged
        for ln in open(p):
            if not ln.strip():
                continue
            r = json.loads(ln)
            key = (p, r["game"])
            if r.get("end"):
                games[key] = r
            else:
                r["_g"] = key
                recs.append(r)
    cand = {k: 0.0 for k in games}
    ctrl = {k: 0.0 for k in games}
    by_kind = defaultdict(lambda: defaultdict(float))
    kind_n = defaultdict(int)
    forks = ctrl_forks = panics = 0
    src_ms, cand_ms = [], []
    for r in recs:
        if r["_g"] not in games:
            continue
        fin = r.get("fin") or {}
        panics += r.get("fin_panic", 0)

        def gain(m):
            fa, fb = fin.get(str(m)), fin.get(str(r["src"]))
            if m == r["src"] or not fa or not fb:
                return 0.0
            return sum(x - y for x, y in zip(fa, fb)) / len(fa)

        gc, gr = gain(r["cand"]), (gain(r["ctrl"]) if r["ctrl"] >= 0 else 0.0)
        forks += r["cand"] != r["src"]
        ctrl_forks += r["ctrl"] >= 0 and r["ctrl"] != r["src"]
        cand[r["_g"]] += gc / r["p"]
        ctrl[r["_g"]] += gr / r["p"]
        k = str(r["dkind"]) if r["po_kind"] < 0 else f"{r['dkind']}/{r['po_kind']}"
        by_kind[k]["cand"] += gc / r["p"]
        by_kind[k]["ctrl"] += gr / r["p"]
        kind_n[k] += 1
        if r.get("searched"):
            src_ms.append(r["src_ms"])
            cand_ms.append(r["cand_ms"])
    m, h = clustered_total(cand)
    cm, ch = clustered_total(ctrl)
    pts = lambda x: round(100 * x, 3)  # noqa: E731
    ng = max(len(games), 1)
    s = {"dir": str(out), "games": len(games), "sampled": len(recs), "forks": forks, "ctrl_forks": ctrl_forks,
         "fork_rate": round(forks / max(len(recs), 1), 4), "fin_panics": panics,
         "est": pts(m), "ci95": pts(h), "lo95": pts(m - h), "hi95": pts(m + h), "score": round(0.5 + m, 4),
         "ctrl": {"est": pts(cm), "ci95": pts(ch), "covers0": bool(abs(cm) <= ch)},
         "by_kind": {k: {"n": kind_n[k], "cand": pts(v["cand"] / (2 * ng)), "ctrl": pts(v["ctrl"] / (2 * ng))}
                     for k, v in sorted(by_kind.items())},
         "time_ratio": round(sum(cand_ms) / max(sum(src_ms), 1e-9), 3) if src_ms else None,
         "elig_per_seat_game": round(sum(sum(g["elig"]) for g in games.values()) / (2 * ng), 1)}
    s["gate"] = {"pass": bool(s["est"] >= 100 * GATE_EST / 100 and s["lo95"] > GATE_LO and s["ctrl"]["covers0"]),
                 "rule": f"est >= +{GATE_EST} pt, 95% low > +{GATE_LO} pt, control 95% range covers 0",
                 # 21 Dec 2026 (meta-review decision 2): pass-only. A pass books a deciding match early; a
                 # non-pass decides nothing, and the idea goes on to its own planned match or screen.
                 "pass_only": True,
                 "action": None}
    s["gate"]["action"] = ("book a deciding match" if s["gate"]["pass"] else
                           "no verdict (pass-only gate): continue with the idea's own planned match or screen")
    if logged is not None:
        s["logged"] = logged
        s["miss"] = round(s["est"] - logged, 3)
        s["within_tol"] = bool(abs(s["miss"]) <= VALID_TOL)
        s["resolvable"] = bool(s["ci95"] <= VALID_TOL)  # the run alone can tell a 1.5-point miss from noise
    if not quiet:
        (out / "summary.json").write_text(json.dumps(s, indent=1))
        print(json.dumps(s), flush=True)
    return s


def mode_timing(a):
    a.p, a.parallel, a.no_control, a.finish, a.reps = 1.0, 1, True, "raw", 1
    a.chunk = 1
    name = a.arm or "timing"
    ex = a8_vs_a8(a.rows, a.go_threads)
    if a.base:
        ex.update(json.loads(a.base))
    a.out = str(Path(a.out) / "timing")
    run_arm(a, name, ex)
    src, cand = [], []
    for p in sorted(glob.glob(str(Path(a.out) / name / "c*.jsonl"))):
        for ln in open(p):
            r = json.loads(ln)
            if not r.get("end") and r.get("searched"):
                src.append(r["src_ms"])
                cand.append(r["cand_ms"])

    def stats(x):
        x = sorted(x)
        if not x:
            return {}
        q = lambda f: x[min(len(x) - 1, int(f * len(x)))]  # noqa: E731
        return {"n": len(x), "mean": round(sum(x) / len(x), 1), "p50": q(0.5), "p95": q(0.95), "p99": q(0.99)}
    res = {"arm": name, "a8": stats(src), "cand": stats(cand), "go_threads": a.go_threads,
           "ratio_mean": round(sum(cand) / max(sum(src), 1e-9), 3) if src else None}
    res["pass_1s"] = bool(res["cand"] and res["cand"]["p99"] < 1000)
    Path(a.out, name, "timing.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def mode_raw(a):
    """a7 raw + the arm's keys (model 0) vs a7 raw (model 1), seat-swapped held-out pairs."""
    import numpy as np
    from env import END_NATURAL, OPP_SELF, Env  # noqa: E402
    from rollout import paired_deals  # noqa: E402
    decks = split_decks(a.raw_split)
    # --from/--to: this process's part of the list; at a multiple of --chunk the games are those of one whole run
    lo, hi = a.from_, a.to or a.pairs
    if not 0 <= lo < hi <= a.pairs or lo % a.chunk:
        raise SystemExit(f"raw: bad pair range {lo}-{hi} of {a.pairs} (start at a multiple of {a.chunk})")
    deals = paired_deals(a.pairs, len(decks), a.seed, None)[2 * lo:2 * hi]
    out = Path(a.out) / (a.arm or "raw")
    out.mkdir(parents=True, exist_ok=True)
    ex = {"search": True, "go_net": [str(A7), str(A7)], "deal_rng": True, "opp_belief": BELIEF,
          "opp_belief_pool": str(POOL_TSV)}
    if a.cand:
        ex.update(json.loads(a.cand))
    if a.trace:
        ex["move_trace"] = str(Path(a.trace).resolve())
    scores = {}
    t0, c0 = time.time(), cpu()
    done = 0
    for k in range(0, len(deals), 2 * a.chunk):
        if done and time.time() - t0 > a.hours * 3600:  # wall cap: score the whole chunks played so far
            break
        part = deals[k:k + 2 * a.chunk]
        env = Env(decks, batch=min(len(part), 2 * a.parallel), opp=OPP_SELF, deals=part, max_decisions=4000,
                  mulligans=2, extra=ex)
        env.bind_search()
        obs = env.search_reset()
        while True:
            e = np.nonzero(obs["end_game"] >= 0)[0]
            for i in e:
                d, w, c, st = (int(obs[x][i]) for x in ("end_deal", "end_winner", "end_code", "end_seat"))
                scores[k + d] = (1.0 if w == st else 0.0) if c == END_NATURAL else 0.5
            if len(e) == 0:
                break
            obs = env.search_step()
        env.close()
        done = k + len(part)
    pair = np.array([scores[d] for d in range(done)]).reshape(-1, 2).mean(1)
    np.save(out / "pairs.npy", pair)  # per-deal scores, so arms on the same deals can be compared pair by pair (288)
    m, se = float(pair.mean()), float(pair.std(ddof=1) / np.sqrt(len(pair)))
    res = {"arm": a.arm, "cand": a.cand, "from": lo, "pairs": len(pair), "seed": a.seed, "score": round(m, 4),
           "ci95": round(Z95 * se, 4), "low95": round(m - Z95 * se, 4),
           "breakdown": [int((pair == 1).sum()), int((pair == 0.5).sum()), int((pair == 0).sum())],
           "wall_h": round((time.time() - t0) / 3600, 3), "cpu_h": round((cpu() - c0) / 3600, 3)}
    (out / "raw.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["run", "read", "validate", "timing", "raw"])
    ap.add_argument("--out", default="organic/runs/268-coupled-fork-gate")
    ap.add_argument("--arm", default="")
    ap.add_argument("--cand", default="", help="JSON Config keys merged last (model 0's entries are the candidate's)")
    ap.add_argument("--base", default="", help="JSON Config keys merged over the a8-vs-a8 base before --cand")
    ap.add_argument("--games", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=26801)
    ap.add_argument("--split", default="train", help="deck split of the source games (training decks: a screen)")
    ap.add_argument("--chunk", type=int, default=32)
    ap.add_argument("--parallel", type=int, default=16, help="games played at once per chunk")
    ap.add_argument("--hours", type=float, default=1.5)
    ap.add_argument("--p", type=float, default=0.25, help="share of eligible decisions sampled")
    ap.add_argument("--kinds", default="", help="decision kinds sampled (e.g. attackers,blockers); empty: all")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--finish", choices=["look", "raw"], default="look")
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--go-threads", type=int, default=2)
    ap.add_argument("--arms", default="v214,v191", help="validate: calibration arms")
    ap.add_argument("--no-control", action="store_true", help="skip the fresh-world control (cheaper)")
    ap.add_argument("--pairs", type=int, default=5000, help="raw: held-out pairs")
    ap.add_argument("--from", dest="from_", type=int, default=0, help="raw: first pair played here")
    ap.add_argument("--to", type=int, default=0, help="raw: end of the pairs played here (0: all)")
    ap.add_argument("--raw-split", choices=["eval", "train"], default="eval", help="raw: train for tests of the code")
    ap.add_argument("--trace", default="", help="raw: append every finished game's moves to this file")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if a.mode == "timing":
        return mode_timing(a)
    if a.mode == "raw":
        return mode_raw(a)
    if a.mode == "read":
        summarise(Path(a.out) / a.arm if a.arm else a.out, logged=LOGGED.get(a.arm))
        return
    if a.mode == "run":
        if not a.arm:
            raise SystemExit("--arm NAME")
        ex = a8_vs_a8(a.rows, a.go_threads)
        if a.base:
            ex.update(json.loads(a.base))
        run_arm(a, a.arm, ex)
        return
    res = {"arms": {}, "tol": VALID_TOL}
    for name in a.arms.split(","):
        s = run_arm(a, name, calib_arm(name, a.rows, a.go_threads), logged=LOGGED[name])
        res["arms"][name] = {k: s[k] for k in ("games", "forks", "est", "ci95", "logged", "miss", "within_tol",
                                               "resolvable", "ctrl", "time_ratio")}
    arms = res["arms"].values()
    res["pass"] = all(x["within_tol"] for x in arms) and all(x["ctrl"]["covers0"] for x in arms)
    res["verdict"] = ("pass" if res["pass"] else "fail") + ("" if all(x["resolvable"] for x in arms) else
                                                             " (a range is wider than the tolerance: inconclusive)")
    Path(a.out, "validate.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


if __name__ == "__main__":
    main()

"""Exp 060: a3 + play-out search (Go playout.go) against a3 raw or a3 + tree search, on held-out decks.

  python organic/playout_eval.py [--run organic/runs/055-wide] [--ckpt final.pt] --playout 8 [--rows 64]
         [--turns 2] [--depth 40] [--tau 0.1] [--cap 16] [--clairvoyant] [--vs raw|tree] [--opp-sims 560]
         [--pairs 100] [--chunk 25] [--seed 2034] [--hours 2] [--tag NAME] [--timing N]

Exp 065: --vs playout sets the other seat to the same model with play-out search at --opp-playout per candidate, and
--go ORGW answers the model in Go (069) on --go-threads goroutines per game (needs a library with opp_playout,
ORGANIC_LIB=organic/liborganic-065.dylib).

Model 0 (the deal's learner seat) chooses by play-outs: for every candidate move, --playout play-outs in which a3
plays both seats from each one's own view until --turns turns after the decision's turn or --depth model decisions,
scored by a3's value head; the move is argmax log p + Q / tau (tau <= 0: best Q). The other seat is the same a3 raw
(--vs raw, sampled) or with tree search at --opp-sims (--vs tree; dirac/search, as a3 + search plays). Seat-swapped
pairs; each finished chunk is appended to OUT/<tag>_s<seed>.jsonl with the play-out counters.

--timing N plays the first N seat-swapped pairs one game at a time and reports milliseconds per play-out decision (for setting
--playout at the ~1 s budget): run it on a quiet machine.
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import OPP_NET, OPP_SELF, Env, run_decks  # noqa: E402
from model import load  # noqa: E402
from rollout import evaluate_search, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--run", default=str(ROOT / "organic/runs/055-wide"))
ap.add_argument("--ckpt", default="final.pt")
ap.add_argument("--playout", type=int, default=8, help="play-outs per candidate move")
ap.add_argument("--rows", type=int, default=64, help="batch rows per game for play-outs")
ap.add_argument("--turns", type=int, default=2)
ap.add_argument("--depth", type=int, default=40)
ap.add_argument("--tau", type=float, default=0.1)
ap.add_argument("--cap", type=int, default=16)
ap.add_argument("--clairvoyant", action="store_true", help="diagnostic: play-outs deal the opponent's real hand")
ap.add_argument("--vs", choices=["raw", "tree", "g011", "playout"], default="raw")
ap.add_argument("--opp-playout", type=int, default=144,
                help="--vs playout (exp 065): the other seat is the same model with play-out search at this many per candidate")
ap.add_argument("--go", default="", help="exp 065: answer the model in Go from this .orgw export (organic/export_go.py; "
                "069: same outputs to ~1e-5) instead of the Python bridge; both seats when they are the model")
ap.add_argument("--go-threads", type=int, default=1, help="--go: goroutines per game for a play-out round's rows")
ap.add_argument("--po-workers", type=int, default=0,
                help="goroutines stepping a game's play-out rows (071; 0: the library's default, --go-threads with --go)")
ap.add_argument("--halving", action="store_true", help="exp 066: model 0's play-out seat uses sequential halving "
                "(same play-outs, spent in rounds on the better half; needs liborganic from 066 on)")
ap.add_argument("--opp-halving", action="store_true", help="--vs playout: the other seat uses sequential halving")
ap.add_argument("--opp-ckpt", default="", help="--vs playout (exp 075): the other seat's model (default: the same)")
ap.add_argument("--opp-go", default="", help="--opp-ckpt's Go export (.orgw), with --go")
ap.add_argument("--judge", default="", help="exp 078: .orgw whose value head scores model 0's play-outs (needs --go "
                "and liborganic-078); model 0 still ranks candidates and plays both sides")
ap.add_argument("--opp-turns", type=int, default=0, help="exp 079: model 1's play-out horizon in turns (0: --turns)")
ap.add_argument("--opp-depth", type=int, default=0, help="exp 079: model 1's play-out decision cap (with --opp-turns)")
ap.add_argument("--opp-judge", default="", help="exp 078: the same for model 1's play-out seat (--vs playout)")
ap.add_argument("--shadow", default="", help="exp 086: JSON list of second opinions for model 0's play-out seat, e.g. "
                "[{\"turns\": 4, \"depth\": 80, \"playout\": 65, \"salt\": 2}, {\"judge\": \"x.orgw\"}] (keys playout, turns, depth, "
                "player, judge, salt; missing = model 0's settings; salt 0 = the same worlds). Each re-searches model 0's "
                "positions after it has chosen and counts how often it would play another move; games unchanged. "
                "Needs --go and liborganic-086")
ap.add_argument("--net", default=str(ROOT / "runs/gym/baseline-3h/gens/g011/model.dzgw"), help="--vs g011: its network")
ap.add_argument("--g011-sims", type=int, default=5000)
ap.add_argument("--opp-sims", type=int, default=560)
ap.add_argument("--opp-root-par", type=int, default=0, help="--vs tree: the opponent's root-parallel trees (0/1: one)")
ap.add_argument("--pairs", type=int, default=100)
ap.add_argument("--chunk", type=int, default=25)
ap.add_argument("--seed", type=int, default=2034)
ap.add_argument("--hours", type=float, default=2.0)
ap.add_argument("--threads", type=int, default=4)
ap.add_argument("--device", default="cpu")
ap.add_argument("--belief", type=int, default=28366)
ap.add_argument("--belief-pool", default=str(ROOT / "data/fdn/pool.tsv"))
ap.add_argument("--out", default=str(ROOT / "organic/runs/060-playout"))
ap.add_argument("--tag", default=None)
ap.add_argument("--timing", type=int, default=0)
ap.add_argument("--start-pair", type=int, default=0, help="first pair to play (runs over disjoint ranges of one deal list)")
ap.add_argument("--end-pair", type=int, default=0, help="stop before this pair (0: --pairs)")
a = ap.parse_args()
torch.set_num_threads(a.threads)
run = Path(a.run)
cfg = json.loads((run / "config.json").read_text())
decks, dpairs = run_decks(cfg)
deals = paired_deals(a.pairs, len(decks), a.seed, dpairs)
probe = Env(decks, batch=1)
spec, tables = probe.spec, probe.cards()
probe.close()
ck = Path(a.ckpt) if Path(a.ckpt).exists() else run / a.ckpt
m = load(ck, spec, tables).eval()
m.set_cache()
out_dir = Path(a.out)
out_dir.mkdir(parents=True, exist_ok=True)
tag = a.tag or f"po{a.playout}_t{a.tau}_vs{a.vs}" + ("_clair" if a.clairvoyant else "")
out = out_dir / f"{tag}_s{a.seed}.jsonl"
extra = {"playout": a.playout, "playout_rows": a.rows, "playout_turns": a.turns, "playout_depth": a.depth,
         "playout_tau": a.tau, "playout_cap": a.cap, "playout_clairvoyant": a.clairvoyant,
         "cpuct": 0.5, "opp_belief": a.belief, "opp_belief_pool": a.belief_pool,
         "opp_model_sims": a.opp_sims if a.vs == "tree" else 0}
if a.po_workers:
    extra["playout_workers"] = a.po_workers
if a.vs == "tree" and a.opp_root_par > 1:
    extra["opp_root_par"] = a.opp_root_par
if a.vs == "playout":
    extra["opp_playout"] = a.opp_playout
if a.halving:
    extra["playout_halving"] = True
if a.opp_halving:
    extra["opp_playout_halving"] = True
m_opp = m
if a.opp_ckpt:
    m_opp = load(a.opp_ckpt, spec, tables).eval()
    m_opp.set_cache()
if a.go:
    extra["go_net"] = [a.go] if a.vs == "g011" else [a.go, a.opp_go or a.go]
    if a.opp_ckpt and not a.opp_go:
        sys.exit("--opp-ckpt with --go needs --opp-go")
    extra["go_threads"] = a.go_threads
if a.opp_turns:
    extra["opp_playout_turns"], extra["opp_playout_depth"] = a.opp_turns, a.opp_depth or a.depth
if a.judge or a.opp_judge:
    if not a.go:
        sys.exit("--judge / --opp-judge need --go")
    extra["playout_judge"] = [a.judge, a.opp_judge]
SHADOW = json.loads(a.shadow) if a.shadow else []
if SHADOW:
    if not a.go:
        sys.exit("--shadow needs --go")
    extra["shadow"] = SHADOW
OPP = OPP_SELF
if a.vs == "g011":  # g011 at --g011-sims through dirac/search (its own bot), out of the lockstep (as check1s.py)
    OPP = OPP_NET
    extra.update({"opp_net": a.net, "opp_sims": a.g011_sims, "opp_cpuct": 0.5, "opp_async": True})
ROWS = max(a.rows, a.opp_root_par if a.vs == "tree" else 0)  # extra rows per game (shared by both seats)
PO = ["PoDecisions", "PoPlayouts", "PoEvals", "PoStopTurn", "PoStopDepth", "PoStopEnd", "PoCands", "PoCapped",
      "PoMiss", "PoByKind", "PoOverByKind", "PoQSpread", "PoNanos", "PoSHDecisions", "PoChosenN"]


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def summary(st):
    d = max(st["PoDecisions"], 1)
    return {"po_ms_per_decision": round(st["PoNanos"] / d / 1e6, 1), "cands_per_decision": round(st["PoCands"] / d, 2),
            "model_steps_per_playout": round(st["PoEvals"] / max(st["PoPlayouts"], 1), 2),
            "q_spread": round(st["PoQSpread"] / d, 4),
            "overrule_share_by_kind[land,combat,cast,other]": [round(o / max(n, 1), 3) for o, n in
                                                               zip(st["PoOverByKind"], st["PoByKind"])]}


SH = ["ShDec", "ShDiff", "ShRegret", "ShRegretN", "ShPlayouts", "ShFail", "ShNanos"]


def shadow_summary(st):
    """Per second opinion: share of model 0's searched moves it would have played differently (all, and by kind
    land/combat/cast/other), its mean Q gap between its own pick and the move played, and its ms per decision."""
    rows = []
    for k, cfg in enumerate(SHADOW):
        dec, diff = st["ShDec"][k], st["ShDiff"][k]
        n = max(sum(dec), 1)
        rows.append({"shadow": cfg, "decisions": sum(dec), "differs": round(sum(diff) / n, 4),
                     "differs_by_kind[land,combat,cast,other]": [round(x / max(y, 1), 3) for x, y in zip(diff, dec)],
                     "mean_q_gap": round(st["ShRegret"][k] / max(st["ShRegretN"][k], 1), 5),
                     "q_gap_n": st["ShRegretN"][k], "failed": st["ShFail"][k],
                     "ms_per_decision": round(st["ShNanos"][k] / n / 1e6, 1)})
    return rows


def sh_counts(st):
    return {x: st[x][:len(SHADOW)] for x in SH} if SHADOW else {}


if a.timing:
    for k in range(a.timing):
        t0 = time.time()
        # one seat-swapped pair, its two games one after the other in a single game slot (as organic/time_search.py)
        e = evaluate_search([m, m_opp], decks, deals[2 * k:2 * k + 2], OPP, a.device, batch=1 + ROWS, extra=extra)
        st = e["env_stats"]
        w = time.time() - t0
        r = {"timing_pair": k, "wall_s": round(w, 1), "wall_per_game_s": round(w / 2, 1), **{x: st.get(x) for x in PO},
             **summary(st), "args": vars(a)}
        print(json.dumps(r), flush=True)
        with (out_dir / f"{tag}_timing.jsonl").open("a") as f:
            f.write(json.dumps(r) + "\n")
    sys.exit(0)

t_start = time.time()
pair_scores = []
end = a.end_pair or a.pairs
for k in range(a.start_pair, end, a.chunk):
    if time.time() - t_start > a.hours * 3600:
        print("time cap: stopping before chunk", k // a.chunk, flush=True)
        break
    d = deals[2 * k: 2 * min(k + a.chunk, end)]
    t0, c0 = time.time(), cpu()
    e = evaluate_search([m, m_opp], decks, d, OPP, a.device, batch=len(d) * (1 + ROWS), extra=extra)
    st = e["env_stats"]
    sl = e["breakdown"]  # [sweep, split, loss]
    pair_scores += [1.0] * sl[0] + [0.5] * sl[1] + [0.0] * sl[2]
    p = np.array(pair_scores)
    r = {"chunk": k // a.chunk, "pairs_from": k, "pairs": len(d) // 2, "ckpt": str(ck), "args": vars(a),
         "score": e["score"], "ci95": e["ci95"], "sweep_split_loss": sl, "pooled_pairs": len(p),
         "pooled_score": float(p.mean()),
         "pooled_ci95": float(1.96 * p.std(ddof=1) / np.sqrt(len(p))) if len(p) > 1 else None,
         "natural": st["Natural"], "draws": st["Draws"], "truncated": st["Truncated"], "fallbacks": st["Fallbacks"],
         "tree_sims": st["Sims"], **{x: st.get(x) for x in PO}, **summary(st), **sh_counts(st),
         **({"shadow_summary": shadow_summary(st)} if SHADOW else {}), "model_evals": e["model_evals"],
         "steps": e["steps"], "wall_s": round(time.time() - t0, 1), "cpu_s": round(cpu() - c0, 1)}
    print(json.dumps(r), flush=True)
    with out.open("a") as f:
        f.write(json.dumps(r) + "\n")
print("PLAYOUT EVAL DONE", flush=True)

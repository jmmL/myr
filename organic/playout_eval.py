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
import os
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stoprule  # noqa: E402
from env import OPP_NET, OPP_SELF, Env, build_info, run_decks  # noqa: E402
import cores  # noqa: E402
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
ap.add_argument("--go-threads", type=int, default=None, help="--go: goroutines per game for a play-out round's "
                "rows (default: CORES if set, else 1; results do not depend on it)")
ap.add_argument("--coreml-sock", default="", help="exp 159: Unix socket of organic/coreml_serve.py (needs --go)")
ap.add_argument("--coreml-models", default="", help="exp 159: the server's names for model 0 and 1, comma-separated ('' keeps Go)")
ap.add_argument("--coreml-inflight", type=int, default=0, help="exp 159: rows waiting on the server per process (0: 384)")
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
ap.add_argument("--po-temp", type=float, default=0, help="exp 123: model 0's play-outs sample imagined moves at this "
                "temperature (0: 1, as before)")
ap.add_argument("--opp-po-temp", type=float, default=0, help="exp 123: the same for model 1's play-out seat")
ap.add_argument("--opp-tau", type=float, default=0, help="exp 158: model 1's prior weight in its play-out choice "
                "(0: --tau, as before)")
ap.add_argument("--prior-floor", type=float, default=0, help="exp 158: model 0's play-out choice treats every candidate's "
                "prior probability as at least this (0: off)")
ap.add_argument("--opp-prior-floor", type=float, default=0, help="exp 158: the same for model 1's play-out seat")
ap.add_argument("--rollout", default="", help="exp 128: .orgw that picks the moves inside model 0's play-outs, both "
                "sides (a cheaper network playing the imagined games); model 0 still gives candidates, priors and the value "
                "at the stop (needs --go and a library built since gorge-organic 19bf50ad6d)")
ap.add_argument("--opp-rollout", default="", help="exp 128: the same for model 1's play-out seat (--vs playout)")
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
ap.add_argument("--threads", type=int, default=None)  # default: CORES if set, else 4
ap.add_argument("--device", default="cpu")
ap.add_argument("--belief", type=int, default=28366)
ap.add_argument("--belief-pool", default=str(ROOT / "draft-zero/data/gorge/pool.tsv"))
ap.add_argument("--out", default=str(ROOT / "organic/runs/060-playout"))
ap.add_argument("--tag", default=None)
stoprule.add_args(ap, opp=True)  # exp 126: on by default since 2026-12-13 (--stop-z 0 --opp-stop-z 0: full search)
ap.add_argument("--unbiased-deal", action="store_true", help="exp 134: model 0's search deals the opponent's hidden "
                "cards without the closed-list truncation bias (needs gorge-organic with unbiased_deal)")
ap.add_argument("--opp-unbiased-deal", action="store_true", help="exp 134: the same for model 1's search")
ap.add_argument("--open-net", default="", help="exp 134: model 0's learned opening model (117 open_pNN.json); "
                "its value feature reads model 0's own network")
ap.add_argument("--bottom-net", default="", help="exp 134: model 0's learned bottoming model (117 bottom_pNN.json)")
ap.add_argument("--dump", default="", help="exp 126: append every searched decision's play-out scores to this JSONL file")
ap.add_argument("--belief-head", default="", help="exp 174 Phase B: model 0's search deals the opponent's hidden cards "
                "steered by this ORGB1 export of the learned guess (organic/export_belief.py; needs --go)")
ap.add_argument("--belief-beta", type=float, default=1.0, help="exp 174 Phase B: how strongly the guess picks the list")
ap.add_argument("--belief-cands", type=int, default=64, help="exp 174 Phase B: lists scored per world")
ap.add_argument("--belief-hand", action="store_true", help="exp 174 Phase B: also deal the hand by the hand guess")
ap.add_argument("--belief-net", default="", help="exp 174 Phase B: the .orgw whose summary vector the guess reads "
                "(the Phase A model it was trained with; default model 0's)")
ap.add_argument("--plan-beam", type=int, default=0, help="exp 176: model 0 chooses by whole-turn plan search with this "
                "beam instead of play-outs (needs --go; plan.go)")
ap.add_argument("--plan-worlds", type=int, default=32, help="exp 176: worlds each plan is played on")
ap.add_argument("--plan-branch", type=int, default=3, help="exp 176: options expanded per plan step")
ap.add_argument("--plan-max-len", type=int, default=12, help="exp 176: moves per plan at most")
ap.add_argument("--plan-tau", type=float, default=0.02, help="exp 176: prior weight in the plan choice")
ap.add_argument("--plan-log", default="", help="exp 176: one JSON line per planned decision")
ap.add_argument("--old-worlds", action="store_true", help="exp 193: model 0's search re-deals cards its seat has seen "
                "(the pre-193 worlds; default keeps them where they lie)")
ap.add_argument("--opp-old-worlds", action="store_true", help="exp 193: the same for model 1's search")
ap.add_argument("--timing", type=int, default=0)
ap.add_argument("--start-pair", type=int, default=0, help="first pair to play (runs over disjoint ranges of one deal list)")
ap.add_argument("--end-pair", type=int, default=0, help="stop before this pair (0: --pairs)")
ap.add_argument("--deck-split", default="", help="exp 176: play decks of this pool split (e.g. train, to tune a "
                "setting off the held-out decks), random pairs; default the run's own evaluation decks")
ap.add_argument("--deck-pool", default="draft-zero/data/gorge/pool.tsv", help="pool table for --deck-split")
a = ap.parse_args()
cores.threads(a.threads, old=4)
a.go_threads = cores.go_threads(a.go_threads, old=1)
run = Path(a.run)
cfg = json.loads((run / "config.json").read_text())
decks, dpairs = run_decks(cfg)
if a.deck_split:
    _pool = Path(a.deck_pool)
    _rows = [ln.split("\t") for ln in _pool.read_text().splitlines()[1:]]
    decks, dpairs = [_pool.parent / "decks" / f"{r[0]}.json" for r in _rows if r[1] == a.deck_split], None
    if a.deck_split == "eval":  # exp 280: never the sealed crowning decks
        import sealed
        decks = sealed.drop(decks)
    if not decks:
        raise SystemExit(f"no {a.deck_split} decks in {_pool}")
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
if a.unbiased_deal or a.opp_unbiased_deal:
    _lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    if b"unbiased_deal" not in _lib.read_bytes():
        sys.exit(f"{_lib} predates the unbiased dealer (exp 134): it would silently use the old one")
    extra["unbiased_deal"], extra["opp_unbiased_deal"] = a.unbiased_deal, a.opp_unbiased_deal
if a.belief_head or a.plan_beam:
    _lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    for flag, key in (("belief_head", b"belief_head"), ("plan_beam", b"plan_beam")):
        if getattr(a, flag) and key not in _lib.read_bytes():
            sys.exit(f"{_lib} has no {key.decode()} (exp 174 B / 176): it would silently search the old way")
    if not a.go:
        sys.exit("--belief-head and --plan-beam need --go")
if a.belief_head:
    extra.update(belief_head=str(Path(a.belief_head).resolve()), belief_beta=a.belief_beta,
                 belief_cands=a.belief_cands, belief_hand=a.belief_hand,
                 belief_net=str(Path(a.belief_net).resolve()) if a.belief_net else "")
if a.plan_beam:
    extra.update(plan_beam=a.plan_beam, plan_worlds=a.plan_worlds, plan_branch=a.plan_branch,
                 plan_max_len=a.plan_max_len, plan_tau=a.plan_tau,
                 plan_log=str(Path(a.plan_log).resolve()) if a.plan_log else "")
if a.open_net:
    extra["open_net"] = [str(Path(a.open_net).resolve())]
if a.bottom_net:
    if not a.open_net:
        sys.exit("--bottom-net needs --open-net")
    extra["bottom_net"] = [str(Path(a.bottom_net).resolve())]
if a.dump:
    extra["playout_dump"] = str(Path(a.dump).resolve())
if a.po_workers:
    extra["playout_workers"] = a.po_workers
if a.vs == "tree" and a.opp_root_par > 1:
    extra["opp_root_par"] = a.opp_root_par
if a.vs == "playout":
    extra["opp_playout"] = a.opp_playout
if a.po_temp:
    extra["playout_temp"] = a.po_temp
if a.opp_po_temp:
    extra["opp_playout_temp"] = a.opp_po_temp
if a.opp_tau or a.prior_floor or a.opp_prior_floor:
    _lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    if b"playout_prior_floor" not in _lib.read_bytes():
        sys.exit(f"{_lib} predates exp 158's per-seat tau and prior floor: it would silently ignore them")
    extra.update({"opp_playout_tau": a.opp_tau, "playout_prior_floor": a.prior_floor,
                  "opp_playout_prior_floor": a.opp_prior_floor})
if a.old_worlds or a.opp_old_worlds:
    _lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    if b"old_worlds" not in _lib.read_bytes():
        sys.exit(f"{_lib} predates exp 193's seen-card worlds: it has no old/new switch")
    extra["old_worlds"], extra["opp_old_worlds"] = a.old_worlds, a.opp_old_worlds
extra.update(stoprule.config(a, opp=True))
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
if a.coreml_sock:
    if not a.go:
        sys.exit("--coreml-sock needs --go")
    _lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    if b"coreml_sock" not in _lib.read_bytes():
        sys.exit(f"{_lib} predates the Core ML bridge (exp 159): it would silently answer everything in Go")
    extra["coreml_sock"] = a.coreml_sock
    extra["coreml_models"] = a.coreml_models.split(",")
    extra["coreml_inflight"] = a.coreml_inflight
if a.opp_turns:
    extra["opp_playout_turns"], extra["opp_playout_depth"] = a.opp_turns, a.opp_depth or a.depth
if a.rollout or a.opp_rollout:
    if not a.go:
        sys.exit("--rollout / --opp-rollout need --go")
    lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).resolve().parent / "liborganic.dylib"))
    if b"playout_rollout" not in lib.read_bytes():
        sys.exit(f"{lib} predates the play-out rollout network (exp 128): build one from gorge-organic 19bf50ad6d or later")
    extra["playout_rollout"] = [str(Path(a.rollout).resolve()) if a.rollout else "",
                                str(Path(a.opp_rollout).resolve()) if a.opp_rollout else ""]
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
      "PoMiss", "PoByKind", "PoOverByKind", "PoQSpread", "PoNanos", "PoSHDecisions", "PoChosenN",
      "PoStopDecisions", "PoStopWorlds", "PoStopFull", "PoDealOverflow", "GoEvals", "CmlEvals",
      "BeliefDecisions"]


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
    for k in range(a.start_pair, a.timing):  # --start-pair K --timing K+1 replays pair K alone
        t0 = time.time()
        # one seat-swapped pair, its two games one after the other in a single game slot (as organic/time_search.py)
        e = evaluate_search([m, m_opp], decks, deals[2 * k:2 * k + 2], OPP, a.device, batch=1 + ROWS, extra=extra)
        st = e["env_stats"]
        w = time.time() - t0
        r = {"timing_pair": k, "wall_s": round(w, 1), "wall_per_game_s": round(w / 2, 1), **{x: st.get(x) for x in PO},
             **summary(st), "args": vars(a), "build": build_info(decks)}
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
    # exp 245 (196's open gap): pool the real per-pair scores; the breakdown's "split" also holds draw pairs (0.25,
    # 0.75), which the old rebuild scored 0.5
    pair_scores += e["pair_scores"] if "pair_scores" in e else [1.0] * sl[0] + [0.5] * sl[1] + [0.0] * sl[2]
    p = np.array(pair_scores)
    r = {"chunk": k // a.chunk, "pairs_from": k, "pairs": len(d) // 2, "ckpt": str(ck), "args": vars(a),
         "score": e["score"], "ci95": e["ci95"], "sweep_split_loss": sl, "pooled_pairs": len(p),
         "pair_scores": e.get("pair_scores"), "game_scores": e.get("game_scores"),  # exp 245: per pair / per game
         "pooled_score": float(p.mean()),
         "pooled_ci95": float(1.96 * p.std(ddof=1) / np.sqrt(len(p))) if len(p) > 1 else None,
         "natural": st["Natural"], "draws": st["Draws"], "truncated": st["Truncated"], "fallbacks": st["Fallbacks"],
         "tree_sims": st["Sims"], **{x: st.get(x) for x in PO}, **summary(st), **sh_counts(st),
         **({"shadow_summary": shadow_summary(st)} if SHADOW else {}), "model_evals": e["model_evals"],
         "steps": e["steps"], "wall_s": round(time.time() - t0, 1), "cpu_s": round(cpu() - c0, 1),
         "build": build_info(decks)}
    print(json.dumps(r), flush=True)
    with out.open("a") as f:
        f.write(json.dumps(r) + "\n")
    # one short line per chunk for live log readers (the tracker; rule 2026-12-15): this process's pairs so far
    ssl = [int((p == 1).sum()), int(((p > 0) & (p < 1)).sum()), int((p == 0).sum())]
    print(f"PROGRESS pairs={len(p)}/{end - a.start_pair} score={p.mean():.4f} "
          f"ci95={r['pooled_ci95'] if r['pooled_ci95'] is not None else float('nan'):.4f} "
          f"ssl={ssl[0]}/{ssl[1]}/{ssl[2]} range={a.start_pair}-{end} wall_h={(time.time() - t_start) / 3600:.2f}",
          flush=True)
print("PLAYOUT EVAL DONE", flush=True)

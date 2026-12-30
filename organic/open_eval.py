"""Exp 090: does a5 + the learned opening model beat a5? Held-out FDN decks, seat-swapped pairs, everything in Go.

Model 0 (the deal's learner seat) is a5 with the opening model on its first hand; model 1 is a5. Both keep a5's
raw choice otherwise (or play-out search with --playout). With DealRng, a deal whose first hand the model keeps plays
out exactly as a5 vs a5 (TestOpenNetUnchanged, with play-out search too), so only changed deals carry signal:

  --mode raw      play every pair with the model (the ordinary paired score), then replay without it the deals whose
                  first hand it redrew, plus a sample of unchanged deals to check they repeat exactly. Paired
                  difference estimate: 0.5 + mean over pairs of the per-deal score change (0 where unchanged), since
                  a5 vs a5 with seats swapped scores 0.5 in expectation.
  --mode select   decide which deals change from their openings alone (games cut after --classify-decisions), then
                  play the first --pairs pairs with at least one changed deal with the model, and report
                  0.5 + (share of changed pairs) x (mean pair score - 0.5), with both uncertainties. Without the
                  model such a pair is one a5 game played twice with the seat labels swapped (it splits exactly);
                  the first --control-pairs are replayed without the model to check that.
  --mode ordinary play --pairs pairs with the model only (the ordinary paired score), e.g. as the plain check.

  ORGANIC_LIB=organic/liborganic-090.dylib python organic/open_eval.py --open FIT/open_p12.json --mode raw --pairs 300 \
      --seed 20902 [--playout 144] --out organic/runs/090-learned-mulligan/eval --tag p12
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env  # noqa: E402
from open_gen import A5, POOL_TSV, split_decks  # noqa: E402
from rollout import paired_deals  # noqa: E402
import stoprule  # noqa: E402


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def play(decks, deals, a, open_net, max_decisions=4000):
    """Play deals (a, b, seed, learner); returns {deal: learner score}, {deal: opening log}, stats."""
    extra = {"search": True, "go_net": [a.net, a.net], "open_log": True, "deal_rng": True, "go_threads": a.go_threads}
    if open_net:
        extra["open_net"] = [open_net]
        if a.bottom_net:
            extra["bottom_net"] = [a.bottom_net]
    R = 0
    if a.playout:
        R = a.rows
        extra.update(playout=a.playout, opp_playout=a.playout, playout_rows=R, playout_turns=2, playout_depth=40,
                     playout_tau=0.02, playout_cap=16, opp_belief=a.belief, opp_belief_pool=str(POOL_TSV))
        extra.update(stoprule.config(a, opp=True))  # exp 126 cheap search, both seats (--stop-z 0: full search)
        if a.unbiased_deal:
            extra.update(unbiased_deal=True, opp_unbiased_deal=True)
    games = max(1, min(a.games, len(deals)))
    env = Env(decks, batch=games * (1 + R), opp=OPP_SELF, deals=deals, max_decisions=max_decisions, extra=extra)
    env.bind_search()
    obs = env.search_reset()
    score, logs = {}, {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            score[d] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
        for r in env.open_log():
            logs[r["deal"]] = r
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    for r in env.open_log():
        logs[r["deal"]] = r
    st = env.stats()
    env.close()
    missing = [d for d in range(len(deals)) if d not in score]
    if missing:
        raise RuntimeError(f"{len(missing)} deals reported no end (first {missing[:5]})")
    return score, logs, st


def ci(x):
    x = np.asarray(x, float)
    return float(1.96 * x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else float("nan")


def describe(logs, land):
    """Redraw share of the model's first hands by land count and play/draw (descriptive)."""
    by, pd = {}, {1: [0, 0], 0: [0, 0]}
    for r in logs.values():
        n = int(sum(land[c] for c in r["hand"] if c >= 0))
        b = by.setdefault(n, [0, 0])
        b[0] += 1
        b[1] += int(r["net_mull"])
        p = pd[int(r["on_play"])]
        p[0] += 1
        p[1] += int(r["net_mull"])
    return {"by_lands[n: hands, redrawn]": dict(sorted(by.items())), "play_draw[hands, redrawn]": [pd[1], pd[0]]}


def play_chunked(decks, deals, a, open_net, chunk_file: Path):
    """Play deals in resumable pair chunks when --playout and --chunk are set (DealRng makes every deal independent)."""
    if not a.playout or not a.chunk or len(deals) <= 2 * a.chunk:
        return play(decks, deals, a, open_net)
    score, logs = {}, {}
    st_tot = {"Games": 0, "Natural": 0, "OpenDec": 0, "OpenMull": 0, "PoNanos": 0, "PoDecisions": 0}
    done_chunks = {}
    if chunk_file.exists():
        for ln in chunk_file.read_text().splitlines():
            if not ln.strip():
                continue
            rec = json.loads(ln)
            done_chunks[rec["chunk"]] = rec
    step = 2 * a.chunk
    for c, k0 in enumerate(range(0, len(deals), step)):
        if c in done_chunks:
            rec = done_chunks[c]
        else:
            tc = time.time()
            sub = deals[k0:k0 + step]
            s_sub, l_sub, st_sub = play(decks, sub, a, open_net)
            rec = {
                "chunk": c, "start": k0, "n_deals": len(sub), "wall_s": round(time.time() - tc, 1),
                "scores": {str(k0 + d): v for d, v in s_sub.items()},
                "logs": {str(k0 + d): {"net_mull": r["net_mull"], "hand": r["hand"], "on_play": r["on_play"]}
                         for d, r in l_sub.items()},
                "stats": {k: st_sub.get(k, 0) for k in st_tot},
            }
            with chunk_file.open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            pair_sub = np.array([s_sub[d] for d in range(len(sub))]).reshape(-1, 2).mean(1)
            print(json.dumps({"progress_chunk": c, "pairs_done": (k0 + len(sub)) // 2, "pairs_total": len(deals) // 2,
                              "chunk_score": round(float(pair_sub.mean()), 4), "wall_s": rec["wall_s"],
                              "po_ms_per_decision": round(st_sub.get("PoNanos", 0) / max(st_sub.get("PoDecisions", 0), 1) / 1e6, 1)}),
                  flush=True)
        for d, v in rec["scores"].items():
            score[int(d)] = v
        for d, r in rec["logs"].items():
            logs[int(d)] = r
        for k in st_tot:
            st_tot[k] += rec["stats"].get(k, 0)
    return score, logs, st_tot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", required=True, help="opening model (open_fit.py's open_pNN.json)")
    ap.add_argument("--bottom-net", default="", help="optional BottomNet JSON for first-mulligan bottoming")
    ap.add_argument("--net", default=str(A5))
    ap.add_argument("--mode", choices=["raw", "select", "ordinary"], default="raw")
    ap.add_argument("--pairs", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20902)
    ap.add_argument("--classify-pairs", type=int, default=25000, help="--mode select: pairs whose openings are classified")
    ap.add_argument("--classify-seed", type=int, default=20904)
    ap.add_argument("--classify-decisions", type=int, default=8)
    ap.add_argument("--select-start", type=int, default=0, help="--mode select: start index in selected pairs")
    ap.add_argument("--select-end", type=int, default=0, help="--mode select: end index in selected pairs (0 = --pairs)")
    ap.add_argument("--control-pairs", type=int, default=10, help="--mode select: selected pairs replayed without the model")
    ap.add_argument("--check-unchanged", type=int, default=40, help="--mode raw: unchanged deals replayed as a check")
    ap.add_argument("--playout", type=int, default=0, help="both seats on play-out search at this many per candidate")
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--games", type=int, default=256, help="games at once")
    ap.add_argument("--chunk", type=int, default=25, help="playout mode: pairs per resumable chunk (0 = all at once)")
    ap.add_argument("--go-threads", type=int, default=1)
    stoprule.add_args(ap, opp=True)
    ap.add_argument("--unbiased-deal", action="store_true", help="exp 134: both seats' searches use the unbiased dealer")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks("eval")
    probe = Env(decks[:1], batch=1)
    land = np.concatenate([probe.cards()["card_f"][:, 0] > 0, [False]])  # index -1: a card outside the pool
    probe.close()
    t0, c0 = time.time(), cpu()
    res = {"tag": a.tag, "mode": a.mode, "open": a.open, "net": a.net, "playout": a.playout, "args": vars(a)}

    chunk_file = out / f"{a.tag}_{a.mode}_s{a.seed}_chunks.jsonl"
    if a.mode in ("raw", "ordinary"):
        deals = paired_deals(a.pairs, len(decks), a.seed, None)
        sT, logs, st = play_chunked(decks, deals, a, a.open, chunk_file)
        s = np.array([sT[d] for d in range(len(deals))])
        pair = s.reshape(-1, 2).mean(1)
        np.save(out / f"{a.tag}_{a.mode}_s{a.seed}_deal_scores.npy", s)  # per-deal scores, for paired model-vs-model diffs
        changed = sorted(d for d, r in logs.items() if r["net_mull"])
        res.update({"pairs": a.pairs, "ordinary_score": float(pair.mean()), "ordinary_ci95": ci(pair),
                    "ordinary_breakdown": [int((pair == 1).sum()), int(((pair > 0) & (pair < 1)).sum()), int((pair == 0).sum())],
                    "first_hands": len(logs), "redrawn": len(changed), "change_share": len(changed) / max(len(logs), 1),
                    "natural_share": st["Natural"] / max(st["Games"], 1), "open_dec": st["OpenDec"], "open_mull": st["OpenMull"],
                    **describe(logs, land)})
        if a.playout:
            res["po_ms_per_decision"] = round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1)
        if a.mode == "raw":
            rng = np.random.default_rng(a.seed + 1)
            unchanged = [d for d in range(len(deals)) if d not in set(changed)]
            check = sorted(rng.choice(unchanged, min(a.check_unchanged, len(unchanged)), replace=False).tolist()) if unchanged else []
            replay = changed + check
            sC, _, _ = play(decks, [deals[d] for d in replay], a, "")
            ctrl = {d: sC[k] for k, d in enumerate(replay)}
            bad = [d for d in check if ctrl[d] != sT[d]]
            diff = np.zeros(len(deals))
            for d in changed:
                diff[d] = sT[d] - ctrl[d]
            pd = diff.reshape(-1, 2).mean(1)
            res.update({"paired_diff_score": float(0.5 + pd.mean()), "paired_diff_ci95": ci(pd),
                        "changed_mean_diff": float(diff[changed].mean()) if changed else None,
                        "control_score_changed": float(np.mean([ctrl[d] for d in changed])) if changed else None,
                        "unchanged_checked": len(check), "unchanged_mismatch": len(bad)})
            if bad:
                res["warning"] = f"{len(bad)} unchanged deals did not repeat: paired-difference estimate invalid"
    else:  # select
        cdeals = paired_deals(a.classify_pairs, len(decks), a.classify_seed, None)
        _, clog, _ = play(decks, cdeals, argparse.Namespace(**{**vars(a), "playout": 0, "games": 256}), a.open,
                          max_decisions=a.classify_decisions)
        if len(clog) != len(cdeals):
            raise RuntimeError(f"classified {len(clog)} of {len(cdeals)} openings")
        ch = np.array([clog[d]["net_mull"] for d in range(len(cdeals))]).reshape(-1, 2).any(1)
        f = float(ch.mean())
        f_se = float(np.sqrt(f * (1 - f) / len(ch)))
        sel_end = a.select_end if a.select_end > 0 else a.pairs
        sel = np.nonzero(ch)[0][a.select_start:sel_end]
        src = [2 * int(k) + j for k in sel for j in (0, 1)]
        deals = [cdeals[i] for i in src]
        sT, logs, st = play_chunked(decks, deals, a, a.open, chunk_file)
        pT = np.array([sT[d] for d in range(len(deals))]).reshape(-1, 2).mean(1)
        np.save(out / f"{a.tag}_{a.mode}_s{a.seed}_pair_scores.npy", pT)
        # without the model a selected pair is the same a5 game twice with the seats' labels swapped, so it splits
        # (0.5) exactly; replay the first --control-pairs pairs to check that rather than all of them
        nc = min(a.control_pairs, len(sel))
        pC = np.array([], dtype=np.float64)
        if nc > 0:
            sC, _, _ = play(decks, deals[:2 * nc], a, "")
            pC = np.array([sC[d] for d in range(2 * nc)]).reshape(-1, 2).mean(1)
        pd = pT - 0.5
        m, m_se = float(pd.mean()), float(pd.std(ddof=1) / np.sqrt(len(pd))) if len(pd) > 1 else float("nan")
        est = 0.5 + f * m
        se = float(np.sqrt((f * m_se) ** 2 + (m * f_se) ** 2))
        # the openings must have been the same when the games were played in full (with search) as when classified
        moved = sum(int(logs[k]["net_mull"] != clog[src[k]]["net_mull"]) for k in range(len(deals)))
        res.update({"classified_pairs": len(ch), "changed_pair_share": f, "changed_pair_share_se": f_se,
                    "selected_pairs": int(len(sel)), "selected_mean_pair_change": m, "selected_mean_pair_change_ci95": 1.96 * m_se,
                    "selected_treated_score": float(pT.mean()), "selected_breakdown": [int((pT == 1).sum()),
                    int((pT == 0.5).sum()), int((pT == 0).sum())], "control_pairs_checked": nc,
                    "control_pairs_not_split": int((pC != 0.5).sum()),
                    "score": est, "ci95": 1.96 * se, "classification_mismatch": moved,
                    "natural_share": st["Natural"] / max(st["Games"], 1), **describe(clog, land)})
        if a.playout:
            res["po_ms_per_decision"] = round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1)
        if res["control_pairs_not_split"] or moved:
            res["warning"] = "a control pair did not split or an opening moved: the selected estimate is invalid"
    res.update({"wall_h": round((time.time() - t0) / 3600, 3), "cpu_h": round((cpu() - c0) / 3600, 3)})
    line = json.dumps(res)
    print(line, flush=True)
    with (out / f"{a.tag}_{a.mode}_s{a.seed}.jsonl").open("a") as fh:
        fh.write(line + "\n")


if __name__ == "__main__":
    main()

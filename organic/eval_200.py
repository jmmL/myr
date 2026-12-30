"""Exp 200 matches: a7 + the picked opening rules (model 0, the deal's learner seat) against a7 (model 1), held-out
decks, seat-swapped pairs, everything in Go (liborganic-200). The rules act only at model 0's first keep-or-redraw and
its first mulligan's bottoming, and the seat's raw choice is still drawn there, so with DealRng a deal whose opening
the rules leave alone plays exactly as a7 against a7 (TestOpenRuleUnchanged, raw and with play-out search).

  raw       5,000 pairs raw: the ordinary paired score, then the deals whose opening changed replayed without the
            rules (plus 40 unchanged deals as a check); paired-difference estimate 0.5 + mean pair change. With
            --yard-open / --yard-bottom the yardstick (218/306-fact models refitted on a7) is scored on the same deals.
            --deck-pool plays another set (exp 313: MH3); pairs the engine refuses to deal are left out and counted.
  classify  which pairs change: the openings of --classify-pairs held-out pairs (games cut after 8 decisions);
            writes the share f and the ordered list of changed pairs.
  search    play changed pairs [--from, --to) of that list with the crowned search on both seats (a7, 144 play-outs
            cap, stop rule z 2 / eq 0.005 / step 8, turns 2, depth 40, top 16, tau 0.0067), resumable 10-pair chunks;
            --control N replays the first N of those pairs without the rules (each must split).
  read      gather every search chunk under --kaggle-dir: interim (look 1, fixed: futility if the played-pair score
            <= 0.500, early keep if z >= 2.80) or final (keep if z >= 1.98). Overall score = 0.5 + f x (played - 0.5).
"""
import argparse
import glob
import json
import os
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
Z_LOOK1, Z_FINAL = 2.80, 1.98
MAX_REFUSED = 0.05  # share of deals whose deck pairing the engine may refuse (MH3: about 1.5%)


def split_decks(split, pool=POOL_TSV):
    pool = Path(pool)
    import deck_lists
    deck_lists.check_pool(pool)
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    out = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]
    if split == "eval":  # exp 280: never the sealed crowning decks
        import sealed
        out = sealed.drop(out)
    return out


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def rules_extra(a, on=True, yard=False):
    ex = {}
    if not on:
        return ex
    if yard:
        if a.yard_open:
            ex["open_net"] = [a.yard_open]
        if a.yard_bottom:
            ex["bottom_net"] = [a.yard_bottom]
        if a.yard_open and json.loads(Path(a.yard_open).read_text())["nf"] > 218:
            ex["open_possible"] = 32
        return ex
    if a.open_rule:
        ex["open_rule"] = [a.open_rule]
    if a.bottom_rule:
        ex["bottom_rule"] = [a.bottom_rule]
    return ex


def play(decks, deals, a, extra, search=False, max_decisions=4000, games=256, refused_ok=False):
    """-> {deal: score}, {deal: opening log}, stats. With refused_ok a deal the engine refused is missing from both."""
    ex = {"search": True, "go_net": [str(a.net), str(a.net)], "open_log": True, "deal_rng": True}
    ex.update(json.loads(os.environ.get("MATCH_EXTRA") or "{}"))   # exp 345: how both seats play, e.g. all_options
    ex.update(extra)
    R = 0
    if search:
        R = a.rows
        ex.update(playout=a.playout, opp_playout=a.playout, playout_rows=R, playout_turns=2, playout_depth=40,
                  playout_tau=a.tau, opp_playout_tau=a.tau, playout_cap=16, opp_belief=a.belief,
                  opp_belief_pool=str(POOL_TSV), go_threads=a.go_threads)
        ex.update(stoprule.config(a, opp=True))
    g = max(1, min(games, len(deals)))
    env = Env(decks, batch=g * (1 + R), opp=OPP_SELF, deals=deals, max_decisions=max_decisions, extra=ex)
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
    gone = len(deals) - len(score)
    if gone and not (refused_ok and gone == st.get("BadDeals", 0) and gone <= MAX_REFUSED * len(deals)):
        raise RuntimeError(f"{len(deals) - len(score)} deals reported no end")
    return score, logs, st


def changed_of(logs, n, yard=False):
    k = "net_mull" if yard else "rule_mull"
    return [d for d in range(n) if logs.get(d, {}).get(k)]


def raw_arm(decks, deals, a, yard):
    sT, logs, st = play(decks, deals, a, rules_extra(a, yard=yard), refused_ok=True)
    # both games of a pair share the decks, so a refused pairing takes the whole pair out
    keep = [k for k in range(len(deals) // 2) if 2 * k in sT and 2 * k + 1 in sT]
    refused = len(deals) // 2 - len(keep)
    if refused:
        src = [2 * k + j for k in keep for j in (0, 1)]
        deals = [deals[d] for d in src]
        sT = {i: sT[d] for i, d in enumerate(src)}
        logs = {i: logs[d] for i, d in enumerate(src) if d in logs}
    n = len(deals)
    s = np.array([sT[d] for d in range(n)])
    changed = changed_of(logs, n, yard)
    rng = np.random.default_rng(a.seed + 1)
    unchanged = sorted(set(range(n)) - set(changed))
    check = sorted(rng.choice(unchanged, min(40, len(unchanged)), replace=False).tolist()) if unchanged else []
    replay = changed + check
    sC, _, _ = play(decks, [deals[d] for d in replay], a, {})
    ctrl = {d: sC[k] for k, d in enumerate(replay)}
    diff = np.zeros(n)
    for d in changed:
        diff[d] = sT[d] - ctrl[d]
    pd = diff.reshape(-1, 2).mean(1)
    pair = s.reshape(-1, 2).mean(1)
    se = pd.std(ddof=1) / np.sqrt(len(pd))
    return {"score": float(0.5 + pd.mean()), "ci95": float(1.96 * se), "low": float(0.5 + pd.mean() - 1.96 * se),
            "ordinary_score": float(pair.mean()), "ordinary_ci95": float(1.96 * pair.std(ddof=1) / np.sqrt(len(pair))),
            "refused_pairs": refused, "first_hands": len(logs), "redrawn": len(changed), "redraw_share": len(changed) / max(len(logs), 1),
            "changed_mean_diff": float(diff[changed].mean()) if changed else None,
            "bottom_rule_used": int(st.get("BottomDec", 0)), "unchanged_checked": len(check),
            "unchanged_mismatch": sum(int(ctrl[d] != sT[d]) for d in check),
            "redraw_share_play_draw": [float(np.mean([logs[d].get("rule_mull" if not yard else "net_mull", False)
                                                      for d in logs if logs[d]["on_play"] == v] or [0])) for v in (1, 0)],
            "natural_share": st["Natural"] / max(st["Games"], 1)}


def mode_raw(a):
    decks = split_decks("eval", a.deck_pool)
    deals = paired_deals(a.pairs, len(decks), a.seed, None)
    t0, c0 = time.time(), cpu()
    res = {"pairs": a.pairs, "seed": a.seed, "deck_pool": a.deck_pool, "open_rule": a.open_rule, "bottom_rule": a.bottom_rule}
    res.update(raw_arm(decks, deals, a, False))
    if a.yard_open or a.yard_bottom:
        res["yardstick"] = raw_arm(decks, deals, a, True)
    res["warning"] = "unchanged deals did not repeat: estimate invalid" if res["unchanged_mismatch"] else None
    res.update(wall_h=round((time.time() - t0) / 3600, 3), cpu_h=round((cpu() - c0) / 3600, 3),
               cores_used=round((cpu() - c0) / max(time.time() - t0, 1e-9), 2))
    if res["unchanged_mismatch"]:
        res["low"] = 0.0  # fail the gate: the estimate is not valid
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def mode_classify(a):
    decks = split_decks("eval")
    cdeals = paired_deals(a.classify_pairs, len(decks), a.seed, None)
    t0 = time.time()
    _, logs, _ = play(decks, cdeals, a, rules_extra(a), max_decisions=a.classify_decisions)
    if len(logs) != len(cdeals):
        raise RuntimeError(f"classified {len(logs)} of {len(cdeals)} openings")
    ch = np.array([bool(logs[d].get("rule_mull")) for d in range(len(cdeals))]).reshape(-1, 2).any(1)
    sel = np.nonzero(ch)[0].tolist()
    res = {"seed": a.seed, "classified_pairs": int(len(ch)), "f": float(ch.mean()),
           "f_se": float(np.sqrt(ch.mean() * (1 - ch.mean()) / len(ch))), "selected": sel,
           "rule_mull": {str(2 * k + j): bool(logs[2 * k + j].get("rule_mull")) for k in sel for j in (0, 1)},
           "wall_s": round(time.time() - t0, 1)}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res))
    print(json.dumps({k: v for k, v in res.items() if k not in ("selected", "rule_mull")}), flush=True)


def mode_search(a):
    decks = split_decks("eval")
    cl = json.loads(Path(a.classified).read_text())
    cdeals = paired_deals(cl["classified_pairs"], len(decks), cl["seed"], None)
    sel = cl["selected"][a.from_:a.to]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        done = {json.loads(ln)["chunk_from"] for ln in out.read_text().splitlines() if ln.strip()}
    t0 = time.time()
    total = len(sel)
    fin = sum(json.loads(ln)["n"] for ln in out.read_text().splitlines() if ln.strip()) if out.exists() else 0
    for c0 in range(0, total, a.chunk):
        g0 = a.from_ + c0
        if g0 in done:
            continue
        if time.time() - t0 > a.hours * 3600:
            print(json.dumps({"stop": "hours", "pairs_done": fin}), flush=True)
            break
        pk = sel[c0:c0 + a.chunk]
        src = [2 * k + j for k in pk for j in (0, 1)]
        tc, cc = time.time(), cpu()
        sT, logs, st = play(decks, [cdeals[i] for i in src], a, rules_extra(a, on=not a.control), search=True,
                            games=len(src))
        pairs = np.array([sT[d] for d in range(len(src))]).reshape(-1, 2).mean(1)
        moved = 0 if a.control else sum(int(bool(logs[k].get("rule_mull")) != cl["rule_mull"][str(src[k])])
                                        for k in range(len(src)))
        rec = {"chunk_from": g0, "n": len(pk), "pairs": pk, "pair_scores": pairs.tolist(), "control": a.control,
               "moved": moved, "wall_s": round(time.time() - tc, 1), "cpu_s": round(cpu() - cc, 1),
               "po_ms_per_decision": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1)}
        with out.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
        fin += len(pk)
        allp = [s for ln in out.read_text().splitlines() if ln.strip() for s in json.loads(ln)["pair_scores"]]
        sc = float(np.mean(allp))
        ci = 1.96 * float(np.std(allp, ddof=1) / np.sqrt(len(allp))) if len(allp) > 1 else float("nan")
        print(f"PROGRESS pairs={fin}/{total} score={sc:.4f} ci95={ci:.4f} range={a.from_}-{a.to} "
              f"wall_h={(time.time() - t0) / 3600:.2f} cores={rec['cpu_s'] / max(rec['wall_s'], 1e-9):.2f}", flush=True)


def gather(kdir):
    recs, cls = {}, []
    for p in glob.glob(f"{kdir}/**/search_*.jsonl", recursive=True):
        for ln in Path(p).read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                recs[(r["control"], r["chunk_from"])] = r  # a chunk copied twice counts once
    for p in glob.glob(f"{kdir}/**/classified.json", recursive=True):
        c = json.loads(Path(p).read_text())
        cls.append((c["f"], c["f_se"], c["classified_pairs"], len(c["selected"])))
    return recs, cls


def mode_read(a):
    recs, cls = gather(a.kaggle_dir)
    if not cls:
        raise SystemExit("no classified.json under " + a.kaggle_dir)
    if len({c[:3] for c in cls}) > 1:
        raise SystemExit(f"shards classified differently: {set(cls)}")
    f, f_se, ncl, nsel = cls[0]
    played = [s for (ctl, _), r in sorted(recs.items()) if not ctl for s in r["pair_scores"]]
    ctrl = [s for (ctl, _), r in sorted(recs.items()) if ctl for s in r["pair_scores"]]
    moved = sum(r["moved"] for r in recs.values())
    n = len(played)
    m = float(np.mean(played)) if n else float("nan")
    se = float(np.std(played, ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    z = (m - 0.5) / se if se and se == se and se > 0 else 0.0
    overall = 0.5 + f * (m - 0.5)
    o_se = float(np.sqrt((f * se) ** 2 + ((m - 0.5) * f_se) ** 2))
    res = {"look": a.look, "played_pairs": n, "played_score": m, "played_se": se, "z": z, "f": f, "f_se": f_se,
           "classified_pairs": ncl, "selected_pairs": nsel, "overall_score": overall,
           "overall_low": overall - 1.96 * o_se, "overall_high": overall + 1.96 * o_se,
           "breakdown": [int(np.sum(np.array(played) == 1)), int(np.sum(np.array(played) == 0.5)),
                         int(np.sum(np.array(played) == 0))],
           "control_pairs": len(ctrl), "control_not_split": int(sum(1 for s in ctrl if s != 0.5)),
           "classification_moved": moved}
    valid = res["control_not_split"] == 0 and moved == 0
    res["valid"] = valid
    if a.look == "interim":
        res["early_keep"] = bool(valid and z >= Z_LOOK1)
        res["futility"] = bool(n > 0 and m <= 0.5)
        res["continue"] = int(valid and n >= a.min_pairs and not res["futility"])
    else:
        res["keep"] = bool(valid and n >= a.min_pairs and z >= Z_FINAL)
        res["verdict"] = "keep" if res["keep"] else ("inconclusive" if m > 0.5 else "discard")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["raw", "classify", "search", "read"])
    ap.add_argument("--net", default=str(A7))
    ap.add_argument("--deck-pool", default=str(POOL_TSV), help="raw: pool.tsv of the set to play (default Foundations)")
    ap.add_argument("--open-rule", default="")
    ap.add_argument("--bottom-rule", default="")
    ap.add_argument("--yard-open", default="")
    ap.add_argument("--yard-bottom", default="")
    ap.add_argument("--pairs", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=22003)
    ap.add_argument("--classify-pairs", type=int, default=40000)
    ap.add_argument("--classify-decisions", type=int, default=8)
    ap.add_argument("--classified", default="")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--control", action="store_true", help="search: play without the rules (control pairs)")
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--hours", type=float, default=5.5)
    ap.add_argument("--playout", type=int, default=144)
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--tau", type=float, default=0.0067)
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--go-threads", type=int, default=2)
    stoprule.add_args(ap, opp=True)
    ap.add_argument("--kaggle-dir", default="")
    ap.add_argument("--look", choices=["interim", "final"], default="interim")
    ap.add_argument("--min-pairs", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.mode != "raw" and Path(a.deck_pool).resolve() != POOL_TSV.resolve():
        raise SystemExit("--deck-pool is for the raw mode: classify and search are exp 200's Foundations match")
    {"raw": mode_raw, "classify": mode_classify, "search": mode_search, "read": mode_read}[a.mode](a)


if __name__ == "__main__":
    main()

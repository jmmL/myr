"""Exp 246: a8's raw ladder (AGENTS.md 2.6, standing crowning rule). a8 with no search = a7's network + exp 200's
opening rules (CROWNED_BOT.md, organic/crown_a8.json: open_rule / bottom_rule on the a8 seat only; the play-out
look-ahead settings there act only inside search, so raw a8 never uses them). a8 plays each earlier a-line crown raw,
2,000 seat-swapped pairs each, seed 21625, on the same decks and deals as 162 and 199 (organic/h2h.py with
organic/runs/080-a5/L's deck list), so each row sits next to 199's a7 row on identical deals.

Both seats play in Go (go_net: a7's .orgw for a8, the anchor's .orgw for the anchor): exp 200's rules live in the Go
model seat, so a8 cannot be played through h2h.py's Python loop. Raw = the network's sampled policy in Go (no play-out,
no tree); the anchors' .orgw exports are the ones 175's opponent pool used. Under OppSelf the deal's learner seat is
model 0 (a8) and the other seat model 1 (the anchor); every game slot is its own goroutine, so one process uses all
GOMAXPROCS cores.

Per anchor, as exp 200's raw screen did (eval_200.py raw_arm), with deal_rng the deals whose opening a8's rules leave
alone play exactly as a7 would, so the run also replays only the deals the rules changed (plus 40 unchanged as a check)
with the rules off. That gives, at ~25% extra games:
  score          a8 vs the anchor, ordinary paired score (the ladder row)
  rule_gain      a8 minus a7 against this anchor on the same deals (paired difference; much tighter than the row)
  a7_same_deals  a7 (in Go) vs the anchor on the same deals = score - rule_gain; next to 199's row it checks that the
                 Go path reproduces 199's Python numbers (no extra games)
Does 200's opening gain hold against weaker opponents? rule_gain per anchor answers it directly.

  python organic/ladder_246.py --anchors a3,a4,a5,a6 --out organic/runs/246-a8-raw-ladder
  python organic/ladder_246.py --smoke ...        # tiny run, any decks (cloud check)
  python organic/ladder_246.py summary --out DIR  # table, monotonic check, ANCHOR_LADDER.tsv rows
"""
import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env, run_decks  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
A7 = "organic/runs/170-retrain-corrected/pick/final.orgw"
OPEN_RULE = "organic/runs/200-mulligan/open_fit/open_rule.json"
BOTTOM_RULE = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
NETS = {  # the a-line crowns' Go exports (175's opponent pool; CROWNED_BOT.md history)
    "a3": "organic/runs/069-speed/a3.orgw",
    "a4": "organic/runs/074-a4/A/final.orgw",
    "a5": "organic/runs/080-a5/L/final.orgw",
    "a6": "organic/runs/098-judge-credit/kaggle/J/final.orgw",
    "a7": A7,
}
DECK_RUN = "organic/runs/080-a5/L"  # 162 / 199: h2h.py's run dir (its held-out deck list and pairs)
# 199 (a7 raw vs each anchor, same decks/deals/seed, Python path, lib 173b) and 200's raw screen (a8 raw vs a7 raw).
REF_199 = {"a3": 0.624, "a4": 0.604, "a5": 0.553, "a6": 0.523}
REF_A7 = {"score": 0.513, "ci95": 0.005, "pairs": 5000, "source": "200-raw (seed 22003, pool eval split)"}
# Registered forecasts (246 md), and the same moderated for optimism bias (AGENTS.md, 20 Dec: 13/13 recent small-tweak
# forecasts ran high): a8 row = 199's a7 row + half of 200's +1.3 raw gain.
PRED = {"a3": 0.635, "a4": 0.615, "a5": 0.565, "a6": 0.535, "a7": 0.513}
PRED_MOD = {k: round(v + 0.0065, 3) for k, v in REF_199.items()}


def paired_deals(n_pairs, n_decks, seed, pairs=None):
    """rollout.paired_deals, copied so this job needs no torch (~0.5 GB less); test_ladder_246.py checks they match."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_pairs):
        if pairs:
            a, b = pairs[rng.integers(len(pairs))]
        else:
            a, b = rng.integers(n_decks), rng.integers(n_decks)
        s = int(rng.integers(1, 2**62))
        out += [(int(a), int(b), s, 0), (int(a), int(b), s, 1)]
    return out


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def play(decks, deals, anchor_net, rules, games, max_decisions=4000):
    """Raw games in Go: model 0 (the deal's learner seat) = a7's net (+ 200's rules when rules), model 1 = anchor."""
    ex = {"search": True, "go_net": [A7, anchor_net], "open_log": True, "deal_rng": True}
    if rules:
        ex.update(open_rule=[OPEN_RULE, ""], bottom_rule=[BOTTOM_RULE, ""])
    env = Env(decks, batch=max(1, min(games, len(deals))), opp=OPP_SELF, deals=deals, max_decisions=max_decisions,
              extra=ex)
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
            raise RuntimeError("a row reached Python although both seats play in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    for r in env.open_log():
        logs[r["deal"]] = r
    st = env.stats()
    env.close()
    if len(score) != len(deals):
        raise RuntimeError(f"{len(deals) - len(score)} of {len(deals)} deals reported no end")
    return score, logs, st


def pair_stats(pair):
    se = pair.std(ddof=1) / np.sqrt(len(pair)) if len(pair) > 1 else float("nan")
    return float(pair.mean()), float(1.96 * se)


def arm(decks, deals, name, games, seed, check=40):
    net = NETS[name]
    t0, c0 = time.time(), cpu()
    sT, logs, st = play(decks, deals, net, True, games)
    n = len(deals)
    s = np.array([sT[d] for d in range(n)])
    changed = [d for d in range(n) if logs.get(d, {}).get("rule_mull")]
    unchanged = sorted(set(range(n)) - set(changed))
    rng = np.random.default_rng(seed + 1)
    chk = sorted(rng.choice(unchanged, min(check, len(unchanged)), replace=False).tolist()) if unchanged else []
    replay = changed + chk
    sC, _, _ = play(decks, [deals[d] for d in replay], net, False, games) if replay else ({}, None, None)
    ctrl = {d: sC[k] for k, d in enumerate(replay)}
    diff = np.zeros(n)
    for d in changed:
        diff[d] = sT[d] - ctrl[d]
    pair = s.reshape(-1, 2).mean(1)
    pd = diff.reshape(-1, 2).mean(1)
    sc, ci = pair_stats(pair)
    g, gci = pair_stats(pd)
    a7p = pair - pd  # a7 (rules off) vs the anchor, per pair, on the same deals
    a7s, a7ci = pair_stats(a7p)
    mism = sum(int(ctrl[d] != sT[d]) for d in chk)
    wall, used = time.time() - t0, cpu() - c0
    return {"anchor": name, "anchor_net": net, "pairs": int(len(pair)), "score": sc, "ci95": ci,
            "low": sc - ci, "high": sc + ci,
            "sweep": int((pair == 1).sum()), "split": int((pair == 0.5).sum()), "loss": int((pair == 0).sum()),
            "rule_gain": g, "rule_gain_ci95": gci, "a7_same_deals": a7s, "a7_same_deals_ci95": a7ci,
            "ref_199": REF_199.get(name), "pred": PRED.get(name), "pred_moderated": PRED_MOD.get(name),
            "first_hands": len(logs), "redrawn": len(changed), "redraw_share": len(changed) / max(len(logs), 1),
            "bottom_rule_used": int(st.get("BottomDec", 0)), "unchanged_checked": len(chk),
            "unchanged_mismatch": mism,
            "warning": "unchanged deals did not repeat: rule_gain / a7_same_deals invalid" if mism else None,
            "natural_share": st["Natural"] / max(st["Games"], 1), "games": int(n + len(replay)),
            "wall_min": round(wall / 60, 2), "cpu_h": round(used / 3600, 3), "cores_used": round(used / max(wall, 1e-9), 2)}


def decks_and_deals(a):
    if a.deck_run:
        cfg = json.loads((ROOT / a.deck_run / "config.json").read_text())
        decks, dpairs = run_decks(cfg, keep_sealed=True)  # crowning ladder: the same deals as 162/199/246
    else:  # smoke: the pool's held-out split (exp 200's raw screen decks)
        pool = ROOT / "draft-zero/data/gorge/pool.tsv"
        rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
        decks, dpairs = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"], None
    return decks, paired_deals(a.pairs, len(decks), a.seed, dpairs)


def run(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in [A7, OPEN_RULE, BOTTOM_RULE] + [NETS[x] for x in a.anchors]:
        if not (ROOT / f).exists():
            raise SystemExit(f"missing {f}")
    decks, deals = decks_and_deals(a)
    meta = {"lib": os.environ.get("ORGANIC_LIB"), "seed": a.seed, "pairs": a.pairs, "deck_run": a.deck_run,
            "decks": len(decks), "gomaxprocs": os.environ.get("GOMAXPROCS"), "games": a.games}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    for name in a.anchors:
        f = out / f"a8-vs-{name}.json"
        if f.exists() and not a.force:
            print(f"[246] {name}: exists, skipped", flush=True)
            continue
        r = arm(decks, deals, name, a.games, a.seed)
        f.write_text(json.dumps(r, indent=1))
        print(f"[246] {time.strftime('%H:%M:%S', time.gmtime())} a8 vs {name}: {r['score']:.4f} +- {r['ci95']:.4f}"
              f"  rule_gain {r['rule_gain']:+.4f} +- {r['rule_gain_ci95']:.4f}  a7 same deals {r['a7_same_deals']:.4f}"
              f" (199: {r['ref_199']})  {r['wall_min']} min, {r['cores_used']} cores", flush=True)
    summary(a)


def summary(a):
    out = Path(a.out)
    rows = {}
    for name in ("a3", "a4", "a5", "a6", "a7"):
        f = out / f"a8-vs-{name}.json"
        if f.exists():
            rows[name] = json.loads(f.read_text())
    if "a7" not in rows:
        rows["a7"] = {"anchor": "a7", **REF_A7, "from_200": True}
    order = [k for k in ("a3", "a4", "a5", "a6", "a7") if k in rows]
    sc = [rows[k]["score"] for k in order]
    # Monotonic: a8 should score more against older crowns. A reversal only counts if the two ranges don't overlap.
    reversals = [(order[i], order[i + 1]) for i in range(len(order) - 1)
                 if sc[i] < sc[i + 1] and (sc[i] + rows[order[i]]["ci95"]) < (sc[i + 1] - rows[order[i + 1]]["ci95"])]
    beats_all = all(rows[k]["score"] - rows[k]["ci95"] > 0.5 for k in order)
    tsv = [f"a8 raw\t{k} raw\traw, no search, held-out decks, seed 21625\t{rows[k]['pairs']}\t{rows[k]['score']:.4f}\t"
           f"{rows[k]['ci95']:.4f}\t{rows[k].get('sweep', '')}/{rows[k].get('split', '')}/{rows[k].get('loss', '')}\t"
           f"2026-12-20_246_a8-raw-ladder" for k in order if not rows[k].get("from_200")]
    res = {"rows": rows, "order": order, "monotonic": not reversals, "reversals": reversals, "beats_all": beats_all,
           "mean_rule_gain": float(np.mean([rows[k]["rule_gain"] for k in order if "rule_gain" in rows[k]] or [np.nan])),
           "any_mismatch": any(rows[k].get("unchanged_mismatch") for k in order), "anchor_ladder_tsv": tsv}
    (out / "result.json").write_text(json.dumps(res, indent=1))
    print("anchor  a8 score (95%)        rule gain          a7 same deals  199 a7  pred(mod)", flush=True)
    for k in order:
        r = rows[k]
        if r.get("from_200"):
            print(f"{k:6}  {r['score']:.3f} +- {r['ci95']:.3f}  (from {r['source']})")
            continue
        print(f"{k:6}  {r['score']:.3f} +- {r['ci95']:.3f}   {r['rule_gain']:+.4f} +- {r['rule_gain_ci95']:.4f}   "
              f"{r['a7_same_deals']:.3f}          {r['ref_199']}   {r['pred_moderated']}")
    print(json.dumps({k: res[k] for k in ("monotonic", "reversals", "beats_all", "mean_rule_gain", "any_mismatch")}),
          flush=True)
    for ln in tsv:
        print(ln)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="run", choices=["run", "summary"])
    ap.add_argument("--anchors", default="a3,a4,a5,a6", help="comma list from a3..a7 (a7 = 200's raw screen by default)")
    ap.add_argument("--pairs", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=21625)
    ap.add_argument("--deck-run", default=DECK_RUN, help="run dir whose config.json gives the decks ('' = pool eval)")
    ap.add_argument("--games", type=int, default=512, help="game slots per Env (one goroutine each)")
    ap.add_argument("--out", default="organic/runs/246-a8-raw-ladder")
    ap.add_argument("--force", action="store_true", help="replay anchors whose result already exists")
    ap.add_argument("--smoke", action="store_true", help="4 pairs, pool eval decks, out/smoke")
    a = ap.parse_args()
    a.anchors = [x for x in a.anchors.split(",") if x]
    bad = [x for x in a.anchors if x not in NETS]
    if bad:
        raise SystemExit(f"unknown anchors {bad}")
    if a.smoke:
        a.pairs, a.deck_run, a.out, a.force = min(a.pairs, 4), "", str(Path(a.out) / "smoke"), True
    os.chdir(ROOT)
    (summary if a.mode == "summary" else run)(a)


if __name__ == "__main__":
    main()

"""Exp 209: where do the look-ahead player's 3.7 points come from, and can it look less often?
(experiments/2026-12-18_209_lookahead-anatomy.md). Library organic/liborganic-209.dylib (organic/build_209.sh: 202's
build + gorge look209.go). Model 0 = a7 as the look-ahead player (202's tau 0.03, 4 re-dealt worlds), model 1 = a7 raw.

  anat     one shard of the anatomy run (training decks): the look-ahead player vs a7 raw with every looked model-0
           decision logged and forked against a coupled plain-policy move (look_fork_p 1). Per-pair scores to
           OUT/anat/shards/, the log to OUT/anat/logs/<stem>.jsonl.
  analyse  the anatomy: each decision's fork gain win_a - win_b (0 where the coupled move is the one played) summed
           per game is, in expectation, the player's whole gain over a7 raw (performance-difference identity), so
           sums by decision kind, policy confidence, turn, menu size split the 3.7 points. Fits the skip rule (per
           kind, look only below a policy-confidence threshold) that saves the most look work while the forks'
           estimate of the lost gain plus one standard error stays under --budget points. -> anatomy.json,
           anatomy.md, rule.json.
  raw      one shard of a held-out raw arm vs a7 raw: full (202's player), sel (rule.json), k8 (8 worlds), greedy
           (best shifted move instead of a sample).
  merge    per-arm scores, paired differences against full, look work per game -> raw/result.json.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look_202 as L  # noqa: E402
from rollout import paired_deals  # noqa: E402

KINDS = ["none", "priority", "attackers", "blockers", "target", "modes", "choose", "trig-order", "mulligan"]
RULE_KINDS = KINDS[1:8]
PTOP_EDGES = [0.0, 0.5, 0.7, 0.85, 0.95, 0.99, 1.0001]  # bins of the policy's top probability
TURN_EDGES = [0, 3, 5, 7, 10, 10_000]
NOPT_EDGES = [2, 3, 5, 9, 10_000]
TV_EDGES = [0.0, 0.01, 0.05, 0.15, 0.3, 1.0001]
Z95 = 1.96


def binlabel(edges, k):
    a, b = edges[k], edges[k + 1]
    return f"{a:g}+" if k == len(edges) - 2 else f"[{a:g}, {b:g})"


def cpu():
    return L.cpu()


# ---------------------------------------------------------------- shards

def arm_extra(a, arm):
    tau = a.tau
    if a.pick and Path(a.pick).exists():
        tau = json.loads(Path(a.pick).read_text())["tau"]
    ex = {"look_tau": [tau, 0.0], "look_k": 4}
    if arm == "k8":
        ex["look_k"] = 8
    elif arm == "greedy":
        ex["look_greedy"] = True
    elif arm == "sel":
        ex["look_rule"] = json.loads(Path(a.rule).read_text())["rule"]
    elif arm != "full":
        raise SystemExit(f"unknown arm {arm}")
    return ex, tau


def run_shard(a, sub, split, arm, log=False):
    decks = L.split_decks(split)
    deals = paired_deals(a.pairs, len(decks), a.seed, None)[2 * a.start:2 * a.end]
    ex, tau = arm_extra(a, arm)
    d = Path(a.out) / sub / "shards" / a.tag
    d.mkdir(parents=True, exist_ok=True)
    stem = f"s{a.seed}_{a.start:06d}_{a.end:06d}"
    if log:
        ld = Path(a.out) / sub / "logs"
        ld.mkdir(parents=True, exist_ok=True)
        lp = ld / f"{stem}.jsonl"
        lp.unlink(missing_ok=True)  # the library appends: a rerun of a killed shard starts the log afresh
        ex.update(look_log=str(lp.resolve()), look_fork_p=a.fork_p)
    t0, c0 = time.time(), cpu()
    pair, st = L.play(decks, deals, ex, games=a.games)
    np.save(d / f"{stem}.tmp.npy", pair)
    w = time.time() - t0
    ld_ = max(st.get("LookDec", 0), 1)
    info = {"tag": a.tag, "arm": arm, "tau": tau, "look_k": ex["look_k"], "split": split, "seed": a.seed,
            "start": a.start, "end": a.end, "score": round(float(pair.mean()), 5), "wall_s": round(w, 1),
            "cpu_s": round(cpu() - c0, 1), "cores_used": round((cpu() - c0) / max(w, 1e-9), 2),
            "games": 2 * (a.end - a.start), "look_dec": st.get("LookDec", 0), "look_skip": st.get("LookSkip", 0),
            "look_evals": st.get("LookEvals", 0), "look_s": round(st.get("LookNanos", 0) / 1e9, 2),
            "look_ms": round(st.get("LookNanos", 0) / ld_ / 1e6, 2), "look_forks": st.get("LookForks", 0)}
    (d / f"{stem}.json").write_text(json.dumps(info))
    (d / f"{stem}.tmp.npy").rename(d / f"{stem}.npy")  # last: the .npy marks the shard done
    print(json.dumps(info), flush=True)


def mode_anat(a):
    run_shard(a, "anat", "train", "full", log=True)


def mode_raw(a):
    run_shard(a, "raw", "eval", a.tag)


# ---------------------------------------------------------------- analysis

def load_anat(anat_dir):
    """Every logged decision of the anatomy shards whose .npy exists (finished), with a game index per shard game."""
    anat = Path(anat_dir)
    rows, n_games, n_pairs, score_sum, cost = [], 0, 0, 0.0, defaultdict(float)
    for npy in sorted((anat / "shards" / "full").glob("s*_*_*.npy")):
        if ".tmp" in npy.name:
            continue
        info = json.loads(npy.with_suffix(".json").read_text())
        pair = np.load(npy)
        gbase = n_games
        n_pairs += len(pair)
        score_sum += float(pair.sum())
        n_games += 2 * len(pair)
        for k in ("cpu_s", "look_s", "look_dec", "look_evals"):
            cost[k] += info.get(k, 0)
        log = anat / "logs" / f"{npy.stem}.jsonl"
        if not log.exists() and log.with_suffix(".jsonl.gz").exists():
            log = log.with_suffix(".jsonl.gz")
        text = gzip.decompress(log.read_bytes()).decode() if log.suffix == ".gz" else log.read_text()
        games = {}
        for ln in text.splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            g = games.setdefault(r["game"], len(games))
            r["_g"] = gbase + g
            rows.append(r)
        if len(games) > 2 * len(pair):
            raise RuntimeError(f"{log}: {len(games)} games logged, {2 * len(pair)} played")
    return rows, n_games, n_pairs, score_sum, dict(cost)


def gain_table(rows, n_games, keyf, p):
    """Per key: looks, looks per game, evals, mean TV, fork share and gain in points per game (+- 95%, clustered by
    game since a game's decisions share its luck)."""
    s = defaultdict(lambda: defaultdict(float))  # key -> game -> summed gain
    agg = defaultdict(lambda: {"looks": 0, "evals": 0.0, "us": 0.0, "tv": 0.0, "forked": 0, "over": 0})
    for r in rows:
        k = keyf(r)
        c = agg[k]
        c["looks"] += 1
        c["evals"] += r["evals"]
        c["us"] += r["look_us"]
        c["tv"] += r["tv"]
        c["over"] += int(r["over"])
        if not r["same"]:
            c["forked"] += 1
            s[k][r["_g"]] += r["win_a"] - r["win_b"]
    tot_ev = sum(c["evals"] for c in agg.values()) or 1.0
    out = {}
    for k, c in agg.items():
        g = np.zeros(n_games)
        for gi, v in s[k].items():
            g[gi] = v
        g /= p
        m = 100 * g.mean()
        h = 100 * Z95 * g.std(ddof=1) / math.sqrt(n_games) if n_games > 1 else float("nan")
        out[k] = {"looks": c["looks"], "looks_per_game": round(c["looks"] / p / n_games, 3),
                  "eval_share": round(c["evals"] / tot_ev, 4), "mean_tv": round(c["tv"] / c["looks"], 4),
                  "overrule_share": round(c["over"] / c["looks"], 4), "fork_share": round(c["forked"] / c["looks"], 4),
                  "gain_pts": round(m, 3), "ci95": round(h, 3),
                  "gain_per_100k_evals": round(m / max(c["evals"] / p / n_games, 1e-9) * 1e5, 3)}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["gain_pts"]))


def per_game(rows, n_games, keep, p):
    """Gain per game (fork sums / p) over the rows keep() selects."""
    g = np.zeros(n_games)
    for r in rows:
        if not r["same"] and keep(r):
            g[r["_g"]] += r["win_a"] - r["win_b"]
    return g / p


def bin_of(edges, x):
    for k in range(len(edges) - 1):
        if x < edges[k + 1]:
            return k
    return len(edges) - 2


def fit_rule(rows, n_games, p, budget, se_mult=1.0):
    """Greedy per-kind thresholds on the policy's top probability. A step lowers one kind's threshold by one bin
    (skipping that cell); the step with the least gain lost per eval saved goes first, while the forks' estimate of
    the lost gain plus one standard error stays within budget points. Returns rule, steps."""
    nb = len(PTOP_EDGES) - 1
    cell_ev = defaultdict(float)
    cell_g = defaultdict(lambda: np.zeros(n_games))
    for r in rows:
        k = (KINDS[r["dkind"]], bin_of(PTOP_EDGES, r["p_top"]))
        cell_ev[k] += r["evals"] / p
        if not r["same"]:
            cell_g[k][r["_g"]] += (r["win_a"] - r["win_b"]) / p
    tot_ev = sum(cell_ev.values()) or 1.0
    level = {k: nb for k in RULE_KINDS}  # look at bins < level[k]
    lost = np.zeros(n_games)
    saved, steps = 0.0, []
    while True:
        best = None
        for k in RULE_KINDS:
            if level[k] == 0:
                continue
            c = (k, level[k] - 1)
            ev = cell_ev.get(c, 0.0)
            g = cell_g[c] if c in cell_g else np.zeros(n_games)
            trial = lost + g
            est = 100 * trial.mean() + se_mult * 100 * trial.std(ddof=1) / math.sqrt(n_games)
            ratio = 100 * g.mean() / ev if ev > 0 else (math.inf if g.mean() > 0 else -math.inf)
            if est <= budget and (best is None or ratio < best[0]):
                best = (ratio, k, ev, g, est)
        if best is None:
            break
        _, k, ev, g, est = best
        level[k] -= 1
        lost += g
        saved += ev
        steps.append({"kind": k, "skip_ptop_from": PTOP_EDGES[level[k]], "saved_eval_share": round(saved / tot_ev, 4),
                      "lost_pts": round(100 * lost.mean(), 3),
                      "lost_ci95": round(100 * Z95 * lost.std(ddof=1) / math.sqrt(n_games), 3),
                      "lost_plus_se": round(est, 3)})
    rule = {}
    for k in RULE_KINDS:
        if level[k] < nb:
            rule[k] = round(PTOP_EDGES[level[k]], 4)  # look only when p_top < this (0: never)
    return rule, steps, saved / tot_ev, lost


def md_table(title, t, keyname):
    lines = [f"### {title}", "", f"| {keyname} | looks / game | share of look work | mean shift (TV) | forks | "
             "gain (points) ± 95% | points per 100k evals |", "|---|---|---|---|---|---|---|"]
    for k, c in t.items():
        lines.append(f"| {k} | {c['looks_per_game']} | {100 * c['eval_share']:.1f}% | {c['mean_tv']:.3f} | "
                     f"{100 * c['fork_share']:.1f}% | {c['gain_pts']:+.2f} ± {c['ci95']:.2f} | "
                     f"{c['gain_per_100k_evals']:+.2f} |")
    return "\n".join(lines) + "\n"


def mode_analyse(a):
    out = Path(a.out)
    rows, n_games, n_pairs, score_sum, cost = load_anat(out / "anat")
    if not rows:
        raise SystemExit("no anatomy logs")
    p = a.fork_p
    total = per_game(rows, n_games, lambda r: True, p)
    match_pts = 100 * (score_sum / n_pairs - 0.5)
    res = {"pairs": n_pairs, "games": n_games, "logged_decisions": len(rows), "fork_p": p,
           "forks": sum(1 for r in rows if not r["same"]),
           "fork_total_pts": round(100 * total.mean(), 3),
           "fork_total_ci95": round(100 * Z95 * total.std(ddof=1) / math.sqrt(n_games), 3),
           "match_pts": round(match_pts, 3), "cost": cost,
           "note": "fork_total should match match_pts within noise: forks are finished by a7 raw from the look-ahead "
                   "player's own positions (performance-difference identity)"}
    sub = defaultdict(int)
    for r in rows:
        if r["dkind"] == 6:
            sub[r["sub"]] += 1
    top_subs = {s for s, _ in sorted(sub.items(), key=lambda kv: -kv[1])[:6]}
    tables = {
        "kind": gain_table(rows, n_games, lambda r: KINDS[r["dkind"]], p),
        "ptop": gain_table(rows, n_games, lambda r: binlabel(PTOP_EDGES, bin_of(PTOP_EDGES, r["p_top"])), p),
        "kind_x_ptop": gain_table(rows, n_games, lambda r: f"{KINDS[r['dkind']]} | "
                                  f"{binlabel(PTOP_EDGES, bin_of(PTOP_EDGES, r['p_top']))}", p),
        "turn": gain_table(rows, n_games, lambda r: binlabel(TURN_EDGES, bin_of(TURN_EDGES, r["turn"])), p),
        "nopt": gain_table(rows, n_games, lambda r: binlabel(NOPT_EDGES, bin_of(NOPT_EDGES, r["nopt"])), p),
        "shift": gain_table(rows, n_games, lambda r: binlabel(TV_EDGES, bin_of(TV_EDGES, r["tv"])), p),
        "overrule": gain_table(rows, n_games, lambda r: "look's favourite differs" if r["over"] else
                               "same favourite", p),
        "choose_sub": gain_table([r for r in rows if r["dkind"] == 6], n_games,
                                 lambda r: f"sub {r['sub']}" if r["sub"] in top_subs else "other", p),
    }
    rule, steps, saved, lost = fit_rule(rows, n_games, p, a.budget, a.se_mult)
    res["tables"] = tables
    fit = {"rule": rule, "budget_pts": a.budget, "se_mult": a.se_mult, "saved_eval_share": round(saved, 4),
           "pred_lost_pts": round(100 * lost.mean(), 3),
           "pred_lost_ci95": round(100 * Z95 * lost.std(ddof=1) / math.sqrt(n_games), 3), "steps": steps,
           "meaning": "per kind, look only when the policy's top probability is below the threshold (0: never); "
                      "kinds not named always look"}
    res["rule_fit"] = fit
    (out / "anatomy.json").write_text(json.dumps(res, indent=1))
    (out / "rule.json").write_text(json.dumps(fit, indent=1))
    md = [f"# 209 anatomy ({n_pairs:,} training-deck pairs, {n_games:,} look-ahead games, {len(rows):,} looked "
          f"decisions)\n",
          f"- Gain by forks: **{res['fork_total_pts']:+.2f} ± {res['fork_total_ci95']:.2f} points** per game; "
          f"by match score: {match_pts:+.2f} points (the two should agree within noise).",
          f"- Skip rule (budget {a.budget} points lost + {a.se_mult:g} SE): `{json.dumps(rule)}` saves "
          f"{100 * saved:.1f}% of look work; forks predict {fit['pred_lost_pts']:+.2f} ± {fit['pred_lost_ci95']:.2f} "
          f"points lost.\n"]
    for name, title, key in (("kind", "By decision kind", "kind"), ("ptop", "By the policy's confidence", "top prob"),
                             ("overrule", "Overrules", "case"), ("shift", "By how far the look moves the odds", "TV"),
                             ("turn", "By turn", "turns"), ("nopt", "By number of legal moves", "moves"),
                             ("choose_sub", "Choices by sub-kind", "sub"),
                             ("kind_x_ptop", "Kind x confidence", "cell")):
        md.append(md_table(title, tables[name], key))
    (out / "anatomy.md").write_text("\n".join(md))
    print(json.dumps({k: v for k, v in res.items() if k != "tables"}), flush=True)


# ---------------------------------------------------------------- held-out arms

def mode_merge(a):
    out = Path(a.out) / "raw"
    arms = a.tags.split(",")
    sc = {t: L.load_arm(out, t, a.seed, a.pairs) for t in arms}
    res = {"seed": a.seed, "pairs": a.pairs, "arms": {}}
    for t in arms:
        infos = [json.loads(f.read_text()) for f in (out / "shards" / t).glob(f"s{a.seed}_*.json")]
        games = sum(i["games"] for i in infos) or 1
        r = {**L.summary(sc[t]), "look_dec_per_game": round(sum(i["look_dec"] for i in infos) / games, 2),
             "look_skip_per_game": round(sum(i["look_skip"] for i in infos) / games, 2),
             "look_evals_per_game": round(sum(i["look_evals"] for i in infos) / games, 1),
             "look_s_per_game": round(sum(i["look_s"] for i in infos) / games, 4),
             "cpu_s_per_pair": round(sum(i["cpu_s"] for i in infos) / a.pairs, 3),
             "cores_used": round(float(np.mean([i["cores_used"] for i in infos])), 2)}
        if t != "full" and "full" in sc:
            d = sc[t] - sc["full"]
            h = Z95 * d.std(ddof=1) / math.sqrt(len(d))
            r["minus_full_pts"] = round(100 * d.mean(), 3)
            r["minus_full_ci95"] = round(100 * h, 3)
            f = res["arms"]["full"]
            r["look_s_vs_full"] = round(r["look_s_per_game"] / max(f["look_s_per_game"], 1e-9), 3)
            r["look_evals_vs_full"] = round(r["look_evals_per_game"] / max(f["look_evals_per_game"], 1e-9), 3)
        res["arms"][t] = r
    if "sel" in res["arms"]:
        s = res["arms"]["sel"]
        rf = json.loads(Path(a.rule).read_text()) if Path(a.rule).exists() else {}
        s["rule"] = rf.get("rule")
        s["pred_lost_pts"] = rf.get("pred_lost_pts")
        # keep: no visible loss in the held-out match, and the rule really saves work
        s["keep"] = int(s["minus_full_pts"] >= -0.3 and s["look_s_vs_full"] <= 0.8)
        s["rule_text"] = ("keep the skip rule if the held-out paired difference to the full player is >= -0.3 points "
                          "(point estimate) and it spends <= 80% of the full player's look time; the forks' predicted "
                          "loss (pred_lost_pts) is the precise estimate, the match is the check that it holds")
    for t in ("k8", "greedy"):
        if t in res["arms"]:
            r = res["arms"][t]
            r["better"] = int(r["minus_full_pts"] - r["minus_full_ci95"] > 0)
    (out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["anat", "analyse", "raw", "merge"])
    ap.add_argument("--out", default="organic/runs/209-lookahead-anatomy")
    ap.add_argument("--tag", default="full", help="raw: arm full | sel | k8 | greedy")
    ap.add_argument("--tags", default="full,sel,k8,greedy")
    ap.add_argument("--tau", type=float, default=0.03, help="look temperature if --pick is missing (202's pick 0.03)")
    ap.add_argument("--pick", default="organic/runs/202-lookahead-player/s1/pick.json")
    ap.add_argument("--rule", default="organic/runs/209-lookahead-anatomy/rule.json")
    ap.add_argument("--fork-p", type=float, default=1.0)
    ap.add_argument("--budget", type=float, default=0.3, help="analyse: lost points + 1 SE allowed for the skip rule")
    ap.add_argument("--se-mult", type=float, default=1.0, help="analyse: standard errors added to the lost gain")
    ap.add_argument("--pairs", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=22090)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=0)
    ap.add_argument("--games", type=int, default=16)
    a = ap.parse_args()
    {"anat": mode_anat, "analyse": mode_analyse, "raw": mode_raw, "merge": mode_merge}[a.mode](a)


if __name__ == "__main__":
    main()

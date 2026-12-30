"""Exp 305: is 206's network, given a8's search, better than a8? (experiments/2026-12-23_305_long-run-crown-match.md)

Model 0 = the new network with a8's search settings and opening rules refitted to it; model 1 = a8 as crowned. Both
seats play in the same library with the same speed switches. The matches and their file format are match_205.py's.
Everything about the new bot is in SET/plan.json (SET = runs/305-crown-206/m2, the stand-in, or .../final).

  pick    206's final network if it beat the 2-million one (206's rule: whole 95% range above 0.50 over 40,000 pairs),
          else the 2-million one -> SET/net.orgw, SET/plan.json
  rules   reads the refit's check (eval_200.py raw): the refitted rules are used only if their 95% low end is above 0.50
  worlds  after `play --tag time` on the Mac (training decks, both bots timed in the same games): the most worlds of 64,
          56, 48, 40, 32 that keep the new bot's mean time per move within 1.10x a8's -> plan.json
  play    pairs [--from, --to) of the fixed list
  read    the looks (1,000 and 2,000 pairs) -> SET/result.json; exits 1 when the match is over, so the queue skips the
          pairs still planned. --tag early: score only. Both give the two bots' time per move
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_205 as m  # noqa: E402
from fork_268 import A7, BR, OR, a8_vs_a8  # noqa: E402
from match_289 import need_vec  # noqa: E402

# tag -> decks, pairs, seed. "early" uses the 2-million network and the open held-out decks: it decides nothing. "time"
# plays open decks too; only its clock is read
MATCH = {"time": ("open", 100, 30505), "match": ("sealed", 2000, 30501), "early": ("open", 1000, 30502)}
# pairs -> (z that ends it either way: O'Brien-Fleming, two-sided 5% over two looks; end if the score is below this)
LOOKS = {1000: (2.797, 0.500), 2000: (1.977, None)}
WORLDS, MAX_SLOWER = (64, 56, 48, 40, 32), 1.10
seats205 = m.config   # match_205's own; use_plan() swaps m.config for this match's


def config(p, net0, net1):
    ex = seats205("raw", net0, net1)
    ex.update(a8_vs_a8(128, 1))
    ex["look_cache_mb"] = 4   # exp 274: also on Kaggle; both seats, moves unchanged; kept per network
    ex.update(playout=p.get("worlds", 64), opp_playout=64, open_rule=[p["open_rule"], OR], bottom_rule=[p["bottom_rule"], BR])
    return ex


def load(a):
    return json.loads((a.set / "plan.json").read_text())


def save(a, p):
    (a.set / "plan.json").write_text(json.dumps(p, indent=1))
    print(json.dumps(p), flush=True)


def do_pick(a):
    r206 = Path("organic/runs/206-long-horizon")
    curve = r206 / "run/curve"
    mid, last = sorted(curve.glob("gate*.pt"))[0], sorted(curve.glob("g0*.pt"))[-1]
    why = {}
    net = mid
    if not a.stand_in:
        why = json.loads((r206 / "score/final-vs-mid_s22062.json").read_text())
        if why["pairs"] != 40000:
            raise SystemExit(f"final-vs-mid has {why['pairs']} pairs, not 40,000")
        if why["score"] - why["ci95"] > 0.5:
            net = last
    a.set.mkdir(parents=True, exist_ok=True)
    tmp = a.set / "net.pt"
    shutil.copy(net, tmp)
    subprocess.run([sys.executable, "organic/export_go.py", str(tmp), str(a.set / "net.orgw")], check=True,
                   stdout=subprocess.DEVNULL)
    save(a, {"from": str(net), "sha256": m.sha(a.set / "net.orgw"), "final_vs_2m": why})


def do_rules(a):
    p = load(a)
    r = json.loads((a.set / "open_eval.json").read_text())
    ok = r["low"] > 0.5
    rule = ""
    if ok:   # the content's checksum in the name: match_205 compares settings, not files
        src = a.set / "open_fit/open_rule.json"
        rule = str(a.set / f"open_rule_{m.sha(src)}.json")
        shutil.copy(src, rule)
    p.update(open_rule=rule, bottom_rule=BR if ok else "",
             open_check={k: round(r[k], 4) for k in ("score", "ci95", "low", "redraw_share")})
    save(a, p)


def seat_times(rows):
    """Both bots' time per searched move in the same games (exp 305's counters; Mac only), with a 95% range on the ratio
    from resampling pairs. Times are heavy-tailed, so two bots timed in different games can't be compared: 247's 1,000
    pairs give a relative standard error of 46% for the mean over 20 pairs."""
    r = [(x["PoSeatNanos"], x["PoSeatDecisions"]) for x in rows if min(x.get("PoSeatDecisions", [0])) > 0]
    if not r:
        return None
    ns, dec = (np.array([x[i] for x in r], float) for i in (0, 1))

    def ratio(i):
        ms = ns[i].sum(0) / dec[i].sum(0)
        return ms[0] / ms[1]
    rng, n = np.random.default_rng(0), len(r)
    boot = [ratio(rng.integers(n, size=n)) for _ in range(2000)]
    ms = ns.sum(0) / dec.sum(0) / 1e6
    return {"pairs": n, "new_ms": round(ms[0], 1), "a8_ms": round(ms[1], 1), "ratio": round(ratio(np.arange(n)), 3),
            "ratio95": [round(float(x), 3) for x in np.quantile(boot, (0.025, 0.975))]}


def do_worlds(a):
    """Reads the timing match (tag time) at the worlds it was played with; 1.10x or less keeps them, more scales down."""
    p = load(a)
    t = seat_times([r for f in sorted((a.set / "s/time").glob("p_*.jsonl")) for r in m.rows_of(f)])
    if t["pairs"] < 0.9 * MATCH["time"][1]:
        raise SystemExit(f"only {t['pairs']} timed pairs")
    # time grows about in line with the worlds, so the ratio at 64 gives the most worlds that stay within the limit
    fit = [w for w in WORLDS if t["ratio"] * w / 64 <= MAX_SLOWER]
    if not fit:
        raise SystemExit(f"{t['ratio']}x a8's time: over the limit even at {WORLDS[-1]} worlds")
    p.update(timing=t, worlds=fit[0])
    save(a, p)


def do_play(a):
    p = load(a)
    if sys.platform.startswith("linux"):
        need_vec()
    if m.sha(a.set / "net.orgw") != p["sha256"]:
        raise SystemExit("net.orgw is not the plan's network")
    m.config = lambda kind, n0, n1, rows=128: config(p, n0, n1)
    if a.tag == "match" and "worlds" not in p:
        raise SystemExit("no worlds in plan.json: the timing comes first")
    decks, pairs, seed = MATCH[a.tag]
    print(json.dumps({"plan": {k: p[k] for k in ("from", "sha256", "worlds", "open_rule") if k in p}, "pairs": [a.from_, a.to]}), flush=True)
    m.do_play(argparse.Namespace(kind="search", net0=str(a.set / "net.orgw"), net1=str(A7), tag=a.tag, out=a.set / "s",
                                 decks=decks, pairs=pairs, seed=seed, from_=a.from_, to=a.to, workers=a.workers,
                                 hours=a.hours))


def judge(by, look):
    """by: pair -> score; every look up to `look` is read in order, each on its own first pairs."""
    res = {"looks": [], "verdict": "play on"}
    for n, (z, fut) in LOOKS.items():
        if n > look:
            break
        x = [by[k] for k in range(n) if k in by]
        if len(x) < 0.97 * n:   # a pair is missing only when its machine ran out of time before starting it
            raise SystemExit(f"only {len(x)} of the first {n} pairs are here")
        q = m.score(x, z)   # the range is the one the rule uses
        t = (q["score"] - 0.5) / q["se"]
        v = "keep" if t > z else "discard" if t < -z else "stop: no gain" if fut and q["score"] < fut else None
        if v is None and n == max(LOOKS):
            v = "inconclusive"
        res["looks"].append({**q, "planned": n, "z": round(t, 2), "z_needed": z, "verdict": v or "play on"})
        if v:
            res["verdict"] = v
            break
    return res


def do_read(a):
    by, keys, rows = {}, set(), []
    for d in (a.set, a.set.parent / "kaggle"):
        for f in sorted(d.rglob(f"{a.set.name}/s/{a.tag}/p_*.jsonl") if d != a.set else d.glob(f"s/{a.tag}/p_*.jsonl")):
            for r in m.rows_of(f):
                keys.add(r["key"])
                rows.append(r)
                if by.setdefault(r["pair"], r["score"]) != r["score"]:
                    print(f"pair {r['pair']}: two machines, two scores ({by[r['pair']]}, {r['score']}); first kept", flush=True)
    if len(keys) != 1:
        raise SystemExit(f"{len(keys)} different matches under {a.set}")
    res = {"tag": a.tag, "key": keys.pop(), "pairs_here": len(by), "time": seat_times(rows)}
    res.update(m.score([by[k] for k in sorted(by)]) if a.tag != "match" else judge(by, a.look))
    (a.set / f"result_{a.tag}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if res.get("verdict", "play on") != "play on" and a.look < max(LOOKS):
        raise SystemExit(f"match over at this look: {res['verdict']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["pick", "rules", "worlds", "play", "read"])
    ap.add_argument("--set", type=Path, required=True)
    ap.add_argument("--stand-in", action="store_true", help="pick: the 2-million network, without 206's final")
    ap.add_argument("--tag", choices=list(MATCH), default="match")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--hours", type=float, default=9.3)
    ap.add_argument("--look", type=int, choices=list(LOOKS), default=max(LOOKS))
    a = ap.parse_args()
    {"pick": do_pick, "rules": do_rules, "worlds": do_worlds, "play": do_play, "read": do_read}[a.mode](a)


if __name__ == "__main__":
    main()

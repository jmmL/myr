"""Exp 214 (equal time): ms per searched move of a8's search arms vs the crown, same deals, threads and slots.

Every arm plays both seats with the same search (as look_202.py timing), so each searched move is that arm's. Arms:
  crown64   the crown: a7 + cheap search, cap 64, imagined games played by a7 (no look)
  full64    a8 as 225 played it: imagined games played by 202's look-ahead player, cap 64
  selC      the same with 209's selective look (look only where the rule says) inside imagined games, cap C
  fullC     202's full look at cap C
Pick (written to OUT/pick.json): the first arm of --order whose time is within --slack of crown64's. a8's opening
rules (200) cost nothing at search time and are left out here; the match adds them.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look_202 as L  # noqa: E402
import stoprule  # noqa: E402
from rollout import paired_deals  # noqa: E402


def arm_extra(a, name, tau, rule):
    """crown<C>[z0] | full<C> | sel<C> | mix<C>z0<D> (a8 full look at cap C vs the crown with no stop rule at cap D)."""
    if name.startswith("mix"):
        c0, c1 = (int(x) for x in name[3:].split("z0"))
        ex = L.search_extra(a, tau, c0, c1)  # model 0 looks in its imagined games, model 1 is the crown
        ex["opp_playout_stop_z"] = 0.0
        return ex
    z0 = name.endswith("z0")
    name = name[:-2] if z0 else name
    look = not name.startswith("crown")
    cap = int(name.lstrip("crownfulsel"))
    ex = L.search_extra(a, tau if look else 0.0, cap, cap)
    if z0:  # the crown's search with its stop rule off: every move plays all cap worlds (more time per move)
        ex.update(playout_stop_z=0.0, opp_playout_stop_z=0.0)
    if look:
        ex["playout_look_tau"] = [tau, tau]  # both seats look: every searched move is this arm's
    if name.startswith("sel"):
        ex.update(look_rule=rule, playout_look_rule=True)
    return ex


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pick", required=True, help="202's s1/pick.json (look tau)")
    ap.add_argument("--rule", required=True, help="209's rule.json (selective look)")
    ap.add_argument("--arms", default="crown64,full64,sel64,sel48,sel40,sel32,full32,crown64")
    ap.add_argument("--order", default="sel64,sel48,sel40,sel32,full32", help="preference order for the pick")
    ap.add_argument("--slack", type=float, default=0.03, help="an arm counts as equal time up to this share slower")
    ap.add_argument("--pairs", type=int, default=8)
    ap.add_argument("--seed", type=int, default=22147)
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--root-tau", type=float, default=0.0067)
    ap.add_argument("--go-threads", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--latency", action="store_true", help="one game at a time (deployment): per-move wall-time "
                    "percentiles from the library's PoMsHist (50 ms bins; exp 214 Mac timing library)")
    ap.add_argument("--budget-ms", type=float, default=1000.0)
    stoprule.add_args(ap, opp=True)
    a = ap.parse_args()
    a.turns0 = 0
    tau = json.loads(Path(a.pick).read_text())["tau"]
    rule = json.loads(Path(a.rule).read_text())["rule"]
    decks = L.split_decks("eval")
    deals = paired_deals(a.pairs, len(decks), a.seed, None)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res = {"tau": tau, "rule": rule, "pairs": a.pairs, "go_threads": a.go_threads, "seed": a.seed, "arms": {}}
    for name in a.arms.split(","):
        t0 = time.time()
        _, st = L.play(decks, deals, arm_extra(a, name, tau, rule), games=1 if a.latency else 2 * a.pairs, rows=a.rows)
        r = {"ms_per_searched_move": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1),
             "searched_moves": st["PoDecisions"], "look_dec": st.get("LookDec", 0), "wall_s": round(time.time() - t0, 1)}
        if a.latency:
            h = st.get("PoMsHist")
            if not h:
                raise SystemExit("--latency needs the exp 214 timing library (PoMsHist)")
            n = sum(h)
            def pct(q):
                c = 0
                for i, x in enumerate(h):
                    c += x
                    if c >= q * n:
                        return 50 * (i + 1)  # bin upper edge, ms
            r.update(p50_ms=pct(0.5), p90_ms=pct(0.9), p95_ms=pct(0.95), p99_ms=pct(0.99),
                     share_over_budget=round(sum(h[int(a.budget_ms // 50):]) / max(n, 1), 4))
        res["arms"].setdefault(name, []).append(r)
        print(json.dumps({name: r}), flush=True)
    ms = {n: sum(x["ms_per_searched_move"] for x in v) / len(v) for n, v in res["arms"].items()}
    crown = ms.get("crown64") or next(iter(ms.values()))
    res["ratio_to_crown"] = {n: round(m / crown, 3) for n, m in ms.items()}
    ok = [n for n in a.order.split(",") if n in ms and ms[n] <= crown * (1 + a.slack)]
    res["pick"] = ok[0] if ok else None
    if ok:
        n = ok[0]
        res["match"] = {"cap": int(n.lstrip("fulsel")), "sel": n.startswith("sel"), "tau": tau}
    (out / "pick.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("ratio_to_crown", "pick")}), flush=True)
    if not ok:
        raise SystemExit("no a8 arm fits the crown's time: widen --order (smaller caps)")


if __name__ == "__main__":
    main()

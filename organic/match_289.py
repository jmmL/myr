"""Exp 289: imagined games 4 turns long, in a real match (experiments/2026-12-21_289_four-turn-match.md).

Model 0 = the winner of 247's match (247's player if its verdict is keep, else a8) with imagined games of 4 turns and
80 decisions; model 1 = that winner as it is (2 turns, 40 decisions). Same network, look-ahead, stop rule and opening
rules on both seats. The matches and their file format are match_205.py's.

  plan    Mac, alone: reads 247's verdict, times both players as the arena plays (both seats alike, one game at a time)
          and gives the 4-turn player the most worlds (64, 48, 32) that take at most 10% longer a move than the base, on
          average and on the slowest 1% (since 22 Dec; before: slowest 1% within 1 s) -> plan.json. Timings already
          in plan.json for the same base are used again, not repeated
  vectest one training-deck pair with plan.json's settings, played by the old forward (ORGANIC_GONET=go) and by 295's
          (vec), side by side in processes of their own -> vectest/result.json; exits 1 unless both games are the same,
          card for card, and vec took clearly less CPU (the sign that it really ran). Not part of the match
  play    pairs [--from, --to) of the fixed list, on the sealed crowning decks, as plan.json says
  read    the looks at 1,000 / 2,000 / 3,000 pairs -> result.json; exits 1 when the match is over, so the queue skips the
          pairs still planned
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_205 as m  # noqa: E402
from fork_268 import A7, a8_vs_a8, split_decks  # noqa: E402
from match_247 import check_lib, cpu, ms_stats, paired_deals, play  # noqa: E402

PAIRS, SEED = 3000, 28901
# pairs -> (z that ends it either way: O'Brien-Fleming, two-sided 5% over three looks; end if the score is below this)
LOOKS = {1000: (3.471, 0.500), 2000: (2.454, 0.503), 3000: (2.004, None)}
WORLDS = (64, 48, 32)
MAX_SLOWER = 1.10
seats205 = m.config   # match_205's own; use_plan() swaps m.config for this match's


def config(base, worlds, net0=A7, net1=A7, both=None, go_threads=1):
    """both=None: the match. both="base" / "long": that player on both seats (timing)."""
    ex = seats205("raw", net0, net1)
    ex.update(a8_vs_a8(128, go_threads))
    ex["look_cache_mb"] = 4   # exp 274: also on Kaggle (a8_vs_a8 sets it on the Mac only); both seats, moves unchanged
    if base == "247":
        ex.update(m.look_player())
    long0, long1 = both in (None, "long"), both == "long"
    for p, on in (("", long0), ("opp_", long1)):
        ex.update({p + "playout_turns": 4 if on else 2, p + "playout_depth": 80 if on else 40,
                   p + "playout": worlds if on else 64})
    return ex


def slower(t, base):
    """Time per move against the base's: the mean and the slowest 1% (upper edges of 50 ms bins)."""
    return {k: t[k] / base[k] for k in ("mean_ms", "p99_ms_le")}


def do_plan(a):
    r = json.loads(a.r247.read_text())
    if not r.get("complete"):
        raise SystemExit(f"{a.r247}: 247's match is not finished")
    base = "247" if r["verdict"] == "keep" else "a8"
    ds = split_decks("train")
    deals = paired_deals(a.pairs, len(ds), 28909)
    check_lib(["opp_playout_turns", "opp_playout_depth", "look_ext", "PoMsHist"])

    def timed(both, worlds):
        ns, dec, hist = 0, 0, 0
        for p in range(a.pairs):
            _, st = play(ds, deals[2 * p:2 * p + 2], config(base, worlds, both=both, go_threads=a.go_threads), 1)
            ns, dec, hist = ns + st["PoNanos"], dec + st["PoDecisions"], hist + np.array(st["PoMsHist"], dtype=float)
        s = ms_stats(ns, dec, hist)
        print("PROGRESS timing " + json.dumps({"player": both, "worlds": worlds, **s}), flush=True)
        return s

    f = a.out / "plan.json"
    old = json.loads(f.read_text()) if f.exists() else {}
    saved = old.get("timing", {}) if old.get("base") == base else {}
    plan = {"base": base, "verdict_247": r["verdict"], "score_247": r["score"], "max_slower": MAX_SLOWER,
            "timing": {"base": saved["base"] if "base" in saved else timed("base", 64)}, "against_base": {}}
    for w in WORLDS:
        k = f"long{w}"
        t = plan["timing"][k] = saved[k] if k in saved and "base" in saved else timed("long", w)
        plan["against_base"][k] = x = slower(t, plan["timing"]["base"])
        if max(x.values()) <= MAX_SLOWER:
            plan["worlds"] = w
            break
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "plan.json").write_text(json.dumps(plan, indent=1))
    print(json.dumps(plan), flush=True)
    if "worlds" not in plan:
        raise SystemExit(f"4 turns take over {MAX_SLOWER}x the base's time even at {WORLDS[-1]} worlds: no match")


def use_plan(a):
    p = json.loads((a.out / "plan.json").read_text())
    m.config = lambda kind, n0, n1, rows=128: config(p["base"], p["worlds"], n0, n1)
    return p


def need_vec():
    """Linux: stop unless the library will run 295's forward. It falls back to the old one without failing."""
    if not sys.platform.startswith("linux"):
        return
    lib = Path(os.environ.get("ORGANIC_LIB", ""))
    flags = Path("/proc/cpuinfo").read_text().split()
    why = [f"ORGANIC_GONET is {os.environ.get('ORGANIC_GONET')!r}"] if os.environ.get("ORGANIC_GONET") != "vec" else []
    why += [f"{lib} lacks 295's forward"] if b"gonetCMode" not in lib.read_bytes() else []
    why += [f"this processor lacks {f}" for f in ("avx2", "fma", "bmi2") if f not in flags]
    if why:
        raise SystemExit("vec would not run: " + "; ".join(why))
    print("forward: vec", flush=True)


def do_vecarm(a):
    p = json.loads((a.out / "plan.json").read_text())
    t = a.out / "vectest" / f"{a.arm}.trace.jsonl"
    t.unlink(missing_ok=True)
    ds = split_decks("train")
    c0 = cpu()
    s, st = play(ds, paired_deals(1, len(ds), 28910), {**config(p["base"], p["worlds"]), "move_trace": str(t.resolve())}, 2)
    print(json.dumps({"score": float(s[0]), "cpu_s": round(cpu() - c0, 1), "searched": st["PoDecisions"],
                      "look_dec": st["LookDec"], "ms_per_move": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 1)}))


def do_vectest(a):
    from bench_295 import compare, games
    d, arms = a.out / "vectest", a.arms.split(",")
    d.mkdir(parents=True, exist_ok=True)
    if arms[1] == "vec":
        os.environ["ORGANIC_GONET"] = "vec"
        need_vec()
    ps = {x: subprocess.Popen([sys.executable, __file__, "vecarm", "--out", str(a.out), "--arm", x], text=True,
                              stdout=subprocess.PIPE, env=dict(os.environ, ORGANIC_GONET=x)) for x in arms}
    said = {x: p.communicate()[0] for x, p in ps.items()}
    if any(p.returncode for p in ps.values()):
        raise SystemExit(f"a process failed: { {x: p.returncode for x, p in ps.items()} }")
    r = {x: json.loads(o.strip().splitlines()[-1]) for x, o in said.items()}
    compare(r, {x: games(d / f"{x}.trace.jsonl") for x in arms}, arms[0])
    old, new = (r[x] for x in arms)
    plan = json.loads((a.out / "plan.json").read_text())
    res = {"base": plan["base"], "worlds": plan["worlds"], **r, "cpu_ratio": round(old["cpu_s"] / new["cpu_s"], 2),
           "same": old["games"] == new["games"] == new["same_games"] == 2}
    res["pass"] = bool(res["same"] and res["cpu_ratio"] > 1.3)
    (d / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if not res["pass"]:
        raise SystemExit("vectest failed: the match must not start on vec")


def do_play(a):
    need_vec()
    p = use_plan(a)
    print(json.dumps({"base": p["base"], "worlds": p["worlds"], "pairs": [a.from_, a.to]}), flush=True)
    m.do_play(argparse.Namespace(kind="search", net0=str(A7), net1=str(A7), tag="T4", out=a.out / "s", decks="sealed",
                                 pairs=PAIRS, seed=SEED, from_=a.from_, to=a.to, workers=a.workers, hours=a.hours))


def judge(by, look):
    """by: pair -> score; every look up to `look` is read in order, each on its own first pairs."""
    res = {"looks": [], "verdict": "play on"}
    for n, (z, fut) in LOOKS.items():
        if n > look:
            break
        x = [by[k] for k in range(n) if k in by]
        if len(x) < 0.97 * n:  # a pair is missing only when its machine ran out of time before starting it
            raise SystemExit(f"only {len(x)} of the first {n} pairs are here")
        q = m.score(x)
        t = (q["score"] - 0.5) / q["se"]
        v = "keep" if t > z else "discard" if t < -z else "stop: no useful gain" if fut and q["score"] < fut else None
        if v is None and n == max(LOOKS):
            v = "inconclusive"
        res["looks"].append({**q, "planned": n, "z": round(t, 2), "z_needed": z, "verdict": v or "play on"})
        if v:
            res["verdict"] = v
            break
    return res


def do_read(a):
    by, keys = {}, set()
    for f in sorted(a.out.rglob("T4/p_*.jsonl")):
        for r in m.rows_of(f):
            keys.add(r["key"])
            by.setdefault(r["pair"], r["score"])
    if len(keys) != 1:
        raise SystemExit(f"{len(keys)} different matches under {a.out}")
    res = {**{k: v for k, v in json.loads((a.out / "plan.json").read_text()).items() if k != "timing"},
           **judge(by, a.look)}
    (a.out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if res["verdict"] != "play on" and a.look < max(LOOKS):
        raise SystemExit(f"match over at this look: {res['verdict']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["plan", "vectest", "vecarm", "play", "read"])
    ap.add_argument("--out", type=Path, default=Path("organic/runs/289-four-turn-match"))
    ap.add_argument("--r247", type=Path, default=Path("organic/runs/247-reply-look-search/match/result.json"))
    ap.add_argument("--pairs", type=int, default=6, help="plan: timing pairs per player")
    ap.add_argument("--go-threads", type=int, default=5)
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=PAIRS)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--hours", type=float, default=9.3)
    ap.add_argument("--look", type=int, choices=list(LOOKS), default=max(LOOKS))
    ap.add_argument("--arms", default="go,vec", help="vectest: the old forward, then the new one")
    ap.add_argument("--arm", default="", help="vecarm: the forward this process plays")
    a = ap.parse_args()
    {"plan": do_plan, "vectest": do_vectest, "vecarm": do_vecarm, "play": do_play, "read": do_read}[a.mode](a)


if __name__ == "__main__":
    main()

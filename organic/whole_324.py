"""Exp 324: search whole attacks and blocks (gorge organic/whole324.go) against one pick at a time, on the same positions.

Library: a build with gorge probe324.go. Model 1, the base bot (a9 on Foundations, 301's final network on MH3), plays both
seats of each source game. At a share --p of its declarations with two or more possible picks, model 0 (the same bot,
whole declarations) and model 1 on other worlds (the noise floor) choose too. Where a choice differs, each is played to
the end of the game on fresh deals (--fresh) and on the real hidden cards (--real) by neither search.

  run   --set fdn|mh3 --box DIR --games N --hours H --out DIR [--cand JSON]   -> OUT/c*.jsonl; resumable
  read  --out DIR [DIR ...]                                                  -> printed summary, OUT/summary.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
BELIEF = 28366
FINISH_RULE = {"priority": 0.95, "blockers": 0.95, "target": 0.95, "choose": 0.95, "attackers": 0, "modes": 0,
               "trig-order": 0}
MH3_OUT = ("Party Thrasher", "Archway of Innovation", "Cursed Mirror", "Reiterating Bolt")   # as search_248.belief_pool


def paired_deals(n_pairs, n_decks, seed):   # rollout.paired_deals, without torch
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_pairs):
        a, b = rng.integers(n_decks), rng.integers(n_decks)
        out.append((int(a), int(b), int(rng.integers(1, 2**62)), 0))
    return out


def pool(tsv, split):
    rows = [ln.split("\t") for ln in tsv.read_text().splitlines()[1:]]
    return [tsv.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def base(a):
    """Both seats the base bot, a list setting [model 0, model 1]; model 0 adds the arm's keys."""
    b = Path(a.box).resolve()
    ex = {"search": True, "deal_rng": True, "opp_belief": BELIEF, "playout_rows": 8, "playout_turns": 2, "playout_depth": 40,
          "playout_cap": 16, "playout_stop_step": 8, "go_threads": 1, "playout_look_tau": [0.03, 0.03], "playout_look_k": 1,
          "playout_cache_mb": 4, "look_cache_mb": 4, "cache_key128": True, "playout_drop_z": [2.0, 2.0],
          "playout_batch": True, "playout_tau": 0.0067, "opp_playout_tau": 0.0067, "playout_stop_z": 2.0,
          "opp_playout_stop_z": 2.0, "playout_stop_eq": 0.005, "opp_playout_stop_eq": 0.005}
    if a.set == "fdn":
        r = b / "organic/runs/305-crown-206/final"
        tsv = b / "draft-zero/data/gorge/pool.tsv"
        rule = str(b / "organic/runs/200-mulligan/bottom_fit/bottom_rule.json")
        ex.update(go_net=[str(r / "net.orgw")] * 2, playout=56, opp_playout=56, opp_belief_pool=str(tsv),
                  open_rule=[str(r / "open_rule_23bb195e9fd2.json")] * 2, bottom_rule=[rule] * 2)
    else:
        tsv = b / "draft-zero/data/gorge-mh3/pool.tsv"
        n = str(b / "organic/runs/301-mh3-joint-more/K2/final.orgw")
        ex.update(go_net=[n, n], playout=64, opp_playout=64, unbiased_deal=True, opp_unbiased_deal=True, seen_worlds=True,
                  opp_seen_worlds=True, stall_skip=True, opp_belief_pools=[str(mh3_belief(tsv)), str(Path(a.fdn_pool).resolve())],
                  panic_stop_frac=0.02)
    decks = pool(tsv, "eval")
    if a.set == "mh3":
        decks = [d for d in decks if playable(d)]
    ex.update(fork_p=a.p, fork_reps=a.real, probe324=True, probe_fresh=a.fresh, probe_ctrl=a.ctrl, probe_src_k=16, fork_finish_look_tau=0.03,
              fork_finish_look_k=1, fork_finish_look_rule=FINISH_RULE, whole_combat=[True, False])
    ex.update(json.loads(a.cand))
    return decks, ex


def playable(deck):
    t = deck.read_text()
    return not any(c in t for c in MH3_OUT)


def mh3_belief(tsv):
    """The MH3 training decks without a card the bot isn't built for, listed beside the pool (not in the results folder)."""
    f = tsv.parent / "belief-324.tsv"
    if not f.exists():
        head, *rows = tsv.read_text().splitlines()
        keep = [r for r in rows if r.split("\t")[1] == "train" and playable(tsv.parent / "decks" / f"{r.split(chr(9))[0]}.json")]
        tmp = tsv.parent / f"belief-324.{os.getpid()}.tmp"   # two processes may start together
        tmp.write_text("\n".join([head, *keep]) + "\n")
        tmp.replace(f)
    return f


def run(a):
    from env import OPP_SELF, Env
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks, ex = base(a)
    setup = json.dumps({"set": a.set, "seed": a.seed, "lib": os.environ["ORGANIC_LIB"], "ex": ex}, sort_keys=True)
    sf = out / "setup.json"
    if sf.exists() and sf.read_text() != setup:
        raise SystemExit(f"{out} was begun with other settings")
    sf.write_text(setup)
    deals = paired_deals(a.games, len(decks), a.seed)
    t0 = time.time()
    for c in range(a.first, a.games, a.chunk):
        done = out / f"c{c:05d}.done"
        if done.exists():
            continue
        if time.time() - t0 > a.hours * 3600:
            break
        log = out / f"c{c:05d}.jsonl"
        log.unlink(missing_ok=True)
        part = deals[c:c + a.chunk]
        env = Env(decks, batch=min(a.parallel, len(part)) * (1 + ex["playout_rows"]), opp=OPP_SELF, deals=part,
                  max_decisions=4000, mulligans=2, extra=dict(ex, fork_log=str(log.resolve())))
        env.bind_search()
        obs = env.search_reset()
        while (obs["end_game"] >= 0).any():
            obs = env.search_step()
        st = env.stats()
        env.close()
        done.write_text(json.dumps({k: v for k, v in st.items() if k.startswith(("Whole", "Panics", "PoMiss", "Games", "PoStalls"))}))
        n = sum(1 for x in log.open() if '"src_ms"' in x)
        print(f"PROGRESS chunk {c}: {n} positions, {time.time() - t0:.0f} s, panics {st.get('Panics', 0)}", flush=True)


def load(dirs):
    rows = []
    for d in dirs:
        for f in sorted(Path(d).glob("c*.done")):
            for x in f.with_suffix(".jsonl").read_text().splitlines():
                r = json.loads(x)
                if "src_ms" in r:
                    rows.append(dict(r, g=int(f.stem[1:]) + r["deal"]))   # its place in the whole list of deals
    return rows


def mean_ci(x, g):
    """Mean over positions and its 95% half-width, grouped by source game."""
    x, n = np.asarray(x, float), len(x)
    if n < 2:
        return float("nan"), float("nan")
    m, by = x.mean(), {}
    for v, k in zip(x - x.mean(), g):
        by[k] = by.get(k, 0) + v
    return m, 1.96 * math.sqrt(sum(v * v for v in by.values())) / n


def ratio_ci(a, b, g):
    """sum(a) / sum(b) with its 95% range over source games."""
    by = {}
    for x, y, k in zip(a, b, g):
        p, q = by.get(k, (0, 0))
        by[k] = (p + x, q + y)
    v = np.array(list(by.values()))
    idx = np.random.default_rng(0).integers(len(v), size=(2000, len(v)))
    s = v[idx].sum(1)
    r = s[:, 0] / s[:, 1]
    return [round(float(x), 3) for x in (v[:, 0].sum() / v[:, 1].sum(), *np.percentile(r, [2.5, 97.5]))]


def summarise(rows):
    out = {}
    for kind in ("all", "attackers", "blockers"):
        rs = [r for r in rows if kind in ("all", r["kind"])]
        if not rs:
            continue
        g = [r["g"] for r in rs]
        o = {"positions": len(rs), "whole_searched": float(np.mean([r["whole"] for r in rs])),
             "cand_differs": float(np.mean([r["cand_ne"] for r in rs])),
             "ctrl_differs": float(np.mean([r["ctrl_ne"] for r in rs if r["has_ctrl"]] or [0])),
             "src_among_candidates": float(np.mean([r["src_in"] for r in rs if r["whole"]] or [0])),
             "ms": [round(float(np.mean([r[k] for r in rs]))) for k in ("src_ms", "cand_ms")]}
        o["time_ratio"] = ratio_ci([r["cand_ms"] for r in rs], [r["src_ms"] for r in rs], g)
        whole_rs, whole_g, ctrl_rs = rs, g, [r for r in rs if r["has_ctrl"]]
        ctrl_g = [r["g"] for r in ctrl_rs]
        for f in ("fresh", "real"):
            for name, k, ne in (("cand", 1, "cand_ne"), ("ctrl", 2, "ctrl_ne")):
                rs, g = whole_rs if k == 1 else ctrl_rs, whole_g if k == 1 else ctrl_g
                if not rs:
                    continue
                gain = [100 * (np.mean(r[f][k]) - np.mean(r[f][0])) if r[ne] and r[f][k] else 0.0 for r in rs]
                m, h = mean_ci(gain, g)
                o[f"{name}_{f}"] = [round(m, 3), round(h, 3)]
                d = [x for x, r in zip(gain, rs) if r[ne]]
                o[f"{name}_{f}_when_differs"] = [round(v, 2) for v in mean_ci(d, [r["g"] for r in rs if r[ne]])]
        out[kind] = o
    return out


def split(rows):
    """Where the gain sits: by kind, by number of possible picks, by whether the new choice uses more or fewer creatures."""
    out, ks = {}, {
        "picks": lambda r: "2-3" if r["nopt"] <= 3 else "4-6" if r["nopt"] <= 6 else "7+",
        "size": lambda r: "same" if not r["cand_ne"] else "more" if len(r["cand"]) > len(r["src"]) else
                          "fewer" if len(r["cand"]) < len(r["src"]) else "swap"}
    gain = [100 * (np.mean(r["fresh"][1]) - np.mean(r["fresh"][0])) if r["cand_ne"] and r["fresh"][1] else 0.0 for r in rows]
    for name, f in ks.items():
        by = {}
        for r, v in zip(rows, gain):
            by.setdefault((r["kind"], f(r)), []).append((v, r["g"]))
        out[name] = {" ".join(k): [len(v), *(round(x, 3) for x in mean_ci(*zip(*v)))] for k, v in sorted(by.items())}
    return out


def show(rows, n):
    """The changed positions with the clearest gain and loss, in card names."""
    d = [(100 * (np.mean(r["fresh"][1]) - np.mean(r["fresh"][0])), r) for r in rows if r["cand_ne"] and r["fresh"][1]]
    d.sort(key=lambda x: x[0])

    def board(ps):
        c = [f"{p['name']} {p['p']}/{p['t']}{' (tapped)' if p['tapped'] else ''}" for p in ps if p["creature"]]
        return ", ".join(c) or "no creatures"
    for v, r in d[:n] + d[-n:]:
        print(f"\n{v:+.1f} points  game {r['g']} turn {r['turn']} {r['kind']}  life {r['life'][0]} v {r['life'][1]}")
        print("  mine:  ", board(r.get("mine", [])), "| hand:", ", ".join(r["hand"] or []) or "empty")
        print("  theirs:", board(r.get("theirs", [])), "| cards in hand:", r["opp_hand"])
        if r.get("attackers"):
            print("  attacked by:", ", ".join(r["attackers"]))
        print("  today:", ", ".join(r["src"]) or "nothing", "| whole:", ", ".join(r["cand"]) or "nothing")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("run", "read"))
    p.add_argument("--set", default="fdn", choices=("fdn", "mh3"))
    p.add_argument("--box")
    p.add_argument("--fdn-pool", help="MH3 only: the Foundations pool.tsv, second list of imagined opponents")
    p.add_argument("--out", nargs="+", required=True)
    p.add_argument("--games", type=int, default=400)
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--chunk", type=int, default=40)
    p.add_argument("--parallel", type=int, default=4)
    p.add_argument("--hours", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=32401)
    p.add_argument("--p", type=float, default=1.0)
    p.add_argument("--fresh", type=int, default=96)
    p.add_argument("--real", type=int, default=4)
    p.add_argument("--ctrl", type=float, default=0.25)
    p.add_argument("--need", type=int, default=6000, help="read: refuse with fewer positions")
    p.add_argument("--show", type=int, default=0, help="read: also print this many of the largest losses and gains")
    p.add_argument("--cand", default="{}")
    a = p.parse_args()
    if a.mode == "run":
        a.out = a.out[0]
        return run(a)
    rows = load(a.out)
    if len(rows) < a.need:
        raise SystemExit(f"{len(rows)} positions of {a.need}: not read")
    keys = [(r["g"], r["step"]) for r in rows]
    if len(set(keys)) != len(keys):
        raise SystemExit("the same position is in two parts")
    s = summarise(rows)
    s["failed_finishes"] = sum(r["panic"] for r in rows)   # each counts as 0.5 for its own chooser: must stay near zero
    s["split"] = split(rows)
    (Path(a.out[0]) / "summary.json").write_text(json.dumps(s, indent=1))
    print(json.dumps(s, indent=1))
    if a.show:
        show(rows, a.show)


if __name__ == "__main__":
    main()

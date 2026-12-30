"""Exp 280: a8 with search against the fixed searched anchors (experiments/2026-12-21_280_searched-anchors-sealed-decks.md).

a8 exactly as crowned (CROWNED_BOT.md; organic/crown_a8.json's keys moved onto model 0) against
  a3    a3 + the cheap play-out search, settings exactly as organic/anchor_ladder.py's ANCHORS["a3"] (162)
  g011  g011 at 5,000 sims through dirac/search, as anchor_ladder.py's ANCHORS["g011"]
Both seats play in Go (no torch): model 0 (the deal's learner seat) = a8: a7's .orgw, 200's opening rules, play-out
search cap 64 whose imagined games use 202's look-ahead player (tau 0.03, k 1), stop rule z 2 / eq 0.005 / step 8,
root tau 0.0067, top 16 candidates, 2 turns / 40 decisions, 128 rows. Model 1 = the anchor. 500 seat-swapped pairs per
anchor, seed 28001, on the sealed crowning decks (organic/sealed.py; --decks open plays the other held-out decks).
The search cache (playout_cache_mb, moves unchanged) is set only when the library knows it (lib 214 on Kaggle does not).

  python organic/anchor_280.py play --anchor a3 --from 0 --to 250 --out S/a3_0_250.jsonl   # resumable 10-pair chunks
  python organic/anchor_280.py read --anchor a3 --dir organic/runs/280-searched-anchors [--look interim|final]
  python organic/anchor_280.py record --dir organic/runs/280-searched-anchors              # ANCHOR_LADDER.tsv rows
  python organic/anchor_280.py config --anchor g011                                          # the Env config, printed
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_NET, OPP_SELF, Env  # noqa: E402
import sealed  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXP = "2026-12-21_280_searched-anchors-sealed-decks"
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A7 = "organic/runs/170-retrain-corrected/pick/final.orgw"
CROWN = ROOT / "organic/crown_a8.json"
SEED, PAIRS = 28001, 500
BELIEF = 28366
Z95, Z99 = 1.96, 2.576
# a8 (CROWNED_BOT.md): search settings of model 0
A8 = dict(playout=64, playout_tau=0.0067, playout_rows=128, playout_turns=2, playout_depth=40, playout_cap=16,
          playout_stop_z=2.0, playout_stop_eq=0.005, playout_stop_step=8)
# The anchors as Config keys. Must equal organic/anchor_ladder.py's ANCHORS + SEARCH + CHEAP (162) for model 1;
# test_anchor_280.py checks this against that file. playout_rows / playout_cap / stop step are one Env setting each
# and the same in both (128 / 16 / 8).
ANCHORS = {
    "a3": {"label": "a3 + cheap play-out search (162 settings: 144 cap, tau 0.02, 2 turns / 40, stop z 2 eq 0.005)",
           "net": "organic/runs/069-speed/a3.orgw",
           "cfg": dict(opp_playout=144, opp_playout_tau=0.02, opp_playout_turns=2, opp_playout_depth=40,
                       opp_playout_stop_z=2.0, opp_playout_stop_eq=0.005)},
    "g011": {"label": "g011 at 5,000 sims (dirac/search, 162 settings)",
             "net": "runs/gym/baseline-3h/gens/g011/model.dzgw",
             "cfg": dict(opp_sims=5000, opp_cpuct=0.5, opp_async=True)},
}
PRED = {"a3": 0.62, "g011": 0.60}  # registered (meta-review, moderated)
RULE_A3 = 0.58


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def lib_bytes():
    return Path(os.environ.get("ORGANIC_LIB", "")).read_bytes()


def decks(which):
    rows = [ln.split("\t") for ln in POOL_TSV.read_text().splitlines()[1:]]
    ev = [POOL_TSV.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"]
    if which == "sealed":
        sealed.check(POOL_TSV)  # manifest hash + the pool's eval split unchanged since it was built
        return sealed.only(ev)
    import deck_lists
    deck_lists.check_pool(POOL_TSV)   # the sealed decks above are a fixed sample; open play is not
    return sealed.drop(ev)


def paired_deals(n_pairs, n_decks, seed):
    """rollout.paired_deals (random deck pairs), copied so this needs no torch; the test checks they match."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_pairs):
        a, b = rng.integers(n_decks), rng.integers(n_decks)
        s = int(rng.integers(1, 2**62))
        out += [(int(a), int(b), s, 0), (int(a), int(b), s, 1)]
    return out


def a8_seat(lib):
    """crown_a8.json gives model 1 the crown; here a8 is model 0: per-model lists are reversed, opp_playout -> playout."""
    c = json.loads(CROWN.read_text())
    out = {}
    for k, v in c.items():
        if k.startswith("_") or k == "opp_playout":
            continue
        if isinstance(v, list):
            out[k] = list(reversed(v))
        elif k == "playout_cache_mb":
            if k.encode() in lib:
                out[k] = v
        else:
            out[k] = v
    if c.get("opp_playout") != A8["playout"]:
        raise SystemExit(f"crown_a8.json cap {c.get('opp_playout')} != {A8['playout']}: CROWNED_BOT.md changed?")
    for k in out:
        if k.encode() not in lib:
            raise SystemExit(f"{os.environ.get('ORGANIC_LIB')} does not know Config key {k} (needs lib 214 or later)")
    return out


def config(anchor, go_threads, lib):
    an = ANCHORS[anchor]
    ex = {"search": True, "deal_rng": True, "opp_belief": BELIEF, "opp_belief_pool": str(POOL_TSV),
          "go_threads": go_threads, **A8, **a8_seat(lib)}
    if anchor == "g011":
        ex.update(go_net=[A7], opp_net=an["net"], **an["cfg"])
        opp = OPP_NET
    else:
        ex.update(go_net=[A7, an["net"]], **an["cfg"])
        opp = OPP_SELF
    for k in ("playout_look_tau", "playout_stop_eq", "opp_playout_tau"):
        if k.encode() not in lib:
            raise SystemExit(f"library lacks {k}")
    return ex, opp


def play(ds, deals, ex, opp):
    g = len(deals)
    env = Env(ds, batch=g * (1 + ex["playout_rows"]), opp=opp, deals=deals, max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    score = {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            score[d] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both seats play in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    if len(score) != len(deals):
        raise RuntimeError(f"{len(deals) - len(score)} deals reported no end")
    return np.array([score[d] for d in range(len(deals))]).reshape(-1, 2).mean(1), st


def mode_play(a):
    lib = lib_bytes()
    for f in (A7, ANCHORS[a.anchor]["net"]):
        if not (ROOT / f).exists():
            raise SystemExit(f"missing {f}")
    ds = decks(a.decks)
    deals = paired_deals(a.pairs, len(ds), a.seed)
    ex, opp = config(a.anchor, a.go_threads, lib)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(ln)["chunk_from"] for ln in out.read_text().splitlines() if ln.strip()} if out.exists() else set()
    t0, to = time.time(), a.to or a.pairs
    print(json.dumps({"anchor": a.anchor, "decks": a.decks, "n_decks": len(ds), "range": [a.from_, to],
                      "go_threads": a.go_threads, "config": ex}), flush=True)
    for c0 in range(a.from_, to, a.chunk):
        if c0 in done:
            continue
        if time.time() - t0 > a.hours * 3600:
            print(json.dumps({"stop": "hours"}), flush=True)
            break
        c1 = min(c0 + a.chunk, to)
        tc, cc = time.time(), cpu()
        pair, st = play(ds, deals[2 * c0:2 * c1], ex, opp)
        w = time.time() - tc
        rec = {"exp": EXP, "anchor": a.anchor, "chunk_from": c0, "n": c1 - c0, "pair_scores": pair.tolist(),
               "seed": a.seed, "decks": a.decks, "wall_s": round(w, 1), "cpu_s": round(cpu() - cc, 1),
               "po_dec": st.get("PoDecisions", 0),
               "po_ms_per_decision": round(st.get("PoNanos", 0) / max(st.get("PoDecisions", 0), 1) / 1e6, 1),
               "look_dec": st.get("LookDec", 0), "open_dec": st.get("OpenDec", 0), "open_mull": st.get("OpenMull", 0),
               "natural": st.get("Natural"), "draws": st.get("Draws"), "truncated": st.get("Truncated"),
               "tree_sims": st.get("Sims"), "cache": "playout_cache_mb" in ex}
        with out.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
        allp = [s for ln in out.read_text().splitlines() if ln.strip() for s in json.loads(ln)["pair_scores"]]
        p = np.array(allp)
        ci = Z95 * float(p.std(ddof=1) / np.sqrt(len(p))) if len(p) > 1 else float("nan")
        print(f"PROGRESS pairs={len(p)}/{to - a.from_} score={p.mean():.4f} ci95={ci:.4f} "
              f"ssl={int((p == 1).sum())}/{int(((p > 0) & (p < 1)).sum())}/{int((p == 0).sum())} "
              f"range={a.from_}-{to} wall_h={(time.time() - t0) / 3600:.2f} "
              f"cores={rec['cpu_s'] / max(w, 1e-9):.2f} s_per_pair={w / (c1 - c0):.0f}", flush=True)


def gather(d, anchor):
    recs = {}
    for p in glob.glob(f"{d}/**/{anchor}_*.jsonl", recursive=True):
        for ln in Path(p).read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                if r.get("anchor") == anchor and r["seed"] == SEED:
                    recs[(r["chunk_from"], r["n"])] = r  # a chunk copied twice counts once
    return recs


def pair_scores(recs):
    """Score per pair index: a pair played twice (the smoke's chunks again inside a shard) counts once."""
    by = {}
    for (c0, _), r in sorted(recs.items()):
        for i, s in enumerate(r["pair_scores"]):
            by.setdefault(c0 + i, s)
    return by


def result(d, anchor, look="final", min_pairs=0):
    recs = gather(d, anchor)
    by = pair_scores(recs)
    p = np.array([by[k] for k in sorted(by)])
    n = len(p)
    m = float(p.mean()) if n else float("nan")
    se = float(p.std(ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    wall = sum(r["wall_s"] for r in recs.values())
    cpu_s = sum(r["cpu_s"] for r in recs.values())
    res = {"anchor": anchor, "look": look, "pairs": n, "score": m, "ci95": Z95 * se, "low95": m - Z95 * se,
           "high95": m + Z95 * se, "low99": m - Z99 * se, "high99": m + Z99 * se,
           "breakdown": [int((p == 1).sum()), int(((p > 0) & (p < 1)).sum()), int((p == 0).sum())],
           "predicted": PRED[anchor], "cpu_h": round(cpu_s / 3600, 2), "process_wall_h": round(wall / 3600, 2),
           "cores_used": round(cpu_s / max(wall, 1e-9), 2),
           "ms_per_searched_move": float(np.mean([r["po_ms_per_decision"] for r in recs.values()])) if recs else None,
           "complete": bool(n >= (min_pairs or PAIRS)),
           "missing": [k for k in range(PAIRS) if k not in by][:50]}
    if anchor == "a3" and n:
        res["rule"] = (f"a3 row < {RULE_A3}: add the anchor match to every crowning; >= {RULE_A3}: repeat at every "
                       "second crown")
        res["a3_below_rule"] = bool(m < RULE_A3)
    return res


def mode_read(a):
    res = result(a.dir, a.anchor, a.look, a.min_pairs)
    out = Path(a.dir) / "s" / f"{a.anchor}_{a.look}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res), flush=True)


def mode_record(a):
    tsv = ROOT / "experiments/ANCHOR_LADDER.tsv"
    rows = []
    for anchor in ANCHORS:
        r = result(a.dir, anchor)
        if r["pairs"]:
            rows.append(["a8 + search (cap 64, look 0.03)", anchor, ANCHORS[anchor]["label"] + f", sealed decks seed {SEED}",
                         str(r["pairs"]), f"{r['score']:.4f}", f"{r['ci95']:.4f}", "/".join(map(str, r["breakdown"])),
                         EXP])
    lines = tsv.read_text().splitlines(keepends=True)
    keep = [ln for ln in lines[1:] if ln.rstrip("\n").split("\t")[-1] != EXP]
    tsv.write_text(lines[0] + "".join(keep) + "".join("\t".join(r) + "\n" for r in rows))
    print("\n".join("\t".join(r) for r in rows) or "no results yet")


def mode_config(a):
    ex, opp = config(a.anchor, a.go_threads, lib_bytes())
    print(json.dumps({"opp": opp, **ex}, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["play", "read", "record", "config"])
    ap.add_argument("--anchor", choices=list(ANCHORS))
    ap.add_argument("--decks", choices=["sealed", "open"], default="sealed")
    ap.add_argument("--pairs", type=int, default=PAIRS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--hours", type=float, default=5.5)
    ap.add_argument("--go-threads", type=int, default=int(os.environ.get("CORES", "2").split(".")[0]))
    ap.add_argument("--out", default="")
    ap.add_argument("--dir", default="organic/runs/280-searched-anchors")
    ap.add_argument("--look", choices=["interim", "final"], default="final")
    ap.add_argument("--min-pairs", type=int, default=0)
    a = ap.parse_args()
    {"play": mode_play, "read": mode_read, "record": mode_record, "config": mode_config}[a.mode](a)


if __name__ == "__main__":
    main()

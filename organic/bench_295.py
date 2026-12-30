#!/usr/bin/env python3
"""Exp 295 bench: the vector-maths forward (ORGANIC_GONET=vec / vecblas, gorge organic/gonet_vec.h) against the forward
each machine runs today (go on Linux, c on the Mac). One library for every arm, so only the network maths differs.

  search    a8 on both seats (a7 + 200's opening rules + cap-64 play-out search with 202's look, both exact-input
            caches), 252's training-deck deals and seed: ms per searched move, one pair per block, arm order
            randomised per block. Config move_trace records every move, so each arm's games are compared move by move.
  selfplay  raw a7 against itself on the training decks, every core: games finished per second, arms alternating.
  parity    raw self-play on one core (repeatable): the same N games by the baseline and by vec, recorded in full.
            Everything the network reads and every action must be equal; log-probabilities and values within 1e-4.
  summary   -> OUT/result.json: gate and verdict, with the searched games compared again from their traces. It is
            rewritten after every part and every searched pair, so a run that is cut short still has one; `missing`
            says what it lacks. --part parity,selfplay,search,summary runs several.

Gate (experiment 295): parity exact, and >= 95% of the searched pairs play the same game, card for card. Both seats are
a8, so a pair's two deals are one game with the seats' names swapped: it counts once, and its score is always 0.5
(which is why the score is no longer the gate). A game that differs is not by itself a fault: search adds up many
network values, so rounding can turn a near-tie. Look at the first move that differs before judging. Keep: the gate
plus median searched-move speed-up >= 1.10x with the 95% interval's low end above 1.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import bench_142 as b142

ROOT = b142.ROOT
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
OR = "organic/runs/200-mulligan/open_fit/open_rule.json"
BR = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
A8 = {"open_rule": [OR, OR], "bottom_rule": [BR, BR], "playout_look_tau": [0.03, 0.03], "playout_look_k": 1,
      "playout_cache_probe": False, "playout_cache_mb": 4, "look_cache_mb": 4}


def with_env(gonet: str, lib: str, fn):
    old = dict(os.environ)
    os.environ.update(ORGANIC_GONET=gonet, ORGANIC_LIB=lib, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                      VECLIB_MAXIMUM_THREADS="1")
    try:
        return fn()
    finally:
        os.environ.clear()
        os.environ.update(old)


def child(mode: str, gonet: str, a, *args) -> dict:
    """This script's own worker modes in a fresh process (the library and its forward are fixed at import)."""
    cmd = [sys.executable, str(Path(__file__).resolve()), "--part", mode, "--out", a.out, "--lib", a.lib,
           "--cores", str(a.cores), "--net", a.net, "--pool", a.pool, *map(str, args)]
    r = with_env(gonet, a.lib, lambda: subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, text=True))
    return json.loads(r.stdout.strip().splitlines()[-1])


# ---- search ----------------------------------------------------------------------------------------------------------
AK_ORDER = 12  # dirac.AkOrder: which waiting trigger goes next; its target field is a place in the queue, not an object


def by_card(m: int, cards: list[int]) -> tuple:
    """A packed dirac action (kind << 26 | source << 17 | target << 8 | mode, dirac/seats.go) with its objects replaced
    by their cards."""
    def card(code):
        return ("card", cards[code]) if code < len(cards) else code
    kind, target = m >> 26, m >> 8 & 0x1FF
    return kind, card(m >> 17 & 0x1FF), None if kind == AK_ORDER else card(target), m & 0xFF


def games(trace: Path) -> dict:
    """deal -> (exact line, the game with every object replaced by its card). Two copies of one card are equal inputs, so
    which copy is played is decided by rounding alone; the second form sees through that."""
    out = {}
    for ln in trace.read_text().splitlines():
        r = json.loads(ln)
        mv = [by_card(m, r["cards"]) for m in r["moves"]]
        out[r["deal"]] = (r["moves"], [mv, r["code"], r["winner"], r["turns"]])
    return out


def compare(blk: dict, tr: dict, base: str):
    """Counts each arm's games that match the baseline's, by card and to the copy, into the block."""
    for name, g in tr.items():
        blk[name]["games"] = len(g)
        blk[name]["same_games"] = sum(k in tr[base] and tr[base][k][1] == v[1] for k, v in g.items())
        blk[name]["same_to_the_copy"] = sum(k in tr[base] and tr[base][k][0] == v[0] for k, v in g.items())


def search(a, arms):
    out = Path(a.out) / "search"
    out.mkdir(parents=True, exist_ok=True)
    f = Path(a.out) / "search.json"
    res = json.loads(f.read_text()) if f.exists() else {"blocks": []}
    res.update(planned=a.blocks, cpu=cpu_model(), cores=a.cores)
    done = {b["pair"] for b in res["blocks"]}
    for b in range(a.blocks):
        pair = 100 + b
        if pair in done:
            continue
        order = [(x, x) for x in arms] + ([(arms[0] + "-repeat", arms[0])] if b < a.repeat else [])
        random.Random(b142.SEED + 295 + b).shuffle(order)
        blk = {"pair": pair, "order": [n for n, _ in order], "load1": round(os.getloadavg()[0], 2)}
        tr = {}
        for name, gonet in order:
            t = out / f"p{pair}_{name}.trace.jsonl"
            t.unlink(missing_ok=True)
            extra = dict(A8, move_trace=str(t.resolve()))
            r = with_env(gonet, a.lib, lambda: b142.run_search(out / f"p{pair}_{name}.jsonl", (pair, pair + 1), extra, a.cores))[0]
            tr[name] = games(t)
            blk[name] = {"ms_per_move": r["po_ms_per_decision"], "cpu_s": r["cpu_s"], "wall_s": r["wall_s"],
                         "scores": r["pair_scores"], "look_dec": r.get("look_dec", 0)}
        compare(blk, tr, arms[0])
        res["blocks"].append(blk)
        f.write_text(json.dumps(res, indent=1))
        summary(a, arms, quiet=True)
        print(json.dumps({"pair": pair, **{n: [blk[n]["ms_per_move"], f"{blk[n]['same_games']}/{blk[n]['games']}", blk[n]["same_to_the_copy"]] for n in tr}}), flush=True)


# ---- raw self-play ---------------------------------------------------------------------------------------------------
def make_env(a, batch, threads):
    import bench_train
    from env import OPP_SELF, Env
    return Env(bench_train.decks(Path(a.pool)), batch=batch, seed=5, opp=OPP_SELF,
               extra={"search": True, "record": True, "go_net": [a.net, a.net], "go_threads": threads, "split_seats": False})


def collector(env, limit):
    import train_a4
    env.bind_search(); env.bind_record(); env.bind_record_act()
    c = train_a4.Collector("s", env, 0, limit, False)
    c.start()
    return c


def sp_child(a):
    c = collector(make_env(a, 128, a.cores), 10**9)

    def cpu():
        r = resource.getrusage(resource.RUSAGE_SELF)
        return r.ru_utime + r.ru_stime
    time.sleep(a.warm)
    g0, t0, c0 = c.finished(), time.time(), cpu()
    time.sleep(a.secs)
    g, t, u = c.finished() - g0, time.time() - t0, cpu() - c0
    if c.error:
        raise c.error
    print(json.dumps({"games_s": round(g / t, 2), "cores": round(u / t, 2), "cpu_ms_game": round(1000 * u / max(g, 1), 2)}), flush=True)
    os._exit(0)


def selfplay(a, arms):
    runs = []
    for b in range(a.sp_blocks):
        order = arms if b % 2 == 0 else arms[::-1]
        for x in order:
            r = dict(child("sp-child", x, a, "--warm", a.warm, "--secs", a.secs), arm=x, block=b)
            runs.append(r)
            print(json.dumps(r), flush=True)
    (Path(a.out) / "selfplay.json").write_text(json.dumps({"net": Path(a.net).name, "runs": runs}, indent=1))


def par_child(a):
    c = collector(make_env(a, 16, 1), a.games)
    while c.finished() < a.games:
        if c.error:
            raise c.error
        time.sleep(0.05)
    b, res = c.take()
    c.halt = True
    np.savez(Path(a.out) / f"parity_{os.environ['ORGANIC_GONET']}.npz",
             _res=np.array([[k, *res[k]] for k in sorted(res)], np.int64), **b.a)
    print(json.dumps({"games": len(res), "decisions": int(b.n)}), flush=True)
    os._exit(0)


def parity(a, arms):
    one = argparse.Namespace(**dict(vars(a), cores=1))
    os.environ.update(CORES="1", GOMAXPROCS="1")
    r = {"base": arms[0], "arms": {}}
    try:
        for x in arms:
            r["games"] = child("par-child", x, one, "--games", a.games)
    finally:
        os.environ.pop("GOMAXPROCS"); os.environ["CORES"] = str(a.cores)
    z0 = np.load(Path(a.out) / f"parity_{arms[0]}.npz")
    for x in arms[1:]:
        z = np.load(Path(a.out) / f"parity_{x}.npz")
        bad = [k for k in z0.files if k not in ("logp", "value") and not np.array_equal(z0[k], z[k])]
        mx = {k: float(np.abs(z0[k] - z[k]).max()) if z0[k].shape == z[k].shape else None for k in ("logp", "value")}
        r["arms"][x] = {"identical": not bad, "differ": bad, "max_abs": mx,
                        "ok": not bad and all(v is not None and v < 1e-4 for v in mx.values())}
    for x in arms:
        (Path(a.out) / f"parity_{x}.npz").unlink()
    (Path(a.out) / "parity.json").write_text(json.dumps(r, indent=1))
    print(json.dumps(r), flush=True)


# ---- summary ---------------------------------------------------------------------------------------------------------
def summary(a, arms, quiet=False):
    out = Path(a.out)
    rng = np.random.default_rng(b142.SEED + 295)
    base = arms[0]
    sj = json.loads((out / "search.json").read_text()) if (out / "search.json").exists() else {"blocks": []}
    s, planned = sj["blocks"], sj.get("planned", a.blocks)
    res = {"lib": a.lib, "cores": sj.get("cores", a.cores), "cpu": a.cpu or sj.get("cpu") or cpu_model(),
           "baseline": base, "pairs_planned": planned, "pairs_used": len(s), "missing": [], "search": {}, "selfplay": {}}
    if len(s) < planned:
        res["missing"].append(f"{planned - len(s)} of {planned} searched pairs")
    for b in s:
        t = {n: out / "search" / f"p{b['pair']}_{n}.trace.jsonl" for n in b["order"]}
        if all(p.exists() for p in t.values()):
            compare(b, {n: games(p) for n, p in t.items()}, base)
    for x in arms[1:] + [base + "-repeat"]:
        bl = [b for b in s if x in b]
        if not bl:
            continue
        sp = np.array([b[base]["ms_per_move"] / b[x]["ms_per_move"] for b in bl])
        bo = [float(np.median(rng.choice(sp, len(sp)))) for _ in range(4000)]
        res["search"][x] = {
            "pairs": len(bl), "median_speedup": round(float(np.median(sp)), 3),
            "speedup95": [round(float(np.percentile(bo, q)), 3) for q in (2.5, 97.5)],
            "ms_per_move": [round(float(np.mean([b[k]["ms_per_move"] for b in bl])), 1) for k in (base, x)],
            "cpu_ratio": round(sum(b[base]["cpu_s"] for b in bl) / sum(b[x]["cpu_s"] for b in bl), 3),
            "same_game_pairs": sum(b[x]["same_games"] == b[x]["games"] > 0 for b in bl),
            "same_to_the_copy_pairs": sum(b[x]["same_to_the_copy"] == b[x]["games"] > 0 for b in bl),
            "pairs_that_differ": [b["pair"] for b in bl if b[x]["same_games"] != b[x]["games"]],
            "max_look_count_diff": round(max(abs(b[x]["look_dec"] / max(b[base]["look_dec"], 1) - 1) for b in bl), 4)}
    if (out / "selfplay.json").exists():
        runs = json.loads((out / "selfplay.json").read_text())["runs"]
        g = {x: [r["games_s"] for r in runs if r["arm"] == x] for x in arms}
        c = {x: [r["cpu_ms_game"] for r in runs if r["arm"] == x] for x in arms}
        res["selfplay"] = {x: {"games_s": g[x], "speedup": round(float(np.mean(g[x]) / np.mean(g[base])), 3),
                               "cpu_ratio": round(float(np.mean(c[base]) / np.mean(c[x])), 3)} for x in arms}
    else:
        res["missing"].append("raw self-play speed")
    par = json.loads((out / "parity.json").read_text()) if (out / "parity.json").exists() else {"arms": {}}
    if not par["arms"]:
        res["missing"].append("parity")
    res["parity"] = par
    res["verdict"] = {}
    for x in arms[1:]:
        q, p = res["search"].get(x), par["arms"].get(x)
        gate = bool(q and p and p["ok"] and q["same_game_pairs"] >= 0.95 * q["pairs"])
        res["verdict"][x] = {"gate": gate, "keep": bool(gate and q["median_speedup"] >= 1.10 and q["speedup95"][0] > 1)}
    (out / "result.json").write_text(json.dumps(res, indent=1))
    if not quiet:
        print(json.dumps(res, indent=1), flush=True)


def cpu_model() -> str:
    try:
        return next(ln.split(":", 1)[1].strip() for ln in open("/proc/cpuinfo") if ln.startswith("model name"))
    except (OSError, StopIteration):
        import platform
        return platform.processor() or platform.machine()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="parity,selfplay,search,summary",
                    help="search last: one long game can use up a session")
    ap.add_argument("--out", default=str(ROOT / "organic/runs/295-vector-forward"))
    ap.add_argument("--lib", default=os.environ.get("ORGANIC_LIB", ""))
    ap.add_argument("--arms", default="c,vec,vecblas" if sys.platform == "darwin" else "go,vec", help="baseline first")
    ap.add_argument("--cores", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--blocks", type=int, default=12, help="searched pairs")
    ap.add_argument("--repeat", type=int, default=2, help="blocks in which the baseline also runs twice")
    ap.add_argument("--sp-blocks", type=int, default=3)
    ap.add_argument("--warm", type=float, default=8)
    ap.add_argument("--secs", type=float, default=20)
    ap.add_argument("--games", type=int, default=200, help="parity games")
    ap.add_argument("--net", default=str(A7), help=".orgw for self-play and parity (search always uses a7)")
    ap.add_argument("--cpu", default="", help="summary of another machine's run: that machine's processor")
    ap.add_argument("--pool", default=str(ROOT / "draft-zero/data/gorge/pool.tsv"), help="deck pool for self-play and parity")
    a = ap.parse_args()
    if a.part != "summary":
        if not a.lib or b"gonetCMode" not in Path(a.lib).read_bytes():
            raise SystemExit(f"--lib {a.lib!r} has no vector forward (ORGANIC_GONET=vec)")
        a.lib = str(Path(a.lib).resolve())
    a.out = str(Path(a.out).resolve())
    Path(a.out).mkdir(parents=True, exist_ok=True)
    if a.part == "sp-child":
        return sp_child(a)
    if a.part == "par-child":
        return par_child(a)
    for p in a.part.split(","):
        {"search": search, "selfplay": selfplay, "parity": parity, "summary": summary}[p](a, a.arms.split(","))
        if p != "summary":
            summary(a, a.arms.split(","), quiet=True)


if __name__ == "__main__":
    main()

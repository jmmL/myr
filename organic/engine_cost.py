"""What does a change to dirac cost in time? The engine just before the change against the one with it (exp 349).

  engine_cost.py build BEFORE AFTER OUT [--forced engine_cost/exalted_test.go.txt] [--tags openblas]
        BEFORE, AFTER: gorge worktrees with their card tables made (make dirac-tables). Builds the library and the test
        program of each into OUT, and puts the worktrees back as they were.
  engine_cost.py run OUT --net NET.orgw --fdn POOL.tsv --mh3 POOL.tsv [--blocks 6 --games 900 --pairs 1 --steps 200]
        Needs the machine to itself; about 30 minutes on 4 cores as shown, nearly all of it the searched games (--pairs). Each block's deals are played by before, before again and after, the order turning
        from block to block; resumable by block.
  engine_cost.py read OUT       the tables, and OUT/result.json

Three measurements:
  steps   dirac alone, one thread: time to make the choices and to apply one, decision by decision on the same states
          (random legal play from fixed seeds, compared up to each game's first difference), allocations, bytes a copy
  games   whole games with the network on both seats, without search ("raw") and with it ("search"), on all cores: CPU and
          wall time a decision. A game that the change alters stays in the totals
  forced  the position the change is about, and the same board without it (a test file of its own for each change)
Ratios are after / before; "noise" is before again / before, the same engine twice. Ranges are 95%, from resampling whole
blocks of deals. 5% less throughput or a 10% longer 95th percentile asks for a look; it is no veto.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ARMS = ("before", "again", "after")
REC = np.dtype([("game", "<u4"), ("hash", "<u8"), ("step", "<u4"), ("apply", "<u4")])
SEARCH = {"playout": 64, "opp_playout": 64, "playout_tau": 0.0067, "opp_playout_tau": 0.0067, "playout_stop_z": 2.0,
          "opp_playout_stop_z": 2.0, "playout_stop_eq": 0.005, "opp_playout_stop_eq": 0.005, "playout_stop_step": 8,
          "playout_turns": 2, "playout_depth": 40, "playout_cap": 16, "playout_look_tau": [0.03, 0.03], "playout_look_k": 1,
          "playout_cache_mb": 4, "look_cache_mb": 4, "playout_batch": True, "cache_key128": True, "unbiased_deal": True,
          "opp_unbiased_deal": True, "seen_worlds": True, "opp_seen_worlds": True, "stall_skip": True, "panic_stop_frac": 0.02,
          "opp_belief": 28366, "playout_drop_z": [2, 2], "playout_max_asks": [10000, 10000]}


def sh(*c, **k):
    subprocess.run([str(x) for x in c], check=True, **k)


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


# ---------------------------------------------------------------- build

def build(a):
    a.out.mkdir(parents=True, exist_ok=True)
    info = {}
    for arm, tree in (("before", a.before.resolve()), ("after", a.after.resolve())):
        tests = {tree / "dirac/enginecost_test.go": HERE / "engine_cost/steps_test.go.txt"}
        if a.forced:
            tests[tree / "dirac/enginecost_forced_test.go"] = a.forced
        lib, prog = (a.out / f"{arm}.{x}" for x in ("lib", "test"))
        if any(f.exists() for f in tests):
            raise SystemExit(f"{tree} already holds {[f.name for f in tests]}")
        env = {**os.environ, "CGO_ENABLED": "1"}
        try:
            for f, src in tests.items():
                shutil.copy(src, f)
            sh("go", "test", "-c", "-o", prog.resolve(), "./dirac", cwd=tree, env=env)
        finally:
            for f in tests:
                f.unlink(missing_ok=True)
        sh("go", "build", *(["-tags", a.tags] if a.tags else []), "-trimpath", "-buildvcs=false", "-ldflags=-s -w",
           "-buildmode=c-shared", "-o", lib.resolve(), "./organic/cmd/liborganic", cwd=tree, env=env)
        git = lambda *c: subprocess.check_output(["git", "-C", str(tree), *c], text=True).strip()  # noqa: E731
        info[arm] = {"tree": str(tree), "commit": git("rev-parse", "HEAD"), "changed_files": git("status", "--short", "-uno", "--", "."),
                     "lib_sha256": sha(lib)}
    info["go"] = subprocess.check_output(["go", "version"], text=True).strip()
    info["tags"] = a.tags
    (a.out / "build.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))


# ---------------------------------------------------------------- run

def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def play(a):
    """One block in this process, by the engine in ORGANIC_LIB -> one JSON line. The clock starts once the engine is up."""
    sys.path.insert(0, str(HERE))
    from env import OPP_SELF, Env
    p = json.loads(a.spec)
    pool = Path(p["pool"])
    decks = [pool.parent / "decks" / f"{r.split(chr(9))[0]}.json" for r in pool.read_text().splitlines()[1:]
             if r.split("\t")[1] == "train"]
    rng = np.random.default_rng([349, p["block"]])
    n = p["deals"]
    deals = [(int(rng.integers(len(decks))), int(rng.integers(len(decks))), int(rng.integers(1, 2**60)), i % 2) for i in range(n)]
    out = Path(p["trace"])
    out.unlink(missing_ok=True)
    ex = {"search": True, "go_net": [p["net"]] * 2, "deal_rng": True, "move_trace": str(out), "playout_rows": 0,
          "go_threads": p["threads"]}
    if p["mode"] == "search":
        ex.update(SEARCH, playout_rows=128, opp_belief_pools=p["belief"])
    lib = Path(os.environ["ORGANIC_LIB"]).read_bytes()
    lacks = [k for k in ex if k != "search" and k.encode() not in lib]
    if lacks:
        raise SystemExit(f"the engine lacks {lacks}")   # it would ignore them in silence
    env = Env(decks, batch=n * (1 + ex["playout_rows"]) if p["mode"] == "search" else min(128, n), seed=1, opp=OPP_SELF,
              deals=deals, mulligans=2, max_decisions=4000, extra=ex)
    env.bind_search()
    c0, t0, done = cpu(), time.perf_counter(), 0
    obs = env.search_reset()
    while True:
        done += int((obs["end_game"] >= 0).sum())
        if done + env.stats()["BadDeals"] >= n:
            break
        obs = env.search_step()
    wall, used, st = time.perf_counter() - t0, cpu() - c0, env.stats()
    env.close()
    print(json.dumps({"wall": wall, "cpu": used, "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                      "stats": {k: st.get(k) for k in ("Games", "BadDeals", "Panics", "RuleStops", "CapStops", "PoSeatNanos",
                                                       "PoSeatDecisions")}}), flush=True)


def tree_env(a, arm):
    b = json.loads((a.out / "build.json").read_text())
    side = "after" if arm == "after" else "before"
    return side, b[side], {**os.environ, "ORGANIC_LIB": str((a.out / f"{side}.lib").resolve()), "GORGE_CARDS": b[side]["tree"] + "/.cards",
                           "ORGANIC_SET": "fdnblbmh3", "ORGANIC_PLCTR": "1", "OPENBLAS_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def run(a):
    if a.blocks % 3:
        raise SystemExit("--blocks must be a multiple of 3, so that every engine plays equally often first, second and third")
    pools = {"fdn": str(a.fdn.resolve()), "mh3": str(a.mh3.resolve())}
    a.threads = a.threads or os.cpu_count()
    plan = {"net": sha(a.net), "pools": {k: sha(v) for k, v in pools.items()}, "games": a.games, "pairs": a.pairs, "steps": a.steps,
            "threads": a.threads, "gonet": os.environ.get("ORGANIC_GONET", ""), "libs": [sha(a.out / f"{x}.lib") for x in ("before", "after")]}
    f = a.out / "plan.json"
    if f.exists() and json.loads(f.read_text()) != plan:
        raise SystemExit(f"{a.out} holds another comparison")
    f.write_text(json.dumps(plan))
    (a.out / "t").mkdir(exist_ok=True)
    for b in range(a.blocks):
        order = [ARMS[(b + i) % 3] for i in range(3)]
        for side in pools:
            for mode, deals in (("raw", a.games), ("search", 2 * a.pairs)):
                for arm in order:
                    out = a.out / "t" / f"{mode}-{side}-{b:02d}-{arm}.json"
                    if out.exists() or not deals:
                        continue
                    spec = {"pool": pools[side], "block": b, "deals": deals, "mode": mode, "net": str(a.net.resolve()), "threads": a.threads,
                            "belief": [pools["mh3"], pools["fdn"]], "trace": str(out.with_suffix(".jsonl").resolve())}
                    got = subprocess.run([sys.executable, __file__, "play", json.dumps(spec)], env=tree_env(a, arm)[2],
                                         capture_output=True, text=True)
                    if got.returncode:
                        raise SystemExit(f"{out.name}: {got.stdout[-1500:]}{got.stderr[-1500:]}")
                    out.write_text(next(x for x in got.stdout.splitlines() if x.startswith('{"wall"')))
            for arm in order:   # one thread, on a core of its own where the system allows it
                out = a.out / "t" / f"steps-{side}-{b:02d}-{arm}.bin"
                if out.with_suffix(".ok").exists() or not a.steps:
                    continue
                who, info, env = tree_env(a, arm)
                decks = a.out / "t" / f"decks-{side}-{b:02d}"   # other decks in every block
                if not decks.exists():
                    decks.mkdir()
                    names = [r.split("\t")[0] for r in Path(pools[side]).read_text().splitlines()[1:] if r.split("\t")[1] == "train"]
                    for i in np.random.default_rng([349, b]).permutation(len(names))[:200]:
                        os.symlink(Path(pools[side]).parent / "decks" / f"{names[i]}.json", decks / f"{names[i]}.json")
                pin = ["taskset", "-c", "1"] if shutil.which("taskset") else []
                sh(*pin, (a.out / f"{who}.test").resolve(), "-test.run", "TestEngineCostSteps", cwd=info["tree"] + "/dirac", stdout=subprocess.DEVNULL,
                   env={**env, "ENGINE_COST_OUT": str(out.resolve()), "ENGINE_COST_GAMES": str(a.steps), "ENGINE_COST_REPS": "5",
                        "ENGINE_COST_SET": "fdnblbmh3", "ENGINE_COST_DECKS": str(decks.resolve())})
                out.with_suffix(".ok").touch()
        print(f"PROGRESS block {b + 1}/{a.blocks}", flush=True)
    for arm in ARMS:
        out = a.out / "t" / f"forced-{arm}.json"
        if not out.exists():
            who, info, env = tree_env(a, arm)
            sh((a.out / f"{who}.test").resolve(), "-test.run", "TestEngineCostForced", "-test.benchtime", "200ms", cwd=info["tree"] + "/dirac",
               stdout=subprocess.DEVNULL, env={**env, "ENGINE_COST_FORCED": str(out.resolve())})


# ---------------------------------------------------------------- read

def boot(num, den, reps=4000):
    """Ratio of the totals, with its 95% range from resampling the blocks (or games) both came from."""
    num, den = np.asarray(num, float), np.asarray(den, float)
    i = np.random.default_rng(0).integers(len(num), size=(reps, len(num)))
    with np.errstate(invalid="ignore"):   # a resample of nothing but games that differ from the start
        r = num[i].sum(1) / den[i].sum(1)
    return [round(float(x), 4) for x in (num.sum() / den.sum(), *np.quantile(r, (0.025, 0.975)))]


def trace(f):
    return {r["deal"]: r for r in map(json.loads, Path(f).read_text().splitlines())}


def read_games(t, mode, side):
    runs = {arm: [json.loads(f.read_text()) for f in sorted(t.glob(f"{mode}-{side}-*-{arm}.json"))] for arm in ARMS}
    n = min(map(len, runs.values()))
    if not n:
        return None
    tr = {arm: [trace(t / f"{mode}-{side}-{b:02d}-{arm}.jsonl") for b in range(n)] for arm in ARMS}
    dec = {arm: [sum(len(r["moves"]) for r in x.values()) for x in tr[arm]] for arm in ARMS}
    out = {"blocks": n, "games": sum(len(x) for x in tr["before"]), "decisions": sum(dec["before"])}
    for arm in ("again", "after"):
        d, first = 0, []
        for b in range(n):
            x, y = tr["before"][b], tr[arm][b]
            for k in sorted(x.keys() | y.keys()):
                if k not in x or k not in y or any(x[k][q] != y[k][q] for q in ("moves", "winner", "turns")):
                    d += 1
                    p, q = (z.get(k, {"moves": []})["moves"] for z in (x, y))
                    first.append([b, k, next((i for i, (u, v) in enumerate(zip(p, q)) if u != v), min(len(p), len(q)))])
        out["differ_" + arm], out["first_" + arm] = d, first[:20]
    for what in ("cpu", "wall"):
        ms = {arm: [1000 * runs[arm][b][what] / dec[arm][b] for b in range(n)] for arm in ARMS}
        out[what] = {"before_ms": round(1000 * sum(r[what] for r in runs["before"][:n]) / sum(dec["before"]), 4),
                     "noise": boot(ms["again"], ms["before"]), "after": boot(ms["after"], ms["before"]),
                     "after_v_both": boot(ms["after"], (np.array(ms["before"]) + ms["again"]) / 2),
                     "median_pair": round(float(np.median(np.array(ms["after"]) / ms["before"])), 4)}
    out["rss_mb"] = {arm: round(max(r["rss_mb"] for r in runs[arm][:n])) for arm in ARMS}
    out["bad"] = {arm: {k: sum(r["stats"].get(k) or 0 for r in runs[arm][:n]) for k in ("BadDeals", "Panics", "RuleStops", "CapStops")} for arm in ARMS}
    return out


def read_steps(t, side):
    blocks = sorted({f.name.split("-")[2] for f in t.glob(f"steps-{side}-*.ok")})
    blocks = [b for b in blocks if all((t / f"steps-{side}-{b}-{arm}.ok").exists() for arm in ARMS)]
    if not blocks:
        return None
    same = {arm: [] for arm in ARMS}
    out, game, sizes, differ, total = {}, [], [], {"again": 0, "after": 0}, {arm: 0 for arm in ARMS}
    for nb, b in enumerate(blocks):
        r = {arm: np.fromfile(t / f"steps-{side}-{b}-{arm}.bin", REC) for arm in ARMS}
        by = {arm: np.split(x, np.flatnonzero(np.diff(x["game"])) + 1) for arm, x in r.items()}
        for arm in ARMS:
            total[arm] += len(r[arm])
        sizes.append(len(by["before"]))
        for g in range(len(by["before"])):
            x = [by[arm][g] for arm in ARMS]
            n = min(map(len, x))
            keep = n
            for arm, y in zip(ARMS[1:], x[1:]):
                bad = np.flatnonzero(y["hash"][:n] != x[0]["hash"][:n])
                if len(bad) or len(y) != len(x[0]):
                    differ[arm] += 1
                    keep = min(keep, bad[0] if len(bad) else n)
            for arm, y in zip(ARMS, x):
                same[arm].append(y[:keep])
            game.append(keep)
    ends = np.r_[0, np.cumsum(game)]
    cut = ends[np.r_[0, np.cumsum(sizes)]]
    out.update(games=len(game), decisions=total["before"], decisions_after=total["after"], same_states=int(ends[-1]),
               differ_again=differ["again"], differ_after=differ["after"])
    whole = {arm: np.concatenate(same[arm]) for arm in ARMS}
    for what in ("step", "apply"):
        ns = {arm: whole[arm][what].astype(float) for arm in ARMS}
        per = {arm: [ns[arm][i:j].sum() for i, j in zip(cut[:-1], cut[1:])] for arm in ARMS}   # a run's own noise is shared by its games: blocks
        out[what] = {"before_mean_ns": round(ns["before"].mean(), 1), "noise": boot(per["again"], per["before"]),
                     "after": boot(per["after"], per["before"]),
                     "after_by_block": [round(x / y, 4) for x, y in zip(per["after"], per["before"]) if y],
                     **{f"p{q}": [round(float(np.percentile(ns[arm], q))) for arm in ARMS] for q in (50, 95, 99)}}
    sums = {arm: [json.loads((t / f"steps-{side}-{b}-{arm}.bin.json").read_text()) for b in blocks] for arm in ARMS}
    out["per_decision"] = {k: [round(float(np.mean([s[k] for s in sums[arm]])), 5) for arm in ARMS]
                           for k in ("allocs_per_decision", "alloc_bytes_per_decision", "copy_bytes", "state_bytes")}
    return out


def read(a):
    t, res = a.out / "t", {"build": json.loads((a.out / "build.json").read_text()), "plan": json.loads((a.out / "plan.json").read_text())}
    for side in ("fdn", "mh3"):
        res[side] = {"steps": read_steps(t, side), "raw": read_games(t, "raw", side), "search": read_games(t, "search", side)}
    res["forced"] = {arm: json.loads((t / f"forced-{arm}.json").read_text()) for arm in ARMS if (t / f"forced-{arm}.json").exists()}
    looks = []
    for side in ("fdn", "mh3"):
        for mode in ("raw", "search"):
            g = res[side][mode]
            for what in ("cpu", "wall") if g else ():
                r, lo, hi = g[what]["after_v_both"]
                looks += [f"{side} {mode} {what}: {'slower' if lo > 1.05 else 'unresolved'} {r} ({lo} to {hi})"] if hi > 1.05 else []
        for what in ("step", "apply") if res[side]["steps"] else ():
            p = res[side]["steps"][what]["p95"]
            looks += [f"{side} {what} 95th percentile: {p}"] if p[2] > 1.10 * max(p[:2]) else []
    res["look_at"] = looks
    (a.out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=None if a.short else 1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("build")
    for k in ("before", "after", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--forced", type=Path)
    p.add_argument("--tags", default="openblas" if sys.platform.startswith("linux") else "")
    p = sub.add_parser("run")
    p.add_argument("out", type=Path)
    for k in ("net", "fdn", "mh3"):
        p.add_argument(f"--{k}", type=Path, required=True)
    for k, v in (("blocks", 6), ("games", 900), ("pairs", 1), ("steps", 200), ("threads", 0)):
        p.add_argument(f"--{k}", type=int, default=v)
    p = sub.add_parser("play")
    p.add_argument("spec")
    p = sub.add_parser("read")
    p.add_argument("out", type=Path)
    p.add_argument("--short", action="store_true")
    a = ap.parse_args()
    {"build": build, "run": run, "play": play, "read": read}[a.mode](a)


if __name__ == "__main__":
    main()

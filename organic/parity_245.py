"""Exp 245: parity gates and timing for the merged engine build (gorge claude/245-unify).

The merged library must play the crowned bots move for move like their crowned library when every new switch is off
(ORGANIC_GONET=go: the old forward; no seen-card worlds, play-out batching or look cache). Each library runs in its own
process (ORGANIC_LIB is read at import), plays the same held-out deals with Config move_trace on, and `compare` lines
the traces up by deal. The reference library is the a8 crown's (gorge claude/214-a8-sel) plus only the trace
(organic/patches/245-trace-ref.patch: games unchanged), so a7 and a8 are both checked against the build they were
crowned on.

  ORGANIC_LIB=<lib> ORGANIC_GONET=go python organic/parity_245.py run --arm a8 --tag ref --pairs 200 --out DIR
  python organic/parity_245.py compare --out DIR            # -> DIR/parity.json, exit 1 on any difference
  ORGANIC_LIB=<lib> python organic/parity_245.py timing --tag new --pairs 20 --out DIR   # arena settings

Arms (both seats play the same bot, so every searched move of the pair is checked):
  a7       the a7 crown's search (cap 64, stop rule z 2, root tau 0.0067; no opening rules, no look-ahead)
  a8       organic/crown_a8.json on both seats (200's opening rules, 202 look tau 0.03, k 1, cap 64)
  a8cache  a8 + playout_cache_mb 4 (the adopted 142 cache; compared with the ref a8 trace: must be identical)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look_202  # noqa: E402
from rollout import paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
CROWN_A8 = ROOT / "organic/crown_a8.json"
SEED = 22450
ARMS = ("a7", "a8", "a8cache")


def lib_bytes():
    return Path(os.environ.get("ORGANIC_LIB", "")).read_bytes()


def a8_keys(both=True):
    """crown_a8.json's model-1 entries given to both seats (paths made absolute)."""
    c = {k: v for k, v in json.loads(CROWN_A8.read_text()).items() if not k.startswith("_")}
    out = {}
    for k in ("open_rule", "bottom_rule"):
        p = str(ROOT / c[k][1])
        out[k] = [p, p] if both else ["", p]
    t = c["playout_look_tau"][1]
    out["playout_look_tau"] = [t, t] if both else [0.0, t]
    out["playout_look_k"] = c.get("playout_look_k", 1)
    return out


def arm_extra(arm, go_threads, cap=64):
    ex = dict(playout=cap, opp_playout=cap, playout_rows=128, playout_turns=2, playout_depth=40, playout_tau=0.0067,
              opp_playout_tau=0.0067, playout_cap=16, go_threads=go_threads, playout_stop_z=2.0,
              playout_stop_eq=0.005, playout_stop_step=8, opp_playout_stop_z=2.0, opp_playout_stop_eq=0.005)
    if arm in ("a8", "a8cache"):
        ex.update(a8_keys())
    if arm == "a8cache":
        ex["playout_cache_mb"] = 4
    return ex


def check_lib(ex):
    lib = lib_bytes()
    for k in list(ex) + ["move_trace"]:
        if k.encode() not in lib:
            raise SystemExit(f"{os.environ.get('ORGANIC_LIB')} does not know Config key {k}: wrong library")


def mode_run(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    look_202.NET0 = look_202.NET1 = A7
    decks = look_202.split_decks("eval")
    deals = paired_deals(a.pairs, len(decks), a.seed, None)
    ex0 = arm_extra(a.arm, a.go_threads)
    check_lib(ex0)
    trace = out / f"{a.arm}_{a.tag}.jsonl"
    prog = out / f"{a.arm}_{a.tag}.progress.jsonl"
    done = {json.loads(ln)["chunk_from"] for ln in prog.read_text().splitlines() if ln.strip()} if prog.exists() else set()
    tmp = out / f".{a.arm}_{a.tag}.chunk.jsonl"
    for c0 in range(0, a.pairs, a.chunk):
        if c0 in done:
            continue
        c1 = min(c0 + a.chunk, a.pairs)
        tmp.unlink(missing_ok=True)
        ex = dict(ex0, move_trace=str(tmp))
        t0 = time.time()
        pair, st = look_202.play(decks, deals[2 * c0:2 * c1], ex, games=2 * (c1 - c0), rows=128)
        lines = []
        for ln in tmp.read_text().splitlines() if tmp.exists() else []:
            r = json.loads(ln)
            r["deal"] += 2 * c0  # the chunk's Env numbers its deals from 0
            lines.append(json.dumps(r))
        with trace.open("a") as fh:
            fh.write("".join(x + "\n" for x in lines))
        rec = {"chunk_from": c0, "n": c1 - c0, "pair_scores": pair.tolist(), "wall_s": round(time.time() - t0, 1),
               "po_dec": st["PoDecisions"], "po_ms": round(st["PoNanos"] / max(st["PoDecisions"], 1) / 1e6, 2),
               "panics": st.get("Panics", 0), "games_traced": len(lines), "lib": os.environ.get("ORGANIC_LIB"),
               "gonet": os.environ.get("ORGANIC_GONET", "")}
        with prog.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
        print(f"PROGRESS arm={a.arm} tag={a.tag} pairs={c1}/{a.pairs} ms/move={rec['po_ms']} wall={rec['wall_s']}s",
              flush=True)
    tmp.unlink(missing_ok=True)


def load_trace(p):
    out = {}
    if p.exists():
        for ln in p.read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                out[r["deal"]] = r
    return out


def compare_traces(ref, new):
    deals = sorted(set(ref) | set(new))
    diffs, missing = [], []
    for d in deals:
        r, n = ref.get(d), new.get(d)
        if r is None or n is None:
            missing.append({"deal": d, "ref": r is not None, "new": n is not None})
            continue
        if r["moves"] == n["moves"] and (r["code"], r["winner"]) == (n["code"], n["winner"]):
            continue
        k = next((i for i, (x, y) in enumerate(zip(r["moves"], n["moves"])) if x != y),
                 min(len(r["moves"]), len(n["moves"])))
        diffs.append({"deal": d, "pair": d // 2, "first_move": k, "ref_len": len(r["moves"]), "new_len": len(n["moves"]),
                      "ref_end": [r["code"], r["winner"], r["turns"]], "new_end": [n["code"], n["winner"], n["turns"]]})
    return {"deals": len(deals), "compared": len(deals) - len(missing), "differing": len(diffs),
            "differing_pairs": len({x["pair"] for x in diffs}), "missing": missing, "diffs": diffs[:50]}


def mode_compare(a):
    out = Path(a.out)
    res = {"exp": 245, "ok": True}
    for arm in ARMS:
        new = load_trace(out / f"{arm}_new.jsonl")
        ref = load_trace(out / f"{'a8' if arm == 'a8cache' else arm}_ref.jsonl")
        if not new and (arm == "a8cache" or not ref):  # an arm that was not run
            continue
        if arm == "a8cache" and new:  # a shorter run than the ref's: compare the pairs it played
            top = 2 * (max(new) // 2 + 1)
            ref = {d: r for d, r in ref.items() if d < top}
        r = compare_traces(ref, new)
        r["ok"] = bool(r["compared"] > 0 and r["differing"] == 0 and not r["missing"])
        res[arm] = r
        res["ok"] = res["ok"] and r["ok"]
        print(f"{arm}: {r['compared']} games compared, {r['differing']} differ ({r['differing_pairs']} pairs), "
              f"{len(r['missing'])} missing", flush=True)
    (out / "parity.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if not isinstance(v, dict)}), flush=True)
    sys.exit(0 if res["ok"] else 1)


def hist_quantile(h, q):
    """Upper edge (ms) of the 50 ms bin holding quantile q of the PoMsHist counts."""
    h = np.asarray(h, dtype=float)
    if h.sum() == 0:
        return None
    k = int(np.searchsorted(np.cumsum(h), q * h.sum()))
    return 50 * (k + 1)


def mode_timing(a):
    """Arena settings: a8 (+ its 142 cache where the library has it) on both seats, one game at a time, go_threads
    5 (the arena's NumCPU/2 on the Mac). Writes ms per searched move (mean, p95, p99 from 50 ms bins), share over 1 s."""
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    look_202.NET0 = look_202.NET1 = A7
    decks = look_202.split_decks("eval")
    deals = paired_deals(a.pairs, len(decks), a.seed + 1, None)
    ex = arm_extra("a8", a.go_threads)
    if b"playout_cache_mb" in lib_bytes() and not a.no_cache:
        ex["playout_cache_mb"] = 4
    if a.extra:
        ex.update(json.loads(a.extra))
    check_lib({k: 1 for k in ex if k != "move_trace"})
    t0 = time.time()
    hist = np.zeros(200)
    nanos = dec = 0
    pairs = []
    for p in range(a.pairs):
        pair, st = look_202.play(decks, deals[2 * p:2 * p + 2], ex, games=1, rows=128)
        hist += np.asarray(st["PoMsHist"])
        nanos += st["PoNanos"]
        dec += st["PoDecisions"]
        pairs.append(float(pair[0]))
        print(f"PROGRESS timing tag={a.tag} pairs={p + 1}/{a.pairs} ms/move={nanos / max(dec, 1) / 1e6:.1f}", flush=True)
    res = {"tag": a.tag, "lib": os.environ.get("ORGANIC_LIB"), "gonet": os.environ.get("ORGANIC_GONET", "default"),
           "pairs": a.pairs, "go_threads": a.go_threads, "config": ex, "searched_moves": int(dec),
           "ms_mean": round(nanos / max(dec, 1) / 1e6, 1), "ms_p95_le": hist_quantile(hist, 0.95),
           "ms_p99_le": hist_quantile(hist, 0.99), "share_over_1s": round(float(hist[20:].sum() / max(hist.sum(), 1)), 4),
           "hist50": hist.astype(int).tolist(), "wall_s": round(time.time() - t0, 1), "pair_scores": pairs}
    (out / f"timing_{a.tag}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k not in ("hist50", "pair_scores", "config")}), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("run", "compare", "timing"))
    ap.add_argument("--arm", choices=ARMS, default="a8")
    ap.add_argument("--tag", default="new", help="run/timing: ref (the crowned library + trace) or new (merged)")
    ap.add_argument("--pairs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--go-threads", type=int, default=int(os.environ.get("CORES", "8")))
    ap.add_argument("--no-cache", action="store_true", help="timing: no playout_cache_mb")
    ap.add_argument("--extra", default="", help="timing: further Config keys (JSON)")
    ap.add_argument("--out", default=str(ROOT / "organic/runs/245-engine-unify-a8-arena/parity"))
    a = ap.parse_args()
    {"run": mode_run, "compare": mode_compare, "timing": mode_timing}[a.mode](a)


if __name__ == "__main__":
    main()

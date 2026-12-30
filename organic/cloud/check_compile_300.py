#!/usr/bin/env python3
"""Exp 300: does --compile train as the ordinary learner does, on this GPU? Real rows, the real train_a4.update(), one
pass of 8,192-row steps from the same weights: without the switch twice (the GPU's own noise), then with it; the same
again with 307's --pick-rows 0.5 --pick-cap 20. From the box root (Colab or Kaggle). Exit 0: both within 1e-3 (or twice the noise).

  python organic/cloud/check_compile_300.py [WEIGHTS.pt [result.json]]     (default weights: the box's a8)
CHECK_EMBED=1: the --compile runs also use --embed-select (the lookup-table fix); the runs they are held against don't.
CHECK_POOLS="POOL.tsv [POOL2.tsv]": other deck pools, CHECK_GAMES from each (308: MH3 and Foundations). CHECK_CASES="all rows": leave
out the picked case. CHECK_REUSE=1: the rows of the last call instead of new games.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
POOL = "draft-zero/data/gorge/pool.tsv"
BATCH = "/tmp/check300.npz"
POOLS = (os.environ.get("CHECK_POOLS") or POOL).split()
CASES = os.environ.get("CHECK_CASES", "")
DEVICE, GAMES = os.environ.get("CHECK_DEVICE", "cuda"), os.environ.get("CHECK_GAMES", "600")   # a CPU rehearsal


def collect(weights, go):
    """CHECK_GAMES games from each pool -> BATCH."""
    import numpy as np
    parts = []
    for k, pool in enumerate(POOLS):
        out = BATCH if len(POOLS) == 1 else f"/tmp/check300_{k}.npz"
        subprocess.run([sys.executable, "organic/bench_train.py", "collect", out, "--ckpt", str(weights), "--go", str(go),
                        "--deck-pool", pool, "--games", GAMES], check=True, timeout=600)
        parts.append(out)
    if len(parts) > 1:
        zs, base = [], 0
        for f in parts:   # one batch: every array is flat, one row (or token, or option) after another; game ids are made unique
            z = dict(np.load(f))
            top = int(max(z["game"].max(), z["_res"][:, 0].max())) + 1
            z["game"] = z["game"] + z["game"].dtype.type(base)
            z["_res"] = z["_res"].copy()
            z["_res"][:, 0] += base
            zs.append(z)
            base += top
        np.savez(BATCH, **{k: np.concatenate([z[k] for z in zs]) for k in zs[0]})


def main():
    os.environ["ORGANIC_GONET"] = "vec"
    import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    weights = Path(sys.argv[1] if len(sys.argv) > 1 else "organic/runs/170-retrain-corrected/pick/final.pt")
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "organic/runs/300-learner-ops/check_compile.json"
    go = weights.with_suffix(".orgw")
    if not go.exists():
        import watch_206
        go = watch_206.export_net(weights)
    if not (os.environ.get("CHECK_REUSE") == "1" and Path(BATCH).exists()):
        collect(weights, go)
    import torch
    import train_a4
    import verify_273 as v
    import learner_opts
    learner_opts.patch_nb_copies()
    learner_opts.patch_sdpa()
    torch.set_num_threads(2)
    model, opt_state, _, batch, res, _ = v.real_inputs(BATCH, str(weights), POOLS[0], 10 ** 9)
    adv, ret = train_a4.gae(batch.a, res, 0.95)
    w0 = [p.detach().cpu().double() for p in model.parameters()]
    result = {"rows": batch.n, "pools": POOLS, "torch": torch.__version__, "embed_select": os.environ.get("CHECK_EMBED") == "1", "cases": {}, "ok": True}
    for name, extra in (("all rows", {}), ("picked", {"pick_rows": 0.5, "pick_cap": 20.0})):
        if CASES and name not in CASES:
            continue
        def run(**kw):
            args = v.ns(minibatch=8192, len_chunks=8, vf=1.0, chunk_backward=True, data_device=True, epochs=1,
                        **extra, **kw)
            t = time.time()
            got = v.run(model, opt_state, batch, adv, ret, args, DEVICE, fused=True)
            return got, time.time() - t
        (first, _), (again, plain_s) = run(), run()
        train_a4._COMPILED.clear()
        plain_embedding = torch.nn.functional.embedding
        if os.environ.get("CHECK_EMBED") == "1":
            learner_opts.patch_embed_select()
        try:
            (got, compiled_s) = run(compile=1)
        finally:
            torch.nn.functional.embedding = plain_embedding
        noise = v.compare(model, first, again, w0, 1e-3)
        tol = max(1e-3, 2 * noise["grad_rel_err_max"])
        r = v.compare(model, first, got, w0, tol)
        stats = {k: [first[2][k], got[2][k], again[2][k]] for k in ("pi_loss", "v_loss", "entropy", "kl", "clip")}
        c = got[2]["compile"]
        # weights after the whole pass and the loss numbers drift between identical GPU runs too: allow 3x that drift
        weights = r["weight_diff_max"] <= max(0.01 * r["weight_step_max"], 3 * noise["weight_diff_max"])
        same_stats = all(abs(y - x) <= max(1e-3 * max(abs(x), 0.1), 3 * abs(z - x)) for x, y, z in stats.values())
        ok = bool(r["grad_rel_err_max"] <= tol and weights and same_stats and c["compiled"] > 0)
        result["cases"][name] = {"ok": ok, "grad_rel_err": r["grad_rel_err_max"], "noise": noise["grad_rel_err_max"],
                                 "weight_diff": r["weight_diff_max"], "weight_noise": noise["weight_diff_max"],
                                 "weight_step": r["weight_step_max"], "stats_plain_compiled_plain": stats, "compile": c,
                                 "plain_s": round(plain_s, 1), "compiled_s_with_compiling": round(compiled_s, 1)}
        result["ok"] &= ok
        print("[check300]", name, json.dumps(result["cases"][name]), flush=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()

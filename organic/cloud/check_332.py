#!/usr/bin/env python3
"""Exp 332: does an arm of run_332.py train as the ordinary learner does, on this GPU? Real rows, the real train_a4.update(),
8,192-row steps, one pass an update. From the box root (Colab):

  python organic/cloud/check_332.py now|few|plain WEIGHTS.pt result.json

The rows' games are split into A (more than half, with the longest rows) and B. The arm keeps ONE model object, as training does:
  1  an update on A: its graphs are compiled, warmed up and recorded
  2  the starting weights copied back in place, a new optimizer, an update on B: the row buffers are refilled and every chunk
     must replay a recorded graph, so its first step's gradient tests replay over new rows
  3  the same as 2 under PyTorch's profiler: what the program starts on the GPU (information only)
1 and 2 are held against the ordinary learner on the same rows: gradients within 1e-3 or twice this GPU's own noise (two equal
ordinary updates), and that noise at most 5e-3. Update 2 must also run no chunk the ordinary way, grow no buffer, compile and
record no graph, skip none, and replay at least one a chunk. Exit 0: all of it held. The result is written before step 3.
CHECK_POOLS, CHECK_GAMES (from each), CHECK_DEVICE: as in check_compile_300.py. CHECK_REUSE=1: the last call's games again.
"""
import copy
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_compile_300 as c3  # noqa: E402

FEW = {"compile": 1, "few_ops": True, "sync_depth": 2}
ARMS = {"now": ({"compile": 1}, True), "few": (FEW, True), "plain": (FEW, False)}   # train_a4's settings, built-in attention or not
STATS = ("pi_loss", "v_loss", "entropy", "kl", "clip")
MAX_NOISE = 5e-3


def launches(run):
    """What the CPU starts on the GPU during run(), by kind of call (a recorded graph is one)."""
    from torch.profiler import ProfilerActivity, profile
    with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], acc_events=True) as prof:
        run()
    n = {e.key: e.count for e in prof.key_averages() if any(x in e.key for x in ("LaunchKernel", "GraphLaunch", "cudaMem"))}
    return {**n, "single_kernels": sum(c for k, c in n.items() if "LaunchKernel" in k),
            "graph_launches": sum(c for k, c in n.items() if "GraphLaunch" in k)}


def count_graphs():
    """Counts CUDA graphs recorded and replayed from here on."""
    import torch
    seen = {"recorded": 0, "replayed": 0}
    G = torch.cuda.CUDAGraph

    def wrap(name, key):
        orig = getattr(G, name)

        def f(self, *a, **k):
            seen[key] += 1
            return orig(self, *a, **k)
        setattr(G, name, f)
    wrap("capture_begin", "recorded")
    wrap("replay", "replayed")
    return seen


def split(batch):
    """Row masks of A and B: whole games, about 55 to 45, A with the longest row and the one with the most options."""
    import numpy as np
    g = batch.a["game"]
    games = np.random.default_rng(332).permutation(np.unique(g))
    top = np.unique([g[batch.a["ntok"].argmax()], g[batch.a["nopt"].argmax()]])
    in_a = np.isin(g, np.union1d(games[:int(0.55 * len(games))], top))
    return in_a, ~in_a


def judge(v, model, first, got, w0, noise, noise_max):
    """One update of the arm against the ordinary learner's: check_compile_300.py's limits."""
    tol = max(1e-3, 2 * noise["grad_rel_err_max"])
    r = v.compare(model, first, got, w0, tol)
    if "grad_rel_err_max" not in r:
        return {"ok": False, "why": r["why"]}
    # weights after the whole pass and the loss numbers drift between identical GPU runs too: allow 3x that drift
    weights = r["weight_diff_max"] <= max(0.01 * r["weight_step_max"], 3 * noise["weight_diff_max"])
    stats = {k: [first[2][k], got[2][k]] for k in STATS}
    same = all(abs(y - x) <= max(1e-3 * max(abs(x), 0.1), 3 * noise_max[k]) for k, (x, y) in stats.items())
    return {"ok": bool(r["grad_rel_err_max"] <= tol and weights and same), "grad_rel_err": r["grad_rel_err_max"], "limit": tol,
            "grad_worst": r["grad_worst"], "weight_diff": r["weight_diff_max"], "weight_step": r["weight_step_max"],
            "stats_ordinary_arm": stats, "compile": got[2].get("compile")}


def main():
    arm, weights, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    settings, sdpa = ARMS[arm]
    os.environ["ORGANIC_GONET"] = "vec"
    import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    if not (os.environ.get("CHECK_REUSE") == "1" and Path(c3.BATCH).exists()):
        c3.collect(weights, weights.with_suffix(".orgw"))
    import numpy as np
    import torch
    import learner_opts
    import train_a4
    import verify_273 as v
    learner_opts.patch_nb_copies()
    if sdpa:
        learner_opts.patch_sdpa()
    torch.set_num_threads(2)
    dev = c3.DEVICE
    model0, opt_state, _, batch, res, _ = v.real_inputs(c3.BATCH, str(weights), c3.POOLS[0], 10 ** 9)
    sets = {}
    for name, rows in zip("AB", split(batch)):
        b = batch.select(rows)
        sets[name] = (b, *train_a4.gae(b.a, res, 0.95))
    w0 = [p.detach().cpu().double() for p in model0.parameters()]
    size = int(os.environ.get("CHECK_MINIBATCH", "8192"))   # a rehearsal has few rows

    def update(model, rows, **kw):
        opt = torch.optim.Adam(model.parameters(), lr=7.5e-5, eps=1e-5, fused=True)
        if opt_state is not None:
            learner_opts.load_opt_state(opt, copy.deepcopy(opt_state))
        params = list(model.parameters())
        rec = v.Recorder(opt, params)
        np.random.seed(0)
        torch.manual_seed(0)
        args = v.ns(minibatch=size, len_chunks=8, vf=1.0, chunk_backward=True, data_device=True, epochs=1, **kw)
        t = time.time()
        st = train_a4.update(model, None, None, opt, *sets[rows], None, args, dev)
        return rec.first, [p.detach().cpu().double() for p in params], {**st, "seconds": round(time.time() - t, 1)}

    def ordinary(rows):
        return update(copy.deepcopy(model0).to(dev), rows)

    first, again, other = ordinary("A"), ordinary("A"), ordinary("B")
    noise = v.compare(model0, first, again, w0, 1e-3)
    noise_stats = {k: abs(first[2][k] - again[2][k]) for k in STATS}

    learner_opts.patch_embed_select(padding=bool(settings.get("few_ops")))
    model = copy.deepcopy(model0).to(dev)
    cuda = dev.startswith("cuda")   # no recorded graphs on a CPU (a rehearsal)
    seen = count_graphs() if cuda else {"recorded": 0, "replayed": 0}

    def reset():
        with torch.no_grad():
            for p, q in zip(model.parameters(), model0.parameters()):
                p.copy_(q)

    got_a = update(model, "A", **settings)
    before = dict(seen)
    reset()
    got_b = update(model, "B", **settings)
    here = {k: seen[k] - before[k] for k in seen}
    cb, skips = got_b[2]["compile"], int(torch._dynamo.utils.counters["inductor"]["cudagraph_skips"])
    must = {"no chunk the ordinary way": cb["eager"] == 0 and cb["compiled"] > 0, "no buffer grew": cb.get("grown", 0) == 0,
            "nothing compiled": cb["graphs"] == 0, "nothing recorded": here["recorded"] == 0, "no graph skipped": skips == 0 or not cuda,
            "every chunk replayed": here["replayed"] >= cb["compiled"] or not cuda,
            "the GPU's own noise is small": noise["grad_rel_err_max"] <= MAX_NOISE}
    result = {"arm": arm, "torch": torch.__version__, "rows": {k: s[0].n for k, s in sets.items()}, "noise": noise["grad_rel_err_max"],
              "weight_noise": noise["weight_diff_max"], "graphs_first": before, "graphs_second": here, "skips": skips, "must": must,
              "first": judge(v, model0, first, got_a, w0, noise, noise_stats),
              "refilled": judge(v, model0, other, got_b, w0, noise, noise_stats),
              "seconds": {"ordinary": first[2]["seconds"], "first": got_a[2]["seconds"], "refilled": got_b[2]["seconds"]}}
    result["ok"] = bool(result["first"]["ok"] and result["refilled"]["ok"] and all(must.values()))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1))
    print("[check332]", json.dumps(result), flush=True)
    if result["ok"]:
        reset()
        result["launches"] = {**launches(lambda: update(model, "B", **settings)), "steps": -(-sets["B"][0].n // size)}
        out.write_text(json.dumps(result, indent=1))
        print("[check332] launches", json.dumps(result["launches"]), flush=True)
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()

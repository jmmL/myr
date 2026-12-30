#!/usr/bin/env python3
"""Exp 300, eager against torch.compile (Kaggle T4, from the box root; pass mark in the report, section 8d).

One learner step (card encoder once, 8 length groups each forward, loss and backward, fused Adam) run as
  eager      today's shapes
  eager_pad  the compiled arms' padded shapes, not compiled (what padding alone costs)
  compile    torch.compile
  cg         torch.compile(mode="reduce-overhead"), CUDA graphs
Only the per-group forward, loss and backward are compiled. Shapes are fixed from the first half of the rows; the second
half is unseen and every compile it causes is counted. CPU time to issue a step is read with 64-row groups at the same
padded shapes, so the launch queue never fills. Data preparation and upload are outside every timing.

  --toy   made-up rows, small, CPU (checks the script; no engine)
"""
import copy
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
TOY = "--toy" in sys.argv
if TOY:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "organic"))
OUT = ROOT / "organic/runs/300-learner-ops"
A8 = os.environ.get("SCREEN_NET", "organic/runs/170-retrain-corrected/pick/final.pt")
GO = A8[:-3] + ".orgw"
POOL = "draft-zero/data/gorge/pool.tsv"
BATCH = "/tmp/b300c.npz"
STEP, CHUNKS = (256, 4) if TOY else (8192, 8)
SMALL = 16 if TOY else 64


def say(*a):
    print("[300c]", *a, flush=True)


def main():
    os.environ["ORGANIC_GONET"] = "vec"
    if not TOY:
        import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    OUT.mkdir(parents=True, exist_ok=True)
    if not TOY:
        subprocess.run([sys.executable, "organic/bench_train.py", "collect", BATCH, "--ckpt", A8, "--go", GO,
                        "--deck-pool", POOL, "--games", "2000"], check=True, timeout=900)
    import numpy as np
    import torch
    import train_a4
    import verify_273 as v
    import learner_opts
    from rollout import Batch
    dev = "cpu" if TOY else "cuda"
    learner_opts.patch_nb_copies()
    learner_opts.patch_sdpa()
    torch.set_num_threads(2)
    if TOY:
        a, res = v.toy_rows(2048)
        batch, (model, opt_state, _) = Batch(a), v.model_and_opt(None)
    else:
        model, opt_state, _, batch, res, _ = v.real_inputs(BATCH, A8, POOL, 10 ** 9)
    a = batch.a
    adv, ret = train_a4.gae(a, res, 0.95)
    raw = a["rec"] == 2
    srch = a["rec"] == 1
    adv = ((adv - adv[raw].mean()) / (adv[raw].std() + 1e-8)).astype(np.float32)
    kind = np.minimum(a["glo_i"][:, 0].astype(np.int64), train_a4.NK - 1)
    args = v.ns(minibatch=STEP, len_chunks=CHUNKS, vf=1.0, chunk_backward=True)
    model.to(dev).train()
    params = list(model.parameters())
    state0 = copy.deepcopy(model.state_dict())

    def fsync():
        if dev == "cuda":
            torch.cuda.synchronize()

    # --- the rows, as steps of length groups ---
    perm = np.random.default_rng(5).permutation(batch.n)
    halves = [perm[:batch.n // 2], perm[batch.n // 2:]]

    def steps_of(half):
        out = []
        for s in range(0, len(half) - STEP + 1, STEP):
            rows = half[s:s + STEP]
            rows = rows[np.argsort(a["ntok"][rows], kind="stable")]
            out.append((rows, np.array_split(rows, CHUNKS)))
        return out

    first, unseen = steps_of(halves[0]), steps_of(halves[1])

    def up16(x, m):
        return -(-int(x) // m) * m

    def dims(part):
        return up16(a["ntok"][part].max(), 16), up16(a["nopt"][part].max(), 8), int(a["nopt"][part].sum())

    seen = [dims(p) for _, parts in first for p in parts]
    ts = np.array([d[0] for d in seen])
    tb = sorted({int(t) for t in np.quantile(ts, [0.25, 0.5, 0.75], method="higher")} | {int(ts.max()) + 16})
    OW = max(d[1] for d in seen) + 8
    ncap = {}
    for t, _, n in seen:
        b = min(x for x in tb if x >= t)
        ncap[b] = max(ncap.get(b, 0), n)
    ncap = {b: up16(n * 1.1, 256) for b, n in ncap.items()}
    say("shapes: T", tb, "option columns", OW, "real options per group", ncap, "steps", len(first), len(unseen))

    def host(rows_all, part, pad, over):
        """One group: host arrays for the model and the loss. pad: the fixed shapes (over counts rows outside them)."""
        h = batch.tensors_host(part)
        B = len(part)
        o = h["opt_i"].shape[1]
        if pad:
            T0 = h["tok_f"].shape[1]
            fits = [x for x in tb if x >= T0]
            T = fits[0] if fits else T0
            N0 = len(h["opt_bi"])
            N = ncap.get(T, 0)
            W = OW
            over["T"] += not fits
            if N0 > N:
                N = up16(N0, 256)
                over["N"] += 1
            if o > W:
                W = o
                over["O"] += 1
            for k in ("tok_f", "tok_i"):
                x = np.zeros((B, T) + h[k].shape[2:], h[k].dtype)
                x[:, :T0] = h[k]
                h[k] = x
            for k in ("opt_i", "opt_f"):
                x = np.zeros((B, W + 8) + h[k].shape[2:], h[k].dtype)
                x[:, :o] = h[k]
                h[k] = x
            # dummy options point at column W, which is cut off before the loss
            h["opt_bi"] = np.concatenate([h["opt_bi"], np.zeros(N - N0, np.int64)])
            h["opt_oj"] = np.concatenate([h["opt_oj"], np.full(N - N0, W, np.int64)])
        else:
            W = o
        n_rows = len(rows_all)
        tg = train_a4.padded(a, "tgt", batch.opt_off, part, W)
        t = {"act": a["act"][part].astype(np.int64), "raw": raw[part], "srch": srch[part].astype(np.float32),
             "old": a["logp"][part].astype(np.float32), "adv": adv[part], "vt": ret[part].astype(np.float32),
             "kind": kind[part], "alpha": np.full(B, args.ent, np.float32), "tgt": np.asarray(tg, np.float32),
             "n_rows": np.asarray(n_rows, np.float32), "cnt_raw": np.asarray(max(int(raw[rows_all].sum()), 1), np.float32),
             "cnt_s": np.asarray(max(int(srch[rows_all].sum()), 1), np.float32)}
        return h, t, W

    def upload(step, pad, over, small=False):
        rows, parts = step
        if small:  # every k-th row, the longest one included: the same shapes, little device work
            parts = [p[::-1][::max(1, len(p) // SMALL)][::-1] for p in parts]
        out = []
        for p in parts:
            h, t, W = host(rows, p, pad, over)
            out.append(({k: torch.from_numpy(np.ascontiguousarray(x)).to(dev) for k, x in h.items()},
                        {k: torch.from_numpy(np.require(x, requirements="C")).to(dev) for k, x in t.items()}, W))
        return out

    def loss_fn(mdl, card, ab, ob, t, W):
        """train_a4._part_loss for this run's settings (no reference, auxiliary or look terms), with no branch on data."""
        logits, value = mdl(ob, cards=(card, ab))
        logits = logits[:, :W]
        valid = torch.isfinite(logits)
        logp = torch.log_softmax(logits, -1).masked_fill(~valid, 0)
        p = logp.exp() * valid
        lp = logp.gather(1, t["act"][:, None]).squeeze(1)
        ratio = torch.exp(lp - t["old"])
        A = t["adv"]
        pi = -torch.min(ratio * A, ratio.clamp(1 - args.clip, 1 + args.clip) * A)
        pi_sum = (pi * t["raw"]).sum()
        loss = pi_sum / t["cnt_raw"]
        tg = t["tgt"]
        keep = (tg < 0) & valid
        pd = p.detach()
        mass = 1 - (pd * keep).sum(1, keepdim=True)
        target = torch.where(keep, pd, tg.clamp(min=0) * mass)
        ce_sum = (-(target * logp).sum(1) * t["srch"]).sum()
        loss = loss + args.search_w * ce_sum / t["cnt_s"]
        v_sum = ((value - t["vt"]) ** 2).sum()
        ent_row = -(p * logp).sum(1)
        loss = loss + (args.vf * v_sum - (t["alpha"] * ent_row).sum()) / t["n_rows"]
        with torch.no_grad():
            st = torch.stack([((t["old"] - lp) * t["raw"]).sum(), pi_sum / t["cnt_raw"], ce_sum / t["cnt_s"],
                              v_sum / t["n_rows"], ent_row.sum() / t["n_rows"]]).float()
            st = torch.cat([st, st.new_zeros(train_a4.NK).index_add(0, t["kind"], ent_row.detach().float())])
        return loss, st

    def one_step(fn, groups, opt, cg):
        for p in params:
            if p.grad is None:
                p.grad = torch.zeros_like(p)
            else:
                p.grad.zero_()
        cards = model.cards()
        leaf = train_a4._leaves(cards)
        for c in leaf:
            if c.requires_grad:
                c.grad = torch.zeros_like(c)
        sts = 0
        for ob, t, W in groups:
            if cg:
                torch.compiler.cudagraph_mark_step_begin()
            loss, st = fn(model, leaf[0], leaf[1], ob, t, W)
            loss.backward()
            sts = sts + st
        train_a4._surrogate([(cards, leaf)], dev).backward()
        if opt is not None:
            opt.step()
        return sts

    def grads(fn, groups, cg):
        model.load_state_dict(state0)
        one_step(fn, groups, None, cg)
        return [p.grad.detach().cpu().double().clone() for p in params]

    def rel(x, y):
        top = max(float(g.abs().max()) for g in x)
        return max(float((p - q).abs().max()) / max(float(p.abs().max()), 1e-3 * top) for p, q in zip(x, y))

    # is loss_fn the trainer's own loss? one step through train_a4._run_parts
    rows, parts = first[0]
    cx = {"a": a, "args": args, "batch": batch, "adv": adv, "vt": ret.astype(np.float32), "raw_rows": raw,
          "srch": srch, "ref": None, "aux": None, "kind": kind, "alpha": np.full(train_a4.NK, args.ent, np.float32),
          "n_rows": len(rows), "cnt_raw": max(int(raw[rows].sum()), 1), "cnt_s": max(int(srch[rows].sum()), 1),
          "cnt_aux": 1}
    for p in params:
        p.grad = None
    train_a4._run_parts(model, model.cards(), parts, dev, cx, True)
    ref = [p.grad.detach().cpu().double().clone() for p in params]
    over = dict.fromkeys("TNO", 0)
    g0 = upload(first[0], False, over)
    eager = grads(loss_fn, g0, False)
    result = {"rows": batch.n, "shapes": {"T": tb, "W": OW, "N": ncap}, "steps": [len(first), len(unseen)],
              "grad_vs_trainer": rel(ref, eager), "grad_eager_twice": rel(eager, grads(loss_fn, g0, False)),
              "arms": {}}
    say("loss_fn vs trainer", result["grad_vs_trainer"], "eager twice", result["grad_eager_twice"])

    cfg = torch._dynamo.config
    cfg.recompile_limit = 256
    cfg.automatic_dynamic_shapes = False
    cfg.assume_static_by_default = True
    n_time = 2 if TOY else 8

    def graphs():
        return int(torch._dynamo.utils.counters["stats"]["unique_graphs"])

    def timed(fn, steps, pad, cg, opt, small):
        issue, wall = [], []
        for _ in range(3):
            for s in steps[:n_time]:
                groups = upload(s, pad, dict.fromkeys("TNO", 0), small)
                fsync()
                t0 = time.perf_counter()
                one_step(fn, groups, opt, cg)
                issue.append(time.perf_counter() - t0)
                fsync()
                wall.append(time.perf_counter() - t0)
        return round(1000 * statistics.median(issue), 2), round(1000 * statistics.median(wall), 2)

    for arm in os.environ.get("SCREEN_ARMS", "eager,eager_pad,compile,cg").split(","):
        row = result["arms"][arm] = {}
        try:
            torch._dynamo.reset()
            model.load_state_dict(state0)
            opt = torch.optim.Adam(params, lr=7.5e-5, eps=1e-5, fused=True)
            if opt_state is not None:
                learner_opts.load_opt_state(opt, copy.deepcopy(opt_state))
            pad, cg = arm != "eager", arm == "cg"
            fn = loss_fn
            if arm == "compile":
                fn = torch.compile(loss_fn)
            elif cg:
                fn = torch.compile(loss_fn, mode="reduce-overhead")
            over = dict.fromkeys("TNO", 0)
            g_before, t0 = graphs(), time.time()
            for s in first:
                one_step(fn, upload(s, pad, over), opt, cg)
            fsync()
            row["first_pass_s"], row["graphs_first"] = round(time.time() - t0, 1), graphs() - g_before
            row["full_issue_ms"], row["full_wall_ms"] = timed(fn, first, pad, cg, opt, False)
            over = dict.fromkeys("TNO", 0)
            g_before, t0 = graphs(), time.time()
            for s in unseen:
                one_step(fn, upload(s, pad, over), opt, cg)
            fsync()
            row["unseen_pass_s"], row["graphs_unseen"] = round(time.time() - t0, 1), graphs() - g_before
            row["outside_shapes"] = over
            say(arm, json.dumps(row))
            row["grad_vs_eager"] = rel(eager, grads(fn, upload(first[0], pad, dict.fromkeys("TNO", 0)), cg))
            # CPU time: 64-row groups (their own compile, then timed)
            model.load_state_dict(state0)
            for s in first[:n_time]:
                one_step(fn, upload(s, pad, dict.fromkeys("TNO", 0), True), opt, cg)
            row["small_issue_ms"], row["small_wall_ms"] = timed(fn, first, pad, cg, opt, True)
        except Exception as ex:   # noqa: BLE001 - the other arms are still worth having
            row["error"] = f"{type(ex).__name__}: {str(ex)[:1500]}"
        say(arm, json.dumps(row))
        (OUT / "result_c.json").write_text(json.dumps(result, indent=1))

    arms = result["arms"]
    if "small_issue_ms" in arms.get("cg", {}) and "small_issue_ms" in arms.get("eager", {}):
        c, e = arms["cg"], arms["eager"]
        tol = max(1e-3, 2 * result["grad_eager_twice"])
        result["marks"] = {"cpu_half": c["small_issue_ms"] <= 0.5 * e["small_issue_ms"],
                           "no_recompile": c["graphs_unseen"] == 0, "same_grads": c["grad_vs_eager"] <= tol,
                           "cpu_ratio": round(c["small_issue_ms"] / e["small_issue_ms"], 3)}
        say("marks", json.dumps(result["marks"]))
    (OUT / "result_c.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()

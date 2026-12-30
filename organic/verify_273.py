"""Exp 273: check that the learner speed-ups give the same update as the production learner.

  python organic/verify_273.py stage1 [--ckpt M.pt]        # fused Adam + SDPA + 8 chunks + per-chunk backward
  python organic/verify_273.py packed [--ckpt M.pt]        # the packed learner (model.py forward_packed)
  python organic/verify_273.py datadev [--ckpt M.pt]       # exp 206: rows padded on the device (--data-device)
  python organic/verify_273.py real --batch B.npz --check packed|stage1|datadev [--device mps] [--rows N] [--deck-pool POOL]

The synthetic modes need no Go library: the real Model class at the checkpoint's shape (M2 by default: d 64, 2 layers,
card_x, plctr), its real weights and optimizer state when the file is there, and random card tables and rows with the
production layout (token / option / summary columns as the Env writes them). `real` reads a batch saved by
bench_train.py collect (on the Mac).

Each check runs train_a4.update() twice from the same weights, optimizer state and seeds, production settings vs the
candidate, and compares the gradients the optimizer receives at the first minibatch, every minibatch's loss stats and
the weights after the update (verify_244.compare: max relative gradient error per tensor, weight difference against
the update's own size). Pass: gradients within 1e-5 relative on CPU (2e-3 on MPS: float32 reductions run in other
orders there), weights within 1% of the step.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402  (imports env first: heavy_guard + cores on the Mac)
import torch  # noqa: E402
import learner_opts  # noqa: E402
from model import Model, ModelConfig  # noqa: E402
from rollout import Batch  # noqa: E402
from verify_244 import Recorder, ns  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
M2 = ROOT / "organic/runs/234-mh3-adaptation/M2/final.pt"
M2_CFG = dict(d=64, layers=2, heads=4, ff=128, d_ins=32, card_ids=True, dropout=0.0, incoming_targets=False,
              own_deck=False, inputs=1, card_x=True, plctr=True)

# M2's vocabulary and input widths (from its weights); C = pool cards (MH3 union), A abilities, I program steps
VOCAB = dict(op=257, ref=64, vkind=64, ctrl=8, ab_kind=8, trig=256, static=512, repl=256, tgt_kind=64, whose=32,
             zone=8, stack_kind=4, decision=16, choice=128, step=16, action=32, mode=64, sub=1024, pred=64, owner=8,
             word=512)
DIMS = dict(ins_nf=20, ab_nf=128, card_nf=80, tok_nf=64, glo_nf=24, opt_nf=4, fx_nf=144)


def fake_spec(C=941, A=4, I=6, K=4, seed=0):
    """A spec and card tables of M2's widths (values random; the card encoder is not what these checks are about)."""
    r = np.random.default_rng(seed)
    S = I + 3  # filter slots: 3 ability-level + one per program step (model.py CardEncoder._fx)
    fx_f = r.normal(size=(C, A, S, DIMS["fx_nf"])).astype(np.float32)
    fx_f[..., 97] = (r.random((C, A, S)) < 0.3)
    tables = {
        "card_f": r.normal(size=(C, DIMS["card_nf"])).astype(np.float32),
        "ins_i": np.stack([r.integers(0, VOCAB["op"], (C, A, I)), r.integers(0, VOCAB["ref"], (C, A, I)),
                           r.integers(0, VOCAB["vkind"], (C, A, I)), r.integers(0, VOCAB["ctrl"], (C, A, I))], -1),
        "ins_f": r.normal(size=(C, A, I, DIMS["ins_nf"])).astype(np.float32),
        "ab_i": np.stack([r.integers(0, VOCAB["ab_kind"], (C, A)), r.integers(0, VOCAB["trig"], (C, A)),
                          r.integers(0, VOCAB["static"], (C, A)), r.integers(0, VOCAB["repl"], (C, A)),
                          r.integers(0, VOCAB["tgt_kind"], (C, A)), r.integers(0, VOCAB["ctrl"], (C, A)),
                          r.integers(0, VOCAB["tgt_kind"], (C, A)), r.integers(0, VOCAB["whose"], (C, A))], -1),
        "ab_f": r.normal(size=(C, A, DIMS["ab_nf"])).astype(np.float32),
        "fx_i": np.stack([r.integers(0, VOCAB["pred"], (C, A, S)), r.integers(0, VOCAB["sub"], (C, A, S)),
                          r.integers(0, VOCAB["sub"], (C, A, S)), r.integers(0, VOCAB["owner"], (C, A, S)),
                          r.integers(0, VOCAB["word"], (C, A, S)), r.integers(0, VOCAB["word"], (C, A, S)),
                          r.integers(0, VOCAB["sub"], (C, A, S)), r.integers(0, VOCAB["pred"], (C, A, S))], -1),
        "fx_f": fx_f,
        "card_xi": r.integers(0, VOCAB["sub"], (C, K)),
    }
    for k in ("ins_i", "ab_i", "fx_i", "card_xi"):
        tables[k] = tables[k].astype(np.int64)
    return {"vocab": VOCAB, "dims": DIMS, "config": {"plctr": True}}, tables


def toy_rows(n=4096, C=941, A=4, seed=1, max_tok=96, max_opt=40):
    """Rows in the collector's layout. Token lengths and option counts with long tails like the real batches (smoke
    255: tokens per row ~24 on average, padded attention ~2x the real; options ~3, a few rows with dozens)."""
    r = np.random.default_rng(seed)
    ntok = np.clip(r.lognormal(3.0, 0.5, n), 1, max_tok).astype(np.int16)
    nopt = np.clip(r.geometric(0.35, n), 1, max_opt).astype(np.int16)
    T, O = int(ntok.sum()), int(nopt.sum())
    row_t = np.repeat(np.arange(n), ntok)
    nt = ntok[row_t].astype(np.int64)
    tok_i = np.stack([r.integers(0, C + 1, T), r.integers(0, VOCAB["zone"], T), r.integers(0, 3, T),
                      r.integers(0, A + 1, T) * (r.random(T) < 0.4), (r.integers(0, nt + 1)) * (r.random(T) < 0.2),
                      r.integers(0, nt + 1) * (r.random(T) < 0.1), r.integers(0, VOCAB["stack_kind"], T),
                      r.integers(0, nt + 1) * (r.random(T) < 0.2)], -1).astype(np.int16)
    row_o = np.repeat(np.arange(n), nopt)
    no = ntok[row_o].astype(np.int64)
    opt_i = np.stack([r.integers(0, VOCAB["action"], O), r.integers(0, no + 1) * (r.random(O) < 0.7),
                      r.integers(0, no + 1) * (r.random(O) < 0.3), r.integers(0, A + 1, O) * (r.random(O) < 0.3),
                      r.integers(0, VOCAB["mode"], O)], -1).astype(np.int16)
    a = {"tok_f": r.normal(size=(T, DIMS["tok_nf"])).astype(np.float16), "tok_i": tok_i, "opt_i": opt_i,
         "opt_f": r.normal(size=(O, DIMS["opt_nf"])).astype(np.float16), "tgt": np.full(O, -1, np.float16),
         "glo_f": r.normal(size=(n, DIMS["glo_nf"])).astype(np.float32),
         "glo_i": np.stack([r.integers(1, 9, n), r.integers(0, VOCAB["choice"], n), r.integers(0, 16, n),
                            r.integers(0, C + 1, n), r.integers(0, A + 1, n), r.integers(0, 20, n)], -1).astype(np.int16),
         "game": (np.arange(n) // 40).astype(np.int64), "seat": (np.arange(n) % 2).astype(np.int8), "ntok": ntok,
         "nopt": nopt, "act": (r.integers(0, 1 << 30, n) % nopt).astype(np.int16),
         "logp": -r.random(n).astype(np.float32) * 1.5, "value": r.uniform(-1, 1, n).astype(np.float32),
         "rec": np.full(n, 2, np.int8), "rootq": np.zeros(n, np.float32)}
    srch = r.random(n) < 0.15  # search-target rows exercise the cross-entropy path
    a["rec"][srch] = 1
    off = np.concatenate([[0], np.cumsum(nopt.astype(np.int64))])
    for i in np.nonzero(srch)[0]:
        t = r.random(int(nopt[i]))
        a["tgt"][off[i]:off[i + 1]] = (t / t.sum()).astype(np.float16)
    res = {g: (int(r.integers(0, 2)), train_a4.END_NATURAL, 10) for g in np.unique(a["game"]).tolist()}
    return a, res


def model_and_opt(ckpt: str | None):
    spec, tables = fake_spec()
    ck = None
    if ckpt and Path(ckpt).exists():
        ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    cfg = dict(ck["cfg"]) if ck else dict(M2_CFG)
    torch.manual_seed(0)
    model = Model(spec, tables, ModelConfig(**cfg))
    if ck:
        model.load_state_dict(ck["state"])
    opt_state = (ck.get("extra") or {}).get("opt") if ck else None
    return model, opt_state, cfg


def compare(model0, a, b, w0, tol):
    """verify_244.compare with a floor on each tensor's scale: a gradient that is zero in exact arithmetic (score.2's
    bias: softmax ignores a shift shared by a row's options) is pure rounding in both runs, so its error is measured
    against 1e-3 of the largest gradient entry in the model instead of against itself."""
    (g1, w1, s1), (g2, w2, s2) = a, b
    names = [n for n, _ in model0.named_parameters()]
    gmax = max((float(x.abs().max()) for x in g1 if x is not None), default=1.0)
    errs = []
    for n, x, y in zip(names, g1, g2):
        if x is None and y is None:
            continue
        if (x is None) != (y is None):
            return {"ok": False, "why": f"gradient present in one run only: {n}"}
        scale = max(float(x.abs().max()), float(y.abs().max()), 1e-3 * gmax)
        errs.append((float((x - y).abs().max()) / scale, n))
    errs.sort(reverse=True)
    dw = max(float((x - y).abs().max()) for x, y in zip(w1, w2))
    step = max(float((x - z).abs().max()) for x, z in zip(w1, w0))
    stats = {k: (s1[k], s2[k]) for k in s1 if isinstance(s1[k], float)}
    stat_err = max((abs(x - y) / max(abs(x), abs(y), 1e-6) for x, y in stats.values()), default=0.0)
    worst = errs[0] if errs else (0.0, None)
    ok = worst[0] <= tol and dw <= 0.01 * max(step, 1e-12) and stat_err <= max(tol, 1e-5) * 10
    return {"ok": bool(ok), "grad_rel_err_max": worst[0], "grad_worst": worst[1],
            "grad_top5": [[n, round(e, 9)] for e, n in errs[:5]], "grads_compared": len(errs), "grad_abs_max": gmax,
            "weight_diff_max": dw, "weight_step_max": step, "stat_rel_err_max": stat_err,
            "stats": {k: [round(x, 7), round(y, 7)] for k, (x, y) in stats.items() if x or y}}


def run(model0, opt_state, batch, adv, ret, args, dev, fused=False, seed=0):
    model = copy.deepcopy(model0).to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=7.5e-5, eps=1e-5, **({"fused": True} if fused else {}))
    if opt_state is not None:
        learner_opts.load_opt_state(opt, copy.deepcopy(opt_state))
    if fused and opt.param_groups[0].get("fused") is not True:
        raise RuntimeError("fused Adam did not survive loading the optimizer state")
    params = list(model.parameters())
    rec = Recorder(opt, params)
    np.random.seed(seed)
    torch.manual_seed(seed)
    st = train_a4.update(model, None, None, opt, batch, adv, ret, None, args, dev)
    w = [p.detach().cpu().double() for p in params]
    st.pop("ent_kind_raw", None)
    return rec.first, w, st


def stage1(model0, opt_state, batch, adv, ret, dev, tol):
    """Production (32 chunks, joint backward, plain Adam, matrix attention, blocking copies) vs 250's t216_b8all
    switches (8 chunks, per-chunk backward, fused Adam, SDPA, non-blocking copies)."""
    w0 = [p.detach().cpu().double() for p in model0.parameters()]
    base = ns(minibatch=2048, len_chunks=32, vf=1.0)
    a = run(model0, opt_state, batch, adv, ret, base, dev)
    orig = (Model.encode, Model.attend_options, torch.Tensor.to)
    learner_opts.patch_sdpa()
    learner_opts.patch_nb_copies()   # a no-op on CPU; on MPS it checks the non-blocking copies give the same update
    try:
        b = run(model0, opt_state, batch, adv, ret, ns(minibatch=2048, len_chunks=8, vf=1.0, chunk_backward=True),
                dev, fused=True)
    finally:
        Model.encode, Model.attend_options, torch.Tensor.to = orig
    return compare(model0, a, b, w0, tol)


def packed(model0, opt_state, batch, adv, ret, dev, tol, buckets=8):
    """Stage 2: one minibatch's forward, padded (Batch.tensors) vs packed (Batch.packed), then one update of
    stage 1's chunking (8 padded chunks, per-chunk backward) vs one packed chunk with `buckets` attention buckets."""
    m = copy.deepcopy(model0).to(dev)
    m.train()
    rows = np.random.default_rng(5).permutation(batch.n)[:2048]
    rows = rows[np.argsort(batch.a["ntok"][rows], kind="stable")]
    with torch.no_grad():
        cards = m.cards()
        l1, v1 = m(batch.tensors(rows, dev), cards=cards)
        l2, v2 = m(batch.packed(rows, dev, buckets), cards=cards)
    l1, l2, v1, v2 = l1.cpu().double(), l2.cpu().double(), v1.cpu().double(), v2.cpu().double()
    fin = torch.isfinite(l1)
    fwd = {"logits_same_mask": bool((fin == torch.isfinite(l2)).all()),
           "logit_max_abs": float((l1[fin] - l2[fin]).abs().max()), "logit_scale": float(l1[fin].abs().max()),
           "value_max_abs": float((v1 - v2).abs().max())}
    fwd["ok"] = fwd["logits_same_mask"] and fwd["logit_max_abs"] <= tol * max(fwd["logit_scale"], 1.0) * 10 \
        and fwd["value_max_abs"] <= tol * 10
    del m
    w0 = [p.detach().cpu().double() for p in model0.parameters()]
    a = run(model0, opt_state, batch, adv, ret, ns(minibatch=2048, len_chunks=8, vf=1.0, chunk_backward=True), dev)
    b = run(model0, opt_state, batch, adv, ret, ns(minibatch=2048, len_chunks=1, vf=1.0, packed=buckets), dev)
    # the float-order floor: the same padded learner in one chunk instead of 8. A layer norm's bias gradient sums
    # over every token of the minibatch, and summing ~100k float32 terms in one pass instead of 8 moves it by ~1.4e-5
    # relative (cloud check, 21 Dec: padded 8 vs 1 chunks 1.41e-5, padded 1 chunk vs packed 1.56e-5, packed with
    # 8 vs 2 buckets 3.5e-7), so the packed learner must stay within twice that floor.
    c = run(model0, opt_state, batch, adv, ret, ns(minibatch=2048, len_chunks=1, vf=1.0), dev)
    floor = compare(model0, a, c, w0, tol)
    res = compare(model0, a, b, w0, max(tol, 2 * floor["grad_rel_err_max"]))
    res["floor_1_chunk"] = {k: floor[k] for k in ("grad_rel_err_max", "grad_worst", "weight_diff_max")}
    res["tol_used"] = max(tol, 2 * floor["grad_rel_err_max"])
    res["forward"] = fwd
    res["ok"] = bool(res["ok"] and fwd["ok"])
    return res


def datadev(model0, opt_state, batch, adv, ret, dev, tol, minibatch=2048):
    """Exp 206: stage 1's learner with rows padded on the host vs on the device (rollout.DeviceRows): the model's
    inputs must be equal bit for bit and one update the same. ref: how far apart two identical host-side runs land
    (0 on a CPU; CUDA's scatter-adds are not repeatable), so the tolerance is judged against the device's own noise."""
    a = batch.a
    dd = train_a4.DeviceRows(batch, dev, act=a["act"].astype(np.int64))
    r = np.random.default_rng(5)
    bad = []
    for n in (1, 7, 256, 1024):
        part = r.permutation(batch.n)[:n]
        idx = dd.rows(part)
        h, d = batch.tensors(part, dev), dd.ob(part, idx)
        bad += [f"{n}:{k}" for k in h.keys() | d.keys()
                if k not in h or k not in d or h[k].dtype != d[k].dtype or not torch.equal(h[k], d[k])]
        if not np.array_equal(dd.row("act", idx).cpu().numpy(), a["act"][part]):
            bad.append(f"{n}:act")
    w0 = [p.detach().cpu().double() for p in model0.parameters()]
    kw = dict(minibatch=minibatch, len_chunks=8, vf=1.0, chunk_backward=True)
    h1, h2 = (run(model0, opt_state, batch, adv, ret, ns(**kw), dev, fused=True) for _ in range(2))
    d = run(model0, opt_state, batch, adv, ret, ns(**kw, data_device=True), dev, fused=True)
    ref = compare(model0, h1, h2, w0, tol)
    res = compare(model0, h1, d, w0, max(tol, 2 * ref["grad_rel_err_max"]))
    res["ref_same_run_twice"] = {k: ref[k] for k in ("grad_rel_err_max", "weight_diff_max")}
    res["inputs_differ"] = bad
    res["ok"] = bool(res["ok"] and not bad)
    return res


def real_inputs(path: str, ckpt: str, deck_pool: str, rows: int):
    """A batch saved by bench_train.py collect (on the Mac: needs the Go library for the card tables), cut to whole
    games totalling >= rows rows, with the checkpoint's model and optimizer state."""
    import bench_train
    from env import Env
    z = np.load(path)
    a = {k: z[k] for k in z.files if k != "_res"}
    res = {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in z["_res"]}
    probe = Env(bench_train.decks(Path(deck_pool))[:2], batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    model = Model(spec, tables, ModelConfig(**ck["cfg"]))
    model.load_state_dict(ck["state"])
    batch = Batch(a)
    if rows and rows < batch.n:
        g = a["game"].astype(np.int64)
        ug, cnt = np.unique(g, return_counts=True)
        keep = ug[:int(np.searchsorted(np.cumsum(cnt), rows)) + 1]
        batch = batch.select(np.isin(g, keep))
    b = batch.a
    nt = b["ntok"].astype(np.int64)
    row = np.repeat(np.arange(batch.n), nt)
    ptr = b["tok_i"][:, [4, 5, 7]].astype(np.int64)
    opt_row = np.repeat(np.arange(batch.n), b["nopt"].astype(np.int64))
    ops = b["opt_i"][:, [1, 2]].astype(np.int64)
    outside = {"tok_ptr": int((ptr > nt[row][:, None]).sum()), "opt_ptr": int((ops > nt[opt_row][:, None]).sum())}
    return model, (ck.get("extra") or {}).get("opt"), ck["cfg"], batch, res, outside


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["stage1", "packed", "datadev", "real"])
    ap.add_argument("--batch", help="real: a batch saved by bench_train.py collect")
    ap.add_argument("--deck-pool", default="draft-zero/data/gorge-mh3/pool.tsv", help="real: for the card tables")
    ap.add_argument("--check", choices=["stage1", "packed", "datadev"], default="packed", help="real: which check")
    ap.add_argument("--ckpt", default=str(M2))
    ap.add_argument("--rows", type=int, default=4096)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--minibatch", type=int, default=2048, help="datadev: rows per step")
    ap.add_argument("--buckets", type=int, default=8, help="packed: attention length buckets")
    args = ap.parse_args()
    if args.mode == "real":
        model, opt_state, cfg, batch, res, outside = real_inputs(args.batch, args.ckpt, args.deck_pool, args.rows)
        a = batch.a
        args.mode = args.check
    else:
        model, opt_state, cfg = model_and_opt(args.ckpt)
        a, res = toy_rows(args.rows)
        batch = Batch(a)
        outside = None
    adv, ret = train_a4.gae(a, res, 0.95)
    tol = 1e-5 if args.device == "cpu" else 2e-3
    out = {"cfg": cfg, "weights": "checkpoint" if Path(args.ckpt).exists() else "random", "rows": batch.n,
           "torch": torch.__version__, "device": args.device, "batch": args.batch,
           "pointers_outside_row": outside}   # real data: the packed path reads none for these (the padded, a pad row)
    if args.mode == "stage1":
        out["stage1"] = stage1(model, opt_state, batch, adv, ret, args.device, tol)
        ok = out["stage1"]["ok"]
    elif args.mode == "datadev":
        out["datadev"] = datadev(model, opt_state, batch, adv, ret, args.device, tol, args.minibatch)
        ok = out["datadev"]["ok"]
    else:
        out["packed"] = packed(model, opt_state, batch, adv, ret, args.device, tol, args.buckets)
        ok = out["packed"]["ok"]
    out["pass"] = bool(ok)
    print(json.dumps(out, indent=1, default=str))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

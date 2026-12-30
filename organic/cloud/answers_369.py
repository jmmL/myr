#!/usr/bin/env python3
"""Exp 369, for exp 368: how fast the L4 answers self-play's positions, by batch size, in 32 and 16 bits, plain and compiled.

  python organic/cloud/answers_369.py INPUTS OUT.jsonl [--device cuda] [--seconds 3] [--budget 170]

The route is the engine's: arrays padded to the longest list, model.to_tensors() to cut a batch to its own longest and send it to the
card, Model.forward without gradients, move odds and values back in ordinary memory. Clock: from numpy arrays to numpy arrays. A line is
written as soon as a case is done, and none starts after --budget seconds. The compiled cases are last: a new shape may compile for long.
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np

SIZES = (64, 128, 256, 512, 1024)


class Positions:
    """Recorded moves as the engine hands them over: float32 / int32, every row padded to the longest."""

    def __init__(self, batch, n, seed=368):
        a = batch.a
        rows = np.random.default_rng(seed).permutation(batch.n)[:n]
        ob = batch.tensors_host(rows)
        self.n = len(rows)
        self.ob = {k: ob[k] for k in ("tok_f", "tok_i", "glo_f", "glo_i", "opt_i", "opt_f")}
        self.ob["ntok"], self.ob["nopt"] = a["ntok"][rows].astype(np.int32), a["nopt"][rows].astype(np.int32)


def answer(torch, model, pos, idx, dev, amp=None):
    import model as m
    with torch.inference_mode():
        ob = m.to_tensors(pos.ob, idx, dev)
        if amp is None:
            logits, value = model(ob)
        else:
            with torch.autocast(device_type=dev.split(":")[0], dtype=amp):
                logits, value = model(ob)
        return logits.float().cpu().numpy(), value.float().cpu().numpy()


def run(torch, model, pos, dev, size, seconds=None, stop=None, amp=None, seed=0, fn=None):
    """Batches of size() random positions for `seconds`, or until stop()."""
    model.set_cache()
    rng, ms, rows = np.random.default_rng(seed), [], 0
    for _ in range(3):   # not timed
        answer(torch, fn or model, pos, rng.integers(0, pos.n, size()), dev, amp)
    t0 = time.perf_counter()
    while (time.perf_counter() - t0 < seconds) if stop is None else not stop():
        idx = rng.integers(0, pos.n, size())
        t = time.perf_counter()
        answer(torch, fn or model, pos, idx, dev, amp)
        ms.append(1000 * (time.perf_counter() - t))
        rows += len(idx)
    s = time.perf_counter() - t0
    q = np.percentile(ms, [50, 90, 100]) if ms else [0, 0, 0]
    return {"rows_per_s": round(rows / s), "ms_median": round(float(q[0]), 2), "ms_p90": round(float(q[1]), 2), "ms_max": round(float(q[2]), 1),
            "batches": len(ms), "s": round(s, 2)}


def accuracy(torch, model, pos, dev, amp):
    """16-bit answers against the 32-bit ones, on every position with a choice."""
    model.set_cache()
    worst = kl = top = n = v = 0.0
    for i in range(0, pos.n, 512):
        idx = np.arange(i, min(i + 512, pos.n))
        idx = idx[pos.ob["nopt"][idx] > 1]
        (l0, v0), (l1, v1) = (answer(torch, model, pos, idx, dev, x) for x in (None, amp))
        ok = np.isfinite(l0)
        def odds(x):
            x = np.where(ok, x, -np.inf).astype(np.float64)
            x = x - x.max(1, keepdims=True)
            return x - np.log(np.exp(x).sum(1, keepdims=True))
        a, b = odds(l0), odds(l1)
        worst = max(worst, float(np.abs(np.exp(a) - np.exp(b)).max()))
        with np.errstate(invalid="ignore"):
            kl += float(np.where(ok, np.exp(a) * (a - b), 0).sum())
        top += int((a.argmax(1) != b.argmax(1)).sum())
        v = max(v, float(np.abs(v0 - v1).max()))
        n += len(idx)
    return {"positions": int(n), "odds_diff_max": worst, "other_top_move": top / n, "kl_mean": kl / n, "value_diff_max": v}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs")
    ap.add_argument("out")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--budget", type=float, default=170.0)
    a = ap.parse_args()
    begun, inp = time.time(), Path(a.inputs)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import env  # noqa: F401
    import torch
    from model import Model, ModelConfig
    from rollout import Batch
    torch.set_num_threads(2)
    dev = a.device
    kept = pickle.loads((inp / "spec.pkl").read_bytes())
    z = np.load(inp / "held.npz")
    pos = Positions(Batch({k: z[k] for k in z.files if k not in ("_adv", "_ret")}), 8192)
    ck = torch.load(inp / "start.pt", map_location="cpu", weights_only=False)
    model = Model(kept["spec"], kept["tables"], ModelConfig(**ck["cfg"])).to(dev).eval()
    model.load_state_dict(ck["state"])
    half = torch.bfloat16
    rng = np.random.default_rng(1)

    def drawn():
        return int(rng.integers(32, 513))

    def compiled():
        fn = torch.compile(model, dynamic=True)
        c = torch._dynamo.utils.counters["stats"]
        fn.graphs = lambda: int(c["unique_graphs"])
        return fn
    seen = {}

    def case(name, size, **kw):
        if time.time() - begun > a.budget:
            return
        t = time.time()
        try:
            if "fn" in kw:
                fn = seen.setdefault("fn", None) or compiled()
                seen["fn"], g = fn, fn.graphs()
                r = run(torch, model, pos, dev, size, a.seconds, **{**kw, "fn": fn})
                r["graphs_compiled"] = fn.graphs() - g
            else:
                r = run(torch, model, pos, dev, size, a.seconds, **kw)
            r["with_warmup_s"] = round(time.time() - t, 1)
        except Exception as ex:   # noqa: BLE001
            r = {"error": repr(ex)[-300:]}
        with open(a.out, "a") as f:
            f.write(json.dumps({"case": name, **r}) + "\n")
        print(name, r, flush=True)

    for n in SIZES:
        case(f"plain 32-bit {n}", lambda n=n: n)
    case("plain 32-bit 32-512 drawn", drawn)
    for n in SIZES:
        case(f"plain 16-bit {n}", lambda n=n: n, amp=half)
    try:
        r = accuracy(torch, model, pos, dev, half)
    except Exception as ex:   # noqa: BLE001
        r = {"error": repr(ex)[-300:]}
    with open(a.out, "a") as f:
        f.write(json.dumps({"case": "16-bit accuracy", **r}) + "\n")
    for n in SIZES:
        case(f"compiled 32-bit {n}", lambda n=n: n, fn=True)
    case("compiled 32-bit 32-512 drawn", drawn, fn=True)
    case("compiled 16-bit 256", lambda: 256, amp=half, fn=True)


if __name__ == "__main__":
    main()

"""Exp 145: can the Neural Engine and/or GPU (through Core ML) answer a5's network as an extra worker while every CPU
core is busy with play-out search? Scaffolding, smoke and the pilot's load worker. Run in organic/.venv-coreml.

  export  a5 to Core ML at fixed shapes (tokens T x batch B), fp16, and check parity on the 2,048 dumped positions
          (organic/coreml_export.py dump --ckpt ... wrote them) on the Neural Engine, GPU and CPU:
            organic/.venv-coreml/bin/python organic/coreml_cop.py export --tokens 32 64 --batch 32 128
  heat    exp 157: like load, at the real token mix (32/64), scoring fresh held-out position shards for parity as a
          dumper writes them (useful work for the heat check)
  load    keep one compute unit busy for S seconds with real positions; every R seconds print one JSON line:
          positions per second, and the CPU seconds this process used per wall second (its cost to the CPU, which
          a Go/cgo bridge would pay too, roughly):
            organic/.venv-coreml/bin/python organic/coreml_cop.py load --units ane --tokens 32 --batch 128 --seconds 480

Reuses coreml_export.Dense (073's fixed-shape forward pass with the float16-safe integer clamps).
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coreml_export as cx  # noqa: E402
from model import Model, ModelConfig  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "organic/runs/145-coreml-coprocessor"
A5 = ROOT / "organic/runs/080-a5/L/final.pt"


def load_inputs(out: Path, T: int):
    z = dict(np.load(out / "positions.npz"))
    keep = np.nonzero(z["ntok"] <= T)[0]
    return {k: v[keep] for k, v in z.items()}, len(z["ntok"])


def export(out: Path, ckpt: Path, tokens, batches, name="a5", dest: Path | None = None):
    dest = dest or out
    dest.mkdir(parents=True, exist_ok=True)
    import coremltools as ct
    spec = json.loads((out / "spec.json").read_text())
    tables = dict(np.load(out / "tables.npz"))
    ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    m = Model(spec, tables, ModelConfig(**ck["cfg"]))
    m.load_state_dict(ck["state"])
    m.eval()
    units = {"cpu": ct.ComputeUnit.CPU_ONLY, "gpu": ct.ComputeUnit.CPU_AND_GPU, "ane": ct.ComputeUnit.CPU_AND_NE}
    res = []
    for T in tokens:
        cx.T = T
        z, total = load_inputs(out, T)
        N = len(z["ntok"])
        for B in batches:
            x = cx.dense_inputs(z, np.arange(B), B)
            ex = tuple(torch.from_numpy(x[k]) for k in cx.NAMES)
            path = dest / f"{name}_t{T}_b{B}.mlpackage"
            if not path.exists():
                with torch.no_grad():
                    traced = torch.jit.trace(cx.Dense(m, B).eval(), ex)
                ml = ct.convert(traced, inputs=[ct.TensorType(name=k, shape=x[k].shape, dtype=x[k].dtype) for k in cx.NAMES],
                                outputs=[ct.TensorType(name="logits"), ct.TensorType(name="value")],
                                convert_to="mlprogram", minimum_deployment_target=ct.target.macOS15,
                                compute_precision=ct.precision.FLOAT16)
                ml.save(str(path))
            for uname, cu in units.items():
                ml = ct.models.MLModel(str(path), compute_units=cu)
                L, V = [], []
                for s in range(0, N, B):
                    rows = np.arange(s, min(s + B, N))
                    o = ml.predict(cx.dense_inputs(z, rows, B))
                    L.append(o["logits"][:len(rows)])
                    V.append(o["value"][:len(rows)])
                p = cx.parity(np.concatenate(L), np.concatenate(V), z, np.arange(N), f"{name}-t{T}-b{B}-{uname}-fp16")
                p["share_of_positions_that_fit"] = N / total
                res.append(p)
                print(json.dumps(p), flush=True)
    (dest / "parity.json").write_text(json.dumps(res, indent=1))


def load(out: Path, units: str, T: int, B: int, seconds: float, report: float):
    import coremltools as ct
    cu = {"cpu": ct.ComputeUnit.CPU_ONLY, "gpu": ct.ComputeUnit.CPU_AND_GPU, "ane": ct.ComputeUnit.CPU_AND_NE}[units]
    cx.T = T
    z, _ = load_inputs(out, T)
    N = len(z["ntok"])
    rng = np.random.default_rng(145)
    feeds = [cx.dense_inputs(z, rng.choice(N, B, replace=False), B) for _ in range(16)]  # real positions, varied
    ml = ct.models.MLModel(str(out / f"a5_t{T}_b{B}.mlpackage"), compute_units=cu)
    ml.predict(feeds[0])  # compile and warm
    t_end = time.time() + seconds
    i, n0, t0 = 0, 0, time.time()
    r0 = resource.getrusage(resource.RUSAGE_SELF)
    c0 = r0.ru_utime + r0.ru_stime
    while time.time() < t_end:
        ml.predict(feeds[i % len(feeds)])
        i += 1
        now = time.time()
        if now - t0 >= report:
            r = resource.getrusage(resource.RUSAGE_SELF)
            c = r.ru_utime + r.ru_stime
            print(json.dumps({"t": round(now, 1), "units": units, "T": T, "B": B,
                              "pos_per_s": round((i - n0) * B / (now - t0), 1),
                              "ms_per_call": round((now - t0) / max(i - n0, 1) * 1e3, 3),
                              "cpu_s_per_s": round((c - c0) / (now - t0), 3),
                              "maxrss_mb": round(r.ru_maxrss / 2**20, 1)}), flush=True)
            n0, t0, c0 = i, now, c


def heat(out: Path, units: str, seconds: float, report: float, shards: Path):
    """Exp 157: keep one unit busy for `seconds` with the real token mix (about 1 call in 6 on the 64-token export,
    as 17% of a5's positions need it; batch 128), and do useful work with it: whenever a new shard of fresh
    held-out positions appears in `shards` (<dir>/READY written by the dumper), score all of it (32-token export
    for positions that fit, 64 for the rest) and append its parity against PyTorch to <shards>/parity.jsonl;
    then delete the shard's positions (its parity and dump.json stay)."""
    import coremltools as ct
    cu = {"cpu": ct.ComputeUnit.CPU_ONLY, "gpu": ct.ComputeUnit.CPU_AND_GPU, "ane": ct.ComputeUnit.CPU_AND_NE}[units]
    B = 128
    ml = {T: ct.models.MLModel(str(out / f"a5_t{T}_b{B}.mlpackage"), compute_units=cu) for T in (32, 64)}

    def feed(z, rows, T):
        cx.T = T
        return cx.dense_inputs(z, rows, B)

    z0 = dict(np.load(out / "positions.npz"))
    rng = np.random.default_rng(157)
    feeds = {}
    for T in (32, 64):
        idx = np.nonzero(z0["ntok"] <= T)[0] if T == 32 else np.nonzero((z0["ntok"] > 32) & (z0["ntok"] <= 64))[0]
        feeds[T] = [feed(z0, rng.choice(idx, B, replace=len(idx) < B), T) for _ in range(8)]
        ml[T].predict(feeds[T][0])  # compile and warm

    def score_shard(d: Path):
        z = dict(np.load(d / "positions.npz"))
        res = {"shard": d.name}
        L = np.full((len(z["ntok"]), cx.O), -1e4, np.float32)
        V = np.zeros(len(z["ntok"]), np.float32)
        keep = np.nonzero(z["ntok"] <= 64)[0]
        for T in (32, 64):
            rows = keep[(z["ntok"][keep] <= 32)] if T == 32 else keep[(z["ntok"][keep] > 32)]
            for s in range(0, len(rows), B):
                r = rows[s:s + B]
                o = ml[T].predict(feed(z, r, T))
                L[r], V[r] = o["logits"][:len(r)], o["value"][:len(r)]
        p = cx.parity(L[keep], V[keep], z, keep, f"a5-ane-mix-{d.name}")
        p["positions"], p["skipped_over_64_tokens"] = int(len(keep)), int(len(z["ntok"]) - len(keep))
        p["same_top"] = int(round(p["top_same"] * p["positions_with_choice"]))
        dv = np.abs(V[keep] - z["value"][keep])
        p["value_diff_p99"] = float(np.quantile(dv, 0.99))
        (d / "positions.npz").unlink()  # 120 MB a shard; the parity line and dump.json stay
        res.update(p)
        with open(shards / "parity.jsonl", "a") as f:
            f.write(json.dumps(res) + "\n")
        (d / "SCORED").touch()
        return len(keep)

    t_end = time.time() + seconds
    i, n_pos, n0, t0 = 0, 0, 0, time.time()
    useful, scored = 0, 0
    r0 = resource.getrusage(resource.RUSAGE_SELF)
    c0 = r0.ru_utime + r0.ru_stime
    while time.time() < t_end:
        T = 64 if i % 6 == 5 else 32
        ml[T].predict(feeds[T][i % 8])
        i += 1
        n_pos += B
        now = time.time()
        if now - t0 >= report:
            for d in sorted(shards.glob("*/READY")) if shards.exists() else []:
                if not (d.parent / "SCORED").exists():
                    k = score_shard(d.parent)
                    useful += k
                    n_pos += k
                    scored += 1
            now = time.time()
            r = resource.getrusage(resource.RUSAGE_SELF)
            c = r.ru_utime + r.ru_stime
            print(json.dumps({"t": round(now, 1), "units": units, "T": "mix", "B": B,
                              "pos_per_s": round((n_pos - n0) / (now - t0), 1),
                              "ms_per_call": round((now - t0) / max(n_pos - n0, 1) * B * 1e3, 3),
                              "cpu_s_per_s": round((c - c0) / (now - t0), 3),
                              "maxrss_mb": round(r.ru_maxrss / 2**20, 1),
                              "useful_positions": useful, "shards_scored": scored}), flush=True)
            n0, t0, c0 = n_pos, now, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "load", "heat"])
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--ckpt", default=str(A5))
    ap.add_argument("--tokens", type=int, nargs="+", default=[32, 64])
    ap.add_argument("--batch", type=int, nargs="+", default=[32, 128])
    ap.add_argument("--units", choices=["ane", "gpu", "cpu"], default="ane")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--report", type=float, default=10)
    ap.add_argument("--threads", type=int, default=1, help="torch threads (export only)")
    ap.add_argument("--name", default="a5", help="export: file name prefix (exp 159)")
    ap.add_argument("--dest", default="", help="export: write the .mlpackage files and parity.json here (default --out)")
    ap.add_argument("--shards", default="", help="heat: directory the dumper fills with fresh position shards")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    if a.cmd == "export":
        export(Path(a.out), Path(a.ckpt), a.tokens, a.batch, a.name, Path(a.dest) if a.dest else None)
    elif a.cmd == "heat":
        heat(Path(a.out), a.units, a.seconds, a.report, Path(a.shards))
    else:
        load(Path(a.out), a.units, a.tokens[0], a.batch[0], a.seconds, a.report)


if __name__ == "__main__":
    main()

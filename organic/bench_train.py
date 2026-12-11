"""Exp 076 / 085: why plain training uses about one core, and how fast a GPU (Mac MPS or Colab/cloud CUDA) runs it.

  python organic/bench_train.py collect OUT.npz [--games 1000] [--go PATH] [--deck-pool PATH]
  python organic/bench_train.py time OUT.npz --device auto|cuda|mps|cpu [--ckpt PATH] [--threads N]
                                              [--minibatch 2048] [--len-chunks 8] [--prefetch 0|1]
                                              [--amp none|bf16|fp16] [--epochs 2]

`time` runs train_a4.update() on the captured batch (a fresh copy of a4 each run) and splits its wall time into
batch preparation (numpy padding + copy to the device), the card encoder, forward, backward and the optimizer step.
Speed only: the losses printed are a check that the variants compute the same thing, never a selection metric.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402
from env import Env, OPP_SELF  # noqa: E402
from model import Model, ModelConfig  # noqa: E402
from rollout import Batch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
A4 = Path(os.environ.get("A4_PT", str(ROOT / "organic/runs/074-a4/A/final.pt")))
A4_GO = Path(os.environ.get("A4_GO", str(ROOT / "organic/runs/074-a4/A/final.orgw")))


def decks(pool_path: Path | None = None):
    pool = pool_path or train_a4.POOL_TSV
    prow = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    return [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"]


def resolve_device(dev: str) -> str:
    if dev != "auto":
        return dev
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def collect(out, games, slots, go_threads, go_path: Path, pool_path: Path):
    d = decks(pool_path)
    env = Env(d, batch=slots, seed=5, opp=OPP_SELF,
              extra={"search": True, "record": True, "go_net": [str(go_path), str(go_path)], "go_threads": go_threads,
                     "split_seats": False})
    env.bind_search(); env.bind_record(); env.bind_record_act()
    c = train_a4.Collector("self", env, 0, games, False)
    t0 = time.time()
    c.start()
    while c.finished() < games:
        if c.error:
            raise c.error
        time.sleep(0.05)
    wall = time.time() - t0
    b, res = c.take()
    c.halt = True
    keys = sorted(res)
    np.savez(out, **b.a, _res=np.array([[k, *res[k]] for k in keys], np.int64))
    print(json.dumps({"games": len(res), "rows": b.n, "wall_s": round(wall, 1), "slots": slots,
                      "go_threads": go_threads, "games_per_s": round(len(res) / wall, 1)}), flush=True)


class Timer:
    def __init__(self, dev):
        self.dev, self.t = str(dev), {}

    def sync(self):
        if self.dev.startswith("cuda"):
            torch.cuda.synchronize()
        elif self.dev.startswith("mps"):
            torch.mps.synchronize()

    def wrap(self, obj, name, key):
        if isinstance(getattr(obj, name), torch.nn.Module):  # time a submodule through its forward
            obj, name = getattr(obj, name), "forward"
        f = getattr(obj, name)

        def g(*a, **k):
            self.sync()
            t = time.perf_counter()
            r = f(*a, **k)
            self.sync()
            self.t[key] = self.t.get(key, 0.0) + time.perf_counter() - t
            return r
        setattr(obj, name, g)


def time_update(path, args):
    z = np.load(path)
    a = {k: z[k] for k in z.files if k != "_res"}
    res = {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in z["_res"]}
    torch.set_num_threads(args.threads)
    dev = resolve_device(args.device)
    probe = Env(decks(Path(args.deck_pool))[:2], batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    ck = torch.load(args.ckpt, map_location=dev, weights_only=False)
    model = Model(spec, tables, ModelConfig(**ck["cfg"])).to(dev)
    model.load_state_dict(ck["state"])
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, eps=1e-5)
    opt.load_state_dict(ck["extra"]["opt"])
    for g in opt.param_groups:
        g["lr"] = 3e-4
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    amp_map = {"bf16": "bfloat16", "fp16": "float16"}
    amp = amp_map.get(args.amp, args.amp)
    ns = argparse.Namespace(adv_norm=1, value_blend=0.0, epochs=args.epochs, minibatch=args.minibatch,
                            len_chunks=args.len_chunks, clip=0.2, search_w=1.0, vf=0.5, ent=0.01, ref_beta=0.0,
                            aux=0.0, grad_clip=1.0, target_kl=1e9, prefetch=args.prefetch, amp=amp,
                            cpu_share=args.cpu_share)
    twin = train_a4.CpuTwin(model, args.cpu_threads) if args.cpu_share > 0 else None
    tm = Timer(dev)
    if args.breakdown:  # adds a device sync around each part; run with --breakdown 0 for the true wall time
        tm.wrap(batch, "tensors", "prep")
        tm.wrap(model, "cards", "cards")
        tm.wrap(opt, "step", "step")
    np.random.seed(0); torch.manual_seed(0)
    if dev.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    tm.sync()
    t0, c0 = time.perf_counter(), train_a4.cpu_seconds()
    st = train_a4.update(model, None, None, opt, batch, adv, ret, None, ns, dev, twin)
    tm.sync()
    wall, cpu = time.perf_counter() - t0, train_a4.cpu_seconds() - c0
    out = {"device": dev, "threads": args.threads, "minibatch": args.minibatch, "len_chunks": args.len_chunks,
           "prefetch": args.prefetch, "amp": args.amp, "breakdown": args.breakdown, "cpu_share": args.cpu_share,
           "cpu_threads": args.cpu_threads, "rows": batch.n, "epochs": st["epochs_done"],
           "wall_s": round(wall, 2), "cpu_s": round(cpu, 2), "rows_per_s": round(batch.n * st["epochs_done"] / wall),
           **{k: round(v, 2) for k, v in tm.t.items()},
           "check": {k: round(st[k], 4) for k in ("pi_loss", "v_loss", "entropy", "kl")}}
    if dev.startswith("cuda"):
        out["gpu"] = torch.cuda.get_device_name(0)
        out["gpu_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
    print(json.dumps(out), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["collect", "time"])
    ap.add_argument("path")
    ap.add_argument("--ckpt", default=str(A4))
    ap.add_argument("--go", default=str(A4_GO))
    ap.add_argument("--deck-pool", default=str(train_a4.POOL_TSV))
    ap.add_argument("--games", type=int, default=1000)
    ap.add_argument("--slots", type=int, default=256)
    ap.add_argument("--go-threads", type=int, default=1)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--minibatch", type=int, default=2048)
    ap.add_argument("--len-chunks", type=int, default=8)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--prefetch", type=int, default=0)
    ap.add_argument("--amp", default="none")
    ap.add_argument("--breakdown", type=int, default=1)
    ap.add_argument("--cpu-share", type=float, default=0.0)
    ap.add_argument("--cpu-threads", type=int, default=4)
    args = ap.parse_args()
    if args.mode == "collect":
        collect(args.path, args.games, args.slots, args.go_threads, Path(args.go), Path(args.deck_pool))
    else:
        time_update(args.path, args)


if __name__ == "__main__":
    main()

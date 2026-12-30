"""Exp 076 / 085: why plain training uses about one core, and how fast a GPU (Mac MPS or Colab/cloud CUDA) runs it.

  python organic/bench_train.py collect OUT.npz [--games 1000] [--go PATH] [--deck-pool PATH]
  python organic/bench_train.py time OUT.npz --device auto|cuda|mps|cpu [--ckpt PATH] [--threads N]
                                              [--minibatch 2048] [--len-chunks 8] [--prefetch 0|1]
                                              [--amp none|bf16|fp16] [--epochs 2]

`time` runs train_a4.update() on the captured batch (a fresh copy of a4 each run) and splits its wall time into
batch preparation (numpy padding + copy to the device), the card encoder, forward, backward and the optimizer step.
Speed only: the losses printed are a check that the variants compute the same thing, never a selection metric.

Exp 250 what-ifs (bench only, all off by default; train_a4.py itself is unchanged):
  --fused-adam      torch.optim.Adam(fused=True) (supported on MPS since 2.x; train_a4 uses the per-parameter loop)
  --nb-copies       every CPU -> GPU tensor copy is non_blocking (a blocking copy to MPS waits for the whole GPU queue)
  --sdpa            the trunk's and option layers' attention through F.scaled_dot_product_attention instead of
                    written-out matrix products (same function; torch 2.16 has native Metal attention kernels)
  --chunk-backward  each length chunk's backward runs as soon as its loss is built (the card encoder's output is a
                    detached leaf; its gradient goes back through the encoder in the minibatch's one final pass), so
                    the GPU holds one chunk's graph at a time instead of all of them. Same gradients up to float order.
                    Runs train_a4's own --chunk-backward (exp 244) since 21 Dec, not a copy of it
  --mem-trace MS    poll MPS/CUDA memory and the process footprint every MS ms: peaks in the output
Exp 260 (train_a4's switches, same update):
  --prep-ahead      the next minibatch's host arrays are built in a worker thread while the device runs this one
  --sync-depth D    loss stats read once per epoch, the host at most D minibatches ahead of the device (with D > 0 the
                    minibatch boundaries below no longer follow a sync: compare arms on whole-pass rows_per_s)
Exp 259: --split-cost LAM (train_a4's switch): length boundaries by cost (rollout.cost_split) instead of equal counts.
Exp 255 (diagnostic, never timed against other arms):
  --mps-signposts   PyTorch's MPS profiler emits an os_signpost interval per op and copy (torch.mps.profiler, interval
                    mode) for Instruments; each minibatch boundary adds a marker op on a [7, 4099] tensor (a shape
                    nothing else uses) and one device sync, so the trace can be cut at complete steps
  --marks FILE      JSONL, written as it runs: each boundary (unix and perf_counter ns), each chunk's real and padded
                    token / attention-cell / option counts and its host preparation time, and the final result line
Per-minibatch boundaries (optimizer.zero_grad, after the previous minibatch's one sync) give steady rows/s without
the first minibatch's warm-up (Metal shader compiles).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402
from env import Env, OPP_SELF  # noqa: E402
from model import Model, ModelConfig  # noqa: E402
from rollout import Batch  # noqa: E402
import learner_opts  # noqa: E402
from learner_opts import load_opt_state, patch_nb_copies, patch_sdpa  # noqa: E402 (exp 273: shared with train_a4)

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
    np.savez_compressed(out, **b.a, _res=np.array([[k, *res[k]] for k in keys], np.int64))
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


# ---- exp 250 what-ifs (bench only; --nb-copies and --sdpa live in learner_opts.py, shared with train_a4) ------------
class MemTrace(threading.Thread):
    """Peak device memory and process footprint, polled every ms milliseconds."""

    def __init__(self, dev, ms):
        super().__init__(daemon=True)
        self.dev, self.dt, self.stop = str(dev), ms / 1000.0, False
        self.peak = {"dev_driver_gb": 0.0, "dev_alloc_gb": 0.0, "footprint_gb": 0.0}
        try:
            sys.path.insert(0, str(ROOT / "organic"))
            from expq.hostmem import footprint_bytes
            self.fp = footprint_bytes
        except Exception:  # noqa: BLE001 - not macOS / not importable: footprint stays 0
            self.fp = lambda pid: None

    def read(self):
        g = 2 ** 30
        if self.dev.startswith("mps"):
            r = {"dev_driver_gb": torch.mps.driver_allocated_memory() / g,
                 "dev_alloc_gb": torch.mps.current_allocated_memory() / g}
        elif self.dev.startswith("cuda"):
            r = {"dev_driver_gb": torch.cuda.memory_reserved() / g, "dev_alloc_gb": torch.cuda.memory_allocated() / g}
        else:
            r = {}
        fp = self.fp(os.getpid())
        if fp:
            r["footprint_gb"] = fp / g
        for k, v in r.items():
            self.peak[k] = max(self.peak[k], v)

    def run(self):
        while not self.stop:
            try:
                self.read()
            except Exception:  # noqa: BLE001 - a failed poll only loses one reading
                pass
            time.sleep(self.dt)


class _EnoughSteps(Exception):
    """exp 255: raised at a minibatch boundary once --max-steps/--min-secs are met."""


def time_update(path, args):
    z = np.load(path)
    a = {k: z[k] for k in z.files if k != "_res"}
    res = {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in z["_res"]}
    torch.set_num_threads(args.threads)
    dev = resolve_device(args.device)
    if args.nb_copies:
        patch_nb_copies()
    if args.embed_select:
        learner_opts.patch_embed_select(padding=args.few_ops)
    if args.sdpa:
        patch_sdpa(args.sdpa_backend)
    probe = Env(decks(Path(args.deck_pool))[:2], batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    ck = torch.load(args.ckpt, map_location=dev, weights_only=False)
    cfg = dict(ck["cfg"])
    if args.fresh:  # exp 181: a random model of another shape (speed only), e.g. "d=128,layers=4,heads=8,ff=512"
        cfg.update({k: int(v) for k, v in (kv.split("=") for kv in args.fresh.split(","))})
    model = Model(spec, tables, ModelConfig(**cfg)).to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, eps=1e-5, **({"fused": True} if args.fused_adam else {}))
    if not args.fresh:
        model.load_state_dict(ck["state"])
        if "opt" in (ck.get("extra") or {}):
            load_opt_state(opt, ck["extra"]["opt"])   # keeps fused=True (load_state_dict reset it before 21 Dec)
    for g in opt.param_groups:
        g["lr"] = args.lr
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    amp_map = {"bf16": "bfloat16", "fp16": "float16"}
    amp = amp_map.get(args.amp, args.amp)
    ns = argparse.Namespace(adv_norm=1, value_blend=0.0, epochs=args.epochs, minibatch=args.minibatch,
                            len_chunks=args.len_chunks, clip=0.2, search_w=1.0, vf=args.vf, ent=0.01, ref_beta=0.0,
                            aux=0.0, aux_lib=0.0, grad_clip=1.0, target_kl=1e9, prefetch=args.prefetch, amp=amp,
                            cpu_share=args.cpu_share, packed=args.packed, prep_ahead=args.prep_ahead,
                            sync_depth=args.sync_depth, split_cost=args.split_cost,
                            pick_rows=args.pick_rows, pick_cap=args.pick_cap,
                            chunk_backward=args.chunk_backward, data_device=args.data_device, few_ops=args.few_ops)
    twin = train_a4.CpuTwin(model, args.cpu_threads) if args.cpu_share > 0 else None
    tm = Timer(dev)
    if args.breakdown:  # adds a device sync around each part; run with --breakdown 0 for the true wall time
        tm.wrap(batch, "tensors", "prep")
        tm.wrap(model, "cards", "cards")
        tm.wrap(opt, "step", "step")
    if args.breakdown >= 2:  # exp 181: split forward + backward. "fwd" includes "trunk"; "cards" is outside "fwd"
        tm.wrap(model, "forward", "fwd")
        tm.wrap(model, "encode", "trunk")
        tm.wrap(torch.Tensor, "backward", "bwd")
    prof = None
    if args.profile_ops:  # exp 181: per-operation table (CPU timings are exact; run with --device cpu)
        # Only --profile-steps optimizer steps are recorded (after one warm-up step): recording a whole 2,000-game
        # update kept every op event and reached a 33-42 GB footprint on 16 Dec (181-profile killed twice).
        from torch.profiler import profile, schedule, ProfilerActivity

        def _table(p):
            Path(args.profile_ops).write_text(p.key_averages().table(sort_by="self_cpu_time_total", row_limit=40))
        prof = profile(activities=[ProfilerActivity.CPU], on_trace_ready=_table,
                       schedule=schedule(wait=0, warmup=1, active=args.profile_steps, repeat=1))
        prof.__enter__()
        _step = opt.step

        def _step_and_tick(*a, **k):
            r = _step(*a, **k)
            prof.step()
            return r
        opt.step = _step_and_tick
    bounds = []  # exp 250: minibatch boundaries (zero_grad runs after the previous minibatch's one device sync)
    _zg = opt.zero_grad

    def _zero_grad(*a, **k):
        bounds.append(time.perf_counter())
        step["k"] += 1
        mark("bound")
        if args.max_steps > 0 and step["k"] >= args.max_steps and bounds[-1] - bounds[0] >= args.min_secs:
            raise _EnoughSteps   # exp 255: a traced arm needs a bounded number of steps, not the whole update
        return _zg(*a, **k)
    opt.zero_grad = _zero_grad
    mt = MemTrace(dev, args.mem_trace) if args.mem_trace > 0 else None
    # exp 255: step markers, per-chunk shape counts and op signposts
    marks = open(args.marks, "a", buffering=1) if args.marks else None
    step = {"k": -1}
    mk = torch.zeros(7, 4099, device=dev) if (args.mps_signposts and dev.startswith("mps")) else None

    def mark(kind):
        if mk is not None:
            mk.add_(1.0)
            torch.mps.synchronize()  # the queue is already drained here (previous minibatch's sync): ~0.2 ms
        if marks is not None:
            marks.write(json.dumps({"type": kind, "k": step["k"], "unix_ns": time.time_ns(),
                                    "perf_ns": time.perf_counter_ns()}) + "\n")
    if marks is not None:
        _tensors = batch.tensors

        def tensors(rows, device):
            t0 = time.perf_counter_ns()
            r = _tensors(rows, device)
            t1 = time.perf_counter_ns()
            ntok, nopt = a["ntok"][rows].astype(np.int64), a["nopt"][rows].astype(np.int64)
            n, T, O = len(rows), int(r["tok_f"].shape[1]), int(r["opt_i"].shape[1])
            marks.write(json.dumps({"type": "chunk", "k": step["k"], "rows": n, "T": T, "O": O,
                                    "tok": int(ntok.sum()), "tok_pad": n * T, "att": int((ntok ** 2).sum()),
                                    "att_pad": n * T * T, "opt": int(nopt.sum()), "opt_pad": n * O,
                                    "oatt": int((nopt ** 2).sum()), "oatt_pad": n * O * O,
                                    "t0_perf_ns": t0, "t1_perf_ns": t1}) + "\n")
            return r
        batch.tensors = tensors
    np.random.seed(0); torch.manual_seed(0)
    if dev.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    tm.sync()
    if mt is not None:
        mt.start()
    if mk is not None:
        torch.mps.profiler.start(mode="interval", wait_until_completed=False)
    t0, c0, u0 = time.perf_counter(), train_a4.cpu_seconds(), time.time()
    try:
        st = train_a4.update(model, None, None, opt, batch, adv, ret, None, ns, dev, twin)
        stopped = 0
    except _EnoughSteps:   # the last boundary (already marked) ends the run
        st = {"epochs_done": 0}
        stopped = len(bounds) - 1
        bounds.pop()
    tm.sync()
    if not stopped:
        step["k"] += 1
        mark("end")
    if mk is not None:
        torch.mps.profiler.stop()
    wall, cpu = time.perf_counter() - t0, train_a4.cpu_seconds() - c0
    t_end, u1 = time.perf_counter(), time.time()
    rows_done = stopped * args.minibatch if stopped else batch.n * st["epochs_done"]
    if mt is not None:
        mt.stop = True
        mt.join(1.0)
        mt.read()
    if prof is not None:
        prof.__exit__(None, None, None)   # writes the table (on_trace_ready) if the window did not close earlier
    out = {"device": dev, "threads": args.threads, "minibatch": args.minibatch, "len_chunks": args.len_chunks,
           "prefetch": args.prefetch, "amp": args.amp, "fresh": args.fresh,
           "weights": sum(p.numel() for p in model.parameters()), "breakdown": args.breakdown, "cpu_share": args.cpu_share,
           "cpu_threads": args.cpu_threads, "rows": batch.n, "epochs": st["epochs_done"], "stopped_after": stopped,
           "wall_s": round(wall, 2), "cpu_s": round(cpu, 2), "rows_per_s": round(rows_done / wall),
           **{k: round(v, 2) for k, v in tm.t.items()},
           "check": {} if stopped else {k: round(st[k], 4) for k in ("pi_loss", "v_loss", "entropy", "kl")},
           "pick_rows": args.pick_rows, "pick_cap": args.pick_cap, "pick": st.get("pick"), "vf": args.vf, "lr": args.lr,
           "tag": args.tag, "torch": torch.__version__, "fused_adam": int(args.fused_adam),
           "nb_copies": int(args.nb_copies), "sdpa": int(args.sdpa), "sdpa_backend": args.sdpa_backend, "amp_arg": args.amp, "chunk_backward": int(args.chunk_backward), "packed": args.packed,
           "data_device": int(args.data_device), "few_ops": int(args.few_ops), "embed_select": int(args.embed_select), "prep_ahead": int(args.prep_ahead), "sync_depth": args.sync_depth, "split_cost": args.split_cost,
           "t0_unix": round(u0, 2), "t1_unix": round(u1, 2),
           "mps_signposts": int(mk is not None), "marks": args.marks, "batch_gb": round(sum(v.nbytes for v in a.values()) / 2**30, 3)}
    if len(bounds) >= 3:  # steady state: from the second minibatch's start to the end (first = warm-up)
        mb = np.diff(bounds + [t_end])
        rows_after_first = rows_done - min(args.minibatch, batch.n)
        out.update({"minibatches": len(bounds), "mb_first_s": round(float(mb[0]), 3),
                    "mb_median_s": round(float(np.median(mb[1:])), 4),
                    "steady_rows_per_s": round(rows_after_first / max(t_end - bounds[1], 1e-9))})
    if mt is not None:
        out.update({f"peak_{k}": round(v, 3) for k, v in mt.peak.items()})
    if dev.startswith("cuda"):
        out["gpu"] = torch.cuda.get_device_name(0)
        out["gpu_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
    print(json.dumps(out), flush=True)
    if marks is not None:
        marks.write(json.dumps({"type": "result", **out}) + "\n")
        marks.close()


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
    ap.add_argument("--packed", type=int, default=0, metavar="K", help="exp 273: packed tokens, attention in K length "
                    "buckets (Batch.packed / Model.forward_packed); use with --len-chunks 1 or 2. 0 = padded")
    ap.add_argument("--split-cost", type=float, default=0.0, help="exp 259: length boundaries by cost "
                    "(train_a4 --split-cost)")
    ap.add_argument("--few-ops", action="store_true", help="exp 332: train_a4 --few-ops")
    ap.add_argument("--embed-select", action="store_true", help="exp 300: train_a4 --embed-select")
    ap.add_argument("--data-device", action="store_true", help="exp 206: rows live on the device (train_a4's switch)")
    ap.add_argument("--prep-ahead", action="store_true", help="exp 260: next minibatch's host arrays built in a "
                    "worker thread (train_a4 --prep-ahead)")
    ap.add_argument("--sync-depth", type=int, default=0, help="exp 260: stats read once per epoch, host at most D "
                    "minibatches ahead (train_a4 --sync-depth)")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--pick-rows", type=float, default=0.0, help="exp 307: train_a4 --pick-rows")
    ap.add_argument("--pick-cap", type=float, default=0.0, help="exp 307: train_a4 --pick-cap")
    ap.add_argument("--vf", type=float, default=0.5)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--prefetch", type=int, default=0)
    ap.add_argument("--amp", default="none")
    ap.add_argument("--breakdown", type=int, default=1)
    ap.add_argument("--cpu-share", type=float, default=0.0)
    ap.add_argument("--cpu-threads", type=int, default=4)
    ap.add_argument("--fresh", default="", help="exp 181: time a random model of this shape, e.g. d=128,layers=4,"
                    "heads=8,ff=512 (other settings from --ckpt)")
    ap.add_argument("--profile-ops", default="", help="exp 181: write a per-operation time table to this file")
    ap.add_argument("--profile-steps", type=int, default=8, help="optimizer steps recorded by --profile-ops")
    ap.add_argument("--tag", default="", help="exp 250: arm name, copied into the output line")
    ap.add_argument("--fused-adam", action="store_true", help="exp 250: Adam(fused=True)")
    ap.add_argument("--nb-copies", action="store_true", help="exp 250: non-blocking CPU -> device copies")
    ap.add_argument("--sdpa", action="store_true", help="exp 250: attention through F.scaled_dot_product_attention")
    ap.add_argument("--sdpa-backend", default="", help="exp 250: with --sdpa, force this SDPBackend (e.g. "
                    "EFFICIENT_ATTENTION)")
    ap.add_argument("--chunk-backward", action="store_true", help="exp 250: backward per length chunk")
    ap.add_argument("--mem-trace", type=float, default=0.0, help="exp 250: poll memory every MS ms (0: off)")
    ap.add_argument("--mps-signposts", action="store_true", help="exp 255: op signposts + step markers for "
                    "Instruments (MPS only; elsewhere the flag only writes --marks)")
    ap.add_argument("--marks", default="", help="exp 255: JSONL of step boundaries, chunk shapes and the result")
    ap.add_argument("--max-steps", type=int, default=0, help="exp 255: stop at the first minibatch boundary with at "
                    "least this many complete minibatches and --min-secs since the first boundary (0: whole update)")
    ap.add_argument("--min-secs", type=float, default=0.0, help="exp 255: with --max-steps, run at least this long")
    args = ap.parse_args()
    if args.mode == "collect":
        collect(args.path, args.games, args.slots, args.go_threads, Path(args.go), Path(args.deck_pool))
    else:
        time_update(args.path, args)


if __name__ == "__main__":
    main()

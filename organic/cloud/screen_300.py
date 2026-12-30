#!/usr/bin/env python3
"""Exp 300 screen: 206's learner with 4 length groups instead of 8, on a Kaggle GPU, from the box root.

  offline  one batch of real rows: same training (weights and gradients, 8 twice vs 4), learner seconds alone,
           peak GPU memory
  live     the trainer with the live run's flags: 3 updates at 8 groups write a checkpoint with optimizer state,
           then 8, 4, 4, 8 all resume from it (a resumed run switching the setting), 5 updates each

Pass mark, fixed before the run (report 300 section 3):
  speed    learning beside self-play >= 1.15x as fast with 4 groups, and the whole update faster
  same     4 vs 8: gradient relative error <= max(1e-4, 3 x 8-vs-8), weight difference <= max(3 x 8-vs-8, 1% of step)
  memory   peak GPU memory in use <= 14,000 MiB (T4 has 15,360; the live L4 has 23,034)
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
OUT = ROOT / "organic/runs/300-learner-ops"
A8 = "organic/runs/170-retrain-corrected/pick/final.pt"
POOL = "draft-zero/data/gorge/pool.tsv"
ARMS = [8, 4, 4, 8]


def say(*a):
    print("[300]", *a, flush=True)


class GpuMem(threading.Thread):
    """Peak MiB in use on the GPU, as nvidia-smi sees it, once a second."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak, self.done = 0, threading.Event()
        self.start()

    def run(self):
        while not self.done.wait(1):
            r = subprocess.run(["nvidia-smi", "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                self.peak = max(self.peak, int(r.stdout.split()[0]))

    def stop(self):
        self.done.set()
        self.join()
        return self.peak


def offline(batch_file):
    import numpy as np
    import torch
    import train_a4
    import verify_273 as v
    import learner_opts
    learner_opts.patch_nb_copies()
    learner_opts.patch_sdpa()
    model, opt_state, _, batch, res, _ = v.real_inputs(batch_file, A8, POOL, 10 ** 9)
    adv, ret = train_a4.gae(batch.a, res, 0.95)
    w0 = [p.detach().cpu().double() for p in model.parameters()]
    out = {"rows": batch.n}

    def one(k, epochs):
        args = v.ns(minibatch=8192, len_chunks=k, vf=1.0, chunk_backward=True, data_device=True, epochs=epochs)
        torch.cuda.synchronize()
        t = time.time()
        r = v.run(model, opt_state, batch, adv, ret, args, "cuda", fused=True)
        torch.cuda.synchronize()
        return r, time.time() - t

    one(8, 1)  # warm up
    a, b, c = (one(k, 1)[0] for k in (8, 8, 4))
    spread, diff = v.compare(model, a, b, w0, 1e-4), v.compare(model, a, c, w0, 1e-4)
    keys = ("grad_rel_err_max", "grad_worst", "weight_diff_max", "weight_step_max", "stat_rel_err_max")
    out["same_8_8"] = {k: spread[k] for k in keys}
    out["same_8_4"] = {k: diff[k] for k in keys}
    out["same_pass"] = bool(diff["grad_rel_err_max"] <= max(1e-4, 3 * spread["grad_rel_err_max"])
                            and diff["weight_diff_max"] <= max(3 * spread["weight_diff_max"],
                                                              0.01 * diff["weight_step_max"]))
    say("same training", json.dumps({k: out[k] for k in ("same_8_8", "same_8_4", "same_pass")}))
    alone = {}
    for k in (8, 4, 4, 8):
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        _, s = one(k, 2)
        alone.setdefault(str(k), []).append({"s": round(s, 2),
                                             "peak_alloc_mib": torch.cuda.max_memory_allocated() >> 20,
                                             "peak_reserved_mib": torch.cuda.max_memory_reserved() >> 20})
        say("learner alone", k, "groups", alone[str(k)][-1])
    out["alone"] = alone
    return out


def train(run, init, go, chunks, updates, seed):
    cmd = [sys.executable, "organic/train_a4.py", "--run", str(run), "--init", str(init), "--init-go", str(go),
           "--deck-pool", POOL, "--games", "2000", "--slots", "384", "--collectors", "3", "--minibatch", "8192",
           "--lr", "0.00015", "--vf", "1.0", "--lam", "0.95", "--epochs", "2", "--ent", "0.01",
           "--len-chunks", str(chunks), "--train-device", "cuda", "--data-device", "--chunk-backward", "--sdpa",
           "--lean-rows", "--fast-gather", "2", "--fused-adam", "--nb-copies", "--threads", "2", "--eval-every", "1000",
           "--eval-pairs", "1", "--eval-threads", "1", "--plateau", "1000000", "--ckpt-tail", "1",
           "--updates", str(updates), "--hours", "1", "--cpu-hours", "20", "--seed", str(seed)]
    mem = GpuMem()
    env = dict(os.environ, CORES=str(os.cpu_count()), PYTHONUNBUFFERED="1")
    with open(run.parent / f"{run.name}.log", "w") as f:
        rc = subprocess.run(cmd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=900).returncode
    peak = mem.stop()
    if rc:
        say((run.parent / f"{run.name}.log").read_text()[-4000:])
        raise RuntimeError(f"trainer exit {rc}")
    rows = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    return rows, peak


def live():
    import watch_206
    runs = OUT / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    _, _ = train(runs / "start", A8, A8[:-3] + ".orgw", 8, 3, 906000)
    start = sorted((runs / "start/ckpt").glob("u*.pt"))[-1]
    import torch
    assert "opt" in torch.load(start, map_location="cpu", weights_only=False)["extra"]
    go = watch_206.export_net(start)
    arms = []
    for i, k in enumerate(ARMS):
        rows, peak = train(runs / f"arm{i}_c{k}", start, go, k, 5, 907000)
        kept = rows[1:]   # the first update includes start-up
        m = {x: sum(r[x] for r in kept) / len(kept) for x in ("wait_s", "train_s", "rows")}
        m["update_s"] = 3600 * (rows[-1]["wall_h"] - rows[0]["wall_h"]) / len(kept)
        arms.append({"chunks": k, "updates": len(kept), "peak_gpu_mib": peak, **{x: round(y, 2) for x, y in m.items()}})
        say("live arm", json.dumps(arms[-1]))
    return arms


def main():
    os.environ["ORGANIC_GONET"] = "vec"   # as run_206.sh: the live run's self-play forward
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"gpu": subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout.split("(")[0].strip(),
           "cpus": os.cpu_count()}
    subprocess.run([sys.executable, "organic/bench_train.py", "collect", "/tmp/b300.npz", "--ckpt", A8, "--go",
                    A8[:-3] + ".orgw", "--deck-pool", POOL, "--games", "2000"], check=True, timeout=900)
    for name, f in (("live", live), ("offline", lambda: offline("/tmp/b300.npz"))):   # live first: no CUDA held beside it
        try:
            out[name] = f()
        except Exception as ex:   # noqa: BLE001 - the other part is still worth having
            import traceback
            traceback.print_exc()
            out[name] = {"error": f"{type(ex).__name__}: {ex}"}
        (OUT / "result.json").write_text(json.dumps(out, indent=1, default=str))
    if isinstance(out["live"], list):
        def mean(k, x):
            v = [a[x] for a in out["live"] if a["chunks"] == k]
            return sum(v) / len(v)
        out["speed"] = {x: {"8": round(mean(8, x), 2), "4": round(mean(4, x), 2),
                            "x": round(mean(8, x) / mean(4, x), 3)} for x in ("train_s", "update_s")}
        out["speed_pass"] = out["speed"]["train_s"]["x"] >= 1.15 and out["speed"]["update_s"]["x"] > 1
        out["memory_pass"] = max(a["peak_gpu_mib"] for a in out["live"]) <= 14000
    (OUT / "result.json").write_text(json.dumps(out, indent=1, default=str))
    say("RESULT", json.dumps(out, default=str))


if __name__ == "__main__":
    main()

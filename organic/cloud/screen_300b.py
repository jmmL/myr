#!/usr/bin/env python3
"""Exp 300, third screen (Kaggle T4, from the box root), 8 length groups, one batch, each arm twice in mirrored order:

  alone / same / child    the update with no self-play, with the trainer's three collectors in this process, and with the
                          same three in a child process (--child). Self-play games/s recorded in each, so arms compare
  play2                   collectors in this process with 2 Go threads each instead of 4
  *+embed                 the same with learner_opts.patch_embed_select (the lookup tables' gradient without the sort)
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
A8 = os.environ.get("SCREEN_NET", "organic/runs/170-retrain-corrected/pick/final.pt")   # the Colab test: 206's net
GO = A8[:-3] + ".orgw"
POOL = "draft-zero/data/gorge/pool.tsv"
BATCH = "/tmp/b300.npz"


def say(*a):
    print("[300b]", *a, flush=True)


class SelfPlay:
    """The trainer's three collectors in this process; finished rows are taken and dropped."""

    def __init__(self, go_threads=0):
        import bench_train
        import train_a4
        from env import Env
        self.cols, self.done = [], threading.Event()
        for k in range(3):
            env = Env(bench_train.decks(Path(POOL)), batch=128, seed=5 + 1000 * k, opp=train_a4.OPP_SELF,
                      extra={"search": True, "record": True, "go_net": [GO, GO], "go_threads": go_threads or os.cpu_count(),
                             "split_seats": False})
            env.bind_search(); env.bind_record(); env.bind_record_act()
            self.cols.append(train_a4.Collector(f"self{k}", env, k << 36, 1 << 30, False))
        for c in self.cols:
            c.start()
        self.drain = threading.Thread(target=self._drain, daemon=True)
        self.drain.start()

    def _drain(self):
        while not self.done.wait(3):
            for c in self.cols:
                if c.finished():
                    c.take()

    def games(self):
        return sum(c.n_games for c in self.cols)

    def stop(self):
        self.done.set()
        self.drain.join()
        for c in self.cols:
            c.halt = True
        for c in self.cols:
            c.join(60)


def child():
    """The collectors alone, printing the games finished so far every second."""
    sp = SelfPlay()
    while True:
        time.sleep(1)
        assert not any(c.error for c in sp.cols), [c.error for c in sp.cols]
        print(json.dumps({"t": time.time(), "games": sp.games()}), flush=True)


class Child:
    def __init__(self):
        self.proc = subprocess.Popen([sys.executable, __file__, "--child"], stdout=subprocess.PIPE, text=True)
        self.last = 0
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        for line in self.proc.stdout:
            if line.startswith('{"t"'):
                self.last = json.loads(line)["games"]

    def games(self):
        assert self.proc.poll() is None, "the self-play child ended"
        return self.last

    def stop(self):
        self.proc.kill()
        self.proc.wait()


def main():
    os.environ["ORGANIC_GONET"] = "vec"
    import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    if "--child" in sys.argv:
        return child()
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "organic/bench_train.py", "collect", BATCH, "--ckpt", A8, "--go", GO, "--deck-pool",
                    POOL, "--games", "2000"], check=True, timeout=900)
    import torch
    import torch.nn.functional as F
    import train_a4
    import verify_273 as v
    import learner_opts
    learner_opts.patch_nb_copies()
    learner_opts.patch_sdpa()
    plain = F.embedding
    learner_opts.patch_embed_select()
    select = F.embedding
    F.embedding = plain
    torch.set_num_threads(2)
    model, opt_state, _, batch, res, _ = v.real_inputs(BATCH, A8, POOL, 10 ** 9)
    adv, ret = train_a4.gae(batch.a, res, 0.95)
    out = {"rows": batch.n, "arms": []}

    def update():
        args = v.ns(minibatch=8192, len_chunks=8, vf=1.0, chunk_backward=True, data_device=True, epochs=2)
        torch.cuda.synchronize()
        t = time.time()
        v.run(model, opt_state, batch, adv, ret, args, "cuda", fused=True)
        torch.cuda.synchronize()
        return time.time() - t

    update()
    order = os.environ.get("SCREEN_ARMS", "alone,alone+embed,same,same+embed,child,child+embed,play2").split(",")
    for cond in order + order[::-1]:
        sp = None
        try:
            kind, _, embed = cond.partition("+")
            if kind != "alone":
                sp = Child() if kind == "child" else SelfPlay(2 if kind == "play2" else 0)
                t = time.time()
                while sp.games() < 100 and time.time() - t < 120:
                    time.sleep(1)
            F.embedding = select if embed else plain
            g0, t0 = sp.games() if sp else 0, time.time()
            row = {"cond": cond, "learn_s": round(update(), 2)}
            if sp:
                row["games_per_s"] = round((sp.games() - g0) / (time.time() - t0), 1)
            out["arms"].append(row)
        except Exception as ex:   # noqa: BLE001 - the other arms are still worth having
            out["arms"].append({"cond": cond, "error": f"{type(ex).__name__}: {ex}"})
        finally:
            F.embedding = plain
            if sp:
                sp.stop()
        say(json.dumps(out["arms"][-1]))
        (OUT / "result_b.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()

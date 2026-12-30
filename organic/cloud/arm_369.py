#!/usr/bin/env python3
"""Exp 369: one arm of the L4 timing of the learning step (run_369.py starts it and tells it, line by line, what to do).

  python organic/cloud/arm_369.py ARM INPUTS OUTDIR [--device cuda] [--minibatch 8192] [--rows N]

INPUTS holds rows.npz (one update's moves as the trainer had them, exp 355's trial engine, start and decks), held.npz (other
games), spec.pkl (what the network is built from, so no engine is needed here, and the trainer's own arguments), start.pt,
wide96.pt (widen_312.py) and model_packed.py (organic/model.py of PR 9).

It builds the network as train_a4.py does, runs one untimed update (graphs are compiled and recorded) and says "ready". Every update
starts from the same weights and optimizer state, put back in place, so update s of every arm has the same moves in the same order.
Commands on stdin; every answer is one line "ARM369 {json}":
  time TAG            updates with seeds 1, 2, 3; the card is waited for before the clock stops
  weights S FILE      update S's weights go to FILE (untimed updates are not run again: only after `time`)
  kl FILE...          how far each saved network's move odds are from the first one's on held-out games
  beside BATCH        two updates while a second thread answers self-play positions with the same network (exp 368)
  trace FOLDER        one update of a single pass under PyTorch's profiler
  quit
ARMS only change the learner for this timing; train_a4.py, few_ops.py and compiled_learner.py are as they are on top/main.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import pickle
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORGANIC = HERE.parent
ARMS = {
    "A": {},                                                        # today's fastest settings
    "B": {"lengths": 8},                                      # a padding length for every multiple of 8, not the usual three or four
    "C": {"amp": "bfloat16"},                                       # the network inside a chunk in 16-bit; the card encoder stays in 32
    "D": {"lengths": 8, "amp": "bfloat16"},
    "E": {"args": {"pick_rows": 0.33, "pick_cap": 20.0}},           # learn from a third of the moves (exp 307)
    "F": {"model": "model_packed.py"},                              # packed card tables (PR 9)
    "G": {"steps": 4},                                              # four times the moves a step: another way of learning
    "H": {"start": "wide96.pt"},                                    # a 96-wide network
    "T": {"tf32": True},                                            # matrix products in TF32, the rest in 32-bit
    "X": {"lengths": 8, "amp": "bfloat16", "model": "model_packed.py", "args": {"pick_rows": 0.33, "pick_cap": 20.0}},
}


def say(**kw):
    print("ARM369 " + json.dumps(kw), flush=True)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def choose_shapes_every(step, up, np):
    """compiled_learner.choose_shapes with a padding length for every multiple of `step` that a chunk needs, plus one longer. The rest
    (option columns, room for real options) is line for line the same."""
    def choose_shapes(ntok, nopt, parts, rows):
        dims = []
        for p in parts:
            no = nopt[p]
            dims.append((up(ntok[p].max(), step), up(no.max(), 8), int(no.sum()) + max(0, rows - len(p)) * int(no.min())))
        ts = {d[0] for d in dims}
        T = sorted(ts | {max(ts) + step})
        most = max(d[2] for d in dims)
        N = {}
        for t, _, n in dims:
            N[t] = max(N.get(t, 0), n)
        N = {t: up(N.get(t, most) * 1.25, 256) for t in T}
        return {"T": T, "W": max(d[1] for d in dims) + 8, "N": N}
    return choose_shapes


class Learner:
    def __init__(self, a):
        self.a, self.arm = a, ARMS[a.arm]
        inp = Path(a.inputs)
        sys.path.insert(0, str(ORGANIC))
        import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
        if self.arm.get("model"):
            load_module("model", inp / self.arm["model"])
        import numpy as np
        import torch
        import compiled_learner
        import few_ops
        import learner_opts
        import train_a4
        from model import Model, ModelConfig
        from rollout import Batch
        self.np, self.torch, self.train, self.dev = np, torch, train_a4, a.device
        torch.set_num_threads(2)
        if self.arm.get("tf32"):
            torch.set_float32_matmul_precision("high")
        learner_opts.patch_nb_copies()
        learner_opts.patch_sdpa()
        learner_opts.patch_embed_select(padding=True)
        if self.arm.get("lengths"):
            compiled_learner.choose_shapes = choose_shapes_every(self.arm["lengths"], compiled_learner.up, np)
        self.count_shapes(few_ops)
        few_ops.Store.ROOM = 1.0   # every update has the same rows: no room to grow, so that four arms fit on the card

        with open(inp / "spec.pkl", "rb") as f:
            kept = pickle.load(f)
        z = np.load(inp / "rows.npz")
        d = {k: z[k] for k in z.files}
        adv, ret = d.pop("_adv"), d.pop("_ret")
        batch = Batch(d)
        if a.rows and a.rows < batch.n:
            keep = np.arange(batch.n) < a.rows
            batch, adv, ret = batch.select(keep), adv[keep], ret[keep]
        self.batch, self.adv, self.ret = batch, adv, ret
        ck = torch.load(inp / self.arm.get("start", "start.pt"), map_location="cpu", weights_only=False)
        self.make = lambda: Model(kept["spec"], kept["tables"], ModelConfig(**ck["cfg"])).to(self.dev)
        self.model = self.make()
        self.model.load_state_dict(ck["state"])
        if self.arm.get("amp"):
            self.autocast(Model, getattr(torch, self.arm["amp"]))
        self.args = argparse.Namespace(**{**kept["args"], "lr": 1e-4, "target_kl": 1e9, "compile": True, "few_ops": True, "sync_depth": 2,
                                          "data_device": True, "chunk_backward": True, "minibatch": a.minibatch * self.arm.get("steps", 1),
                                          "len_chunks": 8, "epochs": 2, "vf": 1.0, "train_device": self.dev, **self.arm.get("args", {})})
        self.opt = torch.optim.Adam(self.model.parameters(), lr=self.args.lr, eps=1e-5, fused=True)
        learner_opts.load_opt_state(self.opt, ck["extra"]["opt"])
        for g in self.opt.param_groups:
            g["lr"] = self.args.lr
        self.w0 = [p.detach().clone() for p in self.model.parameters()]
        self.o0 = [{k: v.clone() for k, v in self.opt.state.get(p, {}).items()} for p in self.model.parameters()]
        self.saved = {}

    def autocast(self, Model, dtype):
        """16-bit where PyTorch's autocast wants it; the losses and everything outside the network stay in 32-bit."""
        plain, dev = Model.forward, self.dev.split(":")[0]
        torch = self.torch

        def forward(model, ob, cards=None):
            if not model.training:
                return plain(model, ob, cards)
            with torch.autocast(device_type=dev, dtype=dtype):
                logits, value = plain(model, ob, cards)
            return logits.float(), value.float()
        Model.forward = forward

    def count_shapes(self, few_ops):
        """Real and padded tokens and attention cells (with the summary token) of the chunks, per padding length."""
        self.shapes, plain, me, np = {}, few_ops.FewOps.fit, self, self.np

        def fit(comp, a, part):
            got = plain(comp, a, part)
            if got is not None and me.counting:
                n, T = a["ntok"][part].astype(np.int64), got[0]
                s = me.shapes.setdefault(T, dict.fromkeys(("chunks", "rows", "tok", "tok_pad", "att", "att_pad", "opt", "opt_room"), 0))
                for k, v in (("chunks", 1), ("rows", len(part)), ("tok", n.sum()), ("tok_pad", comp.rows * T), ("att", ((n + 1) ** 2).sum()),
                             ("att_pad", comp.rows * (T + 1) ** 2), ("opt", a["nopt"][part].astype(np.int64).sum()), ("opt_room", got[1])):
                    s[k] += int(v)
            return got
        few_ops.FewOps.fit = fit
        self.counting = False

    def sync(self):
        if self.dev.startswith("cuda"):
            self.torch.cuda.synchronize()

    def reset(self):
        """The start's weights and optimizer state, in place: recorded graphs hold their addresses."""
        for p, s in zip(self.model.parameters(), self.o0):
            if not s:
                self.opt.state.pop(p, None)   # had none at the start
        with self.torch.no_grad():
            for p, w, s in zip(self.model.parameters(), self.w0, self.o0):
                p.copy_(w)
                for k, v in s.items():
                    self.opt.state[p][k].copy_(v)

    def update(self, seed, epochs=None):
        self.reset()
        self.np.random.seed(seed)
        self.torch.manual_seed(seed)
        args = self.args if epochs is None else argparse.Namespace(**{**vars(self.args), "epochs": epochs})
        self.sync()
        u0, c0, t0 = time.time(), self.train.cpu_seconds(), time.perf_counter()
        st = self.train.update(self.model, None, None, self.opt, self.batch, self.adv, self.ret, None, args, self.dev)
        self.sync()
        s = time.perf_counter() - t0
        return {"seed": seed, "s": round(s, 4), "cpu_s": round(self.train.cpu_seconds() - c0, 3), "t0": round(u0, 3), "t1": round(u0 + s, 3),
                "rows_per_s": round(self.batch.n * st["epochs_done"] / s),
                **{k: st[k] for k in ("pi_loss", "v_loss", "entropy", "kl", "clip")}, "compile": st["compile"], "pick": st.get("pick")}

    def warm(self):
        self.counting = True
        r = self.update(1)
        self.counting = False
        self.free()
        return {**r, "shapes": self.shapes}

    def free(self):
        """Unused card memory goes back, for the arms beside this one. Never inside a timed update."""
        if self.dev.startswith("cuda"):
            self.torch.cuda.empty_cache()

    def memory(self):
        if not self.dev.startswith("cuda"):
            return {}
        g = 2 ** 30
        return {"gb_peak": round(self.torch.cuda.max_memory_allocated() / g, 2), "gb_held": round(self.torch.cuda.memory_reserved() / g, 2)}

    def time(self, tag):
        if self.dev.startswith("cuda"):
            self.torch.cuda.reset_peak_memory_stats()
        runs = []
        for s in (1, 2, 3):
            runs.append(self.update(s))
            self.saved[s] = [p.detach().cpu().clone() for p in self.model.parameters()]
        say(event="time", tag=tag, runs=runs, rows=self.batch.n, weights=sum(p.numel() for p in self.model.parameters()), **self.memory())
        self.free()

    def weights(self, seed, file):
        names = [n for n, _ in self.model.named_parameters()]
        self.torch.save(dict(zip(names, self.saved[int(seed)])), file)
        say(event="weights", file=file)

    def answers(self, model, rows, size=2048):
        """Move odds (log, padded with 0), values and the option mask of rows of the held-out games."""
        torch, out = self.torch, []
        with torch.inference_mode():
            model.set_cache()
            for i in range(0, len(rows), size):
                part = rows[i:i + size]
                part = part[self.np.argsort(self.held.a["ntok"][part])]
                logits, value = model(self.held.tensors(part, self.dev))
                valid = torch.isfinite(logits)
                logp = torch.log_softmax(logits.float(), -1).masked_fill(~valid, 0)
                out.append((logp, value.float(), valid))
        return out

    def kl(self, files):
        torch, np = self.torch, self.np
        from rollout import Batch
        z = np.load(Path(self.a.inputs) / "held.npz")
        self.held = Batch({k: z[k] for k in z.files if k not in ("_adv", "_ret")})
        rows = np.flatnonzero(self.held.a["nopt"] > 1)[:self.a.rows or None]
        model = self.make().eval()

        def read(f):
            if f != "start":
                w = torch.load(f, map_location=self.dev, weights_only=True)
            else:
                w = dict(zip([n for n, _ in self.model.named_parameters()], self.w0))
            with torch.no_grad():
                for n, p in model.named_parameters():
                    p.copy_(w[n])
            return self.answers(model, rows)
        first, got = read(files[0]), {}
        for f in files[1:]:
            kl = top = sq = n = 0.0
            for (p, v, ok), (q, w, _) in zip(first, read(f)):
                kl += float((p.exp() * ok * (p - q)).sum())
                top += float(((p.masked_fill(~ok, -1e9)).argmax(1) != (q.masked_fill(~ok, -1e9)).argmax(1)).sum())
                sq += float(((v - w) ** 2).sum())
                n += len(v)
            got[Path(f).stem] = {"kl": kl / n, "other_top_move": top / n, "value_rms": (sq / n) ** 0.5}
        say(event="kl", first=Path(files[0]).stem, positions=len(rows), against=got)

    def beside(self, size):
        """Exp 368: self-play's answers from a second thread, alone and while this thread learns."""
        import answers_369
        model = self.make().eval()
        model.load_state_dict(self.model.state_dict())
        asked = answers_369.Positions(self.batch, 4096)
        stop, did = threading.Event(), {}

        def answer():
            try:
                did.update(answers_369.run(self.torch, model, asked, self.dev, lambda: size, stop=stop.is_set))
            except Exception as ex:   # noqa: BLE001 - the timing goes on and says so
                did["error"] = repr(ex)[-300:]
        alone = answers_369.run(self.torch, model, asked, self.dev, lambda: size, seconds=self.a.seconds)
        th = threading.Thread(target=answer, daemon=True)
        th.start()
        runs = [self.update(s) for s in (1, 2)]
        stop.set()
        th.join(30)
        say(event="beside", batch=size, answers_alone=alone, answers_beside=did, runs=runs, **self.memory())

    def trace(self, folder):
        from torch.profiler import ProfilerActivity, profile
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        acts = [ProfilerActivity.CPU] + ([ProfilerActivity.CUDA] if self.dev.startswith("cuda") else [])
        t = time.time()
        with profile(activities=acts, record_shapes=True, acc_events=True) as prof:
            run = self.update(1, epochs=1)
        by = "cuda_time_total" if len(acts) > 1 else "cpu_time_total"
        (out / "top60.txt").write_text(prof.key_averages().table(sort_by=by, row_limit=60))
        say(event="trace", run=run, table_s=round(time.time() - t, 1))
        prof.export_chrome_trace(str(out / "trace.json.gz"))
        say(event="trace-file", bytes=(out / "trace.json.gz").stat().st_size, s=round(time.time() - t, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("arm", choices=sorted(ARMS))
    ap.add_argument("inputs")
    ap.add_argument("out")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--minibatch", type=int, default=8192)
    ap.add_argument("--rows", type=int, default=0, help="rehearsals: only the first N moves, and N held-out ones")
    ap.add_argument("--seconds", type=float, default=4.0, help="beside: how long the answers alone are timed")
    a = ap.parse_args()
    t = time.time()
    x = Learner(a)
    built = time.time() - t
    r = x.warm()
    say(event="ready", arm=a.arm, build_s=round(built, 1), warm=r, torch=x.torch.__version__, **x.memory())
    for line in sys.stdin:
        cmd, *rest = line.split()
        try:
            if cmd == "quit":
                break
            if cmd == "beside":
                rest = [int(rest[0])]
            {"time": x.time, "weights": x.weights, "kl": lambda *f: x.kl(f), "beside": x.beside, "trace": x.trace}[cmd](*rest)
        except Exception as ex:   # noqa: BLE001 - one failed command must not lose the arm
            import traceback
            traceback.print_exc()
            say(event="error", cmd=line.strip(), why=repr(ex)[-400:])


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        main()

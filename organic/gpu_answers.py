"""Exp 368 stage B: answer self-play's network questions in batches, on a graphics card when there is one.

The engine (Go ask368.go, Env extra {"ask": True}) plays every game up to its next decision and parks the position;
Env.step_ask() hands over all that wait. Answerer holds a frozen copy of the learner's network and answers them.
train_a4.py --card-answers runs one Answerer for all self-play collectors; play() is the same loop on its own.

Also 368: collectors' questions share a batch. While the card works on one batch, whatever other collectors ask piles up,
and the next batch takes all of it. So each collector can keep few games in flight (64: their state stays in the
processor's cache, 368's measurement) while the card still gets large batches.

Not the same bits as the engine's own network: PyTorch and the Go forward round differently. Measure the difference
with extra {"ask_check": True} (the Go network plays, these answers are compared: Env.stats() Ask* counters) before a
training run uses a new device or precision."""
import copy
import threading
import time

import numpy as np
import torch

FLOATS = {"tok_f": "T", "opt_f": "O", "glo_f": "", "deck_n": ""}      # T, O: one row per token, per option
INTS = {"tok_i": "T", "opt_i": "O", "glo_i": "", "deck_i": "", "ntok": "1", "nopt": "1"}


def device_for(asked: str, train_device: str) -> str:
    """--answer-device: "" the learner's; "auto" the second graphics card when the machine has one, else the learner's."""
    if asked == "auto":
        return "cuda:1" if str(train_device).startswith("cuda") and torch.cuda.device_count() > 1 else str(train_device)
    return asked or str(train_device)


class _Job:
    __slots__ = ("ob", "got", "error", "done")

    def __init__(self, ob):
        self.ob, self.got, self.error, self.done = ob, None, None, False


class Answerer:
    """A frozen copy of `model` on `device`. update() takes the learner's new weights (call it where train_a4 exports
    learner.orgw); answer() is safe to call from collector threads while the learner trains its own copy on train_device."""

    def __init__(self, model, device, train_device=None, half: bool = False):
        self.device, self.half = torch.device(device), half
        self.learner = torch.device(train_device or device)
        self.cuda = self.device.type == "cuda"
        # its own queue on the card: in the learner's, an answer would wait behind the learning steps sent ahead
        self.stream = torch.cuda.Stream(self.device, priority=-1) if self.cuda else None
        self.lock, self.mu, self.waiting = threading.Lock(), threading.Lock(), []
        self.host = {}
        self.t_answer, self.t_cpu, self.n_rows, self.n_calls, self.n_asked = 0.0, 0.0, 0, 0, 0
        cache, model._cards = model._cards, None   # a cached card table is not part of the copy
        try:
            self.net = copy.deepcopy(model)
        finally:
            model._cards = cache
        self.net = self.net.to(self.device).eval()
        for p in self.net.parameters():
            p.requires_grad_(False)
        self.names = [k for k in (*FLOATS, *INTS) if self.net.deck is not None or not k.startswith("deck")]
        self.update(model)

    @torch.inference_mode(False)
    @torch.no_grad()
    def update(self, model):
        with self.lock:
            if self.learner.type == "cuda":
                torch.cuda.synchronize(self.learner)   # the last learning step has ended
            with torch.cuda.stream(self.stream):   # None: nothing happens
                self.net.load_state_dict(model.state_dict())
                keep = model.cards.id_keep   # --id-drop: the vectors left out until the next update, not in the weights
                self.net.cards.id_keep = None if keep is None else keep.to(self.device)
                self.net.set_cache()  # the card vectors, once per set of weights
            if self.cuda:
                torch.cuda.synchronize(self.device)

    def timing(self) -> dict:
        """Since the start: seconds spent on batches, the calling threads' processor seconds in them, positions, batches, and calls answered."""
        return {"s": self.t_answer, "cpu_s": self.t_cpu, "rows": self.n_rows, "batches": self.n_calls, "calls": self.n_asked}

    def answer(self, ob: dict):
        """ob: Env.step_ask()'s batch (numpy views, unchanged until this returns). Returns (logits [n, O'], value [n]) as
        float32 numpy arrays; past a row's options the logits are -30. A number that is not finite stays: the engine refuses it."""
        job = _Job(ob)
        with self.mu:
            self.waiting.append(job)
        with self.lock:   # whoever gets it next answers for everyone who waits
            if not job.done:
                with self.mu:
                    jobs, self.waiting = self.waiting, []
                try:
                    self._run(jobs)
                except Exception as ex:   # noqa: BLE001 - every collector in the batch must hear of it
                    for j in jobs:
                        j.error = ex
                for j in jobs:
                    j.done = True
        if job.error is not None:
            raise RuntimeError(f"--card-answers: {job.error!r}") from job.error
        return job.got

    def _buffer(self, name, size, dtype):
        """A piece of ordinary memory that grows when needed; locked in place for a card, which then reads it by itself."""
        have = self.host.get(name)
        if have is None or len(have) < size:
            have = self.host[name] = torch.empty(int(size * 1.25) + 64, dtype=dtype, pin_memory=self.cuda)
        return have[:size]

    def _send(self, jobs, n, T, O):
        """The jobs' rows below each other, padded to the longest, in two copies to the device: numbers and whole numbers."""
        out = {}
        for kinds, dtype, name in ((FLOATS, torch.float32, "f"), (INTS, torch.int32, "i")):
            shapes, at = {}, 0
            for k in kinds:
                if k in self.names:
                    w = jobs[0].ob[k].shape[1:]
                    shape = {"T": (n, T, *w[1:]), "O": (n, O, *w[1:]), "": (n, *w), "1": (n,)}[kinds[k]]
                    size = int(np.prod(shape))
                    shapes[k] = shape, at, at + size
                    at += size
            host = self._buffer(name, at, dtype)
            flat = host.numpy()
            for k, (shape, s, e) in shapes.items():
                into, r = flat[s:e].reshape(shape), 0
                for j in jobs:
                    x = j.ob[k]
                    m = len(x)
                    if kinds[k] in ("T", "O"):
                        into[r:r + m, :x.shape[1]] = x
                        into[r:r + m, x.shape[1]:] = 0
                    else:
                        into[r:r + m] = x
                    r += m
            there = host.to(self.device, non_blocking=True)
            out.update({k: there[s:e].view(shape) for k, (shape, s, e) in shapes.items()})
        nopt = np.concatenate([j.ob["nopt"] for j in jobs]).astype(np.int64)
        real = self._buffer("real", 2 * int(nopt.sum()), torch.int64)   # where the real options are: the card need not count them
        r = real.numpy().reshape(2, -1)
        r[0] = np.repeat(np.arange(n), nopt)
        r[1] = np.arange(r.shape[1]) - np.repeat(np.cumsum(nopt) - nopt, nopt)
        out["opt_bi"], out["opt_oj"] = real.to(self.device, non_blocking=True).view(2, -1)
        return out

    @torch.inference_mode()
    def _run(self, jobs):
        t, c = time.perf_counter(), time.thread_time()
        n = sum(len(j.ob["ntok"]) for j in jobs)
        T, O = max(j.ob["tok_f"].shape[1] for j in jobs), max(j.ob["opt_f"].shape[1] for j in jobs)
        with torch.cuda.stream(self.stream):
            x = self._send(jobs, n, T, O)
            if self.half and self.cuda:
                with torch.autocast("cuda", dtype=torch.float16):
                    lg, v = self.net(x)
            else:
                lg, v = self.net(x)
            lg = lg.float()
            both = torch.cat([torch.where(torch.isneginf(lg), -30.0, lg).reshape(-1), v.float()])
            if self.cuda:
                back = self._buffer("back", len(both), torch.float32)
                back.copy_(both, non_blocking=True)
                e = torch.cuda.Event(blocking=True)   # this thread sleeps while the card works: the games need the processor
                e.record()
                e.synchronize()
            else:
                back = both
        got = back.numpy()
        lg, v, r = got[:n * O].reshape(n, O), got[n * O:], 0
        for j in jobs:
            m = len(j.ob["ntok"])
            j.got = lg[r:r + m, :j.ob["opt_f"].shape[1]].copy(), v[r:r + m].copy()
            r += m
        self.t_answer += time.perf_counter() - t
        self.t_cpu += time.thread_time() - c
        self.n_rows += n
        self.n_calls += 1
        self.n_asked += len(jobs)


def play(env, answerer: Answerer, store, min_wait: int, take_every: int = 16, halt=lambda: False):
    """Play env's games, answering through `answerer`, until the deals run out or halt() is true. store(rows, ends)
    gets what Env.search_rounds() would return (train_a4.Collector._store_rounds fits). env: bound (bind_search,
    bind_record, bind_record_act, bind_ask) and reset (search_reset). min_wait: positions that must wait before the
    engine hands a batch over; about half the games in flight keeps the processors busy while the card answers.
    Returns (calls, questions, seconds inside the engine call)."""
    calls = asked = 0
    t_step = 0.0
    while not halt():
        t = time.perf_counter()
        ob = env.step_ask(min_wait)
        t_step += time.perf_counter() - t
        if ob is None:
            break
        if np.any(ob["model"] != 0):
            raise RuntimeError("a position asks for model 1: give the frozen opponent a Go network (go_net)")
        env.ask_answer(*answerer.answer(ob))
        calls, asked = calls + 1, asked + len(ob["ntok"])
        if calls % take_every == 0:
            store(*env.take_ask())
    store(*env.take_ask())
    return calls, asked, t_step

"""a4 training (exp 074): PPO self-play from a3, plus any of four additions, each switchable so arms differ only in
the parts being tested.

  python organic/train_a4.py --run organic/runs/074-a4/B --init organic/runs/055-wide/final.pt \
      --playout 48 --playout-frac 0.25 --pool-share 0.3 --ref-beta 0.02 --aux 0.05 --value-blend 0.5

Every decision is made in Go (the model's Go export, organic/export_go.py), and every decision of the learner with
two or more options comes back as a training row with the move taken (gorge-organic search.go recordAct).

The additions (all off by default; off = plain PPO self-play as 055, on the same code path):
  - search targets (--playout K --playout-frac F): the learner's seat runs play-out search (exp 060) on a share F of
    its decisions, K imagined games per candidate, and plays the search's move. Those rows train the policy toward
    the search's improved policy p'(c) ∝ p(c) exp(Q(c)/tau_t) (cross-entropy, weight --search-w) instead of PPO;
    the other rows train by PPO as usual. Options the search did not try keep the model's own probability.
  - value blend (--value-blend b): a searched row's value target is (1 - b) x its PPO return + b x the search's Q of
    the move played (exp 068's idea; 0..1 mapped to -1..1).
  - past copies (--pool-share s): a share s of games are played against a frozen past copy (a3 or a snapshot of this
    run, one picked at random each update), learner seat drawn per game; only the learner's rows are trained.
  - reference pull (--ref-beta beta): beta x KL(policy || reference) on every row, the reference starting as the init
    model and moved to the current model every --ref-every updates (the "magnet" of Ataraxos-style training).
  - entropy floor (--ent-floor f, exp 080 refresh): each decision kind k (priority, attackers, blockers, target,
    modes, choose, trigger order, mulligan) gets its own entropy weight alpha_k, starting at --ent. After every update,
    if kind k's mean policy entropy is below f x the mean log(options) of its rows, alpha_k rises (up to --ent-max);
    when above, it falls back toward --ent, never below. The model chooses where within a kind to stay unsure; nothing
    says which move. Off (f = 0): every alpha_k = --ent, the plain loss exactly.
  - own deck list (--own-deck, exp 099): the model also reads the deciding seat's own starting deck (unordered card
    counts; gorge-organic deck.go): the summary token gets mlp(count-weighted mean of the list's card vectors). Grown
    from a checkpoint without it, the new part starts at zero, so the first policy is the init's exactly. Inside
    play-out search the imagined opponent reads the list its world's closed-list deal implies, never the real one.
    The matched control is the same command without --own-deck (the env always gives the list; that model ignores it).
  - hand guess (--aux w): two training-only outputs on the model's summary vector predict the opponent's main colours
    (32 masks) and the cards in their hand, weight w each. Targets come from the real game (peek.go) and are never
    model input; the outputs are not exported and play no part in choosing moves.

Nothing hand-written proposes, picks or scores a move. Checkpoints are judged by games (head to head against the init
model on held-out decks), never by loss.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import resource
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np

# exp 244: env first. Importing it runs heavy_guard.check() (the MPS pool cap and the queue-only rule, which must be in
# force before torch starts) and cores.setup() (which may re-execute this script; cheaper before torch is loaded).
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import torch216  # noqa: E402  (PyTorch 2.16 on Colab and Kaggle; must come before torch is imported)
    torch216.use()
except ImportError:
    print("[torch216] torch216.py is not in this package: training on the image's torch", file=sys.stderr)
from env import Env, OPP_SELF, END_NATURAL, build_info  # noqa: E402
import cores  # noqa: E402
import loops_325  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
from export_go import export, go_ok  # noqa: E402
from guesser import deck_counts, hand_loss, main_colours  # noqa: E402
from model import Model, ModelConfig, save  # noqa: E402
import learner_opts  # noqa: E402
import play_nice  # noqa: E402
import token_table  # noqa: E402
from rollout import OPT_RAGGED, Batch, DeviceRows, LandDrops, _ranges, cost_split, deck_rows, head_to_head, paired_deals  # noqa: E402
import stoprule  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


CHUNK_COMPACT = 256  # harvested chunks merged into one (same rows, same order) once this many wait for take()


def _nbytes(d) -> int:
    return sum(int(getattr(v, "nbytes", 0)) for v in d.values())


def malloc_relief() -> int | None:
    """Exp 244 (--malloc-relief): hand the C allocator's free pages back to the OS (macOS malloc_zone_pressure_relief,
    glibc malloc_trim); returns bytes released (macOS) or None. Changes no data: only pages already freed by numpy,
    Go's cgo buffers and torch's host side, which fragmentation otherwise keeps in the process's footprint."""
    import ctypes
    try:
        if sys.platform == "darwin":
            f = ctypes.CDLL("/usr/lib/libSystem.B.dylib").malloc_zone_pressure_relief
            f.restype, f.argtypes = ctypes.c_size_t, [ctypes.c_void_p, ctypes.c_size_t]
            return int(f(None, 0))
        if sys.platform.startswith("linux"):
            ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:  # noqa: BLE001 - best effort; training does not depend on it
        pass
    return None


def _footprint_fn():
    """This process's physical footprint in bytes (macOS phys_footprint: includes MPS buffers; Linux: RSS)."""
    try:
        from expq.hostmem import footprint_bytes
        if sys.platform == "darwin":
            return lambda: footprint_bytes(os.getpid())
    except Exception:  # noqa: BLE001
        pass

    def rss():
        try:
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except Exception:  # noqa: BLE001
            return None
    return rss


class MemTrace(threading.Thread):
    """Exp 244 (--mem-trace S): samples this process's footprint and the MPS driver's allocation every S seconds and
    keeps the peak of each training-loop phase (wait: games being made; take: rows gathered into the update's batch;
    update: the learner; post: export, logging), so each update's log row says where the memory goes."""

    def __init__(self, dev, every_s):
        super().__init__(daemon=True, name="memtrace")
        self.dev, self.dt = str(dev), every_s
        self.fp = _footprint_fn()
        self.phase, self.peaks = "start", {}
        self.lock = threading.Lock()
        self.start()

    def sample(self):
        g = 2 ** 30
        r = {}
        fp = self.fp()
        if fp:
            r["fp"] = fp / g
        if self.dev.startswith("mps"):
            r["mps"] = torch.mps.driver_allocated_memory() / g
        return r

    def set(self, phase):
        self._note()
        with self.lock:
            self.phase = phase

    def _note(self):
        try:
            r = self.sample()
        except Exception:  # noqa: BLE001 - a failed poll only loses one reading
            return
        with self.lock:
            pk = self.peaks.setdefault(self.phase, {})
            for k, v in r.items():
                pk[k] = max(pk.get(k, 0.0), v)

    def run(self):
        while True:
            self._note()
            time.sleep(self.dt)

    def take(self):
        with self.lock:
            out, self.peaks = self.peaks, {}
        return {ph: {k: round(v, 3) for k, v in d.items()} for ph, d in out.items()}


def _split_consume(b: Batch, keep):
    """(b.select(keep), b.select(~keep)) built key by key, dropping each of b's arrays once split, so the peak is
    one copy of the rows plus one key rather than two copies (exp 221: trainers at 12-14 GB were shed). Same rows,
    same order as select. b is emptied."""
    a = b.a
    sides = []
    for m in (keep, ~keep):
        rows = np.nonzero(m)[0]
        sides.append((rows, _ranges(b.tok_off[rows], a["ntok"][rows]), _ranges(b.opt_off[rows], a["nopt"][rows])))
    outs = ({}, {})
    for k in list(a):
        arr = a.pop(k)
        for (rows, tok_idx, opt_idx), out in zip(sides, outs):
            out[k] = arr[tok_idx] if k in ("tok_f", "tok_i") else arr[opt_idx] if k in OPT_RAGGED else arr[rows]
        del arr
    return Batch(outs[0]), Batch(outs[1])


TOK_RAGGED = ("tok_f", "tok_i", "tok_at")   # one entry per token
_SEQ_LOCK = threading.Lock()
_SEQ = [0]


def _seq_block(n: int) -> np.ndarray:
    """Exp 272: n row sequence numbers, unique across collectors (row sampling maps kept rows to their games' GAE)."""
    with _SEQ_LOCK:
        s0 = _SEQ[0]
        _SEQ[0] += n
    return np.arange(s0, s0 + n, dtype=np.int64)


def _gather(chunks, masks, drop: bool) -> dict:
    """Exp 244 (--lean-rows): the rows of `chunks` (dicts of one collector's harvest, in order) where each chunk's row
    mask is true (None: all rows), as one dict: the same arrays as concatenating the chunks and then Batch.select(mask).
    Each key is written straight into one preallocated array (np.compress(out=...)), with no concatenated copy and
    no second selected copy; drop=True releases each chunk's array once it is copied, so the peak is one copy of the
    rows plus what is left of the chunks."""
    sel = []
    for ch, m in zip(chunks, masks):
        if m is None:
            sel.append(None)
        else:
            sel.append((m, np.repeat(m, ch["ntok"].astype(np.int64)), np.repeat(m, ch["nopt"].astype(np.int64))))
    out = {}
    for k in list(chunks[0]):
        arrs = [ch[k] for ch in chunks]
        mk = [None if sm is None else (sm[1] if k in TOK_RAGGED else sm[2] if k in OPT_RAGGED else sm[0])
              for sm in sel]
        sizes = [len(x) if m is None else int(m.sum()) for x, m in zip(arrs, mk)]
        dest = np.empty((sum(sizes),) + arrs[0].shape[1:], np.result_type(*arrs))
        o = 0
        for i, (x, m, n) in enumerate(zip(arrs, mk, sizes)):
            if m is None:
                dest[o:o + n] = x
            elif n:
                np.compress(m, x, axis=0, out=dest[o:o + n])
            o += n
            if drop:
                chunks[i][k] = None
                arrs[i] = None
            del x
        del arrs
        out[k] = dest
    return out


FAST_JOB = 4 << 20  # bytes one copy job of _gather_fast moves


def _picks(ch, m):
    """(rows, tokens, options, their counts in the chunk): which of ch's entries mask m keeps, as indices (None: all)."""
    nt, no = ch["ntok"].astype(np.int64), ch["nopt"].astype(np.int64)
    full = (len(nt), int(nt.sum()), int(no.sum()))
    if m is None:
        return None, None, None, full
    if len(m) != len(nt):
        raise ValueError(f"--fast-gather: a mask of {len(m)} rows for a chunk of {len(nt)}")
    return np.flatnonzero(m), np.flatnonzero(np.repeat(m, nt)), np.flatnonzero(np.repeat(m, no)), full


def _copy_job(job):
    for dst, x, at in job:
        if isinstance(at, slice):
            dst[...] = x[at]
        elif x.dtype == dst.dtype:  # "clip": straight into dst ("raise" goes through a buffer); _gather_fast checks sizes
            np.take(x, at, axis=0, out=dst, mode="clip")
        else:
            dst[...] = x[at]


def _gather_fast(chunks, masks, drop: bool, ex=None) -> dict:
    """Exp 206 (--fast-gather): _gather()'s arrays, byte for byte. Each mask is turned into indices once, not once per
    key, and each key's copy is cut into jobs of about FAST_JOB bytes that ex's threads run (None: this thread). Still
    one key at a time, each chunk's array dropped once copied; new memory: the indices (8 bytes a token)."""
    run = map if ex is None else ex.map
    sel = list(run(_picks, chunks, masks))
    out = {}
    for k in list(chunks[0]):
        w = 1 if k in TOK_RAGGED else 2 if k in OPT_RAGGED else 0
        arrs = [ch[k] for ch in chunks]
        for x, sm in zip(arrs, sel):
            if len(x) != sm[3][w]:
                raise ValueError(f"--fast-gather: {k} has {len(x)} entries, its chunk's rows say {sm[3][w]}")
        sizes = [len(x) if sm[w] is None else len(sm[w]) for x, sm in zip(arrs, sel)]
        dest = np.empty((sum(sizes),) + arrs[0].shape[1:], np.result_type(*arrs))
        step = max(1, FAST_JOB // max(1, dest.itemsize * int(np.prod(dest.shape[1:], dtype=np.int64))))
        jobs, job, room, o = deque(), [], step, 0  # jobs: (entries to copy, chunks finished with it)
        ends = []
        for i, (x, sm, n) in enumerate(zip(arrs, sel, sizes)):
            a = 0
            while a < n:
                b = min(n, a + room)
                job.append((dest[o + a:o + b], x, slice(a, b) if sm[w] is None else sm[w][a:b]))
                room -= b - a
                a = b
                if room == 0:
                    jobs.append((job, ends))
                    job, ends, room = [], [], step
            ends.append(i)  # its last entry is in the open job, or in one before it
            o += n
        jobs.append((job, ends))
        del job, x
        if ex is not None:
            jobs = deque((ex.submit(_copy_job, j), e) for j, e in jobs)
        while jobs:
            j, ends = jobs.popleft()
            if ex is None:
                _copy_job(j)
            else:
                j.result()
            del j
            if drop:
                for i in ends:
                    chunks[i][k] = arrs[i] = None
        del arrs
        out[k] = dest
    return out


def gather_update(takes, threads=0):
    """The update's rows (_gather_takes). threads > 0 (--fast-gather): the same arrays by _gather_fast on that many
    threads (1: this one); none of them outlives the call."""
    if any("tok_at" in ch for _, chs, _ in takes for ch in chs):   # --token-table
        return token_table.gather(takes, lambda t, own=None: _gather_threads(t, threads, own))
    return _gather_threads(takes, threads)


def _gather_threads(takes, threads, own=None):
    if threads <= 0:
        return _gather_takes(takes, _gather, own)
    if threads == 1:
        return _gather_takes(takes, _gather_fast, own)
    ex = ThreadPoolExecutor(threads, thread_name_prefix="gather206")
    try:
        return _gather_takes(takes, partial(_gather_fast, ex=ex), own)
    finally:
        ex.shutdown(wait=True, cancel_futures=True)


def _gather_takes(takes, _gather, own=None):
    """Exp 244 (--lean-rows): takes = [(collector, chunks, results)] in collector order. Returns the finished games'
    rows of all collectors as one dict (= each collector's old take() rows, joined in collector order) and puts each
    collector's unfinished rows back at the front of its chunks, as take() did. own(rows): called on those (--token-table)."""
    done_chunks, done_masks = [], []
    for col, chunks, results in takes:
        if not chunks:
            continue
        fin_ids = np.fromiter(results.keys(), np.int64, len(results))
        masks = [np.isin(ch["game"], fin_ids) for ch in chunks]
        if not all(m.all() for m in masks):
            rest = _gather(chunks, [~m for m in masks], drop=False)
            if len(rest["game"]):
                if own is not None:
                    own(rest)
                with col.lock:
                    col.chunks.insert(0, rest)
            del rest
        done_chunks += chunks
        done_masks += [None if m.all() else m for m in masks]
    if not done_chunks:
        return None
    a = _gather(done_chunks, done_masks, drop=True)
    return a if len(a["game"]) else None


def _concat(chunks):
    return {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]}


def collect_only_update(upd, a, results, per, cols, col_t, t0, c0, ta, cpu_a, log, dump):
    """Exp 282 (--collect-only): log one update's collection timing (the same "collect" record a training update logs)
    and, with --collect-dump, each finished game's result and a hash of its recorded moves (parity across forwards)."""
    tn, cpu_n = time.time(), cpu_seconds()
    row = {"update": upd, "games": len(results), "rows": int(len(a["game"])), "games_by_env": per,
           "wall_s": round(tn - ta, 3), "cores": round((cpu_n - cpu_a) / max(tn - ta, 1e-9), 3),
           "run_wall_s": round(tn - t0, 3), "run_cpu_s": round(cpu_n - c0, 3),
           "col_steps": {c.name: c.steps for c in cols}, "collect": {}}
    for c in cols:
        now, was = c.timing(), col_t[c.name]
        row["collect"][c.name] = {k: v if k in ("slots", "gomaxprocs") else round(v - was.get(k, 0), 3)
                                  for k, v in now.items()}
        col_t[c.name] = now
    who = next((c.answerer for c in cols if c.answerer is not None), None)
    if who is not None:   # exp 368: since the start
        row["answers_total"] = {"device": str(who.device), **who.timing()}
    log.write(json.dumps(row) + "\n")
    log.flush()
    print(json.dumps(row), flush=True)
    if dump is None:
        return
    g = a["game"].astype(np.int64)
    act = a["act"].astype(np.int64)
    order = np.argsort(g, kind="stable")  # rows of a game keep their recorded order
    gs, acts = g[order], act[order]
    cut = np.flatnonzero(np.diff(gs)) + 1
    for gid, mv in zip(np.split(gs, cut), np.split(acts, cut)):
        if not len(gid) or int(gid[0]) not in results:
            continue
        w, code, turns = results[int(gid[0])]
        h = np.uint64(1469598103934665603)
        for x in mv.tolist():  # FNV-1a over the move indices
            h = np.uint64((int(h) ^ (x & 0xFFFF)) * 1099511628211 & 0xFFFFFFFFFFFFFFFF)
        for k, v in (("game", gid[0]), ("winner", w), ("code", code), ("turns", turns), ("moves", len(mv)),
                     ("acthash", h)):
            dump[k].append(np.array([v], np.uint64 if k == "acthash" else np.int64))


class Collector(threading.Thread):
    """One search-mode Env playing on its own thread (the Go calls release the GIL). Keeps the learner's record rows
    and finished games' results; pauses while `cap` finished games wait to be taken.

    Exp 272 (row_sample p < 1, --row-sample): each record row is kept with probability p at harvest; every row (kept
    or not) also leaves a light record (game, seat, value, seq) so GAE runs over whole games (take() puts the finished
    games' light records in self.last_light; kept rows carry their seq). p = 1: exactly the old path."""

    ROW_KEYS = ("glo_f", "glo_i", "game", "seat", "ntok", "nopt")

    def __init__(self, name, env: Env, offset: int, cap: int, peek: bool, row_sample: float = 1.0, seed: int = 0,
                 rounds: int = 1):
        super().__init__(daemon=True, name=name)
        self.rounds = rounds  # exp 331 (--rounds): search steps played per call into the engine
        self.env, self.offset, self.cap, self.peek = env, offset, cap, peek
        self.row_sample = row_sample
        self.rng = np.random.default_rng(seed)
        self.light, self.n_light_small, self.last_light = [], 0, None
        # exp 205: look-ahead rows keep their sampling offsets V(o)/tau (up to ~1/tau) in tgt: float16 would round
        # them by ~0.01 nats; the plain recipe keeps float16 (memory)
        self.tgt_dtype = np.float16
        self.lock = threading.Lock()
        self.chunks, self.results = [], {}
        self.n_small = 0  # trailing chunks not yet merged (CHUNK_COMPACT)
        self.swaps = []
        self.halt = False
        self.error = None
        self.token_table = False  # --token-table: rows name their tokens in a table (token_table.py)
        self.answerer = None  # exp 368 (--card-answers): gpu_answers.Answerer for an env made with "ask"
        self.lands = LandDrops()
        self.steps = 0
        # exp 282 timing (logging only): wall seconds inside env.search_step (Go plays), in _harvest (Python copies
        # rows; includes waiting for the GIL), this thread's CPU in _harvest, and asleep at the cap; games finished
        self.t_step = self.t_harvest = self.cpu_harvest = self.t_capped = self.t_answer = 0.0
        self.n_games = 0
        self.old_loops = False  # --time-loops: this update counts land drops the way it was done before exp 325

    def swap(self, model_id, path):
        with self.lock:
            self.swaps.append((model_id, str(path)))

    def finished(self):
        with self.lock:
            return len(self.results)

    def _harvest(self, obs):
        rb = self.env.rbuf
        idx = np.nonzero(rb["record"] > 0)[0]
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        if len(idx) == 0 and len(ends) == 0:
            return
        ch = lt = None
        all_idx = idx
        if len(idx) and self.row_sample < 1:  # exp 272: light records of every row, heavy rows for the kept ones
            seq = _seq_block(len(idx))
            lt = {"game": obs["game"][idx] + self.offset, "seat": obs["seat"][idx].astype(np.int8),
                  "value": rb["val"][idx].copy(), "seq": seq}
            keep = self.rng.random(len(idx)) < self.row_sample
            idx, kseq = idx[keep], seq[keep]
        if len(idx):
            ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
            T, O = int(ntok.max()), int(nopt.max())
            tm = np.arange(T)[None] < ntok[:, None]
            om = np.arange(O)[None] < nopt[:, None]
            ch = {"tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16),
                  "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
                  "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16),
                  "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
                  "tgt": rb["target"][idx, :O][om].astype(self.tgt_dtype),
                  "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
                  "game": obs["game"][idx] + self.offset, "seat": obs["seat"][idx].astype(np.int8),
                  "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16),
                  "act": rb["act"][idx].astype(np.int16), "logp": rb["logp"][idx].copy(),
                  "value": rb["val"][idx].copy(), "rec": rb["record"][idx].astype(np.int8),
                  "rootq": rb["rootq"][idx].copy(), **deck_rows(obs, idx)}
            if self.peek:
                pb = self.env.pbuf
                ch["opp_deck"] = pb["opp_deck"][idx].copy()
                ch["opp_hand"] = pb["opp_hand"][idx].astype(np.int16)
                ch["opp_seen"] = pb["opp_seen"][idx].astype(np.int16)
                if "own_lib" in pb:  # exp 272: top library cards (training-only critic inputs)
                    ch["own_lib"] = pb["own_lib"][idx].astype(np.int16)
                    ch["opp_lib"] = pb["opp_lib"][idx].astype(np.int16)
            if lt is not None:
                ch["seq"] = kseq
        if ch is not None and self.row_sample >= 1 and not self.old_loops:   # exp 325's faster count, by the engine's own game ids as see()
            self.lands.see_packed({**{k: ch[k] for k in ("nopt", "opt_i", "seat", "glo_f")}, "game": ch["game"] - self.offset}, ch["act"])
        elif len(all_idx):
            self.lands.see(obs, all_idx, rb["act"][all_idx])
        if ch is not None and self.token_table:   # the rows of search_reset(): the rest come through _store_rounds
            token_table.pack(ch)
        with self.lock:
            if lt is not None:
                self.light.append(lt)
                self.n_light_small += 1
                if self.n_light_small >= CHUNK_COMPACT:
                    self.light[-self.n_light_small:] = [_concat(self.light[-self.n_light_small:])]
                    self.n_light_small = 0
            if ch is not None:
                self.chunks.append(ch)
                self.n_small += 1
                if self.n_small >= CHUNK_COMPACT:  # exp 201 memory: millions of tiny arrays cost ~3 GB in malloc
                    c0 = self.chunks[-self.n_small:]  # the newest small chunks, merged in order (rows unchanged)
                    self.chunks[-self.n_small:] = [{k: np.concatenate([c[k] for c in c0]) for k in c0[0]}]
                    self.n_small = 0
            for i in ends:
                self.results[int(obs["end_game"][i]) + self.offset] = (
                    int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_turns"][i]))
            self.n_games += len(ends)

    def _store_rounds(self, rows, ends):
        """Exp 331: _harvest for Env.search_rounds(), whose rows come packed."""
        if rows is not None:
            if self.old_loops:
                loops_325.old_see(self.lands, rows, rows["act"])
            else:
                self.lands.see_packed(rows, rows["act"])  # by the engine's own game ids, as _harvest does
            rows["game"] += self.offset
            if self.token_table:
                token_table.pack(rows)
        game, winner, code, turns = (x.tolist() for x in ends)
        with self.lock:
            if rows is not None:
                self.chunks.append(rows)
                self.n_small = 0  # already hundreds of rows: _harvest's merging of tiny chunks starts afresh
            for g, w, c, t in zip(game, winner, code, turns):
                self.results[g + self.offset] = (w, c, t)
            self.n_games += len(game)

    def run(self):
        try:
            env = self.env
            if self.answerer is not None:
                return self._run_ask(env)
            obs = env.search_reset()
            self._harvest(obs)
            while not self.halt:
                with self.lock:
                    swaps, self.swaps = self.swaps, []
                for m, p in swaps:
                    env.set_go_net(m, p)
                if len(self.results) >= self.cap:
                    t = time.perf_counter()
                    time.sleep(0.02)
                    self.t_capped += time.perf_counter() - t
                    continue
                t = time.perf_counter()
                if self.rounds > 1:
                    rows, ends = env.search_rounds(self.rounds)
                    t1, c1 = time.perf_counter(), time.thread_time()
                    self.t_step += t1 - t
                    self.steps += self.rounds
                    self._store_rounds(rows, ends)
                    self.t_harvest += time.perf_counter() - t1
                    self.cpu_harvest += time.thread_time() - c1
                    continue
                obs = env.search_step()
                t1, c1 = time.perf_counter(), time.thread_time()
                self.t_step += t1 - t
                self.steps += 1
                if obs["active"].any():
                    raise RuntimeError("a row asks Python for an answer: every model must have a Go network")
                self._harvest(obs)
                self.t_harvest += time.perf_counter() - t1
                self.cpu_harvest += time.thread_time() - c1
        except Exception as ex:  # surfaced by the main thread
            self.error = ex

    def _run_ask(self, env):
        """Exp 368 (--card-answers): PyTorch answers model 0's positions in batches (Env.step_ask); the engine logs
        the rows and ends as search_rounds does. New weights arrive through Answerer.update(), not set_go_net.
        t_step is this thread inside the engine, t_answer inside the Answerer, waiting for its turn on the card included."""
        env.search_reset()
        calls = 0
        while not self.halt:
            with self.lock:
                swaps, self.swaps = self.swaps, []
            for m, p in swaps:
                if m != 0:  # model 0 has no Go network here: one would take the answers back from PyTorch
                    env.set_go_net(m, p)
            if len(self.results) >= self.cap:
                t = time.perf_counter()
                time.sleep(0.02)
                self.t_capped += time.perf_counter() - t
                continue
            t = time.perf_counter()
            ob = env.step_ask(env.ask_min)
            t1 = time.perf_counter()
            self.t_step += t1 - t
            self.steps += 1
            if ob is None:  # the deals ran out
                break
            if np.any(ob["model"] != 0):
                raise RuntimeError("a position asks for model 1: --card-answers covers self-play collectors only")
            got = self.answerer.answer(ob)
            t2, c2 = time.perf_counter(), time.thread_time()
            self.t_answer += t2 - t1
            env.ask_answer(*got)
            calls += 1
            if calls % 16 == 0:
                self._store_rounds(*env.take_ask())
            self.t_harvest += time.perf_counter() - t2
            self.cpu_harvest += time.thread_time() - c2
        self._store_rounds(*env.take_ask())

    def timing(self) -> dict:
        """Exp 282: cumulative collector timing (logging only); the library's lockstep totals when it has them."""
        d = {"step_s": self.t_step, "harvest_s": self.t_harvest, "harvest_cpu_s": self.cpu_harvest,
             "capped_s": self.t_capped, "steps": self.steps, "games": self.n_games}
        if self.answerer is not None:
            d["answer_s"] = self.t_answer
        ls = self.env.lockstep()
        if ls:
            d.update(settle_s=ls["SettleNs"] / 1e9, slot_run_s=ls["SlotRunNs"] / 1e9, rounds=ls["Rounds"],
                     slots=ls["Slots"], gomaxprocs=ls["GoMaxProcs"])
        return d

    def take_chunks(self):
        """Exp 244 (--lean-rows): take() without building the batch: (chunks, results); gather_update() then copies
        every collector's finished rows once, straight into the update's arrays."""
        with self.lock:
            chunks, results = self.chunks, self.results
            self.chunks, self.results = [], {}
            self.n_small = 0
            light, self.light, self.n_light_small = self.light, [], 0
        self._take_light(light, results)
        return chunks, results

    def _take_light(self, light, results):
        if self.row_sample < 1:  # exp 272: the finished games' light records; the rest wait for their games
            self.last_light = None
            if light:
                lt = _concat(light)
                fin_l = np.isin(lt["game"], np.fromiter(results.keys(), np.int64, len(results)))
                if not fin_l.all():
                    with self.lock:
                        self.light.insert(0, {k: v[~fin_l] for k, v in lt.items()})
                self.last_light = {k: v[fin_l] for k, v in lt.items()}

    def take(self):
        """Rows of finished games (as one Batch) and their results; rows of unfinished games stay."""
        with self.lock:
            chunks, results = self.chunks, self.results
            self.chunks, self.results = [], {}
            self.n_small = 0
            light, self.light, self.n_light_small = self.light, [], 0
        self._take_light(light, results)
        if not chunks:
            return None, results
        # exp 221 memory: concatenate key by key, dropping each chunk's array as it is copied, so the transient extra
        # is one key's rows rather than a second copy of the whole update (221-C was shed at 14.3 GB). Same rows, same
        # order: training is unchanged.
        a = {}
        for k in list(chunks[0]):
            parts = [c.pop(k) for c in chunks]
            a[k] = parts[0] if len(parts) == 1 else np.concatenate(parts)
            del parts
        del chunks  # exp 201 memory: hold one copy of the update's rows, not two
        b = Batch(a)
        fin = np.isin(a["game"], np.fromiter(results.keys(), np.int64, len(results)))
        if fin.all():  # the usual case: no copy
            return b, results
        done, rest = _split_consume(b, fin)  # exp 221 memory: = b.select(fin), b.select(~fin) without a 2nd copy
        del a, b
        if rest.n:
            with self.lock:
                self.chunks.insert(0, rest.a)
        # results of games whose rows are all here (a game with no learner rows still counts as played)
        return (done if done.n else None), results


class EvalWorker(threading.Thread):
    """Plays the head-to-head checks against the init model on the CPU in the background, so the training loop
    never waits for them (exp 076). One at a time, in order."""

    def __init__(self, make_model, ref_model, decks, deals, threads, device="cpu", extra=None):
        super().__init__(daemon=True, name="eval")
        self.extra = extra  # Env extra for the checks (exp 193: the input layout)
        self.make, self.ref, self.decks, self.deals, self.threads = make_model, ref_model, decks, deals, threads
        self.device = device  # 098 follow-up: "cuda" plays the checks on a GPU that idles while games are made
        self.q, self.out, self.cv = [], [], threading.Condition()
        self.busy = False
        self.start()

    def submit(self, upd, state):
        with self.cv:
            self.q.append((upd, state))
            self.cv.notify()

    def done(self):
        with self.cv:
            out, self.out = self.out, []
        return out

    def drain(self):
        with self.cv:
            while self.q or self.busy:
                self.cv.wait()
            out, self.out = self.out, []
        return out

    def run(self):
        torch.set_num_threads(self.threads)
        while True:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                upd, state = self.q.pop(0)
                self.busy = True
            m = self.make().to(self.device)
            m.load_state_dict(state)
            m.eval()
            m.set_cache()
            try:
                with torch.no_grad():
                    hh = head_to_head(m, self.ref, self.decks, self.deals, self.device, extra=self.extra)
            except Exception as ex:  # exp 239: a failed check must not leave busy set (drain() would wait forever)
                print(f"[eval] check at update {upd} failed: {ex}", flush=True)
                hh = {"score": float("nan"), "ci95": float("nan"), "error": str(ex)}
            with self.cv:
                self.out.append((upd, hh))
                self.busy = False
                self.cv.notify_all()


def gae(a, results, lam):
    """Advantages and λ-returns per (game, seat) row sequence; reward +1 win, -1 loss, 0 draw/stall/cap (as train.py).

    Exp 333: one pass backwards over plain Python lists. Reading numpy arrays one element at a time cost 0.5 to 0.8 s an
    update on an L4, with the GPU idle. Not whole-array numpy: it lets go of Python's one lock at every step and waits to get
    it back while the collector threads run (several times slower than this in that case). Same bits as the loop it replaced
    (organic/test_325_gae.py)."""
    v = a["value"].astype(np.float64)
    key = a["game"].astype(np.int64) * 2 + a["seat"].astype(np.int64)
    order = np.argsort(key, kind="stable")
    n = len(v)
    ks, vs = key[order].tolist(), v[order].tolist()
    out = [0.0] * n   # in sorted order
    run = nxt = 0.0
    prev = None
    for j in range(n - 1, -1, -1):
        k, x = ks[j], vs[j]
        if k != prev:   # this sequence's last row
            prev = k
            g, s = divmod(k, 2)
            w, code, _ = results[g]
            R = 0.0 if (code != END_NATURAL or w < 0) else (1.0 if w == s else -1.0)
            run = R - x
        else:
            run = nxt - x + lam * run
        out[j] = run
        nxt = x
    adv = np.empty(n)
    adv[order] = out
    return adv.astype(np.float32), (adv + v).astype(np.float32)


def sampled_gae(lights, a, results, lam):
    """Exp 272 (--row-sample): GAE over every row of the finished games (the collectors' light records: game, seat,
    value, seq), then the advantages and returns of the kept rows a (matched by seq). Same numbers the kept rows get
    from gae() over the unsampled batch. Returns (adv, ret, rows in all games)."""
    lt = _concat(lights) if lights else {"game": np.zeros(0, np.int64), "seat": np.zeros(0, np.int8),
                                         "value": np.zeros(0, np.float32), "seq": np.zeros(0, np.int64)}
    o = np.argsort(lt["seq"], kind="stable")  # seq is handed out in harvest order: each game's rows in play order
    lt = {k: v[o] for k, v in lt.items()}
    adv_l, ret_l = gae(lt, results, lam)
    pos = np.searchsorted(lt["seq"], a["seq"]) if len(o) else np.zeros(0, np.int64)
    if len(a["seq"]) and (len(pos) != len(a["seq"]) or pos.max() >= len(o)
                          or not np.array_equal(lt["seq"][pos], a["seq"])):
        raise RuntimeError("row sampling: a kept row has no light record")
    return adv_l[pos], ret_l[pos], len(o)


class Aux(nn.Module):
    """Training-only outputs on the model's summary vector (the value head's input): opponent main colours, hand."""

    def __init__(self, model: Model, n_cards: int):
        super().__init__()
        d2 = 2 * model.cfg.d
        self.colours = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, 32))
        self.hand = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, n_cards))
        # exp 174: the opponent's unseen cards (hand + library) as a distribution over the pool (--aux-lib)
        self.lib = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, n_cards))
        self.deck_cnt = None  # [n_decks, n_cards] card counts of every training deck (set by main with --aux-lib)
        self._x = {}
        model.value.register_forward_pre_hook(lambda m, inp: self._x.__setitem__("x", inp[0]))

    def forward(self):
        x = self._x["x"]
        return self.colours(x), self.hand(x)

    def library(self):
        return self.lib(self._x["x"])


def unseen_target(deck_cnt, opp_deck, opp_seen):
    """Exp 174: the opponent's unseen cards (deck minus what the decider has seen) as a distribution over pool card + 1
    [rows, n_cards]; seen cards are pool card + 1 (0 empty). Training-only: built from the real game (peek.go)."""
    t = deck_cnt[opp_deck].copy()
    rows = np.repeat(np.arange(len(opp_seen)), opp_seen.shape[1])
    np.subtract.at(t, (rows, opp_seen.reshape(-1).astype(np.int64)), 1.0)
    t[:, 0] = 0
    np.maximum(t, 0, out=t)
    tot = t.sum(1, keepdims=True)
    return t / np.maximum(tot, 1)


def padded(a, key, off, rows, O, fill=0.0):
    """A ragged per-option array as [len(rows), O]."""
    nopt = a["nopt"][rows].astype(np.int64)
    out = np.full((len(rows), O), fill, np.float32)
    om = np.arange(O)[None] < nopt[:, None]
    out[om] = a[key][_ranges(off[rows], nopt)]
    return out


def look_stats(a, off, share, envs):
    """Exp 205 (logging only): how the look moved this update's games. spread: mean max - min of V(o)/tau over a looked
    row's options (it grows if the value output feeds on itself through the look); look_ms / looks / skipped are
    cumulative over the run."""
    o = off[:-1]
    sp = (np.maximum.reduceat(a["tgt"], o) - np.minimum.reduceat(a["tgt"], o)).astype(np.float64)
    looked = np.add.reduceat((a["tgt"] != 0).astype(np.int64), o) > 0
    n = sum(e.get("LookDec", 0) for e in envs)
    return {"share": round(share, 4), "spread": round(float(sp[looked].mean()), 4) if looked.any() else 0.0,
            "looks": n, "skipped": sum(e.get("LookSkip", 0) for e in envs),
            "look_ms": round(sum(e.get("LookNanos", 0) for e in envs) / max(n, 1) / 1e6, 2)}


STAT_KEYS = ("kl_raw", "pi_loss", "ce", "v_loss", "entropy", "ref_kl", "aux_col", "aux_hand", "clip", "aux_lib",
             "id_kl", "id_v", "ent_played")
# decision kinds (glo_i[:, 0]; as organic/policy_look.py); per-kind entropy sums ride after STAT_KEYS in the stat vector
KINDS = ("none", "priority", "attackers", "blockers", "target", "modes", "choose", "trig-order", "mulligan")
NK = 16
MULLIGAN = KINDS.index("mulligan")
NSTAT = len(STAT_KEYS) + NK
_COMPILED = {}  # exp 300 (--compile): recorded graphs, kept from update to update


def _compiled(args):
    """Exp 300: the compiled chunk runner for these settings (compiled_learner.py), refusing what it doesn't cover."""
    if not (getattr(args, "data_device", 0) and getattr(args, "chunk_backward", False)):
        raise ValueError("--compile needs --data-device and --chunk-backward")
    if (getattr(args, "look_tau", 0) > 0 or getattr(args, "packed", 0)
            or getattr(args, "split_cost", 0.0) > 0 or getattr(args, "cpu_share", 0.0) > 0
            or getattr(args, "prep_ahead", 0)):
        raise ValueError("--compile: not with --look-tau, --packed, --split-cost, --cpu-share or --prep-ahead")
    if getattr(args, "amp", "none") != "none" and (not getattr(args, "compile", 0) or getattr(args, "board", 0) or getattr(args, "ref_beta", 0)
                                                   or getattr(args, "id_consist", 0)):
        raise ValueError("--amp: with --compile, without --board, --ref-beta and --id-consist")
    key = (args.clip, args.vf, args.search_w, args.minibatch, args.len_chunks, getattr(args, "search_norm", "searched"),
           getattr(args, "pick_rows", 0), bool(getattr(args, "few_ops", False)), getattr(args, "board", 0.0), getattr(args, "ref_beta", 0.0),
           getattr(args, "id_consist", 0.0), getattr(args, "pad_step", 0), getattr(args, "amp", "none"))
    if not getattr(args, "compile", 0):   # exp 332: --few-ops alone
        from few_ops import Grouped
        return Grouped()
    if key not in _COMPILED:
        if getattr(args, "few_ops", False):
            from few_ops import FewOps as Kind
        else:
            from compiled_learner import Compiled as Kind
        _COMPILED[key] = Kind(args, NK)
    return _COMPILED[key]


_ID_ANCHOR = None  # exp 219 arm A (--id-anchor): a frozen copy of the starting network, set by main()


def _host_part(cx, part, obs=True):
    """Exp 260: the host side of one length chunk: its observation arrays (Batch.tensors_host / packed_host) and
    per-row targets, numpy only and no random draws, so a worker thread can build the next minibatch's while the
    device runs this one (--prep-ahead). The device side (_part_loss) is the same either way."""
    a, args, batch = cx["a"], cx["args"], cx["batch"]
    pk = getattr(args, "packed", 0)   # exp 273: real tokens only, attention in pk length buckets
    srch, kind = cx["srch"][part], cx["kind"][part]
    O = -(-int(a["nopt"][part].max()) // 8) * 8   # the logits' width in both layouts (checked in _part_loss)
    hp = {"O": O, "act": a["act"][part].astype(np.int64), "raw": cx["raw_rows"][part], "srch": srch,
          "old": a["logp"][part], "adv": cx["adv"][part], "vt": cx["vt"][part], "kind": kind,
          "alpha": cx["alpha"][kind]}
    if getattr(args, "look_tau", 0) > 0 or srch.any():
        hp["tgt"] = padded(a, "tgt", batch.opt_off, part, O)
    if obs:
        hp["ob"] = batch.packed_host(part, pk, split_cost=getattr(args, "split_cost", 0.0)) if pk \
            else batch.tensors_host(part)
    return hp


def _host_parts(cx, parts):
    return [_host_part(cx, p) for p in parts]


def explore_weight(a, x):
    """--explore-mull X (exp 328, finding 6): the engine draws a mulligan decision from (1 - X) x the network's odds + X x an even
    draw, but the row keeps the network's own odds p, as if the network had chosen. The row's importance weight,
    p / ((1 - X) p + X / options), puts that right: the average policy gradient is then the one of games without exploration.
    logp stays the network's own, so PPO's clipping and the KL still measure how far the network moved. 1 on every other row.
    The weight only removes the bias. It doesn't make a move the network has given up more likely: --ent-floor does that."""
    w = np.ones(len(a["logp"]), np.float32)
    m = (a["glo_i"][:, 0] == MULLIGAN) & (a["nopt"] > 1) & (a["rec"] == 2)
    p = np.exp(a["logp"][m].astype(np.float64))
    w[m] = p / ((1 - x) * p + x / a["nopt"][m])
    return w


def lr_at(upd, updates, lr, end, tail=1.0, shape="line"):
    """--lr-end: update upd's step size. tail 1: a line from lr at update 0 towards end at `updates` (exp 201)."""
    start = updates * (1 - tail)
    x = max(0.0, (upd - start) / (updates - start))
    if shape == "cosine":
        x = (1 - np.cos(np.pi * x)) / 2
    return float(lr + (end - lr) * x)


def pick_odds(a, adv, ret, frac, vf, cap=0.0, w_pol=1.3, w_val=0.3, floor=0.02):
    """Exp 307 (--pick-rows F): each row's chance of being learned from in one pass; mean = frac. A kept row's loss is
    multiplied by 1 / its chance, so every minibatch's expected gradient is the one all rows would give.
    The chance grows with an estimate of the row's gradient at the start of the update: policy |adv| * (1 - odds of the
    played move), value |ret - value|, plus a floor (all known before learning; adv as the loss uses it, normalised).
    cap: no weight above this (every row keeps at least a 1/cap chance); 0: no limit."""
    pol = w_pol * np.abs(adv) * (1 - np.exp(np.minimum(a["logp"].astype(np.float64), 0)))
    val = w_val * 2 * vf * np.abs(ret - a["value"].astype(np.float64))
    s = np.sqrt(pol ** 2 + val ** 2 + floor ** 2)
    lo_q = 1.0 / cap if cap else 0.0
    if not lo_q < frac < 1:
        raise ValueError(f"--pick-rows {frac} with --pick-cap {cap}: needs 1/cap < share < 1")
    if not np.isfinite(s).all():
        raise ValueError("--pick-rows: a row's score is not finite")
    lo, hi = 0.0, 1.0 / s.min()  # at hi every chance is 1
    for _ in range(60):
        c = (lo + hi) / 2
        if np.clip(c * s, lo_q, 1).mean() > frac:
            hi = c
        else:
            lo = c
    return np.clip(hi * s, lo_q, 1)


def fixed_groups(rows, size):
    """Exp 339 (--pick-group): the kept rows, shortest first, in groups of exactly size rows. The first group is filled up in front with copies
    of the shortest rows, which _part_loss gives no weight. Returns the groups and how many rows are such copies."""
    pad = -len(rows) % size
    return list(np.concatenate([np.resize(rows, pad), rows]).reshape(-1, size)), pad


def _part_loss(mdl, cards, part, dev, cx, hp=None):
    """Summed losses of one length chunk on one device; every sum is divided by the whole minibatch's counts, so
    chunk losses (on any device) add up to the minibatch loss exactly. hp: the chunk's host arrays when a worker
    built them ahead (exp 260); None builds them here."""
    a, args, batch = cx["a"], cx["args"], cx["batch"]
    n_rows, cnt_raw, cnt_s, cnt_aux = cx["n_rows"], cx["cnt_raw"], cx["cnt_s"], cx["cnt_aux"]
    dd = cx.get("dd")   # exp 206: the update's rows live on the device (--data-device)
    if dd is not None:
        idx = dd.rows(part)
        ob = dd.ob(part, idx)
        hp = {"O": ob["opt_i"].shape[1], "srch": cx["srch"][part]}
        if hp["srch"].any():
            hp["tgt"] = padded(a, "tgt", batch.opt_off, part, hp["O"])
    elif hp is None:
        pk = getattr(args, "packed", 0)   # exp 273: real tokens only, attention in pk length buckets
        ob = batch.packed(part, dev, pk, split_cost=getattr(args, "split_cost", 0.0)) if pk \
            else batch.tensors(part, dev)
        hp = _host_part(cx, part, obs=False)
    else:
        ob = batch.upload(hp["ob"], dev)

    def up(k):   # one per-row array of this chunk on the device
        return dd.row(k, idx) if dd is not None else torch.from_numpy(hp[k]).to(dev)
    amp = getattr(args, "amp", "none")
    if amp != "none":
        with torch.autocast(device_type=str(dev).split(":")[0], dtype=getattr(torch, amp)):
            logits, value = mdl(ob, cards=cards)
        logits, value = logits.float(), value.float()
    else:
        logits, value = mdl(ob, cards=cards)
    O = logits.shape[1]
    assert O == hp["O"], (O, hp["O"])
    valid = torch.isfinite(logits)
    logp = torch.log_softmax(logits, -1).masked_fill(~valid, 0)
    p = logp.exp() * valid
    act = up("act")
    lp = logp.gather(1, act[:, None]).squeeze(1)
    mraw = up("raw")
    ms = up("srch")
    if getattr(args, "look_tau", 0) > 0:
        # exp 205: raw moves were sampled from softmax(logits + V/tau) with the offsets stored in tgt; the PPO ratio
        # is the shifted policy's (the offsets are fixed numbers, so the gradient flows through the logits only)
        off = torch.from_numpy(hp["tgt"]).to(dev)
        lplay = torch.log_softmax(logits + off, -1).masked_fill(~valid, 0)
        lp = lplay.gather(1, act[:, None]).squeeze(1)
    # PPO on raw rows
    old = up("old")
    ratio = torch.exp(lp - old)
    A = up("adv")
    pi = -torch.min(ratio * A, ratio.clamp(1 - args.clip, 1 + args.clip) * A)
    # exp 307: a picked row stands for 1 / its chance rows, in the loss and in every logged statistic
    rw = None if cx.get("rw") is None else (dd.row("rw", idx) if dd is not None else torch.from_numpy(cx["rw"][part]).to(dev))
    if rw is not None and cx.get("pad") and part is cx["pad"][0]:   # exp 339: the first cx["pad"][1] rows only fill the group
        rw = rw * torch.from_numpy((np.arange(len(part)) >= cx["pad"][1]).astype(np.float32)).to(dev)
    if rw is not None:
        pi = pi * rw
    pi_sum = (pi * mraw).sum()
    loss = pi_sum / cnt_raw
    # search targets on searched rows
    ce_sum = torch.zeros((), device=dev)
    if hp["srch"].any():  # host-side check: no device sync
        tg = torch.from_numpy(hp["tgt"]).to(dev)
        keep = (tg < 0) & valid
        pd = p.detach()
        mass = 1 - (pd * keep).sum(1, keepdim=True)
        target = torch.where(keep, pd, tg.clamp(min=0) * mass)
        ce = -(target * logp).sum(1)
        ce_sum = (ce * ms).sum()
        ce_denom = n_rows if getattr(args, "search_norm", "searched") == "all" else cnt_s
        loss = loss + args.search_w * ce_sum / ce_denom
    v_row = (value - up("vt")) ** 2
    ent_row = -(p * logp).sum(1)  # the network's own odds
    if rw is not None:
        v_row, ent_row = v_row * rw, ent_row * rw
    v_sum = v_row.sum()
    ent_sum = ent_row.sum()
    # exp 205: the bonus acts on the odds that were played. On the network's own odds it would push on alone wherever
    # the look settles the move (no PPO gradient there), and flatten the network as 173's targets did.
    ent_play = -(lplay.exp() * valid * lplay).sum(1) if getattr(args, "look_tau", 0) > 0 else ent_row
    ent_bonus = ent_play if getattr(args, "look_ent", "played") == "played" else ent_row
    kind = up("kind")
    alpha = up("alpha")  # = args.ent on every row unless --ent-floor
    loss = loss + (args.vf * v_sum - (alpha * ent_bonus).sum()) / n_rows
    rk_sum = torch.zeros((), device=dev)
    ref = cx["ref"]
    if ref is not None and args.ref_beta > 0:
        with torch.no_grad():
            rl, _ = ref(ob, cards=cx.get("ref_cards"))
            rlogp = torch.log_softmax(rl, -1).masked_fill(~valid, 0)
        rk_sum = (p * (logp - rlogp)).sum() if rw is None else ((p * (logp - rlogp)).sum(1) * rw).sum()
        loss = loss + args.ref_beta * rk_sum / n_rows
    ac_sum = ah_sum = torch.zeros((), device=dev)
    aux = cx["aux"]
    if aux is not None and args.aux > 0:
        cl, hl = aux()
        ycol = torch.from_numpy(cx["deck_main"][a["opp_deck"][part]]).to(dev)
        ac_sum = nn.functional.cross_entropy(cl, ycol, reduction="sum")
        hand = torch.from_numpy(a["opp_hand"][part].astype(np.int64)).to(dev)
        has = (hand > 0).any(1)
        if has.any():
            ah_sum = hand_loss(hl[has], hand[has]) * has.sum()
        loss = loss + args.aux * (ac_sum / n_rows + ah_sum / cnt_aux)
    board = cx.get("board")
    if board is not None:  # exp 327 (--board): the outputs that predict how the board turns out
        loss = loss + args.board * board.chunk_loss(dd, part, idx, n_rows)
    al_sum = torch.zeros((), device=dev)
    if aux is not None and getattr(args, "aux_lib", 0) > 0:  # exp 174
        tgt = torch.from_numpy(unseen_target(aux.deck_cnt, a["opp_deck"][part], a["opp_seen"][part])).to(dev)
        al_sum = -(tgt * torch.log_softmax(aux.library(), -1)).sum()
        loss = loss + args.aux_lib * al_sum / n_rows
    # exp 219 arm C (--id-consist): the same rows read again with some per-card vectors left out (cx["cards_m"]);
    # that reading is pulled toward this one's move odds and value (both held fixed), so the rules features learn to
    # carry the play while the ordinary PPO step above is untouched.
    ik_sum = iv_sum = torch.zeros((), device=dev)
    cm = cx.get("cards_m")
    if cm is not None:
        lm, vm = mdl(ob, cards=cm)
        logpm = torch.log_softmax(lm.float(), -1).masked_fill(~valid, 0)
        if _ID_ANCHOR is not None:  # arm A: the target is the frozen starting network's full reading, not the
            with torch.no_grad():   # learner's own (arm C's two readings drifted down together)
                la, va = _ID_ANCHOR(ob, cards=_ID_ANCHOR._cards)
                tlogp = torch.log_softmax(la.float(), -1).masked_fill(~valid, 0)
                tp, tv = tlogp.exp() * valid, va.float()
        else:
            tp, tlogp, tv = p.detach(), logp.detach(), value.detach()
        ik, iv = tp * (tlogp - logpm), (vm.float() - tv) ** 2
        if rw is not None:
            ik, iv = ik * rw[:, None], iv * rw
        ik_sum, iv_sum = ik.sum(), iv.sum()
        loss = loss + args.id_consist * (ik_sum + iv_sum) / n_rows
    with torch.no_grad():  # kept on the device; read once per minibatch (each .item() stalls the GPU queue)
        one = mraw if rw is None else mraw * rw
        cl = (ratio - 1).abs() > args.clip
        st = torch.stack([((old - lp) * one).sum(), pi_sum / cnt_raw, ce_sum / cnt_s, v_sum / n_rows,
                          ent_sum / n_rows, rk_sum / n_rows, ac_sum / n_rows, ah_sum / cnt_aux,
                          (cl & mraw if rw is None else cl * one).sum() / cnt_raw, al_sum / n_rows,
                          ik_sum.detach() / n_rows, iv_sum.detach() / n_rows, ent_play.sum() / n_rows]).float()
        st = torch.cat([st, torch.zeros(NK, device=dev).index_add_(0, kind, ent_row.detach().float())])
    return loss, st


def _leaves(cards):
    """Exp 244: detached copies of the card encoder's output (leaves that collect their gradient in .grad)."""
    return None if cards is None else tuple(c.detach().requires_grad_(c.requires_grad) for c in cards)


def _surrogate(pairs, dev):
    """Exp 244: sum(out * out_leaf.grad) over the card-encoder outputs whose detached leaves gathered gradient in the
    per-chunk backwards. Its backward() sends exactly that gradient through the card encoder (d/dW of sum(c(W) * g) is
    g * dc/dW), once per minibatch. None when no leaf took gradient."""
    sur = None
    for src, leaf in pairs:
        if src is None:
            continue
        for c, lf in zip(src, leaf):
            if lf.grad is not None and c.requires_grad:
                t = (c * lf.grad).sum()
                sur = t if sur is None else sur + t
    return sur


def _run_parts(mdl, cards, parts, dev, cx, chunk_bw, hps=None):
    """The minibatch's length chunks: losses (summing to the minibatch loss) and their backward; returns the summed
    stats. chunk_bw (exp 244, --chunk-backward): each chunk's backward runs as soon as its loss is built, on detached
    leaf copies of the card vectors, and one closing backward takes the summed card-vector gradient through the card
    encoder. The device then holds one chunk's graph at a time instead of all of them, so memory no longer grows with
    the rows per minibatch and fewer, longer chunks fit. Same gradients as the one joint backward up to float order
    (organic/verify_244.py checks it). Off: the joint backward, as before. hps: the chunks' host arrays built ahead
    (exp 260), else None."""
    sts = torch.zeros(NSTAT, device=dev)
    hps = hps or [None] * len(parts)
    if not chunk_bw:
        loss_mb = torch.zeros((), device=dev)
        for part, hp in zip(parts, hps):
            loss, pst = _part_loss(mdl, cards, part, dev, cx, hp)
            loss_mb = loss_mb + loss
            sts = sts + pst
        loss_mb.backward()  # one pass: the chunks share the card encoder's graph
        return sts
    cm = cx.get("cards_m")
    leaf, leaf_m = _leaves(cards), _leaves(cm)
    cxl = dict(cx, cards_m=leaf_m) if cm is not None else cx
    comp = cx.get("comp")  # exp 300 (--compile)
    if comp is not None and hasattr(comp, "parts"):   # exp 332 (--few-ops)
        return comp.parts(mdl, cards, parts, cx, lambda lf, part, cxl: _part_loss(mdl, lf, part, dev, cxl), padded, NSTAT)
    if comp is not None:
        comp.leaves(leaf + (leaf_m or ()))
    for part, hp in zip(parts, hps):
        got = None if comp is None else comp.chunk(mdl, leaf, part, cxl, padded)
        loss, pst = got if got is not None else _part_loss(mdl, leaf, part, dev, cxl, hp)
        (loss if comp is None else comp.scaled(loss)).backward()
        sts = sts + pst.detach()
        del loss, pst
    sur = _surrogate([(cards, leaf), (cm, leaf_m)], dev)
    if sur is not None:
        sur.backward()
    return sts


class CpuTwin:
    """A CPU copy of the model that trains a share of each minibatch in its own thread while the GPU trains the rest
    (exp 076). Its gradients are added to the GPU model's before the one optimizer step, then the new weights are
    copied back, so the result is the same update as training the whole minibatch on one device."""

    def __init__(self, model, threads):
        import copy
        self.m = copy.deepcopy(model).to("cpu")
        self.threads = threads
        self.gp = list(model.parameters())
        self.cp = list(self.m.parameters())

    def pull(self, model):
        with torch.no_grad():
            for c, g in zip(self.cp, self.gp):
                c.copy_(g.detach().to("cpu"))

    def run(self, parts, cx, out):
        try:
            torch.set_num_threads(self.threads)
            for p in self.cp:
                p.grad = None
            self.m.train()
            self.m.clear_cache()
            cards = self.m.cards()
            out["sts"] = _run_parts(self.m, cards, parts, "cpu", cx, getattr(cx["args"], "chunk_backward", False))
        except Exception as ex:  # re-raised by the caller
            out["error"] = ex

    def add_grads(self, dev):
        for c, g in zip(self.cp, self.gp):
            if c.grad is not None:
                cg = c.grad.to(dev)
                g.grad = cg if g.grad is None else g.grad + cg


def _mark_event(dev, idle=False):
    """Exp 260: an event at this point of the device's queue (None on the CPU, where ops run in order anyway).
    idle (exp 368, --idle-wait): on CUDA, waiting for it puts this thread to sleep; CUDA's usual wait keeps a processor busy."""
    d = str(dev)
    try:
        if d.startswith("mps"):
            e = torch.mps.Event()
        elif d.startswith("cuda"):
            e = torch.cuda.Event(blocking=idle)
        else:
            return None
        e.record()
        return e
    except Exception:  # noqa: BLE001 - no events here: _wait_event falls back to a full sync
        return "sync"


def _wait_event(e, dev):
    if e is None:
        return
    if isinstance(e, str):
        d = str(dev)
        if d.startswith("mps"):
            torch.mps.synchronize()
        elif d.startswith("cuda"):
            torch.cuda.synchronize()
        return
    e.synchronize()


def update(model, aux, ref, opt, batch, adv, ret, deck_main, args, dev, twin=None, alpha=None, board=None):
    """board: exp 327's outputs with this update's targets already in them (board_327.BoardHeads.take), or None."""
    a = batch.a
    n = batch.n
    model.train()
    model.clear_cache()
    rec = a["rec"].astype(np.int64)
    raw_rows = rec == 2
    if args.adv_norm and raw_rows.any():
        m, s = adv[raw_rows].mean(), adv[raw_rows].std() + 1e-8
        adv = (adv - m) / s
    if getattr(args, "explore_mull", 0) > 0:   # after the normalising, so that no other row changes
        adv = adv * explore_weight(a, args.explore_mull)
    vt = ret.copy()
    srch = rec == 1
    if args.value_blend > 0 and srch.any():
        q = 2 * a["rootq"][srch].astype(np.float32) - 1
        vt[srch] = (1 - args.value_blend) * ret[srch] + args.value_blend * q
    if twin is not None and (aux is not None or ref is not None):
        raise ValueError("the CPU twin trains plain PPO / search targets only (no aux outputs, no reference pull)")
    st = {k: 0.0 for k in ("pi_loss", "ce", "v_loss", "entropy", "kl", "ref_kl", "aux_col", "aux_hand", "clip",
                           "aux_lib", "id_kl", "id_v", "ent_played")}
    stop = False
    kind_all = np.minimum(a["glo_i"][:, 0].astype(np.int64), NK - 1)
    if alpha is None:
        alpha = np.full(NK, args.ent, np.float32)
    ent_k, cnt_k = np.zeros(NK), np.zeros(NK)
    params = list(model.parameters()) + (list(aux.parameters()) if aux is not None else [])
    cpu_share = getattr(args, "cpu_share", 0.0) if twin is not None else 0.0
    # exp 260: --prep-ahead builds the next minibatch's host arrays in a worker thread while this one runs on the
    # device; --sync-depth D reads the stats once per epoch instead of once per minibatch, with the host at most D
    # minibatches ahead of the device (one event per minibatch). Same ops in the same order: the same update.
    ahead, depth = bool(getattr(args, "prep_ahead", 0)), int(getattr(args, "sync_depth", 0))
    idle = bool(getattr(args, "idle_wait", 0))   # exp 368
    if (ahead or depth) and twin is not None:
        raise ValueError("--prep-ahead / --sync-depth run without the CPU twin")
    pick, pick_q, pick_st = float(getattr(args, "pick_rows", 0) or 0), None, None
    if pick:   # exp 307
        if (twin is not None or aux is not None or srch.any() or ahead or getattr(args, "packed", 0)
                or getattr(args, "look_tau", 0) > 0 or not raw_rows.all()):
            raise ValueError("--pick-rows: plain self-play PPO only (no search targets, aux outputs, CPU "
                             "twin, --prep-ahead, --packed, --look-tau)")
        pick_q = pick_odds(a, adv, vt, pick, args.vf, getattr(args, "pick_cap", 0.0))
        pick_w = (1 / pick_q).astype(np.float32)
        mt = np.random.get_state()  # seeded from the shuffles' generator without advancing it: same shuffles as without
        prng = np.random.default_rng([307, int(mt[2]), *map(int, mt[1][:8])])
        pick_st = {"kept": 0, "rows": 0, "max_w": 0.0}
        # --deck-pool2: the second set's games carry ids from 1 << 39 (main()); each set's kept share is logged
        pick_set = set_of(a["game"]) if "game" in a else np.zeros(len(pick_q), np.int64)
        n_set = max(2, int(pick_set.max()) + 1)
        pick_by = np.zeros((n_set, 2), np.int64)   # [first or second pool][rows, kept]
    dd = None
    if getattr(args, "data_device", 0):   # exp 206: same rows, same chunks, same maths; only where padding happens
        if twin is not None or ahead or getattr(args, "packed", 0) or getattr(args, "look_tau", 0) > 0:
            raise ValueError("--data-device runs without the CPU twin, --prep-ahead, --packed and --look-tau")
        dd = DeviceRows(batch, dev, act=a["act"].astype(np.int64), raw=raw_rows, srch=srch, old=a["logp"], adv=adv,
                        vt=vt, kind=kind_all, alpha=alpha.astype(np.float32)[kind_all],
                        **({"rw": pick_w} if pick else {}))
    if board is not None:   # exp 327
        if dd is None or pick or aux is not None:
            raise ValueError("--board needs --data-device; not with --pick-rows or --aux")
        board.upload(dd, dev)
    # the gradients a recorded graph adds into (--compile / --few-ops): the network's, and exp 327's outputs' with --board
    gparams = params + list(board.parameters()) if board is not None else params
    comp = None
    if getattr(args, "compile", 0) or getattr(args, "few_ops", False):   # exps 300, 332
        if twin is not None or aux is not None:
            raise ValueError("--compile: plain self-play only (no CPU twin or aux outputs)")
        comp = _compiled(args)
    if getattr(args, "compile", 0):   # the frozen copies inside a recorded graph
        for m in (ref, _ID_ANCHOR if getattr(args, "id_consist", 0) > 0 else None):
            if m is not None:
                if m.cfg.dropout:
                    raise ValueError("--compile with --ref-beta or --id-anchor: the frozen copy has dropout")
                m.train()   # only for encode(), the written-out attention that the graph uses for the network too
    ref_cards = None
    if ref is not None:   # the frozen copy does not change during an update: its card vectors are made once
        with torch.no_grad():
            ref_cards = ref.cards()
    pool = None
    if ahead:
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(1, thread_name_prefix="prep260")
    nmb = [0]

    def take(sv, cnt_raw, kls):  # one minibatch's stats, in minibatch order
        ent_k[:] += sv[len(STAT_KEYS):]
        tot = dict(zip(STAT_KEYS, sv.tolist()))
        kl = tot.pop("kl_raw") / cnt_raw
        tot["kl"] = kl
        kls.append(kl)
        for k in st:
            st[k] += tot[k]
        nmb[0] += 1

    if twin is not None:
        twin.pull(model)
    for epoch in range(args.epochs):
        perm = np.random.permutation(n)
        kls = []
        plan = []  # the epoch's minibatches (host-side bookkeeping only; no random draws)
        for s0 in range(0, n, args.minibatch):
            rows = perm[s0:s0 + args.minibatch]
            if len(rows) < 32:
                continue
            cx = {"dd": dd, "a": a, "args": args, "batch": batch, "adv": adv, "vt": vt, "raw_rows": raw_rows, "srch": srch,
                  "ref": ref, "ref_cards": ref_cards, "aux": aux, "deck_main": deck_main, "n_rows": len(rows), "comp": comp, "board": board,
                  "kind": kind_all, "alpha": alpha.astype(np.float32),
                  "cnt_raw": max(int(raw_rows[rows].sum()), 1), "cnt_s": max(int(srch[rows].sum()), 1),
                  "cnt_aux": max(int((a["opp_hand"][rows] > 0).any(1).sum()), 1) if aux is not None else 1}
            cnt_k += np.bincount(kind_all[rows], minlength=NK)
            chunks = args.len_chunks
            if pick:  # exp 307: the counts above stay the whole minibatch's; fewer chunks of about the same size
                cx["rw"] = pick_w
                m = len(rows)
                kept = rows[prng.random(m) < pick_q[rows]]
                if not len(kept):  # only a tiny last minibatch can come up empty: no step
                    continue
                all_rows, rows = rows, kept
                chunks = max(1, round(chunks * len(rows) / m))
                pick_st["kept"] += len(rows)
                pick_st["rows"] += m
                pick_by[:, 0] += np.bincount(pick_set[all_rows], minlength=n_set)
                pick_by[:, 1] += np.bincount(pick_set[rows], minlength=n_set)
                pick_st["max_w"] = max(pick_st["max_w"], float(pick_w[rows].max()))
            if comp is not None and comp.rows:  # exp 300: chunks of at most the recorded graph's rows
                chunks = -(-len(rows) // comp.rows)
            # the CPU's share: every k-th row of the length order, so both devices see the same length mix
            n_cpu = int(round(len(rows) * cpu_share))
            if n_cpu >= 32:
                take_ = np.zeros(len(rows), bool)
                take_[np.linspace(0, len(rows) - 1, n_cpu).round().astype(int)] = True
                cpu_rows, rows = rows[take_], rows[~take_]
            else:
                cpu_rows = rows[:0]
            rows = rows[np.argsort(a["ntok"][rows], kind="stable")]
            sc = getattr(args, "split_cost", 0.0)
            if sc > 0 and not getattr(args, "packed", 0) and len(rows):  # exp 259: chunk boundaries by cost
                parts = np.split(rows, np.cumsum(cost_split(a["ntok"][rows], chunks, sc, 16, att=False))[:-1])
            else:
                parts = [p for p in np.array_split(rows, max(1, min(chunks, len(rows)))) if len(p)]
            if pick and getattr(args, "pick_group", 0):
                parts, n_pad = fixed_groups(rows, args.pick_group)
                cx["pad"] = (parts[0], n_pad)
            plan.append((cx, cpu_rows, parts))
        if comp is not None and epoch == 0:
            comp.start(a, [p for _, _, parts in plan for p in parts])
        pend, evs = [], []
        fut = pool.submit(_host_parts, plan[0][0], plan[0][2]) if (pool is not None and plan) else None
        for i, (cx, cpu_rows, parts) in enumerate(plan):
            hps = None
            if fut is not None:
                hps = fut.result()
                fut = pool.submit(_host_parts, plan[i + 1][0], plan[i + 1][2]) if i + 1 < len(plan) else None
            opt.zero_grad(set_to_none=True)
            if board is not None:
                board.opt.zero_grad(set_to_none=True)
            if comp is not None:
                comp.begin(gparams)
            out, th = {}, None
            if len(cpu_rows):
                cpu_rows = cpu_rows[np.argsort(a["ntok"][cpu_rows], kind="stable")]
                cparts = [p for p in np.array_split(cpu_rows, max(1, min(args.len_chunks, len(cpu_rows)))) if len(p)]
                import threading as _th
                th = _th.Thread(target=twin.run, args=(cparts, cx, out), daemon=True)
                th.start()
            cards = comp.cards(model) if hasattr(comp, "cards") else model.cards()
            if getattr(args, "id_consist", 0) > 0:  # exp 219 arm C: this minibatch's draw of left-out vectors
                enc = model.cards
                rate = args.id_drop if args.id_drop > 0 else float(np.random.random())
                enc.id_keep = (torch.rand(enc.ids.weight.shape[0], device=dev) >= rate).float()
                cx["cards_m"] = model.cards()
                enc.id_keep = None
                cx["anchor"] = _ID_ANCHOR
            sts = _run_parts(model, cards, parts, dev, cx, getattr(args, "chunk_backward", False), hps)
            del cards, hps
            if comp is not None:
                comp.end(gparams)
                comp.unscale(opt)
            if th is not None:
                th.join()
                if "error" in out:
                    raise out["error"]
                twin.add_grads(dev)
            torch.nn.utils.clip_grad_norm_(params, args.grad_clip)
            opt.step() if comp is None else comp.opt_step(opt)
            if board is not None:   # its own clip and optimizer: the network's step is the same with detached outputs
                board.step(args.grad_clip)
            if twin is not None:
                twin.pull(model)
            if depth > 0:   # exp 260: stats stay on the device; wait only for the minibatch `depth` back
                pend.append((sts, cx["cnt_raw"]))
                evs.append(_mark_event(dev, idle))
                if len(evs) > depth:
                    _wait_event(evs[-1 - depth], dev)
                    evs[-1 - depth] = None
                continue
            if idle:
                _wait_event(_mark_event(dev, True), dev)
            sv = sts.cpu().numpy()  # the one device sync of the minibatch
            if th is not None:
                sv = sv + out["sts"].numpy()
            take(sv, cx["cnt_raw"], kls)
        if pend:  # exp 260: the epoch's stats in one read, taken in minibatch order (same sums as above)
            svs = torch.stack([x for x, _ in pend])
            if idle:
                _wait_event(_mark_event(dev, True), dev)
            svs = svs.cpu().numpy()
            for sv, (_, c) in zip(svs, pend):
                take(sv, c, kls)
            del pend, evs
        if kls and np.mean(kls) > args.target_kl:
            stop = True
            break
    if pool is not None:
        pool.shutdown(wait=True)
    nmb = nmb[0]
    out = {k: v / max(nmb, 1) for k, v in st.items()}
    out["epochs_done"], out["kl_stop"] = epoch + 1, stop
    if comp is not None:
        out["compile"] = comp.finish()
    if board is not None:
        out["board"] = board.finish()
    if pick:
        out["pick"] = {"kept": round(pick_st["kept"] / max(pick_st["rows"], 1), 4), "max_w": round(pick_st["max_w"], 1)}
        if pick_by[1:, 0].any():
            out["pick"]["by_pool"] = [round(k / max(n, 1), 4) for n, k in pick_by.tolist()]
    out["ent_kind_raw"] = np.where(cnt_k > 0, ent_k / np.maximum(cnt_k, 1), np.nan)
    if str(dev).startswith("mps"):
        torch.mps.empty_cache()
    model.eval()
    return out


SET2 = 1 << 39   # the second set's self-play games carry ids from here; the first set's stay below
SETN = 42        # the third set's (number 2) from 2 << SETN, and so on


def set_of(game):
    """Each game's set (0 for --deck-pool) from its id, as main() hands them out."""
    game = np.asarray(game).astype(np.int64)
    n = game >> SETN
    return np.where(n > 0, n, game >= SET2).astype(np.int64)


def split_shares(total, shares):
    """total slots or games over the sets by their shares: every set after the first gets its rounded share, at least 1."""
    rest = [max(1, int(round(total * s))) for s in shares[1:]]
    return [total - sum(rest), *rest]


def read_pools(path):
    """--pools FILE: [(set, pool.tsv, share of the games)], from
      {"pools": [{"set": "mh3", "share": 0.5}, {"set": "fdn", "share": 0.2, "floor": 0.1, "pool": "draft-zero/data/bo1-fdn/pool.tsv"}]}
    Shares are made to add up to 1. floor (for a set the network must not forget): the least it gets; what that takes comes from the other
    sets, in proportion. Without pool, the set's own in the register of formats (formats.py)."""
    def stop(why):
        raise SystemExit(f"--pools {path}: {why}")
    cfg = json.loads(Path(path).read_text())
    sets = cfg.get("pools") or stop('needs "pools"')
    if unknown := (set(cfg) - {"pools", "what"}) | {k for s in sets for k in set(s) - {"set", "pool", "share", "floor"}}:
        stop(f"unknown keys {sorted(unknown)}")
    pools = []
    for s in sets:
        if not s.get("pool"):
            try:
                from formats import train_pool
            except ImportError:
                stop(f"{s['set']} has no pool, and there is no organic/formats.py to look it up in")
        pools.append(str(s.get("pool") or train_pool(s["set"])))
    if len({s["set"] for s in sets}) != len(sets) or len(set(pools)) != len(sets):
        stop("a set or a pool is there twice")
    w, low = (np.array([float(s.get(k, 0)) for s in sets]) for k in ("share", "floor"))
    if not (np.isfinite(w).all() and (w >= 0).all() and w.sum() > 0 and (low >= 0).all() and low.sum() < 1):
        stop("shares of 0 or more, and floors that leave room for the rest")
    w = w / w.sum()
    held = np.zeros(len(w), bool)
    while (short := ~held & (w < low - 1e-12)).any():
        held |= short
        free = w[~held].sum()
        if free <= 0:
            stop("no share left beside the floors")
        w = np.where(held, low, w * (1 - low[held].sum()) / free)
    if (w <= 0).any():
        stop("a set gets no games: leave it out, or give it a floor")
    return [(s["set"], p, float(x)) for s, p, x in zip(sets, pools, w)]


def refuse_held_out(paths, listed=None):
    """The odd rivals that only judge (organic/rivals/held_out.json) must never be trained against."""
    f = Path(listed or Path(__file__).with_name("rivals") / "held_out.json")
    held = {r["sha256"]: r["name"] for r in json.loads(f.read_text())["rivals"]} if f.exists() else {}
    for p in paths:
        if name := held.get(hashlib.sha256(Path(p).read_bytes()).hexdigest()):
            raise SystemExit(f"--pool-paths {p} is '{name}', a rival kept for judging only ({f})")


def pool_plan_fault(slots, games, g_pool, cap_self, share2):
    """Exp 348: why these shares can't be played, or "". An env with no slots writes outside its buffers in the engine, and an env
    left out while its games are still counted makes every update wait for ever. share2: 0 with one deck pool, a list of every set's
    share with --pools."""
    g_self = slots - g_pool
    if g_self and not g_pool and cap_self < games:
        return f"--pool-share gives the frozen opponent no slot out of {slots}: raise --slots or --pool-share"
    shares = share2 if isinstance(share2, (list, tuple)) else [1 - share2, share2] if share2 else [1.0]
    if len(shares) > 1 and (g_pool or len(shares) > 2):
        for who, g in (("self-play", g_self), ("the frozen opponent", g_pool)):
            if g and split_shares(g, shares)[0] < 1:
                return f"these shares leave one deck pool no slot out of {g} for {who}: raise --slots or change the shares"
        for who, c in (("self-play", cap_self), ("the frozen opponent", games - cap_self)):
            if c and split_shares(c, shares)[0] < 1:
                return f"these shares leave one deck pool no game out of {c} for {who}: raise --games or change the shares"
    return ""


def sac_switches(args) -> dict:
    """The engine settings of --sac-mana and --sac-treasure, by model id; nothing when both are off."""
    out = {}
    for flag, key in (("--sac-mana", "sac_mana"), ("--sac-treasure", "sac_treasure")):
        if not getattr(args, key):
            continue
        if not args.all_options:
            raise SystemExit(f"{flag} needs --all-options")
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if f'json:"{key}"'.encode() not in lib.read_bytes():  # the bare name is in older libraries too, inside other words
            raise SystemExit(f"{flag}: {lib} does not know {key} and would ignore it")
        out[key] = [True, True]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--inputs", type=int, default=0, help="exp 193: input layout to train on (0: the init's; 2: the "
                    "repaired inputs, library 193). The init is relabelled (same weights) and every Env encodes it")
    ap.add_argument("--init", default=str(ROOT / "organic/runs/055-wide/final.pt"))
    ap.add_argument("--init-go", default=str(ROOT / "organic/runs/069-speed/a3.orgw"),
                    help="the init model's Go export (the first past copy)")
    ap.add_argument("--deck-pool", default=str(POOL_TSV))
    ap.add_argument("--deck-pool2", default="", help="exp 221: a second set's deck pool (pool.tsv); every update's "
                    "self-play games are split between the two pools by --share2 (needs ORGANIC_SET naming a pool that "
                    "holds both sets' cards, e.g. fdnblb). In-training checks stay on --deck-pool's held-out decks")
    ap.add_argument("--pools", default="", metavar="FILE", help="any number of sets instead of --deck-pool, --deck-pool2 and --share2: a JSON "
                    "file with each set's deck pool and weight, and a floor for old sets (read_pools). With two sets: the same games as "
                    "those three. The first set's held-out decks serve the small checks during training")
    ap.add_argument("--share2", type=float, default=0.5, help="exp 221: share of each update's games on --deck-pool2")
    ap.add_argument("--games", type=int, default=1000, help="finished games per update")
    ap.add_argument("--slots", type=int, default=256, help="games in flight (all envs)")
    ap.add_argument("--seed", type=int, default=1)
    # PPO (055's settings)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--minibatch", type=int, default=2048)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--vf", type=float, default=0.5)
    ap.add_argument("--ent", type=float, default=0.01)
    ap.add_argument("--lam", type=float, default=0.95)
    ap.add_argument("--target-kl", type=float, default=0.03)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--len-chunks", type=int, default=8, help="length chunks per minibatch (076: 8 is ~12%% faster than 4)")
    ap.add_argument("--lean-rows", action="store_true",
                    help="exp 244: build each update's rows with one copy (no per-collector batch, no join copy) and "
                         "drop the previous update's arrays before waiting; same rows, same order")
    ap.add_argument("--token-table", action="store_true", help="less memory, same numbers: rows name their card descriptions in one table of the "
                    "different ones (token_table.py; about 0.6 KB a row for 4.6). Needs --lean-rows, --data-device and --rounds above 1")
    ap.add_argument("--fast-gather", type=int, default=0, metavar="N",
                    help="exp 206: with --lean-rows, copy each update's rows with N threads and one index per row mask "
                         "(same arrays, byte for byte; 0 = the copy as before)")
    ap.add_argument("--chunk-backward", action="store_true",
                    help="exp 244: backward per length chunk (one chunk's graph on the device at a time; same gradients)")
    ap.add_argument("--mem-trace", type=float, default=0.0,
                    help="exp 244: sample footprint/MPS every S seconds; each log row gets per-phase peaks (0 = off)")
    ap.add_argument("--malloc-relief", action="store_true",
                    help="exp 244: return the C allocator's free pages to the OS after each take and update")
    ap.add_argument("--fused-adam", action="store_true", help="exp 273: Adam(fused=True), kept through a loaded "
                    "optimizer state (learner_opts.load_opt_state)")
    ap.add_argument("--nb-copies", action="store_true", help="exp 273: non-blocking CPU -> device copies (250)")
    ap.add_argument("--pack-cards", action="store_true", help="the learner computes only the filled places of the card tables (packed_cards.py): "
                    "the same numbers but for rounding, and a save goes on with or without it")
    ap.add_argument("--sdpa", action="store_true", help="exp 273: training attention through "
                    "F.scaled_dot_product_attention (250); acting is unchanged")
    ap.add_argument("--embed-select", action="store_true", help="exp 300: the lookup tables' gradient through "
                    "index_select instead of embedding_dense_backward (fewer GPU kernels on CUDA); same values")
    ap.add_argument("--packed", type=int, default=0, metavar="K",
                    help="exp 273 stage 2: pack each length chunk's real tokens (no [B, T] padding) with attention in "
                    "K length buckets (Model.forward_packed); use with --len-chunks 1. 0 = off")
    ap.add_argument("--split-cost", type=float, default=0.0, metavar="LAM", help="exp 259: choose the length "
                    "boundaries by cost instead of equal row counts: with --packed, at most K attention buckets "
                    "minimising cells + LAM per bucket; else at most --len-chunks chunks minimising padded token "
                    "slots (+ attention) + LAM per chunk (rollout.cost_split). 0 = equal counts")
    ap.add_argument("--compile", action="store_true", help="exp 300: each chunk's forward, loss and backward as one "
                    "recorded graph (torch.compile, CUDA graphs): rows are padded to fixed shapes and what doesn't fit "
                    "runs as before. Same training. Needs --data-device and --chunk-backward")
    ap.add_argument("--data-device", action="store_true", help="exp 206: the update's rows are copied to the training "
                    "device once and padded there (CUDA; ~1.5 GB for 2,000 games). Same update")
    ap.add_argument("--prep-ahead", action="store_true", help="exp 260: build the next minibatch's host arrays in a "
                    "worker thread while the device runs this one (same update)")
    ap.add_argument("--few-ops", action="store_true", help="exp 332: gradients added in one grouped operation a "
                    "chunk; with --compile also rows padded inside the recorded graph and the card encoder compiled. Same "
                    "training. Needs --data-device and --chunk-backward")
    ap.add_argument("--sync-depth", type=int, default=0, metavar="D", help="exp 260: read the loss stats once per "
                    "epoch, the host at most D minibatches ahead of the device (same update; 0 = one sync per "
                    "minibatch, as before)")
    ap.add_argument("--idle-wait", action="store_true", help="exp 368: while the learner waits for the graphics card its thread sleeps, so "
                    "that self-play has the processor. Same training. For machines with few processors; best with --sync-depth 1 or 2")
    ap.add_argument("--pad-step", type=int, default=0, metavar="S", help="exp 369: with --compile, a padding length for every multiple of S "
                    "tokens that a chunk needs (8 is what was counted), in place of three or four lengths. Same training, less padding; each "
                    "length is compiled once, at the start. 0: off")
    ap.add_argument("--amp", choices=("none", "bfloat16", "float16"), default="none", help="exp 369: with --compile, the network runs in "
                    "16-bit numbers in the learning step (bfloat16: L4 and newer; float16, with a loss scale: T4). Card encoder, losses, "
                    "weights and optimizer stay in 32-bit. Other rounding than without")
    ap.add_argument("--pick-rows", type=float, default=0.0, metavar="F", help="exp 307: learn from about this share of "
                    "each minibatch's rows, picked by how much they can teach and weighted so the average gradient is "
                    "unchanged (0: every row)")
    ap.add_argument("--pick-cap", type=float, default=0.0, metavar="W", help="exp 307: with --pick-rows, no row's weight "
                    "above this (rows with little to teach are then kept a little more often; 0: no limit)")
    ap.add_argument("--pick-group", type=int, default=0, metavar="G", help="exp 339: with --pick-rows, learn in groups of exactly "
                    "G rows (0: --len-chunks groups of about equal size, a new size every minibatch). The first group is filled up with rows "
                    "of no weight: the same update. For Macs, whose graphics library keeps memory for every new size")
    ap.add_argument("--adv-norm", type=int, default=1)
    ap.add_argument("--incoming-targets", action="store_true",
                    help="add messages to the visible objects targeted by the stack")
    # additions
    ap.add_argument("--own-deck", action="store_true",
                    help="exp 099: grow the deck-list input (zero-initialised) onto a checkpoint without it")
    ap.add_argument("--playout", type=int, default=0, help="play-outs per candidate on searched decisions (0: off)")
    ap.add_argument("--playout-frac", type=float, default=0.25)
    ap.add_argument("--playout-max-p", type=float, default=0.0,
                    help="exp 135 targeted search: moves whose top policy probability is below this are searched at "
                         "--playout-frac, the rest at --playout-frac-hi (0: off, --playout-frac alone)")
    ap.add_argument("--playout-frac-hi", type=float, default=0.0)
    ap.add_argument("--playout-async", action="store_true",
                    help="exp 135: a searching game steps out of the lockstep so the others keep playing (needs a "
                         "library with playout_async)")
    stoprule.add_args(ap)  # exp 126 stop rule for training search too (default on; --stop-z 0: full search as 074)
    ap.add_argument("--playout-rows", type=int, default=16)
    ap.add_argument("--collectors", type=int, default=1,
                    help="exp 173: split the self-play slots over this many envs, one collector thread each")
    ap.add_argument("--collect-only", action="store_true",
                    help="exp 282 bench: make each update's games and log their timing, but never train (no step, no "
                         "checkpoint, no eval); the run exits after --updates")
    ap.add_argument("--collect-dump", default=None,
                    help="exp 282 parity: with --collect-only, write each finished game's result and a hash of its "
                         "recorded moves to this .npz (games of every update)")
    ap.add_argument("--collectors2", type=int, default=1,
                    help="exp 282: split the --deck-pool2 slots the same way (1: one env, as before). Same games per "
                         "update and pool share; the games themselves come from other seeds")
    ap.add_argument("--settle-share", type=float, default=0.0,
                    help="exp 173: with --playout-async, a search step waits until this share of live slots have rows")
    ap.add_argument("--settle-ms", type=int, default=50, help="exp 173: ... but no longer than this")
    ap.add_argument("--playout-workers", type=int, default=None,
                    help="goroutines stepping one game's play-out rows (0: --go-threads; default: 0 with CORES set, "
                    "else 1). Results do not depend on it. With 1 a searching game runs on one core while the others "
                    "wait for it (exp 178 smoke: 1.9 of 8 cores busy; 7.2 with 8)")
    ap.add_argument("--playout-cap", type=int, default=16, help="candidates per searched move (exp 173 Gumbel: k)")
    ap.add_argument("--gumbel", action="store_true",
                    help="exp 173: Gumbel root search on searched moves (Gumbel-top-k candidates, sequential halving "
                         "by g + logit + sigma(Q)) and Gumbel AlphaZero's completed-Q policy target over every option; "
                         "needs a library with playout_gumbel")
    ap.add_argument("--gumbel-c-visit", type=float, default=50.0)
    ap.add_argument("--gumbel-c-scale", type=float, default=1.0)
    ap.add_argument("--tau", type=float, default=0.02, help="play-out choice temperature (the crowned bot's)")
    ap.add_argument("--target-tau", type=float, default=0.05, help="temperature of the search's policy target")
    ap.add_argument("--search-w", type=float, default=1.0)
    ap.add_argument("--search-norm", choices=("searched", "all"), default="searched",
                    help="divide search CE by searched rows in minibatch (default) or all rows (avoids amplifying sparse search)")
    ap.add_argument("--value-blend", type=float, default=0.0)
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--pool-share", type=float, default=0.0)
    ap.add_argument("--pool-paths", nargs="*", default=[],
                    help="exp 175 league: frozen .orgw opponents (e.g. the crowned a3-a6) for the past-copies share; "
                         "learner snapshots (--snap-every) join them")
    ap.add_argument("--pfsp", action="store_true",
                    help="exp 175: pick each update's past copy by x(1-x) on the learner's running score x against it "
                         "(prior 0.5, 4 pseudo-games) instead of uniformly")
    ap.add_argument("--pool-worst", action="store_true",
                    help="pick each update's frozen opponent by (1-x)^2, x as with --pfsp: mostly those the learner scores worst against")
    ap.add_argument("--pool-floor", type=float, default=0.0,
                    help="exp 175: with --pool-paths, this share of picks goes to --pool-paths uniformly (the crowns)")
    ap.add_argument("--snap-every", type=int, default=10,
                    help="updates between past copies added to the pool (0: never; with --pool-share 1 every game is "
                         "against --init-go, frozen: the hunter of exp 077)")
    ap.add_argument("--ref-beta", type=float, default=0.0)
    ap.add_argument("--ref-every", type=int, default=50)
    ap.add_argument("--aux", type=float, default=0.0)
    ap.add_argument("--board", type=float, default=0.0, metavar="W", help="exp 327: training-only outputs predict which "
                    "creatures are still there two turns on, both sides' life and power then, and the final margin "
                    "(board_327.py), with this weight. 0: off, nothing changes. Needs --data-device")
    ap.add_argument("--board-detach", action="store_true", help="exp 327's control: the same outputs learn, but send "
                    "nothing back into the network, which trains as without --board (bit for bit unless --compile or --few-ops)")
    ap.add_argument("--aux-lib", type=float, default=0.0,
                    help="exp 174: weight of a training-only output predicting the opponent's unseen cards (hand + "
                         "library) over the pool; the target is their real deck minus what the decider has seen")
    ap.add_argument("--look-tau", type=float, default=0.0,
                    help="exp 205: self-play raw moves sample from logits + V(o)/tau, V(o) the learner's value one "
                         "decision after option o on --look-k re-dealt worlds (library with exp 205's look training); "
                         "the PPO ratio uses the shifted policy, the offsets stored per row (0: off)")
    ap.add_argument("--look-k", type=int, default=4, help="exp 205: re-dealt worlds per option")
    ap.add_argument("--look-extra", default="",
                    help="exp 205: JSON Config keys of the look-ahead player (look_ext, look_ext_rule, look_rule, ...), "
                         "both seats; refused when the library does not know a key")
    ap.add_argument("--look-share-min", type=float, default=0.5,
                    help="exp 205: stop after update 0 if a smaller share of raw rows carries look offsets")
    ap.add_argument("--look-ent", choices=["played", "net"], default="played",
                    help="exp 205: the entropy bonus acts on the played odds softmax(logits + V/tau), or on the "
                         "network's own odds (the bonus then flattens the network where the look settles the move)")
    ap.add_argument("--ent-stop", default="",
                    help="exp 205: 'NET,PLAYED': stop when the entropy (nats) of the network's own odds or of the played "
                         "odds is that much above --ent-base for two updates running (173 failed by flattening); "
                         "writes RUN/ENT_STOP")
    ap.add_argument("--ent-base", default="",
                    help="exp 205: JSON file with the starting entropies: read if present, else written at update 0")
    ap.add_argument("--row-sample", type=float, default=1.0,
                    help="exp 272: keep each record row with this probability (GAE still over whole games; pair with "
                         "a larger --games for the same learner rows). 1: every row, as before")
    ap.add_argument("--self-open-rules", action="store_true",
                    help="exp 272: exp 200's opening rules (--open-rule / --bottom-rule) decide every self-play seat's "
                         "first keep-or-redraw and its bottoming, as a8 plays (rule-made choices are not training rows). "
                         "The rules read the network's own value and vectors; they were fitted on a7")
    ap.add_argument("--card-answers", action="store_true",
                    help="exp 368 stage B: PyTorch on --train-device answers the self-play collectors' positions in "
                         "batches instead of the Go network on the processors (needs a library with org_step_ask). "
                         "Collectors that play past copies keep the Go network. Off by default; not yet run on a card. "
                         "Best with about 64 games a collector (--slots, --collectors, --collectors2): their questions share batches")
    ap.add_argument("--answer-device", default="", metavar="DEV",
                    help="with --card-answers: the device that answers (cuda:1; auto: the second card if there is one). Default: --train-device")
    ap.add_argument("--rounds", type=int, default=1, metavar="K",
                    help="exp 331: the engine plays K self-play steps per call, its games not waiting for each other or "
                         "for Python in between (needs a library with org_step_rounds). Same games and rows; new weights "
                         "arrive at a K-step boundary. 1: one step per call, as before")
    ap.add_argument("--open-rule", default="organic/runs/200-mulligan/open_fit/open_rule.json")
    ap.add_argument("--bottom-rule", default="organic/runs/200-mulligan/bottom_fit/bottom_rule.json")
    ap.add_argument("--explore-mull", type=float, default=0.0,
                    help="exp 080: share of model 0's mulligan decisions drawn uniformly in training games (needs "
                    "liborganic-078 or later); the row keeps the policy's own log-prob, and explore_weight() corrects for the draw")
    ap.add_argument("--ent-floor", type=float, default=0.0,
                    help="exp 080 refresh: per decision kind, keep mean entropy >= f x mean log(options) by raising "
                    "that kind's entropy weight (0: off, plain loss)")
    ap.add_argument("--ent-max", type=float, default=0.3, help="largest per-kind entropy weight")
    ap.add_argument("--ent-rate", type=float, default=0.5, help="step of the per-kind weight's log per update")
    ap.add_argument("--ent-min-rows", type=int, default=200, help="rows of a kind needed to adjust its weight")
    ap.add_argument("--cpu-share", type=float, default=0.0,
                    help="share of each minibatch trained on a CPU copy in parallel (076: ~4%% faster; memory-bound)")
    ap.add_argument("--cpu-threads", type=int, default=4)
    ap.add_argument("--eval-threads", type=int, default=4, help="torch threads of the background eval (capped by "
                    "the CORES budget)")
    ap.add_argument("--eval-device", default="cpu", help="device of the background checks (cuda: the training GPU, "
                    "which idles while CPU-bound self-play makes games; frees the CPU for self-play)")
    # devices, evals, stops
    ap.add_argument("--train-device", default="mps" if torch.backends.mps.is_available() else "cpu")  # cpu on Kaggle/Linux (173-GT died on mps)
    ap.add_argument("--threads", type=int, default=None, help="torch threads (default 2; with CORES set and "
                    "--train-device cpu, the budget)")
    ap.add_argument("--go-threads", type=int, default=None, help="goroutines per searching game for its play-out rows "
                    "(default: CORES if set, else 1; organic/cores.py)")
    ap.add_argument("--play-nice", type=int, default=int(os.environ.get("PLAY_NICE") or 0), metavar="N",
                    help="exp 304: the game engine's threads at nice N (1-19; Linux; 0 = off), so the learner's thread "
                    "gets a CPU first (organic/play_nice.py). Same games and rows. Default: PLAY_NICE, else 0")
    ap.add_argument("--all-options", action="store_true",
                    help="exp 249: both seats are also offered the plays their untapped lands pay that the menu leaves "
                    "out (Fishing Pole, Phlage's escape, ...). Changes the games. Needs a library with exp 249")
    ap.add_argument("--keep-hand", action="store_true",
                    help="exp 328: both seats tap lands so that as many cards of the hand as possible can still be "
                    "cast. Changes the games. Needs a library with exp 328")
    ap.add_argument("--sac-mana", action="store_true",
                    help="both seats may sacrifice an Eldrazi Spawn on its own, for its mana, whenever they have priority. "
                    "Changes the games. Needs --all-options and a library with sac_mana")
    ap.add_argument("--sac-treasure", action="store_true",
                    help="the same for a Treasure. Needs --all-options and a library with sac_treasure")
    ap.add_argument("--eval-every", type=int, default=10)
    ap.add_argument("--eval-pairs", type=int, default=100)
    ap.add_argument("--eval-seed", type=int, default=777)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--cpu-hours", type=float, default=26.0)
    ap.add_argument("--updates", type=int, default=10**9)
    ap.add_argument("--lr-end", type=float, default=-1.0,
                    help="exp 201: the step falls in a line from --lr at update 0 to this at --updates (update u trains "
                    "at lr + (lr_end - lr) * u / updates); -1: constant")
    ap.add_argument("--lr-tail", type=float, default=1.0, metavar="F",
                    help="with --lr-end: the step stays at --lr and falls only over the last F of --updates (1: over the whole run)")
    ap.add_argument("--lr-shape", choices=("line", "cosine"), default="line", help="with --lr-end: how the step falls")
    ap.add_argument("--time-loops", action="store_true", help="2.4c of the 27 Dec review: half of the updates use the row-by-row "
                    "gae() and land-drop loops from before exps 325 and 333 (same numbers, only slower), and every row logs its time; "
                    "read with organic/loops_325.py. Off: the faster ones, as before")
    ap.add_argument("--id-drop", type=float, default=0.0,
                    help="exp 219: share of pool cards whose learned per-card vector is left out, re-drawn every "
                         "update; the games of an update and its training step use the same draw (0: off)")
    ap.add_argument("--id-drop-every", type=int, default=1, metavar="K", help="with --id-drop: a new draw every K updates (1: every update)")
    ap.add_argument("--id-drop-lag", type=int, default=0, metavar="L",
                    help="with --id-drop: the training step leaves out what the export L updates back left out. An update's games are "
                         "mostly played while the update before it learns, so with 0 nearly every row is learned under another draw than "
                         "the one it was played with (what spoiled exp 219's arm D); 1 puts that right")
    ap.add_argument("--id-consist", type=float, default=0.0,
                    help="exp 219 arm C: weight of a second reading of every training row with per-card vectors left "
                         "out (share --id-drop, or a fresh uniform share per minibatch when --id-drop is 0), pulled "
                         "toward the full reading's move odds and value. Games are played with every vector.")
    ap.add_argument("--id-anchor", action="store_true",
                    help="exp 219 arm A: with --id-consist, the left-out reading is pulled toward the frozen starting "
                         "network's full reading instead of the learner's own")
    ap.add_argument("--ckpt-tail", type=int, default=0,
                    help="exp 201: also save a checkpoint after each of the last N updates (no extra evals)")
    ap.add_argument("--plateau", type=int, default=8)
    ap.add_argument("--plateau-window", type=int, default=5)
    ap.add_argument("--plateau-delta", type=float, default=0.01)
    args = ap.parse_args()
    sets = read_pools(args.pools) if args.pools else []
    if sets:
        if args.deck_pool2 or args.deck_pool != str(POOL_TSV):
            ap.error("--pools takes the place of --deck-pool, --deck-pool2 and --share2")
        if args.aux or args.aux_lib or args.playout or args.look_tau:
            ap.error("--pools: not with --aux, --aux-lib, --playout or --look-tau (they know one set's decks)")
        args.deck_pool = sets[0][1]
        if len(sets) > 1:
            args.deck_pool2, args.share2 = sets[1][1], sets[1][2]
    if args.explore_mull and not 0 < args.explore_mull < 1:
        ap.error("--explore-mull: a share between 0 and 1")
    if args.lr_end >= 0 and args.updates >= 10**9:
        ap.error("--lr-end needs --updates")
    if not 0 < args.lr_tail <= 1 or (args.lr_end < 0 and (args.lr_tail != 1 or args.lr_shape != "line")):
        ap.error("--lr-tail: a share above 0 and up to 1; it and --lr-shape need --lr-end")
    if args.id_drop_every < 1 or args.id_drop_lag < 0 or ((args.id_drop_every > 1 or args.id_drop_lag) and (args.id_drop <= 0 or args.id_consist > 0)):
        ap.error("--id-drop-every and --id-drop-lag need --id-drop without --id-consist")
    if args.pick_rows and not (0 < args.pick_rows < 1 and (not args.pick_cap or args.pick_cap * args.pick_rows > 1)):
        ap.error("--pick-rows: a share between 0 and 1, and above 1 / --pick-cap")
    if (args.compile or args.few_ops) and not (args.data_device and args.chunk_backward):
        ap.error("--compile and --few-ops need --data-device and --chunk-backward")
    if (args.compile or args.few_ops) and (args.aux or args.aux_lib or args.look_tau or args.packed or args.prep_ahead
                         or args.cpu_share or args.split_cost):
        ap.error("--compile: not with --aux, --aux-lib, --look-tau, --packed, --prep-ahead, "
                 "--cpu-share or --split-cost")
    if args.pad_step < 0 or args.pad_step and not args.compile:
        ap.error("--pad-step: a positive number, with --compile")
    if args.amp != "none" and (not args.compile or args.board or args.ref_beta or args.id_consist):
        ap.error("--amp: with --compile, without --board, --ref-beta and --id-consist")
    if args.card_answers and (args.playout or args.look_tau or args.aux or args.aux_lib or args.row_sample != 1 or args.self_open_rules):
        ap.error("--card-answers: raw self-play only (no --playout, --look-tau, --aux, --aux-lib, --row-sample or --self-open-rules)")
    if args.answer_device and not args.card_answers:
        ap.error("--answer-device needs --card-answers")
    if args.pack_cards and (args.cpu_share or args.aux or args.aux_lib or args.playout):
        ap.error("--pack-cards: not with --cpu-share, --aux, --aux-lib or --playout")
    if args.pick_cap and not args.pick_rows:
        ap.error("--pick-cap needs --pick-rows")
    if args.pick_group and (not args.pick_rows or args.pick_group < 0 or args.compile or args.few_ops or args.split_cost):
        ap.error("--pick-group: a positive number, with --pick-rows and without --compile, --few-ops and --split-cost")
    if args.board_detach and args.board <= 0:
        ap.error("--board-detach needs --board")
    if args.board < 0:
        ap.error("--board: a weight of 0 or more")
    if args.board and (not args.data_device or args.playout or args.aux or args.aux_lib or args.look_tau
                       or args.packed or args.prep_ahead or args.id_consist or args.cpu_share
                       or args.row_sample < 1 or args.pick_rows):
        ap.error("--board: plain self-play with --data-device only (no --playout, --aux, --aux-lib, "
                 "--look-tau, --packed, --prep-ahead, --id-consist, --cpu-share, --row-sample "
                 "or --pick-rows)")
    if args.pick_rows and (args.playout or args.aux or args.aux_lib or args.look_tau or args.packed
                           or args.prep_ahead or args.cpu_share or args.row_sample != 1):
        ap.error("--pick-rows: plain self-play PPO only (no --playout, --aux, --aux-lib, --look-tau, "
                 "--packed, --prep-ahead, --cpu-share, --row-sample)")
    if not 0 < args.row_sample <= 1:
        raise SystemExit("--row-sample must be in (0, 1]")
    if args.rounds < 1 or args.rounds > 1 and (args.playout or args.look_tau or args.aux or args.aux_lib
                                               or args.row_sample != 1):
        raise SystemExit("--rounds K > 1: raw play only (no --playout, --look-tau, --aux, --aux-lib, --row-sample)")
    if args.token_table and (not (args.lean_rows and args.data_device and args.rounds > 1) or args.few_ops or args.compile or args.row_sample < 1
                             or args.look_tau or args.aux or args.board):
        raise SystemExit("--token-table needs --lean-rows, --data-device and --rounds above 1; not with --compile, --few-ops, --row-sample, --look-tau, --aux or --board")
    if args.fast_gather < 0 or (args.fast_gather and not args.lean_rows):
        raise SystemExit("--fast-gather needs --lean-rows and a thread count of 0 or more")
    if args.all_options:
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"opp_all_options" not in lib.read_bytes():
            raise SystemExit(f"--all-options: {lib} does not know all_options (exp 249) and would ignore it")
    if args.keep_hand:
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"keep_hand" not in lib.read_bytes():
            raise SystemExit(f"--keep-hand: {lib} does not know keep_hand (exp 328) and would ignore it")
    sac = sac_switches(args)
    if args.look_tau > 0:
        if args.playout > 0 or args.pool_share > 0:
            raise SystemExit("--look-tau: self-play without search or pool only (offsets ride in the target array)")
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"look_tau" not in lib.read_bytes():
            raise SystemExit(f"{lib} has no look-ahead player (exp 202/205): it would silently play raw")
        look_extra = json.loads(args.look_extra) if args.look_extra else {}
        for k in look_extra:
            if k.encode() not in lib.read_bytes():
                raise SystemExit(f"--look-extra {k}: {lib} does not know this Config key")
    ent_stop = [float(x) for x in args.ent_stop.split(",")] if args.ent_stop else None
    if ent_stop and (len(ent_stop) != 2 or not args.ent_base):
        raise SystemExit("--ent-stop needs two numbers and --ent-base")

    if args.play_nice:  # before anything loads the library
        play_nice.start(args.play_nice)
    if not go_ok():
        sys.exit("liborganic has no Go network (build gorge-organic after 069)")
    if args.packed and args.incoming_targets:
        sys.exit("--packed does not support --incoming-targets (exp 273)")
    if args.nb_copies:   # exp 273 stage 1 (250's t216_b8all); the CPU twin and acting are unaffected
        learner_opts.patch_nb_copies()
    if args.sdpa:
        learner_opts.patch_sdpa()
    if args.embed_select:
        learner_opts.patch_embed_select(padding=args.few_ops)
    run = Path(args.run)
    (run / "ckpt").mkdir(parents=True, exist_ok=True)
    (run / "go").mkdir(exist_ok=True)
    if args.threads is None and args.train_device != "cpu":
        args.threads = 2  # on a GPU, torch's CPU threads would only compete with the Go self-play
    args.threads = cores.threads(args.threads, old=2)
    args.go_threads = cores.go_threads(args.go_threads, old=1)
    if args.playout_workers is None:
        args.playout_workers = 0 if cores.active() else 1
    if cores.active():
        args.eval_threads = min(args.eval_threads, cores.info()["cores"])
        args.cpu_threads = min(args.cpu_threads, cores.info()["cores"])
    print(f"[cores] train_a4: torch={args.threads} go_threads={args.go_threads} "
          f"playout_workers={args.playout_workers or args.go_threads} eval={args.eval_threads}", file=sys.stderr,
          flush=True)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    dev = args.train_device

    pool = Path(args.deck_pool)
    import deck_lists
    for p in (args.deck_pool, args.deck_pool2, *(s[1] for s in sets[2:])):
        if p:
            deck_lists.check_pool(p)
    prow = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"]
    eval_decks = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "eval"]
    import sealed  # exp 280: training-time evals never see the sealed crowning decks
    eval_decks = sealed.drop(eval_decks)
    def train_decks(path):
        path = Path(path)
        got = [path.parent / "decks" / f"{ln.split(chr(9))[0]}.json" for ln in path.read_text().splitlines()[1:] if ln.split("\t")[1] == "train"]
        if not got:
            raise SystemExit(f"{path}: no training decks")
        return got
    decks2 = []
    more_sets = [(name, train_decks(p), share) for name, p, share in sets[2:]]
    if args.deck_pool2:  # exp 221
        decks2 = train_decks(args.deck_pool2)
        if not 0 < args.share2 < 1:
            raise SystemExit("--share2 must be in (0, 1)")

    layout = {"inputs": args.inputs, "opp_inputs": args.inputs} if args.inputs else {}  # exp 193
    probe = Env(decks[:2], batch=1, extra=layout)
    spec, tables = probe.spec, probe.cards()
    if args.inputs and spec["dims"].get("inputs") != args.inputs:
        raise SystemExit(f"--inputs {args.inputs}: this library does not encode input layouts (exp 193's library does)")
    n_pool = len(spec["names"])
    col = probe.pool_colours(n_pool).astype(np.int64)
    probe.close()

    ck = torch.load(args.init, map_location=dev, weights_only=False)
    cfg = ModelConfig(**ck["cfg"])
    if args.inputs and cfg.inputs != args.inputs:  # exp 193: the init continues on another input layout; same weights
        print(f"[a4] init {args.init} trained on input layout {cfg.inputs}: relabelled to layout {args.inputs}", flush=True)
        cfg.inputs = args.inputs
    add_incoming_targets = args.incoming_targets and not cfg.incoming_targets
    if add_incoming_targets:
        cfg.incoming_targets = True
    add_own_deck = args.own_deck and not cfg.own_deck
    if add_own_deck:
        cfg.own_deck = True
    n_init_params = None
    model = Model(spec, tables, cfg).to(dev)
    if add_incoming_targets:
        ck["state"]["incoming_target.weight"] = model.incoming_target.weight.detach()
    if add_own_deck:  # the new part's fresh (last layer zero) weights; it is registered last, so the init's optimizer
        # state still lines up with the first parameters
        n_init_params = len(list(model.parameters())) - len(list(model.deck.parameters()))
        for k, v in model.state_dict().items():
            if k.startswith("deck."):
                ck["state"][k] = v.detach().clone()
    if cfg.own_deck and "deck_k" not in spec["dims"]:
        raise SystemExit("--own-deck needs a liborganic built with exp 099's deck input (org_bind_deck)")
    model.load_state_dict(ck["state"])
    model.eval()
    if args.pack_cards:
        from packed_cards import pack
        pack(model)
    aux = None
    deck_main = None
    if args.aux > 0 or args.aux_lib > 0:
        aux = Aux(model, n_pool + 1).to(dev)
    if args.aux_lib > 0:  # exp 174: every training deck's card counts, cached beside the run
        cache = run.parent / "deck_counts_train.npy"
        if cache.exists():
            aux.deck_cnt = np.load(cache)
        else:
            aux.deck_cnt = deck_counts({"decks": [str(d) for d in decks]}, spec["names"])
            np.save(cache, aux.deck_cnt)
    if args.aux > 0:
        cache = run.parent / "deck_main_train.npy"
        if cache.exists():
            deck_main = np.load(cache)
        else:
            D = deck_counts({"decks": [str(d) for d in decks]}, spec["names"])
            land = np.concatenate([[False], tables["card_f"][:, 0] > 0])
            deck_main = main_colours(D, col, land)
            np.save(cache, deck_main)
    opt = torch.optim.Adam(list(model.parameters()) + (list(aux.parameters()) if aux is not None else []),
                           lr=args.lr, eps=1e-5, **({"fused": True} if args.fused_adam else {}))
    if ck.get("extra", {}).get("opt"):
        # the init's optimizer state covers the init model's parameters; newly added modules (incoming_target, deck, aux) start fresh
        sd = ck["extra"]["opt"]
        if aux is None and n_init_params is None and not add_incoming_targets:
            learner_opts.load_opt_state(opt, sd)   # exp 273: keeps this run's fused setting, not the saved one's
        else:
            own = opt.state_dict()
            added = ({"incoming_target.weight"} if add_incoming_targets else set()) | (
                {k for k, _ in model.named_parameters() if k.startswith("deck.")} if add_own_deck else set())
            new_state = {}
            old_i = 0
            for new_i, (pname, p) in enumerate(model.named_parameters()):
                if pname in added:
                    continue
                if old_i in sd["state"] and sd["state"][old_i]["exp_avg"].shape == p.shape:
                    new_state[new_i] = sd["state"][old_i]
                old_i += 1
            own["state"] = new_state
            learner_opts.load_opt_state(opt, own)
        for g in opt.param_groups:
            g["lr"] = args.lr
    board = None
    if args.board > 0:  # exp 327: beside the model and its optimizer, neither of which it changes
        from board_327 import BoardHeads
        board = BoardHeads(model, args.board_detach, args.lr).to(dev)
        if ck.get("extra", {}).get("board"):   # a later session goes on with the first one's outputs
            board.load(ck["extra"]["board"])
            board.set_lr(args.lr)   # this leg's rate, not the save's
    ref = None
    if args.ref_beta > 0:
        ref = Model(spec, tables, cfg).to(dev)
        ref.load_state_dict(model.state_dict())
        ref.eval()
    if args.id_anchor:
        if args.id_consist <= 0:
            raise SystemExit("--id-anchor needs --id-consist")
        global _ID_ANCHOR
        _ID_ANCHOR = Model(spec, tables, cfg).to(dev)
        _ID_ANCHOR.load_state_dict(model.state_dict())
        _ID_ANCHOR.eval()
        for p_ in _ID_ANCHOR.parameters():
            p_.requires_grad_(False)
        _ID_ANCHOR.set_cache()
    a3_cpu = Model(spec, tables, cfg).to(args.eval_device)  # the checks' fixed reference (the init model)
    a3_cpu.load_state_dict({k: v.to(args.eval_device) for k, v in ck["state"].items()})
    a3_cpu.eval()
    a3_cpu.set_cache()

    twin = CpuTwin(model, args.cpu_threads) if args.cpu_share > 0 else None
    # exp 219: per-card-vector dropout. One draw per update: it is in force for the export the games play with and
    # for the training step on those games (games in flight across a swap carry a few moves from the draw before,
    # like they carry moves from the weights before). Checkpoints, checks and the final export use every vector.
    id_rng = np.random.default_rng(args.seed + 219)
    id_dropped = [0]

    id_draws = []   # the newest last; --id-drop-lag: the training step goes back to an earlier one

    def draw_id_keep(upd=0):
        if args.id_drop <= 0 or args.id_consist > 0:  # arm C leaves vectors out in the training step only
            return
        if upd % args.id_drop_every == 0:
            w = model.cards.ids.weight
            keep = id_rng.random(w.shape[0]) >= args.id_drop
            id_draws.append((int((~keep).sum()), torch.from_numpy(keep.astype(np.float32)).to(w.device)))
        else:
            id_draws.append(id_draws[-1])
        del id_draws[:-1 - args.id_drop_lag]
        id_dropped[0], model.cards.id_keep = id_draws[-1]
        model.clear_cache()

    def export_whole(path):
        """A copy to play against: every per-card vector in place, whatever is left out at the moment."""
        keep, model.cards.id_keep = model.cards.id_keep, None
        model.clear_cache()
        try:
            return export(model, path)
        finally:
            model.cards.id_keep = keep
            model.clear_cache()

    if args.id_drop > 0 or args.id_consist > 0:
        if model.cards.ids is None:
            raise SystemExit("--id-drop: this model has no per-card vectors")
        if args.cpu_share > 0:
            raise SystemExit("--id-drop is not supported with --cpu-share")
        draw_id_keep()
    learner_go = run / "go" / "learner.orgw"
    export(model, learner_go)
    init_go = args.init_go
    if args.inputs:  # exp 193: model 1 (the init's copy) must carry the same layout label, so export the init as loaded
        if args.pool_paths:
            raise SystemExit("--inputs with an opponent pool is not supported (the pool's nets carry their own layout)")
        init_go = run / "go" / f"init_L{args.inputs}.orgw"
        export_whole(init_go)
    refuse_held_out(args.pool_paths)
    snaps = [str(init_go)] + [str(p) for p in args.pool_paths]
    crowns = [str(p) for p in args.pool_paths]
    pool_score = {}  # exp 175: opponent path -> [learner score sum, games]
    pool_cur = snaps[0]

    # envs: self-play (model 0 both seats) and, with a pool share, past copies (model 1 opposite the learner)
    G = args.slots
    R = args.playout_rows if args.playout > 0 else 0
    def make_env(games, split, seed, dk=None):
        extra = {"search": True, "record": True, "go_net": [str(learner_go), snaps[0]], "go_threads": args.go_threads,
                 "split_seats": split, **layout}
        if args.explore_mull > 0:
            extra["explore_mull"] = args.explore_mull  # exp 080: training-only exploration of mulligan decisions
        if args.self_open_rules:  # exp 272: a8's opening (exp 200 rules) on both models' seats
            extra.update(open_rule=[args.open_rule] * 2, bottom_rule=[args.bottom_rule] * 2)
        if args.playout > 0:
            extra.update(playout=args.playout, playout_rows=R, playout_turns=2, playout_depth=40,
                         playout_tau=args.tau, playout_target_tau=args.target_tau, playout_cap=args.playout_cap,
                         playout_frac=args.playout_frac, playout_workers=args.playout_workers,
                         opp_belief=args.belief, opp_belief_pool=str(POOL_TSV))
            if args.playout_max_p > 0:  # exp 135
                extra.update(playout_max_p=args.playout_max_p, playout_frac_hi=args.playout_frac_hi)
            extra.update(stoprule.config(args))
            if args.playout_async:
                extra["playout_async"] = True
                if args.settle_share > 0:  # exp 173: a search step returns a batch of rows (needs liborganic-173b+)
                    extra.update(settle_share=args.settle_share, settle_ms=args.settle_ms)
        if args.look_tau > 0:  # exp 205: both seats (self-play) look; dealing needs the closed list
            extra.update(look_tau=[args.look_tau, args.look_tau], look_k=args.look_k, opp_belief=args.belief,
                         opp_belief_pool=str(POOL_TSV), **look_extra)
        if args.playout > 0 and args.gumbel:  # exp 173
            extra.update(playout_gumbel=True, gumbel_c_visit=args.gumbel_c_visit, gumbel_c_scale=args.gumbel_c_scale)
        if args.all_options:  # exp 249: model 0's seat and model 1's
            extra.update(all_options=True, opp_all_options=True)
        if args.keep_hand:  # exp 328, by model id
            extra.update(keep_hand=[True, True])
        extra.update(sac)
        ask = args.card_answers and not split  # exp 368: self-play only (model 0 on both seats)
        if ask:
            extra["ask"] = True
            del extra["go_net"]  # model 0 must have no Go network, or it would answer
        env = Env(dk or decks, batch=games * (1 + R), seed=seed, opp=OPP_SELF, extra=extra)
        env.bind_search()
        env.bind_record()
        env.bind_record_act()
        env.ask_min = 0
        if ask:
            env.bind_ask()
            env.ask_min = max(1, games // 2)  # half the games wait before a batch goes to the card
        if args.aux > 0 or args.aux_lib > 0:
            env.bind_peek()
        return env

    g_pool = int(round(G * args.pool_share))
    g_self = G - g_pool
    cap_self = max(1, int(round(args.games * (1 - args.pool_share)))) if g_self else 0
    # --collectors N (exp 173): the self-play slots split over N envs, each on its own collector thread, so one env's
    # Go work runs while Python harvests another's rows (ctypes releases the GIL). Collector 0 keeps the old seed.
    peek = args.aux > 0 or args.aux_lib > 0
    shares = [s for _, _, s in sets] if len(sets) > 1 else [1 - args.share2, args.share2] if decks2 else [1.0]
    bad = pool_plan_fault(G, args.games, g_pool, cap_self, shares if len(shares) > 2 else args.share2 if decks2 else 0.0)
    if bad:
        raise SystemExit(bad)
    cols = []
    g2 = cap2 = 0
    g_more, cap_more = [], []
    if decks2 and g_self:  # exp 221: the second set's share of the self-play slots and of each update's games
        g2, cap2 = max(1, int(round(g_self * args.share2))), max(1, int(round(cap_self * args.share2)))
        if more_sets:
            (g_first, g2, *g_more), (cap_first, cap2, *cap_more) = split_shares(g_self, shares), split_shares(cap_self, shares)
        else:
            g_first, cap_first, g_more, cap_more = g_self - g2, cap_self - cap2, [], []
        g_self, cap_self = g_first, cap_first
    if g_self:
        n_col = max(1, min(args.collectors, g_self))
        for k in range(n_col):
            gk = g_self // n_col + (1 if k < g_self % n_col else 0)
            ck_cap = cap_self // n_col + (1 if k < cap_self % n_col else 0)
            cols.append(Collector("self" if k == 0 else f"self{k}", make_env(gk, False, args.seed + 1000 * k),
                                  k << 36, max(1, ck_cap), peek, args.row_sample, args.seed + 2720 + k, args.rounds))
    if g2:  # exp 282 --collectors2: set2 k > 0 on its own seeds and game ids (1 << 39 + k << 36, below pool's 1 << 40)
        n2 = max(1, min(args.collectors2, g2, 7))
        for k in range(n2):
            gk = g2 // n2 + (1 if k < g2 % n2 else 0)
            ck = cap2 // n2 + (1 if k < cap2 % n2 else 0)
            cols.append(Collector("set2" if k == 0 else f"set2_{k}",
                                  make_env(gk, False, args.seed + 7000 + 100 * k, decks2), (1 << 39) + (k << 36),
                                  max(1, ck), peek, args.row_sample, args.seed + 2727 + 10 * k, args.rounds))
    for i, (gi, capi, (name, decks_i, _)) in enumerate(zip(g_more, cap_more, more_sets), 2):   # --pools: the third set and on
        n_i = max(1, min(args.collectors2, gi, 7))
        for k in range(n_i):
            cols.append(Collector(f"set{i + 1}" + (f"_{k}" if k else ""),
                                  make_env(gi // n_i + (1 if k < gi % n_i else 0), False, args.seed + 7000 * i + 100 * k, decks_i),
                                  (i << SETN) + (k << 36), max(1, capi // n_i + (1 if k < capi % n_i else 0)), peek, args.row_sample,
                                  args.seed + 2727 + 1000 * i + 10 * k, args.rounds))
    gp_more, cp_more = [], []
    if g_pool:
        cap_pool, gp2 = args.games - cap_self - cap2 - sum(cap_more), 0
        if decks2:  # exp 348: games against the frozen opponent on both sets too; before, all of them were on --deck-pool
            (_, gp2, *gp_more), (_, cp2, *cp_more) = split_shares(g_pool, shares), split_shares(cap_pool, shares)
            if g_self and args.collectors > 7:
                raise SystemExit("--pool-share with --deck-pool2: at most 7 --collectors (their game ids would meet)")
        # the first set's ids stay under 1 << 39 beside a second set (learn() tells the sets apart by that bit)
        cols.append(Collector("pool", make_env(g_pool - gp2 - sum(gp_more), True, args.seed + 1), 7 << 36 if gp2 else 1 << 40,
                              cap_pool - (cp2 if gp2 else 0) - sum(cp_more), peek, args.row_sample, args.seed + 2728, args.rounds))
        if gp2:
            cols.append(Collector("pool2", make_env(gp2, True, args.seed + 7001, decks2), 1 << 40, cp2, peek,
                                  args.row_sample, args.seed + 2729, args.rounds))
        for i, (gi, capi, (name, decks_i, _)) in enumerate(zip(gp_more, cp_more, more_sets), 2):
            cols.append(Collector(f"pool{i + 1}", make_env(gi, True, args.seed + 1 + 7000 * i, decks_i), (i << SETN) + (1 << 41), capi, peek,
                                  args.row_sample, args.seed + 2729 + 1000 * i, args.rounds))
    answerer = None
    if args.card_answers:  # exp 368 stage B: one frozen copy of the learner answers every self-play collector
        import gpu_answers
        answerer = gpu_answers.Answerer(model, gpu_answers.device_for(args.answer_device, dev), dev)
        for c in cols:
            if c.env.ask_min:
                c.answerer = answerer
    for c in cols:
        if args.look_tau > 0:
            c.tgt_dtype = np.float32
        c.token_table = args.token_table
        c.start()

    eval_deals = paired_deals(args.eval_pairs, len(eval_decks), args.eval_seed, None)
    meta = {"args": vars(args), "n_decks": len(decks), "n_decks2": len(decks2), "deck_pool": args.deck_pool,  # run_decks / h2h.py read these
            "eval_decks": [str(d) for d in eval_decks], "model": cfg.__dict__,
            "params": sum(p.numel() for p in model.parameters()), "slots": {"self": g_self, "set2": g2, **{f"set{i}": g for i, g in enumerate(g_more, 3)}, "pool": g_pool},
            **({"sets": [{"name": n, "pool": p, "share": x} for n, p, x in sets]} if sets else {}),
            "cores": cores.info(), "build": {**build_info(decks), "gonet": os.environ.get("ORGANIC_GONET", ""),
                                                        "leanrow": os.environ.get("ORGANIC_LEANROW", "0"),
                                                        "inputs3": {"rows": spec["dims"].get("inputs3", 0), "net": cfg.inputs3},  # exp 271
                                                        "avx512": os.environ.get("ORGANIC_AVX512", "0")}}
    (run / "config.json").write_text(json.dumps(meta, indent=1, default=str))
    log = open(run / "log.jsonl", "a")
    print(json.dumps({k: v for k, v in meta.items() if k != "eval_decks"}, default=str), flush=True)

    evq = None if args.collect_only else EvalWorker(lambda: Model(spec, tables, cfg), a3_cpu, eval_decks, eval_deals,
                                                    args.eval_threads, args.eval_device, extra=layout or None)
    t0, c0 = time.time(), cpu_seconds()
    total_games = total_rows = total_srch = 0
    evals, best, since_best = [], -1.0, 0
    ent_base, ent_over = None, 0
    alpha = np.full(NK, args.ent, np.float32)
    mt = MemTrace(dev, args.mem_trace) if args.mem_trace > 0 else None
    usage = play_nice.Usage()
    col_t = {c.name: c.timing() for c in cols}  # exp 282: the last update's timing snapshot per collector
    ans_t = answerer.timing() if answerer is not None else None
    dump = {"game": [], "winner": [], "code": [], "turns": [], "moves": [], "acthash": []} if args.collect_dump else None
    for upd in range(args.updates):
        if args.lean_rows:  # exp 244: the last update's rows go before this update's arrive (not after, as before)
            a = batch = adv = ret = None
        old_loops = args.time_loops and loops_325.is_old(upd)
        for c in cols:
            c.old_loops = old_loops
        ta, cpu_a = time.time(), cpu_seconds()
        if mt is not None:
            mt.set("wait")
        while sum(c.finished() for c in cols) < args.games:
            for c in cols:
                if c.error:
                    raise c.error
            time.sleep(0.05)
        if mt is not None:
            mt.set("take")
        parts, results, per, lights = [], {}, {}, []
        fpx = {}  # exp 244: footprint after each step of building the batch (--mem-trace)
        takes = []
        for c in cols:
            if args.lean_rows:  # exp 244: rows stay in their chunks until gather_update() below
                chunks, res = c.take_chunks()
                takes.append((c, chunks, res))
                b = None
                if c.name.startswith("pool") and chunks and res:
                    fin_ids = np.fromiter(res.keys(), np.int64, len(res))
                    ms = [np.isin(ch["game"], fin_ids) for ch in chunks]
                    b = SimpleNamespace(a={"game": np.concatenate([ch["game"][m] for ch, m in zip(chunks, ms)]),
                                           "seat": np.concatenate([ch["seat"][m] for ch, m in zip(chunks, ms)])})
                    del ms
                del chunks
            else:
                b, res = c.take()
            if mt is not None:
                fpx[f"took_{c.name}"] = mt.fp()
            results.update(res)
            if args.row_sample < 1 and c.last_light is not None:
                lights.append(c.last_light)
            per[c.name] = len(res)
            if c.name.startswith("pool") and b is not None and res:  # exp 175: the learner's score against this update's copy
                gs = {}
                for g, s in zip(b.a["game"].astype(np.int64), b.a["seat"].astype(np.int64)):
                    gs.setdefault(int(g), int(s))
                ps = pool_score.setdefault(pool_cur, [0.0, 0])
                for g, s in gs.items():
                    if g in results:
                        w, code, _ = results[g]
                        ps[0] += (1.0 if w == s else 0.0) if code == END_NATURAL else 0.5
                        ps[1] += 1
            if b is not None and not args.lean_rows:
                parts.append(b.a)
            del b
        if args.lean_rows:
            tg = time.perf_counter()
            a = gather_update(takes, args.fast_gather)
            tg = time.perf_counter() - tg
            del takes
            if a is None:
                raise RuntimeError("no finished rows to train on")
        elif len(parts) == 1:
            a = parts[0]
        else:  # exp 244 memory: key by key, each part's array dropped once copied (as Collector.take); same rows
            a = {}
            for k in list(parts[0]):
                ps = [p.pop(k) for p in parts]
                a[k] = np.concatenate(ps)
                del ps
        del parts
        if args.collect_only:  # exp 282 bench: timing of this update's games, then the next update's (no learner)
            collect_only_update(upd, a, results, per, cols, col_t, t0, c0, ta, cpu_a, log, dump)
            total_games += len(results)
            if upd == args.updates - 1:
                if dump is not None:
                    np.savez(args.collect_dump, **{k: np.concatenate(v) for k, v in dump.items()})
                log.close()
                os._exit(0)  # collector threads may sit inside a Go step
            continue
        if mt is not None:
            fpx["joined"] = mt.fp()
        batch = Batch(a)
        mem = {}
        if mt is not None:
            fpx["batch"] = mt.fp()
            mem["fp_steps"] = {k: round(v / 2 ** 30, 3) for k, v in fpx.items() if v}
            mem["batch_gb"] = round(_nbytes(a) / 2 ** 30, 3)
            mem["pending_gb"] = round(sum(_nbytes(ch) for c in cols for ch in list(c.chunks)) / 2 ** 30, 3)
        if args.malloc_relief:
            fp0 = mt.fp() if mt is not None else None
            rel = malloc_relief()
            if mt is not None:
                fp1 = mt.fp()
                mem["relief_take_gb"] = round((rel or 0) / 2 ** 30, 3)
                if fp0 and fp1:
                    mem["fp_take_before"], mem["fp_take_after"] = round(fp0 / 2 ** 30, 3), round(fp1 / 2 ** 30, 3)
        if mt is not None:
            mt.set("update")
        if args.look_tau > 0:  # exp 205: the library must really have looked (202's library plays plain samples here)
            off_rows = np.add.reduceat(np.abs(a["tgt"]).astype(np.float64) > 0, batch.opt_off[:-1]) \
                if hasattr(batch, "opt_off") and len(a["tgt"]) else np.zeros(1)
            look_share = float(((off_rows > 0) & (a["rec"] == 2)).sum() / max((a["rec"] == 2).sum(), 1))
            if upd == 0:
                print(json.dumps({"look_rows_share": round(look_share, 4)}), flush=True)
                if look_share < args.look_share_min:
                    sys.exit(f"--look-tau: only {look_share:.1%} of raw rows carry look offsets: wrong library?")
            look_log = look_stats(a, batch.opt_off, look_share, [c.env.stats() for c in cols])
        tb, cpu_b = time.time(), cpu_seconds()
        if args.row_sample < 1:  # exp 272: GAE over whole games (light records), then the kept rows' share
            adv, ret, rows_all = sampled_gae(lights, a, results, args.lam)
        else:
            adv, ret = (loops_325.old_gae if old_loops else gae)(a, results, args.lam)
        gae_s = time.time() - tb
        if args.lr_end >= 0:  # exp 201: linear step schedule
            for g in opt.param_groups:
                g["lr"] = lr_at(upd, args.updates, args.lr, args.lr_end, args.lr_tail, args.lr_shape)
            if board is not None:
                board.set_lr(opt.param_groups[0]["lr"])
        if board is not None:
            board.take(a, results)
        if id_draws:   # --id-drop-lag: the draw these rows were played with
            id_dropped[0], model.cards.id_keep = id_draws[0]
        usage.read()
        st = update(model, aux, ref, opt, batch, adv, ret, deck_main, args, dev, twin, alpha,
                    **({"board": board} if board is not None else {}))
        sched = usage.read()
        st["lr"] = opt.param_groups[0]["lr"]
        if mt is not None:
            mt.set("post")
            f = mt.fp()
            if f:
                mem["fp_after_update"] = round(f / 2 ** 30, 3)
        if args.malloc_relief:
            rel = malloc_relief()
            if mt is not None:
                mem["relief_update_gb"] = round((rel or 0) / 2 ** 30, 3)
        # per-kind entropy (always logged, descriptive) and, with --ent-floor, the per-kind weight's adjustment
        ent_kind = st.pop("ent_kind_raw")
        kind_all = np.minimum(a["glo_i"][:, 0].astype(np.int64), NK - 1)
        logn = np.log(np.maximum(a["nopt"].astype(np.float64), 1))
        ek, fk, ak, nk = {}, {}, {}, {}
        for k in range(NK):
            m = kind_all == k
            if not m.any():
                continue
            name = KINDS[k] if k < len(KINDS) else str(k)
            ek[name], nk[name] = round(float(ent_kind[k]), 4), int(m.sum())
            if args.ent_floor > 0:
                T = args.ent_floor * float(logn[m].mean())
                fk[name] = round(T, 4)
                if m.sum() >= args.ent_min_rows and T > 0 and np.isfinite(ent_kind[k]):
                    step = float(np.clip(args.ent_rate * (T - ent_kind[k]) / T, -0.5, 0.5))
                    alpha[k] = float(np.clip(alpha[k] * np.exp(step), args.ent, args.ent_max))
                ak[name] = round(float(alpha[k]), 4)
        id_dropped_upd = id_dropped[0]
        draw_id_keep(upd + 1)  # exp 219: the next update's draw, in force from this export on
        export(model, learner_go)
        if answerer is not None:
            answerer.update(model)
        for c in cols:
            c.swap(0, learner_go)
        if g_pool:
            if args.snap_every > 0 and upd % args.snap_every == args.snap_every - 1:
                snaps.append(export_whole(run / "go" / f"snap_u{upd:05d}.orgw"))
            if crowns and args.pool_floor > 0 and random.random() < args.pool_floor:
                pool_cur = random.choice(crowns)
            elif args.pfsp or args.pool_worst:
                xs = [(pool_score.get(p, [0.0, 0])[0] + 2.0) / (pool_score.get(p, [0.0, 0])[1] + 4.0) for p in snaps]
                ws = [((1 - x) ** 2 if args.pool_worst else x * (1 - x)) + 1e-6 for x in xs]
                pool_cur = random.choices(snaps, weights=ws)[0]
            else:
                pool_cur = random.choice(snaps)
            for c in cols:
                if c.name.startswith("pool"):
                    c.swap(1, pool_cur)
        if ref is not None and upd % args.ref_every == args.ref_every - 1:
            ref.load_state_dict(model.state_dict())
        tc = time.time()
        srch = a["rec"] == 1
        total_games += len(results)
        total_rows += batch.n
        total_srch += int(srch.sum())
        nat = [r for r in results.values() if r[1] == END_NATURAL]
        row = {"update": upd, "games": total_games, "rows_total": total_rows, "searched_total": total_srch,
               "wall_h": (tc - t0) / 3600, "cpu_h": (cpu_seconds() - c0) / 3600, "wait_s": tb - ta,
               "train_s": tc - tb, "wait_cores": (cpu_b - cpu_a) / max(tb - ta, 1e-9),  # exp 173: CPU busy while games are made
               "col_steps": {c.name: c.steps for c in cols}, "rows": batch.n, "searched": int(srch.sum()), "games_by_env": per,
               "turns": float(np.mean([r[2] for r in results.values()])) if results else 0.0,
               "unfinished": 1 - len(nat) / max(len(results), 1),
               "land_drop": float(np.nanmean([c.lands.rate() for c in cols])),
               "ret_mean": float(ret.mean()), "adv_abs": float(np.abs(adv).mean()),
               "rootq_mean": float(a["rootq"][srch].mean()) if srch.any() else float("nan"),
               "ev": float(1 - np.var(ret - a["value"]) / max(np.var(ret), 1e-9)), **st,
               "ent_kind": ek, "rows_kind": nk}
        if args.look_tau > 0:
            row["look"] = look_log
        if args.row_sample < 1:  # exp 272
            row["rows_all"] = rows_all
        if sched:
            row["sched"] = sched  # exp 304: CPU use during update()
            if args.play_nice and upd == 0 and sched.get("play_nice") != [args.play_nice]:
                print(f"[304] --play-nice {args.play_nice}: the engine's threads run at {sched.get('play_nice')}", flush=True)
        if args.lean_rows:
            row["gather_s"] = round(tg, 3)  # exp 206: the part of wait_s spent in gather_update()
        if args.time_loops:
            row["loops"] = {"old": bool(old_loops), "gae_s": round(gae_s, 4), "update_s": round(time.time() - ta, 4)}   # read: loops_325.py
        row["collect"] = {}  # exp 282: per collector, since the last update (logging only)
        for c in cols:
            now, was = c.timing(), col_t[c.name]
            row["collect"][c.name] = {k: v if k in ("slots", "gomaxprocs") else round(v - was.get(k, 0), 3)
                                      for k, v in now.items()}
            col_t[c.name] = now
        if answerer is not None:   # exp 368: since the last update
            now = answerer.timing()
            row["answers"] = {"device": str(answerer.device), **{k: round(v - ans_t[k], 3) for k, v in now.items()}}
            ans_t = now
        if mt is not None:  # exp 244
            row["mem"] = {**mem, "peaks": mt.take(), "eval_busy": bool(evq.busy)}
        if args.id_drop > 0:
            row["id_dropped"] = id_dropped_upd
        if args.playout > 0:  # exp 135: searches by kind and play-outs per search, cumulative over the run
            es = [c.env.stats() for c in cols]
            n_srch = sum(x.get("PoDecisions", 0) for x in es)
            row["search_low_p"] = sum(x.get("SearchLowP", 0) for x in es)
            row["search_hi_p"] = sum(x.get("SearchHiP", 0) for x in es)
            row["playouts_per_search"] = sum(x.get("PoPlayouts", 0) for x in es) / max(n_srch, 1)
        if "deck_n" in a:  # exp 099: share of rows that carry a list, and the list size (a check the input arrives)
            dsum = a["deck_n"].astype(np.int64).sum(1)
            row["deck_rows"] = float((dsum > 0).mean())
            row["deck_cards"] = float(dsum[dsum > 0].mean()) if (dsum > 0).any() else 0.0
        if g_pool:  # exp 175: next past copy and the learner's running score against each
            row["pool_next"] = Path(pool_cur).name if pool_cur not in crowns else pool_cur
            row["pool_score"] = {p: [round(v[0] / max(v[1], 1), 3), v[1]] for p, v in pool_score.items()}
        if args.ent_floor > 0:
            row["ent_floor_kind"], row["alpha_kind"] = fk, ak
        # exp 080: mulligan decisions in this update's rows and how many were mulligans (descriptive; exploration check)
        mr = np.nonzero(a["glo_i"][:, 0] == 8)[0]
        if len(mr):
            off = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])[:-1]
            row["mull_rows"] = int(len(mr))
            row["mull_taken"] = int((a["opt_i"][off[mr] + a["act"][mr].astype(np.int64), 0] == 11).sum())
        if srch.any():
            # how far the search's target moves from the played-model policy: share of searched rows whose target's
            # top option is not the move a raw sample would most likely pick (approximated by the target's mode vs
            # the move played) is not observable here; report the target's entropy instead
            off = batch.opt_off
            ent = []
            for r in np.nonzero(srch)[0][:2000]:
                t = a["tgt"][off[r]:off[r + 1]].astype(np.float64)
                t = t[t > 0]
                ent.append(float(-(t * np.log(t)).sum()))
            row["target_entropy"] = float(np.mean(ent))
        tail = args.ckpt_tail > 0 and upd >= args.updates - args.ckpt_tail
        if upd % args.eval_every == 0 or tail:
            extra = {"update": upd, "games": total_games, "opt": opt.state_dict(), "alpha_kind": alpha.tolist()}
            if aux is not None:
                extra["aux"] = aux.state_dict()
            if board is not None:
                extra["board"] = board.saved()
            save(model, run / "ckpt" / f"u{upd:05d}.pt", extra)
        if upd % args.eval_every == 0:
            evq.submit(upd, {k: v.detach().cpu().clone() for k, v in model.state_dict().items()})
        for eu, hh in evq.done():  # background evals that finished since the last update (they lag by a bit)
            row.setdefault("evals", []).append({"eval_update": eu, "vs_ref": hh["score"], "vs_ref_ci": hh["ci95"]})
            row.update({"vs_ref": hh["score"], "vs_ref_ci": hh["ci95"], "vs_ref_update": eu})
            evals.append(hh["score"])
            if len(evals) >= args.plateau_window:
                w = float(np.mean(evals[-args.plateau_window:]))
                row["window_vs_ref"] = w
                if w > best + args.plateau_delta:
                    best, since_best = w, 0
                else:
                    since_best += 1
        row["build"] = meta["build"]
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k != "build"}), flush=True)
        (run / "status.json").write_text(json.dumps({"update": upd, "games": total_games, "best_window": best,
                                                     "since_best": since_best, "wall_h": row["wall_h"],
                                                     "cpu_h": row["cpu_h"]}))
        if since_best >= args.plateau:
            print("plateau stop", flush=True)
            break
        if ent_stop:  # exp 205
            now = {"net": row["entropy"], "played": row["ent_played"]}
            if ent_base is None:
                ent_base = json.loads(Path(args.ent_base).read_text()) if Path(args.ent_base).exists() else now
                Path(args.ent_base).write_text(json.dumps(ent_base))
            over = now["net"] > ent_base["net"] + ent_stop[0] or now["played"] > ent_base["played"] + ent_stop[1]
            ent_over = ent_over + 1 if over else 0
            if ent_over >= 2:
                (run / "ENT_STOP").write_text(json.dumps({"update": upd, "base": ent_base, "now": now, "stop": ent_stop}))
                print(f"entropy stop: {now} against {ent_base}", flush=True)
                break
        if (run / "STOP").exists():  # graceful early stop: finishes the update, saves final.pt
            print("stop file", flush=True)
            break
        if row["wall_h"] >= args.hours or row["cpu_h"] >= args.cpu_hours:
            print("budget stop", flush=True)
            break
    for c in cols:
        c.halt = True
    for eu, hh in evq.drain():
        log.write(json.dumps({"eval_update": eu, "vs_ref": hh["score"], "vs_ref_ci": hh["ci95"], "late": True}) + "\n")
    log.flush()
    extra = {"games": total_games, "opt": opt.state_dict(), "alpha_kind": alpha.tolist()}
    if aux is not None:
        extra["aux"] = aux.state_dict()
    if board is not None:
        extra["board"] = board.saved()
    model.cards.id_keep = None  # exp 219: the final export plays with every per-card vector
    model.clear_cache()
    save(model, run / "final.pt", extra)
    export(model, run / "final.orgw")
    cores.report()  # os._exit skips atexit
    os._exit(0)  # collector threads may sit inside a Go step


if __name__ == "__main__":
    main()

"""An a-line model as a pipe server for the browser arena (gorge-organic/organic/remote.go starts it).

    draft-zero/.venv/bin/python organic/arena_model.py --ckpt organic/runs/055-wide/final.pt

Startup prints one JSON line ({"ready": true, ...}) on stdout. Then each request on stdin is one encoded position
(little-endian): int32 ntok, int32 nopt, then tok_f f32[ntok*64], tok_i i32[ntok*8], glo_f f32[24], glo_i i32[8],
opt_i i32[nopt*6], opt_f f32[nopt*4], deck_i i32[deck_k], deck_n f32[deck_k] (exp 099: the deciding seat's own
deck list, zeros when none; a model without the deck input ignores it); the answer on stdout is f32 value then f32 logits[nopt]. The encoding is the
deciding player's own view (the Go encoder's), so nothing here sees hidden cards.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import torch

ap = argparse.ArgumentParser()
ap.add_argument("--ckpt", required=True)
ap.add_argument("--threads", type=int, default=2)
ap.add_argument("--set", default="", help="card pool the model was trained on (fdnblbmh3 for MH3 models; default fdn)")
ap.add_argument("--plctr", action="store_true", help="exp 227 player counters (MH3 models)")
a = ap.parse_args()
if a.set and a.set != "fdn":  # read by env.py at Env(): the arena's MH3 bots (play/aline -aline ...,set=fdnblbmh3)
    os.environ["ORGANIC_SET"] = a.set
if a.plctr:
    os.environ["ORGANIC_PLCTR"] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, sample_decks  # noqa: E402
from model import load  # noqa: E402

torch.set_num_threads(a.threads)

env = Env(sample_decks(1), batch=1)
spec, tables = env.spec, env.cards()
env.close()
dims = spec["dims"]
TF, TI, GF, GI, OI, OF = (dims[k] for k in ("tok_nf", "tok_ni", "glo_nf", "glo_ni", "opt_ni", "opt_nf"))
assert (TF, TI, GF, GI, OI, OF) == (64, 8, 24, 8, 6, 4), dims
DK = 64  # the pipe protocol's deck entries (gorge-organic remote.go sends organic.DeckK, whatever library this loads)
assert dims.get("deck_k", DK) == DK, dims
model = load(a.ckpt, spec, tables).eval()
model.set_cache()

inp, out = sys.stdin.buffer, sys.stdout.buffer
out.write((json.dumps({"ready": True, "ckpt": a.ckpt, "pid": os.getpid()}) + "\n").encode())
out.flush()


def read(n: int) -> bytes:
    b = inp.read(n)
    if b is None or len(b) < n:
        sys.exit(0)
    return b


def arr(dtype, n: int) -> np.ndarray:
    return np.frombuffer(read(4 * n), dtype=dtype)


with torch.inference_mode():
    while True:
        ntok, nopt = (int(x) for x in arr("<i4", 2))
        T, O = max(1, ntok), max(1, nopt)
        tok_f = np.zeros((1, T, TF), np.float32)
        tok_i = np.zeros((1, T, TI), np.int32)
        tok_f[0, :ntok] = arr("<f4", ntok * TF).reshape(ntok, TF)
        tok_i[0, :ntok] = arr("<i4", ntok * TI).reshape(ntok, TI)
        glo_f = arr("<f4", GF).reshape(1, GF)
        glo_i = arr("<i4", GI).reshape(1, GI)
        opt_i = np.zeros((1, O, OI), np.int32)
        opt_f = np.zeros((1, O, OF), np.float32)
        opt_i[0, :nopt] = arr("<i4", nopt * OI).reshape(nopt, OI)
        opt_f[0, :nopt] = arr("<f4", nopt * OF).reshape(nopt, OF)
        deck_i = arr("<i4", DK).reshape(1, DK)
        deck_n = arr("<f4", DK).reshape(1, DK)
        ob = {"tok_f": tok_f, "tok_i": tok_i, "ntok": np.array([ntok], np.int32), "glo_f": glo_f.copy(),
              "glo_i": glo_i.copy(), "opt_i": opt_i, "opt_f": opt_f, "nopt": np.array([nopt], np.int32),
              "deck_i": deck_i.copy(), "deck_n": deck_n.copy()}
        logits, value = model({k: torch.from_numpy(v) for k, v in ob.items()})
        res = np.empty(1 + nopt, np.float32)
        res[0] = float(value[0])
        res[1:] = logits[0, :nopt].numpy()
        out.write(res.astype("<f4").tobytes())
        out.flush()

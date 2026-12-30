"""Export an organic checkpoint for the Go forward pass (gorge-organic/organic/gonet.go).

  python organic/export_go.py organic/runs/055-wide/final.pt [out.orgw]   # default: next to the checkpoint

The card encoder's output depends only on the weights and the pool's rules programs, so it is computed here once and
exported as two tables (card [C, d], ab [C*A, d]); Go runs everything after it. Format: b"ORGW1\\n" (b"ORGW2\\n"
with incoming target messages; b"ORGW3\\n" for an own-deck model, exp 099, whose optional parts the cfg names;
b"ORGW4\\n" for a model with attention over the options, exp 208, likewise cfg-driven; b"ORGW5\\n" for one with the V3
inputs, exp 271, likewise), a
little-endian
uint32 header length, a JSON header {"cfg": ..., "tensors": {name: [offset, shape]}} (offsets in float32 elements),
then the float32 data. Also writes NAME.parity.npz: 64 recorded positions and the PyTorch outputs, for the Go test.
"""
from __future__ import annotations

import json
import os
import struct
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env  # noqa: E402
from model import cfg_dict, load as load_model, to_tensors  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def tensors(m) -> dict:
    out = {}
    with torch.no_grad():
        card, ab = m.cards()
    out["card"] = card
    out["ab"] = ab.reshape(-1, ab.shape[-1])
    sd = {k: v for k, v in m.state_dict().items() if not k.startswith("cards.")}
    for k, v in sd.items():
        out[k] = v
    return out


def write(path: Path, m, A: int):
    ts = tensors(m)
    header, blobs, off = {}, [], 0
    for k, v in ts.items():
        a = v.detach().float().contiguous().cpu().numpy()
        header[k] = [off, list(a.shape)]
        blobs.append(a.ravel())
        off += a.size
    cfg = cfg_dict(m.cfg)  # exp 208, 271: unchanged headers for models without the newer parts
    for k in ("codes", "ext_amount", "ext_names"):  # exp 347: used up in the two card tables, so any library plays the file
        cfg.pop(k, None)
    x3 = bool(cfg.get("inputs3"))
    if x3 and cfg.get("opt_layers"):
        raise ValueError("no Go forward reads both option layers (exp 208) and the V3 inputs (exp 271)")
    cfg["abilities"] = A
    h = json.dumps({"cfg": cfg, "tensors": header}).encode()
    with open(path, "wb") as f:
        if x3:  # exp 271: likewise refused by a library before it
            f.write(b"ORGW5\n")
        elif getattr(m.cfg, "opt_layers", 0) > 0:  # exp 208: a library before it must refuse, not ignore, the layers
            f.write(b"ORGW4\n")
        else:
            f.write(b"ORGW3\n" if getattr(m.cfg, "own_deck", False) else b"ORGW2\n" if m.cfg.incoming_targets else b"ORGW1\n")
        f.write(struct.pack("<I", len(h)))
        f.write(h)
        for b in blobs:
            f.write(b.astype("<f4").tobytes())
    return off


def export(m, path) -> str:
    """Write m's .orgw (atomically: a process may be loading the old one) and return its path. ~15 ms for a3."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    write(tmp, m, m.cards.ab_i.shape[1])
    os.replace(tmp, path)
    return str(path)


def go_ok() -> bool:
    """The loaded liborganic answers models in Go (built from gorge-organic after 069)."""
    from env import lib
    return hasattr(lib(), "org_set_go_net")


def parity(path: Path, m, env: Env, n=64, seed=5):
    """n positions from a few self-play steps (varied lengths), with the model's logits and value."""
    rng = np.random.default_rng(seed)
    obs = env.reset()
    keys = ("tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt") + (
        ("deck_i", "deck_n") if "deck_i" in obs else ())  # exp 099
    rows = {k: [] for k in keys}
    while len(rows["ntok"]) < n:
        idx = np.nonzero(obs["active"])[0]
        take = idx[rng.random(len(idx)) < 0.1]
        for k in rows:
            rows[k].extend(np.array(obs[k][take]))
        acts = np.zeros(env.B, np.int32)
        acts[idx] = rng.integers(0, np.maximum(obs["nopt"][idx], 1))
        obs = env.step(acts)
    o = {k: np.stack(v[:n]) for k, v in rows.items()}
    with torch.no_grad():
        m.eval()
        m.set_cache()
        logits, value = m(to_tensors(o, np.arange(n), "cpu", tmax=o["tok_i"].shape[1], omax=o["opt_i"].shape[1]))
    lg = torch.nan_to_num(logits, neginf=-30.0).clamp(min=-30.0).numpy()
    np.savez(path, **o, logits=lg, value=value.numpy())


def main():
    ck = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ck.with_suffix(".orgw")
    pool = ROOT / "draft-zero/data/gorge/pool.tsv"
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"][:64]
    env = Env(decks, batch=32, seed=3)
    m = load_model(ck, env.spec, env.cards()).eval()
    A = env.cards()["ab_i"].shape[1]
    n = write(out, m, A)
    parity(out.with_suffix(".parity.npz"), m, env)
    print(json.dumps({"out": str(out), "floats": n, "dims": env.spec["dims"]}))


if __name__ == "__main__":
    main()

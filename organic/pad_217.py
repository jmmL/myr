"""Exp 217: pad a checkpoint's per-card vectors for a bigger card pool (FDN + new sets).

  ORGANIC_LIB=organic/liborganic-217.dylib python organic/pad_217.py SRC.pt DST.pt [--from fdn] [--to fdnblb]

The pool only grows by appending (dirac's ids.tsv: an id never moves), so the source pool's rows keep their place.
The tool checks that: every source pool name is at the same row of the target pool, and the exported card programs
of those rows are identical. Then it appends zero rows to cards.ids.weight (and to Adam's moments for it, so a
continued run picks up the optimiser where it was), and writes DST.pt with extra["pool"] = target pool name. New
cards are read from their rules features alone until training gives them a vector. Run DST through
organic/export_go.py with ORGANIC_SET=<target> for the Go player.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"  # any FDN deck: the Env only needs one


def pool(set_name: str):
    env = Env([PROBE, PROBE], batch=1, extra={"set": set_name})
    names, tables = list(env.spec["names"]), env.cards(raw=True)      # as the engine reads both pools; card_rows.py keeps old numbers for one of them only
    env.close()
    return names, tables


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--from", dest="src_set", default="fdn")
    ap.add_argument("--to", dest="dst_set", default="fdnblb")
    o = ap.parse_args()
    sn, st = pool(o.src_set)
    dn, dt = pool(o.dst_set)
    n0, n1 = len(sn), len(dn)
    if n1 < n0 or dn[:n0] != sn:
        bad = [i for i in range(min(n0, n1)) if sn[i] != dn[i]][:5]
        raise SystemExit(f"{o.dst_set} does not extend {o.src_set} row for row (rows {n0} -> {n1}, first differences {bad})")
    for k in st:
        if not np.array_equal(st[k], dt[k][:n0]):
            rows = np.nonzero((st[k] != dt[k][:n0]).reshape(n0, -1).any(1))[0][:5]
            raise SystemExit(f"card table {k} differs on the shared rows {rows.tolist()}")
    ck = torch.load(o.src, map_location="cpu", weights_only=False)
    key = "cards.ids.weight"
    w = ck["state"][key]
    if w.shape[0] != n0 + 1:
        raise SystemExit(f"{o.src}: {key} has {w.shape[0]} rows, the {o.src_set} pool needs {n0 + 1}")
    pad = n1 - n0

    def grow(t):
        return torch.cat([t, torch.zeros(pad, *t.shape[1:], dtype=t.dtype)])

    ck["state"][key] = grow(w)
    opt = (ck.get("extra") or {}).get("opt")
    moments = 0
    if opt:
        for s in opt["state"].values():
            for kk, t in list(s.items()):
                if torch.is_tensor(t) and tuple(t.shape) == tuple(w.shape):
                    s[kk] = grow(t)
                    moments += 1
    ck.setdefault("extra", {})["pool"] = o.dst_set
    ck["extra"]["padded_from"] = {"src": o.src, "pool": o.src_set, "rows": n0 + 1}
    Path(o.dst).parent.mkdir(parents=True, exist_ok=True)
    torch.save(ck, o.dst)
    out = {"src": o.src, "dst": o.dst, "from": o.src_set, "to": o.dst_set, "rows_from": n0 + 1, "rows_to": n1 + 1,
           "added": pad, "opt_moments_padded": moments, "ids_norm_mean_old": round(float(w.norm(dim=1)[1:].mean()), 5)}
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()

"""Exp 174 Phase B: export a Phase A checkpoint's guess outputs (train_a4.py Aux: hand, unseen cards) for the Go
play-out dealer (gorge-organic organic/beliefdeal.go, Config.BeliefHead).

  python organic/export_belief.py RUN/final.pt [OUT.orgb]   # default: beside the checkpoint, same stem

ORGB1 layout: b"ORGB1\\n", uint32 header length, JSON {"d2", "n"}, then float32 little-endian arrays hand.0.weight
[d2, d2], hand.0.bias [d2], hand.2.weight [n, d2], hand.2.bias [n], then the same four for lib. Training-only outputs:
they read the model's summary vector (the seat's own view), so the dealer they steer sees nothing hidden.
"""
import json
import os
import struct
import sys
from pathlib import Path

import torch

KEYS = ("0.weight", "0.bias", "2.weight", "2.bias")


def write(sd: dict, path: Path) -> Path:
    d2 = sd["hand.0.weight"].shape[0]
    n = sd["hand.2.weight"].shape[0]
    for head in ("hand", "lib"):
        if f"{head}.0.weight" not in sd:
            sys.exit(f"checkpoint has no '{head}' output (train with --aux and --aux-lib)")
    h = json.dumps({"d2": int(d2), "n": int(n)}).encode()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        f.write(b"ORGB1\n")
        f.write(struct.pack("<I", len(h)))
        f.write(h)
        for head in ("hand", "lib"):
            for k in KEYS:
                f.write(sd[f"{head}.{k}"].detach().float().contiguous().cpu().numpy().astype("<f4").tobytes())
    os.replace(tmp, path)
    return path


def main():
    ck = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ck.with_suffix(".orgb")
    sd = torch.load(ck, map_location="cpu", weights_only=False).get("extra", {}).get("aux")
    if sd is None:
        sys.exit(f"{ck} has no guess outputs (extra['aux']): not a Phase A checkpoint")
    print(write(sd, out))


if __name__ == "__main__":
    main()

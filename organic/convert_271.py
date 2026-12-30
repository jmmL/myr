"""Exp 271: give a checkpoint the V3 inputs, playing as before.

  ORGANIC_LIB=<lib 271> ORGANIC_INPUTS3=1 [ORGANIC_SET=... ORGANIC_PLCTR=1] python organic/convert_271.py SRC.pt DST.pt

Every new layer starts at zero, so the converted net gives the same logits and values until it is trained further, and
the tool checks its card vectors are bit-identical. Adam's state is carried by parameter name (new parameters start
with none, at their own step 0). Set ORGANIC_SET and ORGANIC_PLCTR as for playing SRC.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env  # noqa: E402
from model import Model, ModelConfig, cfg_dict, load  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DECKS = ROOT / "draft-zero/data/gorge/decks"  # any FDN deck will do: only the pool's tables are read
NEW = ("cards.x2_", "x3_")


def carry_adam(opt: dict, old_names: list, new_params: list) -> dict:
    """opt (a torch Adam state_dict over old_names) for new_params [(name, p)], by name. A new parameter gets none, so
    Adam starts it at its own step 0: with the old step count its first steps would be 3 to 6 times too large."""
    if len(opt["param_groups"]) != 1 or len(opt["param_groups"][0]["params"]) != len(old_names):
        raise SystemExit("optimizer state does not match the model's parameters one group to one")
    idx = {k: i for i, k in enumerate(old_names)}
    state = {}
    for i, (k, p) in enumerate(new_params):
        j = idx.get(k)
        if j in opt["state"]:
            state[i] = opt["state"][j]
    return {"state": state, "param_groups": [{**opt["param_groups"][0], "params": list(range(len(new_params)))}]}


def convert(src, dst, spec, tables, seed=27100) -> dict:
    ck = torch.load(src, map_location="cpu", weights_only=False)
    if ck["cfg"].get("inputs3"):
        raise SystemExit(f"{src} already reads the V3 inputs")
    if ck["cfg"].get("opt_layers") or ck["cfg"].get("incoming_targets"):
        raise SystemExit("nets with option layers or incoming targets are not supported (no V3 forward, or no packed one)")
    old = load(src, spec, tables)
    rows = int(old.cards.card_f.shape[0])
    new_cfg = ModelConfig(**{**asdict(old.cfg), "inputs3": True, "c_legacy_rows": rows})
    torch.manual_seed(seed)
    new = Model(spec, tables, new_cfg)
    missing, unexpected = new.load_state_dict(ck["state"], strict=False)
    if unexpected or any(not k.startswith(NEW) for k in missing):
        raise SystemExit(f"unexpected state differences: missing {missing}, unexpected {unexpected}")
    with torch.no_grad():
        (c0, a0), (c1, a1) = old.cards(), new.cards()
    if not (torch.equal(c0, c1) and torch.equal(a0, a1)):
        raise SystemExit("card vectors changed")
    extra = dict(ck.get("extra") or {})
    if extra.get("opt"):
        extra["opt"] = carry_adam(extra["opt"], [k for k, _ in old.named_parameters()], list(new.named_parameters()))
    extra["converted_271"] = {"src": str(src), "card_rows": rows}
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"cfg": cfg_dict(new_cfg), "state": new.state_dict(), "extra": extra}, dst)
    n0, n1 = (sum(p.numel() for p in m.parameters()) for m in (old, new))
    return {"src": str(src), "dst": str(dst), "card_rows": rows, "params": [n0, n1], "opt": bool(extra.get("opt"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    o = ap.parse_args()
    probe = next(DECKS.glob("*.json"))
    env = Env([probe, probe], batch=1)
    spec, tables = env.spec, env.cards()
    env.close()
    print(json.dumps(convert(o.src, o.dst, spec, tables)), flush=True)


if __name__ == "__main__":
    main()

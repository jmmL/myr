"""Exp 227: give a checkpoint the extra card inputs (card_x) and/or the player counters (plctr), playing as before.

  ORGANIC_LIB=<lib 227> ORGANIC_SET=fdnblb python organic/convert_227.py SRC.pt DST.pt [--card-x] [--plctr]

card_x adds the CardEncoder layers that read the extra card rows (Go cardsx.go); their output layers start at zero, so
card vectors are unchanged. plctr zeroes the summary-input weights of floats 16-21 (energy, poison,
experience), which the net only ever saw as zero; play with ORGANIC_PLCTR=1 afterwards. Adam's moments are carried
by parameter name (new parameters start with zero moments). The tool checks the card vectors are bit-identical.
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
from model import Model, ModelConfig  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"
PL = slice(16, 22)  # summary floats: energy, poison, experience of me and the opponent (encode.go, exp 227)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--card-x", action="store_true")
    ap.add_argument("--plctr", action="store_true")
    ap.add_argument("--seed", type=int, default=22700)
    o = ap.parse_args()
    if not (o.card_x or o.plctr):
        raise SystemExit("nothing to do: pass --card-x and/or --plctr")
    env = Env([PROBE, PROBE], batch=1)
    spec, tables = env.spec, env.cards()
    env.close()
    ck = torch.load(o.src, map_location="cpu", weights_only=False)
    old_cfg = ModelConfig(**ck["cfg"])
    old = Model(spec, tables, old_cfg)
    old.load_state_dict(ck["state"])
    new_cfg = ModelConfig(**{**asdict(old_cfg), "card_x": old_cfg.card_x or o.card_x, "plctr": old_cfg.plctr or o.plctr})
    torch.manual_seed(o.seed)
    new = Model(spec, tables, new_cfg)
    missing, unexpected = new.load_state_dict(ck["state"], strict=False)
    if unexpected or any(not k.startswith(("cards.sub.", "cards.fx_")) for k in missing):
        raise SystemExit(f"unexpected state differences: missing {missing}, unexpected {unexpected}")
    out = {"src": o.src, "dst": o.dst, "card_x": new_cfg.card_x, "plctr": new_cfg.plctr, "new_params": len(missing)}
    if o.plctr and not old_cfg.plctr:
        w = new.glo_lin.weight
        out["plctr_old_weight_abs_mean"] = round(float(w[:, PL].detach().abs().mean()), 6)
        with torch.no_grad():
            w[:, PL] = 0
    with torch.no_grad():
        c0, a0 = old.cards()
        c1, a1 = new.cards()
    out["card_max_diff"] = float((c0 - c1).abs().max())
    out["ab_max_diff"] = float((a0 - a1).abs().max())
    if out["card_max_diff"] != 0 or out["ab_max_diff"] != 0:
        raise SystemExit(f"card vectors changed: {out}")
    extra = dict(ck.get("extra") or {})
    opt = extra.get("opt")
    if opt:
        old_names = [k for k, _ in old.named_parameters()]
        new_params = list(new.named_parameters())
        idx = {k: i for i, k in enumerate(old_names)}
        step = next((s["step"] for s in opt["state"].values() if "step" in s), None)
        state = {}
        for i, (k, p) in enumerate(new_params):
            j = idx.get(k)
            if j is not None and j in opt["state"]:
                state[i] = opt["state"][j]
            elif j is None:
                st = {"exp_avg": torch.zeros_like(p), "exp_avg_sq": torch.zeros_like(p)}
                if step is not None:
                    st["step"] = step.clone() if torch.is_tensor(step) else step
                state[i] = st
        if len(opt["param_groups"]) != 1 or len(opt["param_groups"][0]["params"]) != len(old_names):
            raise SystemExit("optimizer state does not match the model's parameters one group to one")
        opt = {"state": state, "param_groups": [{**opt["param_groups"][0], "params": list(range(len(new_params)))}]}
        extra["opt"] = opt
        out["opt_params"] = len(new_params)
    extra["converted_227"] = {"src": o.src, "card_x": new_cfg.card_x, "plctr": new_cfg.plctr}
    cfg = asdict(new_cfg)
    if not cfg.get("opt_layers"):
        for k in ("opt_layers", "opt_heads", "opt_ff"):
            cfg.pop(k, None)
    Path(o.dst).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"cfg": cfg, "state": new.state_dict(), "extra": extra}, o.dst)
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()

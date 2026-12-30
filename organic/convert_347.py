"""Exp 347: give a checkpoint its own vector for every extension effect (and every other code that shared an id), playing
as before.

  ORGANIC_LIB=<lib with org_card_codes> ORGANIC_SET=... [ORGANIC_PLCTR=1] python organic/convert_347.py SRC.pt DST.pt

Every new vector starts at zero, and the tool checks that every card the network was trained on keeps its exact card vector,
so in games of such cards it plays the same moves until it is trained further. Adam's state is carried by parameter name; the
new parameters start with none.

A card counts as trained on if its own vector isn't zero: cards that join a network's pool later start with a zero vector, and
training moves it as soon as the card is seen. (Cards of the pool a network was first made with start at random, so they always
count: 4 such cards of 334's network were never trained on. That keeps too much, never too little.) What only other cards use is cleaned up, so that they start from their rules alone:
- a row of the older id tables that no trained card uses becomes zero (it still held its random starting values);
- an old network reads an effect's number as an amount (number / 5), and goes on doing so only for effects of trained cards.
Growing the card pool: widen the network first (card_rows.py widen or pad_217.py), then convert, then export.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from convert_271 import DECKS, carry_adam  # noqa: E402
from env import Env  # noqa: E402
from model import Model, ModelConfig, cfg_dict, load  # noqa: E402

NEW = "cards.c_"


def trained_rows(model) -> torch.Tensor:
    """[C] bool: row 0 (no card) and every card the network was trained on. Without per-card vectors: all of them."""
    if model.cards.ids is None:
        return torch.ones(model.cards.card_f.shape[0], dtype=torch.bool)
    on = (model.cards.ids.weight != 0).any(-1)
    on[0] = True
    return on


def effects_in(spec, tables, rows=slice(None)) -> dict:
    """{effect: number} of the extension effects that these cards of the pool use."""
    names = {n: k for k, n in spec["exts"].items()}
    used = sorted(set(np.unique(tables["ins_code"][rows][..., 0]).tolist()) - {0})
    if unnamed := [n for n in used if n not in names]:
        raise SystemExit(f"the engine has no name for extension effects {unnamed}")
    return {names[n]: n for n in used}


def clear_unused(cards, on) -> int:
    """Zero the id-table rows that no card of on [C] uses, and return how many were not zero already."""
    b = {k: v[on] for k, v in cards.named_buffers() if v.shape[0] == on.shape[0]}
    ii, ai = b["ins_i"], b["ab_i"]
    reads = {"op": [ii[..., 0]], "ref": [ii[..., 1]], "vkind": [ii[..., 2]], "ictrl": [ii[..., 3]], "ab_kind": [ai[..., 0]],
             "trig": [ai[..., 1]], "static": [ai[..., 2]], "repl": [ai[..., 3]], "tgt": [ai[..., 4], ai[..., 6]],
             "actrl": [ai[..., 5]], "whose": [ai[..., 7]]}
    if cards.card_x:
        xi = b["fx_i"]
        reads |= {"sub": [b["card_xi"]], "fx_pred": [xi[..., 0], xi[..., 7]], "fx_sub": [xi[..., 1], xi[..., 6]],
                  "fx_nsub": [xi[..., 2]], "fx_owner": [xi[..., 3]], "fx_word": [xi[..., 4], xi[..., 5]]}
    n = 0
    with torch.no_grad():
        for name, ids in reads.items():
            w = getattr(cards, name).weight
            free = torch.ones(w.shape[0], dtype=torch.bool)
            free[torch.cat([i.flatten() for i in ids])] = False
            n += int((w[free] != 0).any(-1).sum())
            w[free] = 0
    return n


def convert(src, dst, spec, tables) -> dict:
    ck = torch.load(src, map_location="cpu", weights_only=False)
    if ck["cfg"].get("codes"):
        raise SystemExit(f"{src} is already converted")
    old = load(src, spec, tables)
    if old.cfg.inputs3:
        raise SystemExit("networks with the V3 inputs are not supported: their extra id tables would keep random rows")
    on = trained_rows(old)
    amounts = effects_in(spec, tables, on[1:].numpy())
    new_cfg = ModelConfig(**{**asdict(old.cfg), "codes": True, "ext_amount": amounts})
    new = Model(spec, tables, new_cfg)
    missing, unexpected = new.load_state_dict(ck["state"], strict=False)
    if unexpected or any(not k.startswith(NEW) for k in missing):
        raise SystemExit(f"unexpected state differences: missing {missing}, unexpected {unexpected}")
    cleared = clear_unused(new.cards, on)
    with torch.no_grad():
        (c0, a0), (c1, a1) = old.cards(), new.cards()
    if not (torch.equal(c0[on], c1[on]) and torch.equal(a0[on], a1[on])):
        raise SystemExit("card vectors changed")
    extra = dict(ck.get("extra") or {})
    if extra.get("opt"):
        extra["opt"] = carry_adam(extra["opt"], [k for k, _ in old.named_parameters()], list(new.named_parameters()))
    extra["converted_347"] = {"src": str(src), "card_rows": int(c0.shape[0]), "trained_cards": int(on.sum()) - 1}
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"cfg": cfg_dict(new_cfg), "state": new.state_dict(), "extra": extra}, dst)
    n0, n1 = (sum(p.numel() for p in m.parameters()) for m in (old, new))
    return {"src": str(src), "dst": str(dst), "card_rows": int(c0.shape[0]), "trained_cards": int(on.sum()) - 1, "params": [n0, n1], "opt": bool(extra.get("opt")),
            "unused_rows_cleared": cleared, "ext_amount": amounts}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--deck", help="any deck of the pool: only the pool's tables are read")
    o = ap.parse_args()
    probe = o.deck or next(DECKS.glob("*.json"))
    env = Env([probe, probe], batch=1)
    spec, tables = env.spec, env.cards()
    env.close()
    print(json.dumps(convert(o.src, o.dst, spec, tables)), flush=True)


if __name__ == "__main__":
    main()

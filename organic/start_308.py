"""Exp 308: 206's network in the MH3 format, with what an MH3 network knows about MH3's own cards. No engine needed.

  python organic/start_308.py 206.pt MH3NET.pt OUT.pt

206.pt is 206's own file (Foundations format), optimizer state included. Taken from MH3NET, weights and Adam's moments alike: the
vector of every card 206 never saw, the extra card inputs (cards.sub, cards.fx_*) and the player-counter inputs. Everything 206
trained stays as it is. The union pool keeps Foundations' cards in their own rows (checked by pad_217.py, 23 Dec). With a7-x-fbm as
MH3NET, which knows nothing about MH3, the result is 206's network itself in the MH3 format: what pad_217 and convert_227 make.
"""
import json
import sys

import torch

PL = slice(16, 22)   # the player-counter floats, as in convert_227.py
IDS, GLO = "cards.ids.weight", "glo_lin.weight"


def graft(b, m):
    """b: 206's file, m: MH3NET, as loaded. -> the new file. Parameter order (the optimizer's) is the state dict's."""
    bn, mn = list(b["state"]), list(m["state"])
    new = [n for n in mn if n not in b["state"]]
    assert [n for n in mn if n not in new] == bn and all(n.startswith(("cards.sub.", "cards.fx_")) for n in new), "the networks do not match"
    bo, mo = b["extra"]["opt"], m["extra"].get("opt")
    assert len(bo["state"]) == len(bn) and (mo is None or len(mo["state"]) == len(mn)), "optimizer state does not match"

    def join(n, old, own):
        if old is None:
            return own.clone()
        out = old.clone()
        if n == IDS:
            assert len(own) > len(old)
            out = torch.cat([old, own[len(old):]])
        elif n == GLO:
            out[:, PL] = own[:, PL]
        assert out.shape == own.shape, n
        return out
    state = {n: join(n, b["state"].get(n), m["state"][n]) for n in mn}
    step, opt = bo["state"][0]["step"], {}
    for i, n in enumerate(mn):
        o = bo["state"][bn.index(n)] if n in b["state"] else None
        opt[i] = {"step": step.clone() if torch.is_tensor(step) else step}
        for k in ("exp_avg", "exp_avg_sq"):
            opt[i][k] = join(n, o and o[k], mo["state"][i][k] if mo else torch.zeros_like(m["state"][n]))
    group = {**bo["param_groups"][0], "params": list(range(len(mn)))}
    return {"cfg": m["cfg"], "state": state, "extra": {**b["extra"], "opt": {"state": opt, "param_groups": [group]}}}


def main():
    src, mh3, out = sys.argv[1:4]
    b, m = (torch.load(p, map_location="cpu", weights_only=False) for p in (src, mh3))
    r = graft(b, m)
    r["extra"]["graft_308"] = {"from": src, "cards_from": mh3}
    torch.save(r, out)
    print(json.dumps({"out": out, "card_rows_from_the_mh3_network": len(r["state"][IDS]) - len(b["state"][IDS])}))


if __name__ == "__main__":
    main()

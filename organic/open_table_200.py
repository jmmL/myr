"""Exp 200: the counterfactual opening tables, a7 raw against itself, everything in Go (liborganic-200).

Stage A, bottoming (`bottom`): each hand is a training-deck seat forced to redraw once; the seven it then holds is
fixed by a seed (Deal.RedrawSeed) and played twice with different luck (opponent deck, both libraries' order and every
later random number fresh; same deck, seat, first seven and play or draw). In each replicate every distinct card of
the seven is put back in turn and the game finished. Logged once per hand: a7's probability for each card, a7's
value, pooled vector and hand-card vectors of the six-card position each card leaves, and the 306 yardstick facts
(117's BottomFeatures, never a candidate's input). Per branch: the result and a7's value at the focal seat's own
turns 2, 3 and 4.

Stage B, keep or redraw (`open`): each hand is a training-deck seat's first seven (Deal.HandSeed), played keep and
redraw (the redraw leg bottoms with stage A's pick, --bottom-rule), each twice with different luck; both legs of a
replicate share the deal's random stream (DealRng). Logged once per hand: a7's value, pooled vector and hand-card
vectors at the decision, the 218 yardstick facts plus 144's 32-other-hands block (a7 values only). Per leg and
replicate: the result and a7's value at the focal seat's own turns 2, 3, 4.

  ORGANIC_LIB=organic/liborganic-200.dylib python organic/open_table_200.py bottom --out DIR --hands 20000 --seed 22000
  ORGANIC_LIB=... python organic/open_table_200.py open --out DIR --hands 100000 --seed 22001 [--bottom-rule R.json]
  ... [--start K --count N]   # a shard (K a multiple of --chunk); chunks DIR/chunk_NNNN.npz, skipped when present

--deck-pool draft-zero/data/gorge-mh3/pool.tsv (exp 313) plays another set's decks. The engine refuses about 1.5% of
MH3 deck pairings: a refused deal never starts, and a hand with a refused deal in any replicate is dropped whole.

`check DIR` prints the table's consistency checks (both legs / replicates start together, branch counts) as JSON.
"""
import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
OPEN_KEEP, OPEN_REDRAW = 1, 2
TURN_UNSEEN = 9.0
R = 2  # luck replicates per hand
CMAX = 7  # candidates per hand (distinct cards of a seven)
D2 = 128  # a7's pooled vector (2 x d 64)
DV = 64  # a7's per-card vector
MAX_REFUSED, MAX_LOST = 0.05, 0.002  # share of deals: pairings the engine refuses, games without an opening log
TOL = 1e-4  # replicates / legs must agree on the network's numbers to float summation order


def split_decks(split, pool=POOL_TSV):
    pool = Path(pool)
    import deck_lists
    deck_lists.check_pool(pool)
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    return [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def run_deals(decks, deals, net, slots, extra=None):
    """Play fixed deals (a, b, seed, learner, open, bottom_choice, hand_seed, redraw_seed); model 0 is the learner.
    Returns {deal: (score, code, turns)}, {deal: opening log}, stats; a deal the engine refused is in neither."""
    used = sorted({d[0] for d in deals} | {d[1] for d in deals})
    loc = {d: k for k, d in enumerate(used)}
    mapped = [(loc[d[0]], loc[d[1]], *d[2:]) for d in deals]
    ex = {"search": True, "go_net": [str(net), str(net)], "open_log": True, "deal_rng": True, "open_vecs": True,
          "open_turns": True}
    ex.update(json.loads(os.environ.get("MATCH_EXTRA") or "{}"))   # exp 345: how both seats play, e.g. all_options
    ex.update(extra or {})
    env = Env([decks[d] for d in used], batch=min(slots, len(mapped)), opp=OPP_SELF, deals=mapped, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    ends, logs = {}, {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            ends[d] = ((1.0 if w == s else 0.0) if c == END_NATURAL else 0.5, c, int(obs["end_turns"][i]))
        for r in env.open_log():
            logs[r["deal"]] = r
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    for r in env.open_log():
        logs[r["deal"]] = r
    st = env.stats()
    env.close()
    refused = [d for d in range(len(deals)) if d not in ends]
    lost = [d for d in ends if d not in logs]
    if len(refused) != st.get("BadDeals", 0) or len(refused) > MAX_REFUSED * len(deals) or len(lost) > MAX_LOST * len(deals):
        raise RuntimeError(f"{len(refused)} of {len(deals)} deals without an end ({st.get('BadDeals', 0)} refused by the "
                           f"engine), {len(lost)} without an opening log (first {(refused + lost)[:5]})")
    return ends, logs, st


def turnv(r):
    t = r.get("turn_v") or [TURN_UNSEEN] * 3
    return np.array(t, np.float32)


def maxdiff(a, b):
    a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
    if a.shape != b.shape:
        return float("inf")
    return float(np.abs(a - b).max()) if a.size else 0.0


def draw_hands(n, n_decks, seed, redraw):
    """Per hand: deck, seat, hand seed (, redraw seed); per replicate: opponent deck and deal seed."""
    rng = np.random.default_rng(seed)
    hands = []
    for _ in range(n):
        h = {"a": int(rng.integers(n_decks)), "seat": int(rng.integers(2)), "hs": int(rng.integers(1, 2**62)),
             "rs": int(rng.integers(1, 2**62)) if redraw else 0,
             "b": [int(rng.integers(n_decks)) for _ in range(R)], "seed": [int(rng.integers(1, 2**62)) for _ in range(R)]}
        hands.append(h)
    return hands


def deal_of(h, r, open_, bc=0):
    a, b = (h["a"], h["b"][r]) if h["seat"] == 0 else (h["b"][r], h["a"])
    return (a, b, h["seed"][r], h["seat"], open_, bc, h["hs"], h["rs"])


def bottom_chunk(decks, hands, net, slots):
    """Stage A for a list of hands. Returns arrays (hands whose every branch ended are kept) and stats."""
    first = [deal_of(h, r, OPEN_REDRAW, 1) for h in hands for r in range(R)]
    e0, l0, st0 = run_deals(decks, first, net, slots)
    more, where = [], []
    gone = {k // R for k in range(len(first)) if k not in e0 or k not in l0}  # hands with a refused deal
    for k in range(len(first)):
        h, r = divmod(k, R)
        if h in gone:
            continue
        u = len(l0[k].get("bottom_cands") or [])
        for j in range(2, u + 1):
            more.append(deal_of(hands[h], r, OPEN_REDRAW, j))
            where.append((h, r, j - 1))
    e1, l1, st1 = run_deals(decks, more, net, slots) if more else ({}, {}, {"Games": 0, "Natural": 0})
    by = {w: k for k, w in enumerate(where)}
    H = len(hands)
    out = {"a": np.zeros(H, np.int32), "seat": np.zeros(H, np.int8), "on_play": np.zeros(H, np.int8),
           "b": np.zeros((H, R), np.int32), "u": np.zeros(H, np.int8), "first7": np.full((H, 7), -1, np.int32),
           "seven": np.full((H, 7), -1, np.int32), "cand": np.full((H, CMAX), -1, np.int32),
           "p": np.zeros((H, CMAX), np.float32), "av": np.zeros((H, CMAX), np.float32),
           "vec": np.zeros((H, CMAX, D2), np.float16), "hvec": np.zeros((H, CMAX, 6, DV), np.float16),
           "bf": np.zeros((H, CMAX, 306), np.float16), "score": np.full((H, R, CMAX), np.nan, np.float32),
           "code": np.zeros((H, R, CMAX), np.int8), "turnv": np.full((H, R, CMAX, 3), TURN_UNSEEN, np.float32),
           "ok": np.zeros(H, bool)}
    chk = {"rep_value_maxdiff": 0.0, "bad_hands": 0, "branch_mismatch": 0, "refused_hands": len(gone)}
    for h, hd in enumerate(hands):
        if h in gone:
            continue
        r0 = l0[h * R]
        cands = r0.get("bottom_cands") or []
        u = len(cands)
        order = sorted(range(u), key=lambda i: cands[i])  # canonical: by pool card id
        if u < 1 or u > CMAX or len(r0.get("bottom_hand") or []) != 7:
            chk["bad_hands"] += 1
            continue
        out["a"][h], out["seat"][h], out["on_play"][h], out["u"][h] = hd["a"], hd["seat"], int(r0["on_play"]), u
        out["b"][h] = hd["b"]
        out["first7"][h, :len(r0["hand"])] = r0["hand"]
        out["seven"][h] = r0["bottom_hand"]
        for ci, i in enumerate(order):
            out["cand"][h, ci] = cands[i]
            out["p"][h, ci], out["av"][h, ci] = r0["bottom_p"][i], r0["bottom_av"][i]
            out["vec"][h, ci] = r0["bottom_vec"][i]
            out["hvec"][h, ci] = r0["bottom_hand_vec"][i]
            out["bf"][h, ci] = r0["bottom_f"][i]
        ok = True
        for r in range(R):
            rr = l0[h * R + r]
            rc = rr.get("bottom_cands") or []
            if sorted(rc) != sorted(cands) or rr["bottom_hand"] != r0["bottom_hand"] or rr["on_play"] != r0["on_play"]:
                ok = False
                break
            m = dict(zip(rc, rr["bottom_av"]))
            chk["rep_value_maxdiff"] = max(chk["rep_value_maxdiff"], maxdiff([m[c] for c in cands], r0["bottom_av"]))
            for i, c in enumerate(rc):  # branch i+1 of this replicate put back card c
                if i == 0:
                    end, log = e0[h * R + r], rr
                else:
                    k = by.get((h, r, i))
                    if k is None or k not in e1 or k not in l1:
                        ok = False
                        break
                    end, log = e1[k], l1[k]
                if (log.get("bottom") or [None])[0] != c:
                    chk["branch_mismatch"] += 1
                    ok = False
                    break
                ci = order.index(cands.index(c))
                out["score"][h, r, ci], out["code"][h, r, ci] = end[0], end[1]
                out["turnv"][h, r, ci] = turnv(log)
            if not ok:
                break
        out["ok"][h] = ok
        if not ok:
            chk["bad_hands"] += 1
    st = {"games": st0["Games"] + st1["Games"], "natural": st0["Natural"] + st1["Natural"], **chk}
    return out, st


def open_chunk(decks, hands, net, slots, bottom_rule, possible):
    """Stage B for a list of hands: keep and redraw legs, R replicates each."""
    deals = [deal_of(h, r, leg) for h in hands for r in range(R) for leg in (OPEN_KEEP, OPEN_REDRAW)]
    extra = {"open_possible": possible}
    if bottom_rule:
        extra["bottom_rule"] = [str(bottom_rule), ""]
    ends, logs, st = run_deals(decks, deals, net, slots, extra)
    H = len(hands)
    nf = len(next(iter(logs.values()))["f"])
    out = {"a": np.zeros(H, np.int32), "seat": np.zeros(H, np.int8), "on_play": np.zeros(H, np.int8),
           "b": np.zeros((H, R), np.int32), "hand": np.full((H, 7), -1, np.int32), "value": np.zeros(H, np.float32),
           "f": np.zeros((H, nf), np.float32), "vec": np.zeros((H, D2), np.float16),
           "hvec": np.zeros((H, 7, DV), np.float16), "hcard": np.full((H, 7), -1, np.int32),
           "keep": np.zeros((H, R), np.float32), "redraw": np.zeros((H, R), np.float32),
           "keep_code": np.zeros((H, R), np.int8), "redraw_code": np.zeros((H, R), np.int8),
           "keep_turnv": np.zeros((H, R, 3), np.float32), "redraw_turnv": np.zeros((H, R, 3), np.float32),
           "redraw_bottom": np.full((H, R), -1, np.int32), "redraw_rule": np.zeros((H, R), bool),
           "ok": np.zeros(H, bool)}
    # The two legs of a replicate must start identically. Replicates share the hand and play or draw but not the
    # opponent's deck size (public: its library count), so a7's numbers may differ a little between them (logged).
    chk = {"leg_maxdiff": 0.0, "rep_value_maxdiff": 0.0, "bad_hands": 0, "refused_hands": 0}
    for h, hd in enumerate(hands):
        k0 = h * R * 2
        if any(k not in ends or k not in logs for k in range(k0, k0 + 2 * R)):
            chk["refused_hands"] += 1
            continue
        base = logs[k0]
        ok = len(base["hand"]) == 7 and len(base.get("hand_vec") or []) == 7
        for r in range(R):
            kp, rd = logs[k0 + 2 * r], logs[k0 + 2 * r + 1]
            chk["rep_value_maxdiff"] = max(chk["rep_value_maxdiff"], maxdiff([kp["value"]], [base["value"]]))
            chk["leg_maxdiff"] = max(chk["leg_maxdiff"], maxdiff(kp["vec"], rd["vec"]), maxdiff(kp["f"], rd["f"]),
                                     maxdiff([kp["value"]], [rd["value"]]))
            for lg in (kp, rd):
                ok = ok and lg["hand"] == base["hand"] and lg["on_play"] == base["on_play"]
            ok = ok and kp["mulls"] == 0 and rd["mulls"] == 1 and len(rd.get("bottom") or []) == 1
            if not ok:
                break
            out["keep"][h, r], out["keep_code"][h, r] = ends[k0 + 2 * r][:2]
            out["redraw"][h, r], out["redraw_code"][h, r] = ends[k0 + 2 * r + 1][:2]
            out["keep_turnv"][h, r], out["redraw_turnv"][h, r] = turnv(kp), turnv(rd)
            out["redraw_bottom"][h, r], out["redraw_rule"][h, r] = rd["bottom"][0], bool(rd.get("rule_bottom"))
        out["ok"][h] = ok
        if not ok:
            chk["bad_hands"] += 1
            continue
        out["a"][h], out["seat"][h], out["on_play"][h], out["b"][h] = hd["a"], hd["seat"], int(base["on_play"]), hd["b"]
        out["hand"][h], out["value"][h], out["f"][h] = base["hand"], base["value"], base["f"]
        out["vec"][h], out["hvec"][h], out["hcard"][h] = base["vec"], base["hand_vec"], base["hand_cards"]
    if chk["leg_maxdiff"] > TOL:
        raise RuntimeError(f"the two legs start apart: network numbers differ by {chk['leg_maxdiff']}")
    return out, {"games": st["Games"], "natural": st["Natural"], "bottom_dec": st.get("BottomDec", 0), **chk}


def summary_line(kind, data, st):
    ok = data["ok"]
    row = {"hands": int(len(ok)), "kept": int(ok.sum()), **st}
    if kind == "bottom" and ok.any():
        sc, p = data["score"][ok], data["p"][ok]
        mean_hand = np.nanmean(sc, axis=2)  # mean over candidates
        own = np.nansum(np.nan_to_num(sc) * p[:, None, :], axis=2) / np.maximum(p.sum(1), 1e-9)[:, None]
        row.update({"cands_mean": round(float(data["u"][ok].mean()), 2),
                    "score_after_mulligan": round(float(mean_hand.mean()), 4),
                    "a7_choice_score": round(float(own.mean()), 4),
                    "best_card_score": round(float(np.nanmax(np.nanmean(sc, axis=1), axis=1).mean()), 4)})
    if kind == "open" and ok.any():
        d = (data["redraw"] - data["keep"])[ok]
        row.update({"keep_score": round(float(data["keep"][ok].mean()), 4),
                    "redraw_minus_keep": round(float(d.mean()), 4),
                    "replicate_product": round(float((d[:, 0] * d[:, 1]).mean()), 4),
                    "on_play_share": round(float(data["on_play"][ok].mean()), 3)})
    return row


def gen(a, kind):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.split, a.deck_pool)
    hands = draw_hands(a.hands, len(decks), a.seed, redraw=kind == "bottom")
    meta = {"kind": kind, "args": vars(a), "n_decks": len(decks), "replicates": R, "net": str(a.net)}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    if a.start % a.chunk:
        raise SystemExit("--start must be a multiple of --chunk")
    t0, c0 = time.time(), cpu()
    end = min(a.hands, a.start + a.count) if a.count > 0 else a.hands
    log = open(out / f"gen_log_{a.start:06d}.jsonl", "a")
    for k in range(a.start, end, a.chunk):
        path = out / f"chunk_{k // a.chunk:04d}.npz"
        if path.exists():
            continue
        if time.time() - t0 > a.hours * 3600 or (cpu() - c0) / 3600 > a.cpu_hours:
            print(json.dumps({"stop": "cap", "chunk": k // a.chunk}), flush=True)
            break
        tc, cc = time.time(), cpu()
        part = hands[k:min(k + a.chunk, end)]
        if kind == "bottom":
            data, st = bottom_chunk(decks, part, a.net, a.slots)
        else:
            data, st = open_chunk(decks, part, a.net, a.slots, a.bottom_rule, a.possible)
        data["hand_idx"] = np.arange(k, k + len(part), dtype=np.int32)
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, **data)
        tmp.rename(path)
        w = time.time() - tc
        row = {"chunk": k // a.chunk, **summary_line(kind, data, st), "wall_s": round(w, 1),
               "games_per_s": round(st["games"] / max(w, 1e-9), 1), "cpu_s": round(cpu() - cc, 1),
               "cores_used": round((cpu() - cc) / max(w, 1e-9), 2), "wall_h_total": round((time.time() - t0) / 3600, 3)}
        print(json.dumps(row), flush=True)
        log.write(json.dumps(row) + "\n")
        log.flush()


def load(d):
    parts = [dict(np.load(p)) for p in sorted(Path(d).glob("chunk_[0-9][0-9][0-9][0-9].npz"))]
    if not parts:
        raise SystemExit(f"no chunks in {d}")
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["bottom", "open", "check"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--net", default=str(A7))
    ap.add_argument("--deck-pool", default=str(POOL_TSV), help="pool.tsv of the set to play (default Foundations)")
    ap.add_argument("--split", default="train")
    ap.add_argument("--hands", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=22000)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=0)
    ap.add_argument("--chunk", type=int, default=2500)
    ap.add_argument("--slots", type=int, default=256)
    ap.add_argument("--bottom-rule", default="", help="stage B: the redraw leg's bottoming rule (stage A's pick)")
    ap.add_argument("--possible", type=int, default=32, help="stage B: other hands for 144's block (a7 values)")
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--cpu-hours", type=float, default=30.0)
    a = ap.parse_args()
    if a.kind == "check":
        t = load(a.out)
        print(json.dumps({"hands": int(len(t["ok"])), "ok": int(t["ok"].sum())}))
        return
    gen(a, a.kind)


if __name__ == "__main__":
    main()

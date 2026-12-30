"""Exp 117 Stage A: generate paired forced-bottom branch labels on dirac.

Samples random focal-seat openings from FDN training decks, forces one London mulligan + keep, deduplicates
identical cards in the 7-card redrawn hand (~5.5 unique cards/hand), and plays one branch per unique card
(Deal.Open = OpenRedraw, Deal.BottomChoice = 1..U) with frozen a5 raw on both seats under DealRng.
Records each branch's terminal score y_j in {0, 0.5, 1} and BottomFeatures (306 floats) for each candidate.

  ORGANIC_LIB=organic/liborganic-117.dylib python organic/bottom_gen.py \
      --out organic/runs/117-mulligan-and-bottoming/bottom_labels --hands 40000 --seed 21170
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A5 = ROOT / "organic/runs/080-a5/L/final.orgw"


def split_decks(split):
    import deck_lists
    deck_lists.check_pool(POOL_TSV)
    rows = [ln.split("\t") for ln in POOL_TSV.read_text().splitlines()[1:]]
    return [POOL_TSV.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def _run_deals(decks, deals, net, slots):
    used = sorted({d[0] for d in deals} | {d[1] for d in deals})
    loc = {d: k for k, d in enumerate(used)}
    mapped = [(loc[a], loc[b], s, l, o, bc) for a, b, s, l, o, bc in deals]
    env = Env([decks[d] for d in used], batch=min(slots, len(mapped)), opp=OPP_SELF, deals=mapped,
              extra={"search": True, "go_net": [str(net), str(net)], "open_log": True, "deal_rng": True})
    env.bind_search()
    obs = env.search_reset()
    ends, logs = {}, {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            ends[int(obs["end_deal"][i])] = (int(obs["end_code"][i]), int(obs["end_winner"][i]), int(obs["end_turns"][i]))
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
    return ends, logs, st


def play_chunk(decks, hands, net, slots):
    """hands: list of (a, b, seed, seat). First runs BottomChoice=1 for all hands to get U and BottomF,
    then runs BottomChoice=2..U for the remaining branches."""
    deals0 = [(a, b, s, l, 2, 1) for a, b, s, l in hands]
    ends0, logs0, st0 = _run_deals(decks, deals0, net, slots)

    extra_deals = []
    extra_map = []  # (hand_idx, cand_idx)
    for k in range(len(hands)):
        r = logs0.get(k)
        if not r or not r.get("bottom_cands"):
            continue
        u = len(r["bottom_cands"])
        a, b, s, l = hands[k]
        for bc in range(2, u + 1):
            extra_deals.append((a, b, s, l, 2, bc))
            extra_map.append((k, bc - 1))

    ends1, logs1 = {}, {}
    st1 = {"Games": 0, "Natural": 0}
    if extra_deals:
        ends1, logs1, st1 = _run_deals(decks, extra_deals, net, slots)

    # Map extra deals cleanly by (hand_idx, cand_idx)
    extra_by_hc = {}
    for idx, (hk, ci) in enumerate(extra_map):
        extra_by_hc[(hk, ci)] = (ends1.get(idx), logs1.get(idx))

    branch_hand_idx, branch_cand, branch_score, branch_f, branch_centered = [], [], [], [], []
    natural_hands = 0
    for k, (a, b, s, l) in enumerate(hands):
        r0 = logs0.get(k)
        e0 = ends0.get(k)
        if not r0 or not e0 or not r0.get("bottom_cands"):
            continue
        cands = r0["bottom_cands"]
        feats = r0["bottom_f"]
        u = len(cands)
        if u < 2 or e0[0] != END_NATURAL:
            continue
        scores = [(1.0 if e0[1] == l else 0.0)]
        ok = True
        for ci in range(1, u):
            ei, ri = extra_by_hc.get((k, ci), (None, None))
            if not ei or not ri or ei[0] != END_NATURAL or ri.get("bottom") != [cands[ci]]:
                ok = False
                break
            scores.append(1.0 if ei[1] == l else 0.0)
        if not ok:
            continue
        natural_hands += 1
        mean_y = sum(scores) / len(scores)
        for ci in range(u):
            branch_hand_idx.append(k)
            branch_cand.append(cands[ci])
            branch_score.append(scores[ci])
            branch_centered.append(scores[ci] - mean_y)
            branch_f.append(feats[ci])

    out = {
        "hand_idx": np.array(branch_hand_idx, dtype=np.int32),
        "cand": np.array(branch_cand, dtype=np.int32),
        "score": np.array(branch_score, dtype=np.float32),
        "centered": np.array(branch_centered, dtype=np.float32),
        "f": np.array(branch_f, dtype=np.float32) if branch_f else np.zeros((0, 306), dtype=np.float32),
    }
    stats = {"games": st0["Games"] + st1["Games"], "natural_hands": natural_hands, "branches": len(branch_score)}
    return out, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--net", default=str(A5))
    ap.add_argument("--split", default="train")
    ap.add_argument("--hands", type=int, default=40000)
    ap.add_argument("--start", type=int, default=0, help="first hand index to generate (for sharding)")
    ap.add_argument("--count", type=int, default=0, help="number of hands from --start (0: all remaining)")
    ap.add_argument("--seed", type=int, default=21170)
    ap.add_argument("--chunk", type=int, default=2500)
    ap.add_argument("--slots", type=int, default=256)
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--cpu-hours", type=float, default=8.0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.split)
    rng = np.random.default_rng(a.seed)
    hands = [(int(rng.integers(len(decks))), int(rng.integers(len(decks))), int(rng.integers(1, 2**62)),
              int(rng.integers(2))) for _ in range(a.hands)]
    (out / "meta.json").write_text(json.dumps({"args": vars(a), "n_decks": len(decks), "f_layout": "BottomFeatures-306"}, indent=1))
    t0, c0 = time.monotonic(), cpu()
    log = open(out / "gen_log.jsonl", "a")
    end = min(a.hands, a.start + a.count) if a.count > 0 else a.hands
    for s in range(a.start, end, a.chunk):
        p = out / f"chunk_{s // a.chunk:04d}.npz"
        if p.exists():
            continue
        if time.monotonic() - t0 > a.hours * 3600 or cpu() - c0 > a.cpu_hours * 3600:
            break
        tc, cc = time.monotonic(), cpu()
        data, st = play_chunk(decks, hands[s:min(s + a.chunk, end)], a.net, a.slots)
        np.savez_compressed(p, **data)
        contrast = float((data["centered"] != 0).mean()) if len(data["centered"]) else 0.0
        row = {"chunk": p.name, "hands": min(a.chunk, a.hands - s), "natural_hands": st["natural_hands"],
               "branches": st["branches"], "games": st["games"], "contrast_share": round(contrast, 4),
               "mean_score": round(float(data["score"].mean()), 4) if len(data["score"]) else 0.0,
               "wall_s": round(time.monotonic() - tc, 1), "cpu_s": round(cpu() - cc, 1)}
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()

"""Exp 090: paired opening-hand labels on dirac.

Each opening is one random deal from the FDN training decks (seat decks, shuffle seed, focal seat drawn at random)
played twice by frozen a5 (raw, sampled, both seats, all in Go): once with the focal seat forced to keep its first
seven, once forced to take one London mulligan and keep the next hand (a5 puts the card back). Both legs start from
the same deal and the same random stream (DealRng). The label is the focal seat's score (win 1, draw/stall 0.5,
loss 0) in the redraw leg minus the keep leg. The features are the focal seat's own view of its first seven
(liborganic-090 OpenFeatures: hand facts, own deck facts, play or draw, a5's value); never the other leg, the
opponent's cards or future draws.

  ORGANIC_LIB=organic/liborganic-090.dylib python organic/open_gen.py --out organic/runs/090-learned-mulligan/labels \
      --openings 40000 --seed 20900 [--chunk 2000] [--slots 256] [--hours 3] [--cpu-hours 20]

Chunks are saved as OUT/chunk_NNNN.npz and skipped when present (resume by rerunning the same command).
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


def play_chunk(decks, openings, net, slots, bottom_net="", possible=0):
    """openings: list of (deck a, deck b, seed, focal seat) as indexes into decks. Returns per-opening arrays."""
    used = sorted({o[0] for o in openings} | {o[1] for o in openings})
    loc = {d: k for k, d in enumerate(used)}
    deals = []
    for a, b, s, l in openings:
        deals += [(loc[a], loc[b], s, l, 1), (loc[a], loc[b], s, l, 2)]
    extra = {"search": True, "go_net": [str(net), str(net)], "open_log": True, "deal_rng": True}
    if bottom_net:
        extra["bottom_net"] = [str(bottom_net), str(bottom_net)]
    if possible:
        extra["open_possible"] = possible  # exp 144: append the possible-hands block (liborganic-134+)
    env = Env([decks[d] for d in used], batch=min(slots, len(deals)), opp=OPP_SELF, deals=deals, extra=extra)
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
    missing = [d for d in range(len(deals)) if d not in ends or d not in logs]
    if missing:
        raise RuntimeError(f"{len(missing)} deals without an end or an opening log (first {missing[:5]})")
    n = len(openings)
    out = {k: np.zeros(n, t) for k, t in [("a", np.int32), ("b", np.int32), ("seed", np.uint64), ("seat", np.int8),
                                          ("on_play", np.int8), ("value", np.float32), ("keep_score", np.float32),
                                          ("redraw_score", np.float32), ("keep_code", np.int8), ("redraw_code", np.int8),
                                          ("keep_turns", np.int16), ("redraw_turns", np.int16), ("bottom", np.int32),
                                          ("redraw_mulls", np.int8)]}
    out["hand"] = np.full((n, 7), -1, np.int32)
    out["f"] = np.zeros((n, len(logs[0]["f"])), np.float32)
    for k, (a, b, s, l) in enumerate(openings):
        kp, rd = logs[2 * k], logs[2 * k + 1]
        if kp["hand"] != rd["hand"] or kp["f"] != rd["f"] or kp["on_play"] != rd["on_play"] or kp["seat"] != l:
            raise RuntimeError(f"opening {k}: the two legs start apart")
        if kp["mulls"] != 0 or rd["mulls"] != 1 or len(rd["bottom"] or []) != 1:
            raise RuntimeError(f"opening {k}: keep leg {kp['mulls']} mulligans, redraw leg {rd['mulls']} ({rd['bottom']})")
        sc = []
        for d in (2 * k, 2 * k + 1):
            code, win, turns = ends[d]
            sc.append((1.0 if win == l else 0.0) if code == END_NATURAL else 0.5)
        out["a"][k], out["b"][k], out["seed"][k], out["seat"][k] = a, b, s, l
        out["on_play"][k], out["value"][k] = int(kp["on_play"]), kp["value"]
        out["keep_score"][k], out["redraw_score"][k] = sc
        out["keep_code"][k], out["redraw_code"][k] = ends[2 * k][0], ends[2 * k + 1][0]
        out["keep_turns"][k], out["redraw_turns"][k] = ends[2 * k][2], ends[2 * k + 1][2]
        out["bottom"][k], out["redraw_mulls"][k] = rd["bottom"][0], rd["mulls"]
        out["hand"][k, :len(kp["hand"])] = kp["hand"]
        out["f"][k] = kp["f"]
    return out, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--net", default=str(A5), help="frozen model's Go export (a5)")
    ap.add_argument("--bottom-net", default="", help="optional BottomNet JSON for redraw bottoming")
    ap.add_argument("--split", default="train")
    ap.add_argument("--openings", type=int, default=40000)
    ap.add_argument("--start", type=int, default=0, help="first opening index to generate (for sharding)")
    ap.add_argument("--count", type=int, default=0, help="number of openings from --start (0: all remaining)")
    ap.add_argument("--seed", type=int, default=20900)
    ap.add_argument("--possible", type=int, default=0, help="exp 144: other hands per opening for the possible-hands "
                    "block (OpenFeatures + 6; needs liborganic-134 or later); 0: off")
    ap.add_argument("--chunk", type=int, default=2000)
    ap.add_argument("--slots", type=int, default=256)
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--cpu-hours", type=float, default=20.0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.split)
    rng = np.random.default_rng(a.seed)
    openings = [(int(rng.integers(len(decks))), int(rng.integers(len(decks))), int(rng.integers(1, 2**62)),
                 int(rng.integers(2))) for _ in range(a.openings)]
    meta = {"args": vars(a), "n_decks": len(decks), "pool": str(POOL_TSV), "f_layout": "liborganic-090 OpenFeatures"
            + (f" + exp 144 possible-hands block (K {a.possible})" if a.possible else "")}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    land = None
    t0, c0 = time.time(), cpu()
    end = min(a.openings, a.start + a.count) if a.count > 0 else a.openings
    for k in range(a.start, end, a.chunk):
        c = k // a.chunk
        path = out / f"chunk_{c:04d}.npz"
        if path.exists():
            continue
        if time.time() - t0 > a.hours * 3600 or (cpu() - c0) / 3600 > a.cpu_hours:
            print(json.dumps({"stop": "cap", "chunk": c, "wall_h": round((time.time() - t0) / 3600, 2),
                              "cpu_h": round((cpu() - c0) / 3600, 2)}), flush=True)
            break
        tc, cc = time.time(), cpu()
        r, st = play_chunk(decks, openings[k:min(k + a.chunk, end)], a.net, a.slots, a.bottom_net, a.possible)
        np.savez_compressed(path, **r)
        if land is None:
            probe = Env(decks[:1], batch=1)
            land = probe.cards()["card_f"][:, 0] > 0
            probe.close()
        diff = r["redraw_score"] - r["keep_score"]
        nl = (land[np.maximum(r["hand"], 0)] & (r["hand"] >= 0)).sum(1)
        by_lands = {int(n): [int((nl == n).sum()), round(float(diff[nl == n].mean()), 3)] for n in np.unique(nl)}
        w = time.time() - tc
        print(json.dumps({
            "chunk": c, "openings": len(diff), "games": 2 * len(diff), "wall_s": round(w, 1),
            "games_per_s": round(2 * len(diff) / w, 1), "cpu_s": round(cpu() - cc, 1),
            "mean_redraw_minus_keep": round(float(diff.mean()), 4), "mean_abs": round(float(np.abs(diff).mean()), 4),
            "nonzero_share": round(float((diff != 0).mean()), 4),
            "natural": round(float(((r["keep_code"] == END_NATURAL) & (r["redraw_code"] == END_NATURAL)).mean()), 4),
            "keep_score": round(float(r["keep_score"].mean()), 4), "on_play_share": round(float(r["on_play"].mean()), 3),
            "by_lands[n: count, mean diff]": by_lands, "decisions": st["Decisions"], "games_env": st["Games"],
            "wall_h_total": round((time.time() - t0) / 3600, 3)}), flush=True)


if __name__ == "__main__":
    main()

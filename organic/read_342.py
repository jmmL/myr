"""Exp 342's cloud check: is a learned row worth more after a decision that matters? Reads the probe's JSON lines.

    python3 organic/read_342.py DIR_OR_FILE ... [--out result.json] [--boot 1000]

A start is a decision where the network is unsure (top move under 90%) and the look's spread over its first set of dealt worlds is in the top 5% of all
decisions of that set of cards; at most two a game. Rows count only for the player who decides at the start, from there on. The worth of a row
when half of the rows follow such starts = (what a row teaches)^2 / noise, against ordinary rows. Rule: report section 5, fixed before the run.
"""
import argparse, glob, json, os
import numpy as np

LAM, TOP, SHARE = .95, .05, .5


def load(paths):
    """Whole games as (rows, end), by set. A file's name begins with its set."""
    out = {"fdn": [], "mh3": []}
    for p in paths:
        for fn in sorted(glob.glob(os.path.join(p, "**", "*.jsonl"), recursive=True)) if os.path.isdir(p) else [p]:
            cur = []
            for ln in open(fn):
                try:
                    r = json.loads(ln)
                except ValueError:      # a line cut off when the session ended
                    break
                if "end" in r:
                    if cur and r["w"] >= 0 and len({x["g"] for x in cur}) == 1 and cur[0]["g"] == r["end"]:
                        out[os.path.basename(fn)[:3].lower()].append((cur, r))
                    cur = []
                elif cur and cur[-1]["g"] != r["g"]:       # the game before this one crashed and was left out
                    cur = [r]
                else:
                    cur.append(r)
    return out


def table(games):
    """One line a decision: game, seat, unsure, look spread, noise (squared policy gradient), weight and teachable size where played out."""
    T = []
    for g, (rs, end) in enumerate(games):
        adv = [0.] * len(rs)
        for s in (0, 1):
            nxt, a, last = float(end["w"] == s), 0., True
            for i in reversed([i for i, r in enumerate(rs) if r["s"] == s]):
                a = nxt - rs[i]["v"] + (0. if last else LAM * a)
                adv[i], nxt, last = a, rs[i]["v"], False
        for i, r in enumerate(rs):
            p = np.array(r["p"]); e = -p; e[r["a"]] += 1
            spread = 0.
            if "l" in r:
                l = np.array(r["l"]); spread = p @ (l - p @ l) ** 2
            w = sig = gap = 0.
            if "f" in r:
                w = r["w"]
                if r["f"]:
                    js = [int(j) for j in r["f"]]; q = p[js] / p[js].sum()
                    F = np.array([[{"0": 0, "1": 1}.get(c, .5) for c in r["f"][str(j)]] for j in js], float)
                    d = [h - q @ h for h in (F[:, ::2].mean(1), F[:, 1::2].mean(1))]      # even deals: the real hand, odd ones: dealt again
                    sig = (q ** 2) @ (d[0] * d[1])           # what holds in both halves: a gain the player could have known about
            T.append((g, r["s"], p.max() < .9, spread, adv[i] ** 2 * (e @ e), w, sig, float(end["w"] == r["s"]) - r["v"], r["k"], len(r.get("f", ()))))
    return np.array(T, float)


def starts(t, seat=True):
    """Each decision's chance-weighted number of starts that lead to it."""
    g, s, unsure, spread = t[:, 0], t[:, 1], t[:, 2] > 0, t[:, 3]
    hit = unsure & (spread >= max(np.quantile(spread, 1 - TOP), 1e-9))
    w = np.zeros(len(t))
    cut = np.flatnonzero(np.diff(g, prepend=-1))
    for a, b in zip(cut, [*cut[1:], len(t)]):
        n = hit[a:b].sum()
        for q in (0, 1) if n else ():
            m = (s[a:b] == q) if seat else np.ones(b - a, bool)
            h = hit[a:b] & (s[a:b] == q)
            w[a:b] += np.cumsum(h) * m * min(1, 2 / n)
    return hit, w


def worth(t, w, b):
    """b: how often each decision's game counts."""
    tw, sig, m2 = t[:, 5], t[:, 6], t[:, 4]
    mean = lambda y, q: (b * q * y).sum() / (b * q).sum()
    teach = mean(sig, tw * w) / mean(sig, tw)
    noise = mean(m2, w) / mean(m2, np.ones(len(t)))
    return (SHARE * teach + 1 - SHARE) ** 2 / (SHARE * noise + 1 - SHARE), teach, noise


def read(games, boot=1000, seed=342, seat=True):
    t = table(games); hit, w = starts(t, seat); n = len(games); g = t[:, 0].astype(int)
    rng = np.random.default_rng(seed)
    B = np.array([worth(t, w, np.bincount(rng.integers(0, n, n), minlength=n)[g]) for _ in range(boot)])
    x = worth(t, w, np.ones(len(t))); part = np.bincount(g, t[:, 5] * t[:, 6], n) / (t[:, 5] * t[:, 6]).sum()
    rest = worth(t, w, (g != part.argmax()).astype(float))
    lo, hi = np.quantile(B, [.05, .95], axis=0)
    bias = lambda m: float((t[m, 7]).mean()) if m.any() else None
    return {"games": n, "rows": len(t), "played_out": int((t[:, 9] > 0).sum()), "starts_a_game": round(hit.sum() / n, 2),
            **{k: [round(float(v), 3) for v in (x[i], lo[i], hi[i])] for i, k in enumerate(("worth", "teaches", "noise"))},
            "largest_game_holds": round(float(part.max()), 3), "worth_without_it": round(float(rest[0]), 3),
            "result_minus_forecast_at_starts": bias(hit), "result_minus_forecast_everywhere": bias(hit | True)}, B[:, 0]


def rule(r):
    """r: {"fdn": (dict, boots), "mh3": ...}. Go on if the average of the sets is at least 1.25, its 90% range stays above 1.0 and no single game decides it."""
    avg = np.mean([r[s][0]["worth"][0] for s in r]); b = np.mean([r[s][1] for s in r], axis=0)
    lo, hi = np.quantile(b, [.05, .95]); big = max(r[s][0]["largest_game_holds"] for s in r)
    v = "stop" if not (avg >= 1.25 and lo >= 1) else "unsettled" if big > .25 else "go on"
    return {"average": round(float(avg), 3), "range90": [round(float(lo), 3), round(float(hi), 3)], "verdict": v}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("paths", nargs="+"); ap.add_argument("--out"); ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--both-seats", action="store_true", help="count both players' rows (only to compare)")
    ap.add_argument("--least", type=int, default=0, help="fail with fewer games than this on either set")
    a = ap.parse_args(); G = load(a.paths)
    if min(map(len, G.values())) < max(a.least, 1):
        raise SystemExit(f"[342] too few whole games to read: { {s: len(g) for s, g in G.items()} }, at least {max(a.least, 1)} a set")
    r = {s: read(g, a.boot, seat=not a.both_seats) for s, g in G.items()}
    out = {**{s: r[s][0] for s in r}, **rule(r)}
    print(json.dumps(out, indent=1))
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)

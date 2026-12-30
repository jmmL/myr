"""Exp 340's cheaper test: the reading, fixed before the run (experiments/2026-12-25_340_thinking-time.md, section 5).

  python3 organic/read_340m.py ROWS.jsonl ... [--out result.json] [--control]

Rows come from TestMoves340 (organic/patches/340-changed-moves.patch). Only whole games count. In every number a player's
gain in a game is the sum, over the moves where the longer search differs, of how much more often its move wins than today's.
S: search plays this turn and the next, then the network finishes. F: the network alone finishes; far more precise, and if it
leans, it leans to the longer search, whose imagined games the network plays too. Q: the longer search's own estimate, which
flatters the move it chose. `slope`: how much of F's gaps S finds again, move by move. Ranges resample whole games.
--control: the check on a known answer. The bot with search against its network alone; F's sum must equal the lead in wins."""
import argparse
import json
import sys

import numpy as np

SETS = ("fdn", "mh3")
WORTH = 0.5   # points a game: less isn't worth twice the thinking time
S_TOP = 1.0   # S is the rougher one: it has to rule out this much


def load(files):
    """{set: ({game: end row}, [rows of whole games], {game: winner})}"""
    out = {k: ({}, [], {}) for k in SETS}
    if len({f.split("/")[-1] for f in files}) < len(files):
        raise SystemExit("the same rows file is named twice")
    for f in files:
        name = f.split("/")[-1]
        side = next(k for k in SETS if f"{k}-" in name)
        ends, rows, won = out[side]
        for ln in open(f):
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue   # cut off by the session's end
            g = (name, r["deal"])
            if "elig" in r:   # the engine's own line for a finished game
                won[g] = r["winner"]
            elif r.get("end"):
                ends[g] = r
            else:
                rows.append({**r, "g": g})
    for k, (e, _, w) in out.items():
        if n := sum(g not in w for g in e):
            print(f"{k}: {n} games left out, stopped by a crash")
    return {k: ({g: r for g, r in e.items() if g in w}, [r for r in rows if r["g"] in e and r["g"] in w], w) for k, (e, rows, w) in out.items()}


def gain(r, part):
    """One changed move: how much better the longer search's move is; None if this part didn't look at it."""
    if part == "q":
        return r["q"][1] - r["q"][0]
    d = r.get(part)
    if part == "s" and d is None:
        return 0.0   # no deal was drawn here: the others, divided by their average number, stand for it
    if not d or not d["old"]:
        return None
    x = np.array(d["new"]) - np.array(d["old"])
    return float(x.mean()) * (r["ns"] / r["lam"] if part == "s" else 1.0)


def slope(rows):
    """Regression of S's gap on F's over changed moves, with F's own noise taken out (its deals split in halves)."""
    a = b = 0.0
    for r in rows:
        if r.get("same") or not r.get("f") or len(r["f"]["old"]) < 4:
            continue
        x = np.array(r["f"]["new"]) - np.array(r["f"]["old"])
        a += gain(r, "s") * x.mean()
        b += x[::2].mean() * x[1::2].mean()
    return a, b


def per_game(games, rows, part, players=2):
    ix = {g: i for i, g in enumerate(games)}
    v = np.zeros(len(ix))
    for r in rows:
        x = None if r.get("same") else gain(r, part)
        if x is not None:
            v[ix[r["g"]]] += 100 * x / players
    return v


def boot(v, rng, B=10000):
    return np.concatenate([v[rng.integers(len(v), size=(500, len(v)))].mean(1) for _ in range(B // 500)])


def verdict(tot):
    """Fixed before the run; "drop" is tested first. tot: {"s" and "f": {"points_a_game", "95"}}, the average of the two sets."""
    (sl, sh), (fl, fh) = tot["s"]["95"], tot["f"]["95"]
    if fh < WORTH and sh < S_TOP:
        return "drop: longer thinking isn't worth twice the time"
    if sl > 0 and fl > 0 and tot["s"]["points_a_game"] >= WORTH:
        return "worth a match: longer thinking gains"
    return "unclear"


def rng95(b):
    return [round(float(x), 2) for x in np.percentile(b, [2.5, 97.5])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--control", action="store_true")
    a = ap.parse_args()
    data, res, rng, avg, diff = load(a.files), {}, np.random.default_rng(340), {}, []
    for k in SETS:
        games, rows, won = data[k]
        if len(games) < 2:
            print(f"{k}: too few whole games")
            continue
        e, n = list(games.values()), len(games)
        moves, lim, chg = (sum(sum(x[f]) for x in e) for f in ("moves", "lim", "chg"))
        t = np.array([x["sec"] for x in e])
        q = res[k] = {"games": n, "searched_moves": moves, "changed_pct": round(100 * chg / moves, 2), "changed_a_player_a_game": round(chg / n / 2, 3),
                      "lost_deals": sum(r.get("bad", 0) for r in rows)}
        if a.control:
            v = per_game(games, rows, "f", 1)
            w = np.array([100 * ((won[g] == g[1] % 2) - 0.5) if won[g] >= 0 else 0.0 for g in games])
            q |= {"sum_of_moves": round(v.mean(), 2), "sum_95": rng95(boot(v, rng)), "wins": round(w.mean(), 2), "wins_95": rng95(boot(w, rng)),
                  "difference": round((v - w).mean(), 2), "difference_95": rng95(boot(v - w, rng))}
            print(k, json.dumps(q))
            diff.append(((v - w).mean(), boot(v - w, rng)))
            continue
        q |= {"past_todays_limits_pct": round(100 * lim / moves, 2), "time_ratio": round(float(t[:, 1].sum() / t[:, 0].sum()), 2)}
        for part in ("s", "f", "q"):
            v = per_game(games, rows, part)
            b = boot(v, rng)
            avg.setdefault(part, []).append((v.mean(), b))
            q[part] = {"points_a_game": round(float(v.mean()), 2), "95": rng95(b), "sd_a_game": round(float(v.std(ddof=1)), 2)}
        top = sorted((abs(x) for x in per_game(games, rows, "s")), reverse=True)
        ab = {}
        for r in rows:
            u = slope([r])
            o = ab.setdefault(r["g"], [0.0, 0.0])
            o[0] += u[0]
            o[1] += u[1]
        m = np.array(list(ab.values()))
        if len(m) > 1 and m[:, 1].sum() > 0:
            w = np.array([m[rng.integers(len(m), size=len(m))].sum(0) for _ in range(4000)])
            w = w[w[:, 1] > 0]
            q["slope"] = {"s_on_f": round(float(m[:, 0].sum() / m[:, 1].sum()), 2), "95": rng95(w[:, 0] / w[:, 1])}
        q["s_deals"] = sum(r["ns"] for r in rows if not r.get("same"))
        q["largest_game_share"] = round(float(top[0] / max(sum(top), 1e-9)), 3)
        print(k, json.dumps(q))
    if a.control and len(diff) == 2:
        b = rng95(np.mean([x for _, x in diff], axis=0))
        res["average"] = {"difference": round(float(np.mean([m for m, _ in diff])), 2), "95": b, "ok": b[0] <= 0 <= b[1]}
        print("average", json.dumps(res["average"]), "| ok decides whether the main result counts")
    if not a.control and all(k in res for k in SETS):
        tot = res["average"] = {p: {"points_a_game": round(float(np.mean([m for m, _ in x])), 2), "95": rng95(np.mean([b for _, b in x], axis=0))}
                                for p, x in avg.items()}
        res["verdict"] = verdict(tot)
        print("average", json.dumps(tot), "|", res["verdict"])
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    sys.exit(main())

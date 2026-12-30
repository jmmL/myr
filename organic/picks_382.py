"""Exp 382, second part: which human plays really beat c1's. Picks come from the full run, the verdict from fresh deals alone.
  picks_382.py pick OUT.json N ROWS...              the N turns with the highest estimated gain
  picks_382.py read OUT.json FRESH_ROWS... -- ROWS...
The estimate pulls a turn's gain towards its set's average by as much as its own deal noise asks. The rule for the verdict is in the report, section 11."""
import collections, json, math, statistics as S, sys

rows = lambda fs: [(f.split("/")[-1].split("_")[0], json.loads(x)) for f in fs for x in open(f)]
norm = lambda z: .5 * math.erfc(z / math.sqrt(2))


def gain(r, res="c1"):
    a, b = (r["human"], r[res]) if res != "j2" else (r["j2"][0], r["j2"][2])
    d = [100 * (x - y) for x, y in zip(a, b)]
    return S.mean(d), S.stdev(d) / math.sqrt(len(d))


def usable(R):
    return [(s, r) for s, r in R if r["k"] >= 0 and r["human"] and not r.get("miss") and r["k"] < r["of"] - 2]


if sys.argv[1] == "pick":
    R = [(s, r, *gain(r)) for s, r in usable(rows(sys.argv[4:])) if any(r["dc1"])]
    out = []
    for s in ("fdn", "mh3"):
        q = [x for x in R if x[0] == s]; m = S.mean(x[2] for x in q); noise = S.mean(x[3] ** 2 for x in q)
        t2 = max(1, S.variance([x[2] for x in q]) - noise); print(s, len(q), f"average {m:.1f}, true spread {math.sqrt(t2):.1f}")
        for _, r, g, e in q:
            e2 = max(e * e, noise / 4)   # a turn whose 24 deals nearly all ended alike isn't known that well
            out.append((m + (g - m) * t2 / (t2 + e2), s, r["id"], r["k"], round(g, 1)))
    out = sorted(out, reverse=True)[:int(sys.argv[3])]
    print("estimated gain from", round(out[0][0], 1), "to", round(out[-1][0], 1), collections.Counter(x[1] for x in out))
    json.dump({s: {i: [y[3] for y in out if y[2] == i and y[1] == s] for i in {y[2] for y in out if y[1] == s}} for s in ("fdn", "mh3")}, open(sys.argv[2], "w"), indent=0)
else:
    cut = sys.argv.index("--"); want = json.load(open(sys.argv[2])); old = {(r["id"], r["k"]): r for _, r in rows(sys.argv[cut + 1:])}
    got = {(r["id"], r["k"]): (s, r) for s, r in rows(sys.argv[3:cut]) if r["k"] >= 0}
    n = sum(len(v) for g in want.values() for v in g.values()); T = []; lost = collections.Counter()
    for (i, k), (s, r) in got.items():
        o = old[i, k]
        if any(r.get(x) != o.get(x) for x in ("line", "life", "turn")) or any(sorted(r[x] or []) != sorted(o[x] or []) for x in ("hand",)) or [sorted(x or []) for x in r["board"]] != [sorted(x or []) for x in o["board"]]: lost["another position"] += 1; continue
        if r.get("miss") or not r["human"]: lost["a miss"] += 1; continue
        g, e = gain(r); T.append(dict(s=s, r=r, g=g, e=e, p=norm(g / e) if e else 1., g2=gain(r, "j2")[0], old=gain(o)[0], differ=S.mean(r["dc1"])))
    lost["not rebuilt"] = n - len(got); T.sort(key=lambda t: t["p"]); m = len(T)
    top = max([j + 1 for j, t in enumerate(T) if t["p"] <= .10 * (j + 1) / m], default=0)
    print(f"picked {n}, judged {m}, left out {dict(lost)}")
    print(f"average gain: first deals {S.mean(t['old'] for t in T):+.1f}, fresh deals {S.mean(t['g'] for t in T):+.1f} (+-{1.96 * S.stdev([t['g'] for t in T]) / math.sqrt(m):.1f}), fresh with 355's network playing on {S.mean(t['g2'] for t in T):+.1f}")
    print(f"above 0 at p<=0.05: {sum(t['p'] <= .05 for t in T)}, by chance alone at most {.05 * m:.1f}; below 0 at p<=0.05: {sum(t['p'] >= .95 for t in T)}")
    print(f"HOLD UP: {sum(t['g2'] > 0 for t in T[:top])} ({top} pass the 10% false-alarm rule, before asking that 355's network agrees)")
    for j, t in enumerate(T[:max(top, 12)]):
        r = t["r"]; pl = r["plays"]
        print(f"\n{'HOLDS' if j < top and t['g2'] > 0 else '-'} {t['s']} {r['id']} k{r['k']} turn {r['turn']} life {r['life']}: {t['g']:+.1f} +-{1.96 * t['e']:.1f} (p {t['p']:.4f}), 355 {t['g2']:+.1f}, first {t['old']:+.1f}; win chance {100 * S.mean(r['human']):.0f} v {100 * S.mean(r['c1']):.0f}; c1 differs on {100 * t['differ']:.0f}%")
        print("  hand", r["hand"], "\n  mine", (r["board"] or [[]])[0], "\n  opp ", (r["board"] or [[], []])[1])
        for w, side in ((0, "human"), (1, "c1")):
            for x, c in sorted(pl.items(), key=lambda x: -x[1][w])[:3]:
                if c[w]: print(f"  {side:5} {c[w]:4}x {x}")

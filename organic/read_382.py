"""Exp 382: a player's settled turns against c1's and against the network's.  read_382.py ROWS.jsonl...   (names start with the set, or p_ and the set)
Gain: win chance after the player's turn minus after the other's, in points, on the same deals; averaged over the turns on which the two do something
different on at least one deal. Turns with a move that couldn't be made are left out and counted, and so are a game's last two turns, where a player may
have given up half-way. Ranges are 95%, resampling whole games."""
import collections, json, math, random, statistics as S, sys

by = collections.defaultdict(list)
for f in sys.argv[1:] if __name__ == "__main__" else ():
    s = f.split("/")[-1].replace("p_", "").split("_")[0]
    by[s] += [json.loads(x) for x in open(f) if x.endswith("\n")]


def boot(turns, reps=2000):
    g = collections.defaultdict(list); rnd = random.Random(1)
    for i, v in turns: g[i].append(v)
    v = list(g.values()); m = []
    for _ in range(reps):
        s = [rnd.choice(v) for _ in v]; m.append(sum(map(sum, s)) / sum(map(len, s)))
    m.sort(); return m[int(.025 * reps)], m[int(.975 * reps)], S.stdev(m)


def two_sets(name, res, dif, pick=lambda r, k: r[k]):
    """The sets counted equally."""
    m = []
    for R in by.values():
        d = [(r["id"], 100 * (S.mean(pick(r, "human")) - S.mean(pick(r, res)))) for r in R if r["k"] >= 0 and r["human"] and not r.get("miss") and r["k"] < r["of"] - 2 and any(r.get(dif) or []) and pick(r, "human") and pick(r, res)]
        if len(d) < 5: return
        m.append((S.mean(x for _, x in d), boot(d)[2]))
    a, e = S.mean(x for x, _ in m), 1.96 * math.sqrt(sum(x * x for _, x in m)) / len(m)
    print(f"  {name}: {a:+.1f} points ({a - e:+.1f} to {a + e:+.1f}); by set " + ", ".join(f"{s} {x:+.1f} (+-{1.96 * y:.1f})" for s, (x, y) in zip(by, m)))


for s, R in list(by.items()) + ([("both", sum(by.values(), []))] if len(by) > 1 else []):
    ok = [r for r in R if r["k"] >= 0 and r["human"] and not r.get("miss") and r["k"] < r["of"] - 2]
    print("\n" + s, dict(games=len({r["id"] for r in R}), settled_turns=sum(r['k'] >= 0 for r in R), used=len(ok), with_a_miss=sum(r.get('miss', 0) > 0 for r in R), stopped_deals=sum(r.get("bad", 0) for r in R)))
    for name, res, dif in (("network", "bot", "diff"), ("c1", "c1", "dc1")):
        d = [(r["id"], 100 * (S.mean(r["human"]) - S.mean(r[res])), r) for r in ok if any(r.get(dif) or [])]
        if len(d) < 5: continue
        lo, hi, se = boot([(i, x) for i, x, _ in d]); v = S.variance([x for _, x, _ in d]) or 1e-9
        noise = S.mean(S.variance([100 * (a - b) for a, b in zip(r["human"], r[res])]) / len(r["human"]) for *_, r in d)
        print(f"  v {name}: {len(d)} turns differ, {S.mean(x for _, x, _ in d):+.1f} points ({lo:+.1f} to {hi:+.1f}); spread of a turn {math.sqrt(v):.1f}, of which deal noise {math.sqrt(noise):.1f};"
              f" for +-2 points {math.ceil(max(1, se ** 2 * len(d) / v) * v * .96 * len({r['id'] for r in R}) / len(d))} games")
    ms = [r["ms"] for r in ok if r.get("asks")]
    if ms: print(f"  c1's searches: {S.mean(ms) / 1000:.1f} s a turn, {S.mean(r['asks'] for r in ok if r.get('asks')):.0f} a turn")
if len(by) > 1:
    print("\nsets counted equally")
    j2 = lambda r, k: (r.get("j2") or [None] * 3)[("human", "bot", "c1").index(k)]
    two_sets("v network", "bot", "diff"); two_sets("v c1", "c1", "dc1")
    two_sets("v network, network 0 plays on", "bot", "diff", j2); two_sets("v c1, network 0 plays on", "c1", "dc1", j2)

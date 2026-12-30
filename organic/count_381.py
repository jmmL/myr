"""Exp 381, addendum: real games rebuilt, two versions of the rebuilder on the same games.  count_381.py MH3_GAMES.json NAME=ROWS_PREFIX...
whole: rebuilt to the last turn. settled: of turns with a spell, an ability or a block, one answer left after every line was tried
(turns found without the row's mana and abilities don't count). Ranges are 95%, resampling whole games."""
import collections, glob, json, random, sys
from read_381 import answers
mh3 = {json.loads(l)["id"] for l in open(sys.argv[1])}
A = {}
for a in sys.argv[2:]:
    n, p = a.split("="); A[n] = g = {}
    for f in glob.glob(p + "_*.jsonl"):
        for l in open(f):
            if not l.endswith("\n"): continue
            x = json.loads(l); r = g.setdefault(x["id"], dict(whole=0, turns=0, of=x["of"], important=0, settled=0, loose=0))
            if not x["ok"]: continue
            r["turns"] += 1; r["whole"] = int(bool(x.get("last"))); r["loose"] += bool(x.get("loose")); w = [answers(y) for y in x["lines"]]
            if any("what matters" in y for y in w):
                r["important"] += 1; r["settled"] += bool(x.get("full")) and not x.get("loose") and len({str(y.get("what matters")) for y in w}) == 1
both = set.intersection(*(set(g) for g in A.values()))
for s, ids in ("Foundations", both - mh3), ("MH3", both & mh3), ("both", both):
    ids = sorted(ids); T = lambda n, k, I: sum(A[n][i][k] for i in I)
    for n in A:
        print(f"{s:12} {n:4} games {len(ids)} whole {T(n, 'whole', ids)} turns {T(n, 'turns', ids)} of {T(n, 'of', ids)} important {T(n, 'important', ids)} settled {T(n, 'settled', ids)} loose {T(n, 'loose', ids)}")
    if len(A) == 2:
        a, b = A; rnd = random.Random(1); d = {k: [] for k in ("whole", "turns", "settled")}
        for _ in range(2000):
            I = [rnd.choice(ids) for _ in ids]
            for k in d: d[k].append((T(b, k, I) - T(a, k, I)) / (T(a, "of", I) if k == "turns" else len(I)))
        for k in d: d[k].sort()
        print("   gain", {k: tuple(round(v[int(q * 2000)], 3) for q in (.025, .975)) for k, v in d.items()}, "(whole and settled: a game; turns: share)")

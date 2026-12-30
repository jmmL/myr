"""Exp 381: how often is a turn's true line recovered from its 17Lands-style summary?  read_381.py ROWS.jsonl... [--out result.json]

A question is asked of the turns it applies to. Its answer in each line found is weighed with the network's odds of that line.
"what matters": spells and abilities in order, their targets and modes, before/during/after combat, and who blocked whom.
  settled  the rules leave one answer: every line was found (the tree was walked to its end) and all of them agree
  best     the likeliest answer is the true one
  sure     turns whose likeliest answer has at least 95% of the weight, and how often it is the true one (only where not settled)
Ranges are 95%, from resampling whole games."""
import argparse, collections, json, math, random


def answers(line):
    ev, out = line["ev"] or [], {}
    at = ev.index("attack") if "attack" in ev else None
    core, casts, targets, timing = [], [], [], []
    for i, x in enumerate(ev):
        w = x.split(" @")
        if x.startswith(("cast ", "act ")):
            ph, rest = w[-1].split(" ", 1)
            if at is not None:
                ph = "before" if i < at and ph in ("start", "main1", "combat") else "after" if ph in ("main2", "end") else "during"
            else:
                ph = "main" if ph in ("main1", "combat", "main2") else ph
            what = w[0] + " " + rest
            core.append(what + " @" + ph)
            if x.startswith("cast "):
                casts.append(w[0]); timing.append(w[0] + "@" + ph)
        elif x.startswith(("target ", "ttarget ")):   # of a spell, an ability or a trigger
            x = x.replace("ttarget ", "target "); core.append(x); targets.append(x)
        elif x.startswith("mode "):
            core.append(x)
    blk = sorted(line.get("blk") or [])
    if at is not None and casts: out["timing"] = tuple(sorted(timing))
    if targets: out["targets"] = tuple(sorted(targets))
    if len(set(blk)) > 1 or len(blk) > 1: out["blocks"] = tuple(blk)
    if len(casts) > 1: out["order"] = tuple(casts)
    if core or blk: out["what matters"] = (tuple(core), tuple(blk))   # turns with a spell, an ability or a block
    out["every detail"] = (tuple(ev), tuple(blk))   # every turn; also lands, scry, triggers
    return out


def score(rows):
    S = collections.defaultdict(list)
    for r in rows:
        t, g = answers(r["truth"]), (r["seed"], r["game"])
        L = [(answers(l), l["lp"]) for l in r["lines"] or []]
        top = max((lp for _, lp in L), default=0)
        for q, true in t.items():
            w = collections.Counter()
            for a, lp in L: w[a.get(q)] += math.exp(lp - top)
            best, bw = (w.most_common(1) or [(None, 0)])[0]
            S[q].append((g, dict(settled=r["full"] and len(w) == 1, best=best == true, sure=bool(w) and bw / sum(w.values()) >= .95, found=true in w)))
    return S


def share(x, f, given=None, reps=400, seed=1):
    by = collections.defaultdict(lambda: [0, 0])
    for g, d in x:
        if given is None or given(d): by[g][0] += bool(f(d)); by[g][1] += 1
    v = list(by.values()); n = sum(b for _, b in v)
    if not n: return None
    rnd, m = random.Random(seed), []
    for _ in range(reps):
        s = [rnd.choice(v) for _ in v]; m.append(sum(a for a, _ in s) / sum(b for _, b in s))
    m.sort()
    return [round(sum(a for a, _ in v) / n, 3), round(m[int(.025 * reps)], 3), round(m[int(.975 * reps)], 3), n]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("rows", nargs="+"); ap.add_argument("--out"); a = ap.parse_args()
    res = {}
    for f in a.rows:
        R = [json.loads(x) for x in open(f) if x.endswith("\n")]
        name = f.split("/")[-1].split(".")[0]
        res[name] = out = {"turns": len(R), "games": len({(r["seed"], r["game"]) for r in R}), "tree finished": round(sum(r["full"] for r in R) / len(R), 3),
                           "true line found": round(sum(d["found"] for _, d in score(R)["every detail"]) / len(R), 3), "engine stops": sum(r["bad"] for r in R),
                           "ms a turn": round(sum(r["ms"] for r in R) / len(R))}
        print("\n" + name, out)
        for q, x in score(R).items():
            open_ = lambda d: not d["settled"]
            out[q] = {"settled": share(x, lambda d: d["settled"]), "settled is right": share(x, lambda d: d["best"], lambda d: d["settled"]), "best": share(x, lambda d: d["best"]),
                      "best where open": share(x, lambda d: d["best"], open_), "sure where open": share(x, lambda d: d["sure"], open_),
                      "sure is right": share(x, lambda d: d["best"], lambda d: open_(d) and d["sure"])}
            print(f"  {q:13}", " | ".join(f"{k} {v[0]:.0%} ({v[1]:.0%}-{v[2]:.0%}, {v[3]})" if v else f"{k} -" for k, v in out[q].items()))
    if a.out: json.dump(res, open(a.out, "w"), indent=1)

"""Exp 382: which kinds of difference between the player's turn and c1's carry the gain.  kinds_382.py ROWS.jsonl...
The kind is read off the first deal on which the two differ, of the two whose moves are written down. For finding ideas: many kinds, one set of games."""
import collections, json, re, statistics as S, sys
from read_382 import boot

G = collections.defaultdict(list); X = collections.defaultdict(list)


def parts(t):
    m = [x for x in t.split("; ") if x]
    cast = [x for x in m if re.match(r"-?\d+ 2\D", x)]   # phase, kind 2 = cast, the card
    return dict(land=[x for x in m if x.startswith("land ")], attack=[x for x in m if x.startswith("attack ")], cast=sorted(re.sub(r"^-?\d+ ", "", x) for x in cast),
                when=sorted(cast), rest=[x for x in m if not x.startswith(("land ", "attack ")) and x not in cast])


def kind(h, c):
    a, b = parts(h), parts(c)
    A, B = collections.Counter(a["cast"]), collections.Counter(b["cast"])
    if A != B:
        return "casts less than c1" if not A - B else "casts more than c1" if not B - A else "casts other cards"
    if a["when"] != b["when"]: return "same cards, other time"
    if a["attack"] != b["attack"]:
        n, k = len(a["attack"]), len(b["attack"])
        return "attacks with fewer" if n < k else "attacks with more" if n > k else "attacks with others"
    if a["rest"] != b["rest"]: return "other abilities, targets or modes"
    return "other land" if len(a["land"]) == len(b["land"]) else "land kept back" if len(a["land"]) < len(b["land"]) else "land played, c1 kept it"


if __name__ == "__main__":
    for f in sys.argv[1:]:
        s = f.split("/")[-1].split("_")[0]
        for r in map(json.loads, open(f)):
            if r["k"] < 0 or not r["human"] or r.get("miss") or r["k"] >= r["of"] - 2 or not any(r.get("dc1") or []): continue
            d = r["did"]; w = [(d[i], d[i + 2]) for i in range(0, len(d) - 2, 3) if d[i] != d[i + 2]]
            k = kind(*w[0]) if w else "differs on later deals"
            g = 100 * (S.mean(r["human"]) - S.mean(r["c1"])); G[k].append((r["id"], g)); X[k].append((g, s, r, w))
    for k, v in sorted(G.items(), key=lambda x: -len(x[1])):
        lo, hi, _ = boot(v) if len(v) > 4 else (float("nan"),) * 3
        print(f"{k:36} {len(v):4} turns {S.mean(x for _, x in v):+6.1f} ({lo:+.1f} to {hi:+.1f})  fdn {sum(x[1] == 'fdn' for x in X[k])}")

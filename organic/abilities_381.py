"""Which cards an ability number of 17Lands (columns user_abilities, oppo_abilities) may belong to, learned from the games themselves:
abilities_381.py OUT.json GAMES.json...  (games as export_381.py writes them). A card counts when the number shows on at least 3% of the
turns the card is in play, three times as often as on any turn, or when the card is there on 90% of the number's turns. Numbers seen
under 15 times are left out: the rebuilder then lets any ability through. 1001 to 1005 are the basic lands' mana."""
import collections, json, sys
seen, both, base, N = collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter(), 0
for path in sys.argv[2:]:
    for line in open(path):
        last = [[], []]
        for t in json.loads(line)["turns"]:
            for p in (0, 1):
                mine = t["user"] == (p == 0)
                now = set(last[p]) | set(t["board"][p] if t["end"] else []) | set(t["cast"][p]) | set(t["maybe"][p]) | set(t["atk"] if mine else t["blocking"]) | set(t["land"] if mine else [])
                now = {x for x in now if x[0] != "?"}; N += 1; base.update(now)
                for x in set(t["abil"][p]): seen[x] += 1; both[x].update(now)
            if t["end"]: last = t["board"]
out = {x: [y for y, m in both[x].items() if m >= 2 and m / base[y] >= max(.03, 3 * n / N) or m / n >= .9] for x, n in seen.items() if n >= 15}
out.update({str(x): [] for x in range(1001, 1006)})
json.dump(out, open(sys.argv[1], "w"))
print(len(seen), "numbers,", len(out), "kept; uses of the others", round(sum(n for n in seen.values() if n < 15) / sum(seen.values()), 3))

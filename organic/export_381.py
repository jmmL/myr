"""Real 17Lands games for the rebuilder (parquets in ./hf/SET, cards.parquet in ./hf, names.json from names_381.py). export_381.py SET OUT N [fill]: strong players (100+ games, win-rate group 0.62 or better), no mulligans. fill: complete the opponent's deck from the most similar one."""
import duckdb, json, sys, collections, math
S, OUT, N = sys.argv[1], sys.argv[2], int(sys.argv[3])
c = duckdb.connect(); c.sql("set threads=2"); D = f"hf/{S}"; K = "draft_id,build_index,match_number,game_number"
name, tok, types, back = {}, set(), {}, {}
for i, n, f, ty, lay in c.sql("select arena_id,name,front_name,type_line,layout from 'hf/cards.parquet' where arena_id is not null").fetchall():
    name[i] = (f or n).split(" // ")[0]
    ty0 = (ty or "").split(" // ")[0]
    if name[i] not in types: types[name[i]] = "Land" if "Land" in ty0 else next((x for x in ("Creature", "Artifact", "Enchantment", "Planeswalker") if x in ty0), "")
    if " // " in n and lay in ("modal_dfc", "transform"): back[n.split(" // ")[1]] = n.split(" // ")[0]
    if "token" in (lay or "") or "Token" in (ty or ""): tok.add(i)
c.sql(f"create temp table g as select * from '{D}/replay_games.parquet' where user_n_games_bucket>=100 and user_game_win_rate_bucket>=0.62 and num_mulligans=0 and opp_num_mulligans=0 order by hash(draft_id||game_number||match_number) limit {N}")
G = {r[:4]: r[4:] for r in c.sql(f"select {K},on_play,won,opening_hand,num_turns,user_game_win_rate_bucket from g").fetchall()}
deck = collections.defaultdict(dict)
for *k, card, n in c.sql(f"select {K},card,deck from '{D}/replay_deck.parquet' semi join g using({K}) where deck>0").fetchall(): deck[tuple(k)][card.split(" // ")[0]] = n
T = collections.defaultdict(list); q = c.sql(f"select * from '{D}/replay_turns.parquet' semi join g using({K})"); cols = q.columns
for r in q.fetchall(): r = dict(zip(cols, r)); T[tuple(r[x] for x in K.split(","))].append(r)
for i, n, _, ty, lay in c.sql("select arena_id,name,front_name,type_line,layout from 'hf/cards.parquet' where arena_id is not null").fetchall():
    if lay in ("modal_dfc", "transform", "adventure", "prototype") and i + 1 not in name: name[i + 1] = n.split(" // ")[0]   # the back face's own number
for i, n in json.load(open("names.json")).items(): name.setdefault(int(i), n)
FILL = len(sys.argv) > 4
BAS = {"Plains", "Island", "Swamp", "Mountain", "Forest"}
if FILL:
    full = collections.defaultdict(dict); has = collections.defaultdict(list)
    for d, card, n in c.sql(f"select dense_rank() over (order by draft_id,build_index), card, max(deck) from '{D}/replay_deck.parquet' where deck>0 and match_number=1 and game_number=1 group by draft_id,build_index,card").fetchall():
        card = card.split(" // ")[0]; full[d][card] = int(n); has[card].append(d)
ids = lambda x: [int(float(i)) for i in x.split("|") if i] if x else []
BAS = ["Plains", "Island", "Swamp", "Mountain", "Forest"]
print(S, "games", len(G))
nm = lambda x, t=True: [name.get(i, f"?{i}") if i not in tok else f"?{i}" for i in ids(x) if t or i not in tok]
json.dump(back, open("faces.json", "w")); out = open(OUT, "w"); why = collections.Counter()
for k, (play, won, hand, nt, wr) in G.items():
    rs = sorted(T[k], key=lambda r: (r["turn"], (r["side"] == "user") != bool(play)))
    prev = collections.Counter(nm(hand))
    turns, own, last = [], collections.Counter(), [collections.Counter(), collections.Counter()]
    for r in rs:
        me = r["side"] == "user"; ac = nm(r["creatures_cast"]) + nm(r["non_creatures_cast"])
        cu, co = nm(r["user_instants_sorceries_cast"]), nm(r["oppo_instants_sorceries_cast"])
        t = dict(user=me, n=r["turn"], land=nm(r["lands_played"]), cast=[(ac if me else []) + cu, (ac if not me else []) + co], atk=nm(r["creatures_attacked"]), blocked=nm(r["creatures_blocked"]),
                 blocking=nm(r["creatures_blocking"]), drawn=nm(r["cards_drawn"]) if me else [], tutored=nm(r["cards_tutored"]) if me else [], end=r["eot_user_life"] is not None and r["eot_oppo_life"] is not None)
        if t["atk"] and turns and turns[-1]["end"]:   # some rows list the whole combat twice or more
            a, b = collections.Counter(t["atk"]), collections.Counter(turns[-1]["board"][1 - me]) + collections.Counter(t["cast"][1 - me]); m = math.gcd(*a.values())
            if m > 1 and any(x[0] != "?" and a[x] > b[x] > 0 for x in a):
                for f in ("atk", "blocked", "blocking"):
                    a = collections.Counter(t[f])
                    if all(n % m == 0 for n in a.values()): t[f] = [x for x, n in a.items() for _ in range(n // m)]
        t["mana"] = [int(r["user_mana_spent"] or 0), int(r["oppo_mana_spent"] or 0)]; t["abil"] = [[x for x in (r[f"{p}_abilities"] or "").split("|") if x] for p in ("user", "oppo")]
        t["maybe"] = [[], []]
        if (r["eot_user_life"] or 0) == 0 and (r["eot_oppo_life"] or 0) == 0: t["end"] = False   # a blank last row
        if t["end"]:
            t["life"] = [int(r["eot_user_life"]), int(r["eot_oppo_life"])]; t["hand"] = nm(r["eot_user_cards_in_hand"]); t["ohand"] = int(r["eot_oppo_cards_in_hand"] or 0)
            t["board"] = [sorted(x for f in ("creatures", "non_creatures", "lands") for x in nm(r[f"eot_{p}_{f}_in_play"])) for p in ("user", "oppo")]
            o = 1 if me else 0   # permanents that appear on the other side's turn: cast with flash, which the rows leave out
            for x, n in (collections.Counter(t["board"][o]) - last[o] - collections.Counter(t["cast"][o])).items():
                if types.get(x) in ("Creature", "Artifact", "Enchantment", "Planeswalker") and x not in t["tutored"]: t["maybe"][o] += [x] * n   # maybe: it can also have come back from exile or a graveyard
            for x, n in (collections.Counter(t["blocking"]) - last[o] - collections.Counter(t["cast"][o]) - collections.Counter(t["maybe"][o])).items():
                if x[0] != "?" and x not in last[o]: t["maybe"][o] += [x] * n   # one that blocked and died
            if not me:   # the same on its own turn: a few casts, emerge for one, are missing from the row, and the hand's size with them
                for x, n in (collections.Counter(t["board"][1]) - last[1] - collections.Counter(t["cast"][1]) - collections.Counter(t["land"])).items():
                    if types.get(x) in ("Creature", "Artifact", "Enchantment", "Planeswalker"): t["maybe"][1] += [x] * n
            lost = prev + collections.Counter(t["drawn"]) + collections.Counter(t["tutored"]) - collections.Counter(t["hand"]) - collections.Counter(t["cast"][0]) - collections.Counter(t["land"] if me else [])
            t["maybe"][0] += list((lost - collections.Counter(t["maybe"][0])).elements()); prev = collections.Counter(t["hand"])   # left the hand without being listed: a creature cast with flash that didn't stay, or a discard
            last = [collections.Counter(b) for b in t["board"]]
            for x, n in (collections.Counter(t["board"][1]) | collections.Counter(t["maybe"][1])).items(): own[x] = max(own[x], n)
        t["dmg"] = [int(r["user_combat_damage_taken"] or 0), int(r["oppo_combat_damage_taken"] or 0)]
        turns.append(t)
    while len(turns) > 1 and not turns[-1]["end"] and not any(turns[-1][x] for x in ("land", "atk")) and not any(turns[-1]["cast"]): turns.pop()   # blank rows after the game's end
    used = collections.Counter(x for t in turns for x in t["cast"][1] + ([] if t["user"] else t["land"]))
    for x, n in used.items(): own[x] = max(own[x], n)
    if FILL:   # what the opponent didn't show: from the deck, of all in the data, that shares most of what it did show
        land = lambda x: types.get(x) == "Land"
        mine = {x: n for x, n in own.items() if x[0] != "?"}
        sc = collections.Counter()
        for x in mine:
            if x not in BAS:
                for d in has[x]: sc[d] += 1
        for x in BAS:
            if x in mine:
                for d in has[x]:
                    if sc[d]: sc[d] += .4
        if sc:
            best = full[max(sc, key=lambda d: (sc[d], -d))]; own = collections.Counter(mine)
            for spell, most in ((True, 23), (False, 17)):
                room = most - sum(n for x, n in own.items() if land(x) != spell)
                for x in [x for x, n in sorted((collections.Counter(best) - own).items()) for _ in range(n) if land(x) != spell][:max(0, room)]: own[x] += 1
    h = nm(hand)
    if len(h) != 7: why["opening hand not 7"] += 1; continue
    out.write(json.dumps(dict(id="-".join(map(str, k)), play=bool(play), won=bool(won), wr=wr, hand=h, deck=deck[k], opp=own, turns=turns)) + "\n"); why["written"] += 1
print(dict(why))

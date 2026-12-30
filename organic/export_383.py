"""Experiment 383: 17Lands games as positions at the start of the player's own main phases.  export_383.py SET GROUP N OUT
GROUP: strong (win-rate group 0.62+), equal (0.48 and 0.50: they win half their games), ids:FILE (these games, as organic/export_381.py names them).
100+ games, no mulligans on either side. Needs hf/ (17Lands corpus), names.json (names_381.py), faces.json (export_381.py) and tokens.json (tokens_383.json: 17Lands token numbers to engine tokens)."""
import duckdb, json, sys, collections, os, numpy as np
S, GR, N, OUT = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
c = duckdb.connect(); c.sql("set threads=2"); D = f"hf/{S}"; K = "draft_id,build_index,match_number,game_number"
name, types = {}, {}
for i, n, f, ty, lay in c.sql("select arena_id,name,front_name,type_line,layout from 'hf/cards.parquet' where arena_id is not null").fetchall():
    if lay == "token": continue
    name[i] = (f or n).split(" // ")[0]; types.setdefault(name[i], (ty or "").split(" // ")[0])
    if lay == "modal_dfc": name.setdefault(i + 1, n.split(" // ")[0])
for i, n in json.load(open("names.json")).items(): name.setdefault(int(i), n)
TOK = {int(k): v for k, v in json.load(open("tokens.json")).items()} if os.path.exists("tokens.json") else {}
nm = lambda x: [name.get(i) or TOK.get(i) or f"?{i}" for i in (int(float(j)) for j in x.split("|") if j)] if x else []
FR = {}
for b, f in json.load(open('faces.json')).items(): FR.setdefault(f, b)
BK = lambda x: FR.get(x, x) if types.get(x, '') and types[x].split(' ')[0] in ('Instant', 'Sorcery') or types.get(x, '').startswith(('Instant', 'Sorcery')) else x   # a spell on the battlefield is its land side
w = "user_n_games_bucket>=100 and num_mulligans=0 and opp_num_mulligans=0"
if GR.startswith("ids:"):
    ids = {l.strip() for l in open(GR[4:])}
    c.execute("create temp table want(id varchar)"); c.executemany("insert into want values (?)", [(i,) for i in ids])
    q = f"select * from '{D}/replay_games.parquet' where (draft_id||'-'||build_index||'-'||match_number||'-'||game_number) in (select id from want)"
else:
    q = f"select * from '{D}/replay_games.parquet' where {w} and " + ("user_game_win_rate_bucket>=0.62" if GR == "strong" else "user_game_win_rate_bucket between 0.475 and 0.505") + f" order by hash(draft_id||game_number||match_number||'383') limit {N}"
c.sql(f"create temp table g as {q}")
G = {r[:4]: r[4:] for r in c.sql(f"select {K},on_play,won,opening_hand,num_turns,user_game_win_rate_bucket,main_colors,opp_colors from g").fetchall()}
deck = collections.defaultdict(dict)
for *k, card, n in c.sql(f"select {K},card,deck from '{D}/replay_deck.parquet' semi join g using({K}) where deck>0").fetchall(): deck[tuple(k)][card.split(" // ")[0]] = int(n)
pool = collections.defaultdict(dict)
for d, card, n in c.sql(f"with x as (select draft_id,build_index,card,max(deck) n from '{D}/replay_deck.parquet' where deck>0 and match_number=1 and game_number=1 and hash(draft_id)%4=0 group by all) select dense_rank() over (order by draft_id,build_index),card,n from x").fetchall(): pool[d][card.split(" // ")[0]] = int(n)
ds = sorted(pool); cards = {x: i for i, x in enumerate(sorted({x for d in pool.values() for x in d}))}
BAS = ["Plains", "Island", "Swamp", "Mountain", "Forest"]
M = np.zeros((len(ds), len(cards)), np.float32)
for i, d in enumerate(ds):
    for x in pool[d]: M[i, cards[x]] = .4 if x in BAS else 1
T = collections.defaultdict(list)
cols = "side,turn,cards_drawn,cards_tutored,creatures_attacked,lands_played,creatures_cast,non_creatures_cast,user_instants_sorceries_cast,oppo_instants_sorceries_cast,eot_user_life,eot_oppo_life,eot_user_cards_in_hand,eot_oppo_cards_in_hand,eot_user_creatures_in_play,eot_user_non_creatures_in_play,eot_user_lands_in_play,eot_oppo_creatures_in_play,eot_oppo_non_creatures_in_play,eot_oppo_lands_in_play".split(",")
for r in c.sql(f"select {K},{','.join(cols)} from '{D}/replay_turns.parquet' semi join g using({K})").fetchall(): T[r[:4]].append(dict(zip(cols, r[4:])))
C = collections.Counter; why = C(); out = open(OUT, "w")
for k, (play, won, hand, nt, wr, col, ocol) in G.items():
    rs = sorted(T[k], key=lambda r: (r["turn"], (r["side"] == "user") != bool(play)))
    hand = nm(hand); mine = deck[k]
    if len(hand) != 7 or not mine: why["hand or deck"] += 1; continue
    seen = [C(hand), C()]; prev = None; pos = []; own = C(); size = sum(mine.values()); last = [C(), C()]; blank = 0
    real = [r for r in rs if not ((r["eot_user_life"] or 0) == 0 and (r["eot_oppo_life"] or 0) == 0 and not (r["lands_played"] or r["creatures_cast"] or r["creatures_attacked"]))]
    for j, r in enumerate(rs):
        me = r["side"] == "user"; full = 2 * r["turn"] - (1 if me == bool(play) else 0)
        drawn = nm(r["cards_drawn"]) if me else []
        if me and (j == 0 or prev):
            h = list(hand) if j == 0 else list(prev["hand"])
            need = full > 1
            if need and not drawn: why["no draw listed"] += 1
            else:
                h += drawn[:1]
                bd = prev["bd"] if prev else [[], []]
                gy = [sorted((seen[p] - C(bd[p]) - (C(prev["hand"]) if p == 0 and prev else C(hand) if p == 0 else C())).elements()) for p in (0, 1)]
                gy = [[x for x in l if x[0] != "?" and x[:2] != "t:"] for l in gy]
                pos.append(dict(k=j, turn=full, hand=h, bd=bd, gy=gy, ohand=prev["ohand"] if prev else 7, life=prev["life"] if prev else [20, 20],
                                lib=[max(0, size - 7 - (r["turn"] - (1 if play else 0))), max(0, 33 - (r["turn"] - 1 if play else r["turn"] - 1))],
                                tap=prev["atk"] if prev else [], sick=prev["new"] if prev else []))
        seen[0] += C(drawn) + C(nm(r["cards_tutored"]) if me else [])
        o = 0 if me else 1
        if o: seen[1] += C(nm(r["creatures_cast"]) + nm(r["non_creatures_cast"]) + nm(r["lands_played"]))
        seen[1] += C(nm(r["oppo_instants_sorceries_cast"]))
        if r["eot_user_life"] is None or r["eot_oppo_life"] is None or (r["eot_user_life"] == 0 and r["eot_oppo_life"] == 0): prev = None; blank += 1; break
        bd = [sorted(BK(x) for f in ("creatures", "non_creatures", "lands") for x in nm(r[f"eot_{p}_{f}_in_play"])) for p in ("user", "oppo")]
        for x, n in C(bd[1]).items(): seen[1][x] = max(seen[1][x], n)
        prev = dict(hand=nm(r["eot_user_cards_in_hand"]), bd=bd, life=[int(r["eot_user_life"]), int(r["eot_oppo_life"])], ohand=int(r["eot_oppo_cards_in_hand"] or 0),
                    atk=nm(r["creatures_attacked"]) if not me else [], new=sorted((C(bd[1]) - last[1]).elements()) if not me else [])
        last = [C(b) for b in bd]
    mineo = {x: n for x, n in seen[1].items() if x in types and x[0] != "?"}
    v = np.zeros(len(cards), np.float32)
    for x in mineo:
        if x in cards: v[cards[x]] = 1
    b = C(pool[ds[int(np.argmax(M @ v))]]); opp = C(mineo); land = lambda x: "Land" in types.get(x, "")
    for spell, most in ((True, 23), (False, 17)):
        room = most - sum(n for x, n in opp.items() if land(x) != spell)
        for x in [x for x, n in sorted((b - opp).items()) for _ in range(n) if land(x) != spell][:max(0, room)]: opp[x] += 1
    if sum(opp.values()) < 40: opp["Forest"] += 40 - sum(opp.values())
    out.write(json.dumps(dict(id="-".join(map(str, k)), a=mine, b=opp, pos=pos, won=bool(won), play=bool(play), nt=nt, rows=len(real), wr=wr, col=col, ocol=ocol, set=S, group=GR.split(":")[0])) + "\n"); why["games"] += 1
print(S, GR, dict(why))

"""Names for card numbers the public card table lacks, learned over all games of a set."""
import duckdb, json, collections
c=duckdb.connect(); c.sql("set threads=2"); K="draft_id,build_index,match_number,game_number"
out={}; BAS={'Plains','Island','Swamp','Mountain','Forest'}
for S in("FDN","MH3"):
    D=f"hf/{S}"
    c.sql(f"create or replace temp table u as with x as (select {K}, unnest(string_split(eot_user_cards_in_hand,'|')) i from '{D}/replay_turns.parquet') select distinct {K}, try_cast(try_cast(i as double) as int) i from x where i<>''")
    c.sql("create or replace temp table m as select u.* from u where i is not null and i not in (select arena_id from 'hf/cards.parquet' where arena_id is not null)")
    c.sql(f"create or replace temp table b as select {K},card from '{D}/replay_deck.parquet' where deck>0")
    n=dict(c.sql("select i,count(*) from m group by 1").fetchall())
    w=collections.defaultdict(list)
    for i,card,k in c.sql(f"select i,card,count(*) from m join b using({K}) group by 1,2").fetchall(): w[i].append((k/n[i],card))
    bad=[]
    for i in n:
        l=sorted(w[i],reverse=True)[:2]
        if len(l)>1 and l[0][0]>=.98 and l[1][0]<l[0][0]-.08 and n[i]>=5: out[i]=l[0][1].split(" // ")[0]
        elif n[i]>=30 and l and l[0][0]>=.99 and l[0][1] in BAS and l[1][1] not in BAS or n[i]>=30 and l[0][0]>=.99 and l[0][1] not in BAS and l[1][1] in BAS: out[i]=[x for _,x in l if x not in BAS][0].split(' // ')[0]
        else: bad.append((i,n[i],[(round(a,2),b) for a,b in l]))
    print(S,len(n),"missing in hands; not settled:",sorted(bad,key=lambda x:-x[1])[:12])
print(sorted(out.items())); json.dump(out,open("names.json","w"))

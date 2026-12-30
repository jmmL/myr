"""17Lands' pick-by-pick drafts (Hugging Face TrevorJS/17lands-corpus rev 766a56bb, FDN Premier Draft) as arrays.
humans.py : writes /tmp/h/human.npz: packs [draft, 42, 16] and picks [draft, 42] as card numbers of the set's Table, the player's win rate and games, and the split of organic/pools/bo1-dec27"""
import duckdb, csv, gzip
from simlib import *
SET = os.environ.get('DSET', 'fdn'); H = '/tmp/h/' + ('' if SET == 'fdn' else SET + '/')
def load(): z = np.load(H + 'human.npz'); return {k: z[k] for k in z.files}
if __name__ == '__main__':
    t = Table(f'/tmp/w/{SET}_facts.json'); q = duckdb.connect(); q.execute('set threads=4'); n0 = q.sql(f"select distinct card from '{H}pack_cards.parquet' union select distinct pick from '{H}picks.parquet'").fetchall(); bad = [x for (x,) in n0 if x not in t.ix]; print('names not in the table', bad)
    q.execute("create table ix(name varchar, i int)"); q.executemany('insert into ix values (?,?)', [(k, i) for k, i in t.ix.items()])
    d = q.sql(f"select draft_id, max(user_game_win_rate_bucket) wr, max(user_n_games_bucket) g, max(event_match_wins) w, max(event_match_losses) l from '{H}picks.parquet' group by 1 having count(*)=42 order by 1").fetchnumpy(); ids = d['draft_id'].astype(str); N = len(ids); q.execute('create table dr as select draft_id, row_number() over (order by draft_id)-1 r from (select draft_id from ' + f"'{H}picks.parquet' group by 1 having count(*)=42)")
    p = q.sql(f"select r, pack_number*14+pick_number k, i from '{H}picks.parquet' p join dr using(draft_id) join ix on name=pick").fetchnumpy(); picks = np.full((N, 42), -1, np.int16); picks[p['r'], p['k']] = p['i']
    c = q.sql(f"select r, pack_number*14+pick_number k, i, pack_card m from '{H}pack_cards.parquet' p join dr using(draft_id) join ix on name=card where pack_card>0").fetchnumpy(); r, k, i, m = (np.repeat(np.asarray(c[x]), c['m'].astype(int)).astype(np.int64) for x in 'rkim'); s = r * 42 + k; o = np.argsort(s, kind='stable'); s, i = s[o], i[o]; pos = np.arange(len(s)) - np.searchsorted(s, s); print('largest pack', pos.max() + 1); packs = np.full((N * 42, 16), -1, np.int16); u = pos < 16; packs[s[u], pos[u]] = i[u]; packs = packs.reshape(N, 42, 16)
    ok = (picks >= 0).all(1) & (packs == picks[:, :, None]).any(2).all(1) & ((packs >= 0).sum(2) == np.tile(14 - np.arange(14), 3)).all(1); print('drafts', N, 'whole', ok.sum())
    sp = {}
    for x in csv.DictReader(gzip.open(f'../pools/bo1-dec27/{SET}.tsv.gz', 'rt'), delimiter='\t'): sp[x['draft']] = 1 if x['split'] == 'train' else 2 if x['old_eval'] == '0' else 3
    np.savez(H + 'human.npz', ids=ids[ok], picks=picks[ok], packs=packs[ok], wr=np.asarray(d['wr'], float)[ok], g=np.asarray(d['g'])[ok], w=np.asarray(d['w'])[ok], l=np.asarray(d['l'])[ok], split=np.array([sp.get(x, 0) for x in ids[ok]]))

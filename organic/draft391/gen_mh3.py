"""MH3's first games: people's training decks only (no drafter exists yet); same files as gen0.py"""
import csv, gzip, json, sys, numpy as np
from pathlib import Path
sys.path.insert(0, '/home/user/private-repo/organic'); import deck_lists as D
F = json.load(open('/tmp/w/mh3_facts.json')); rng = np.random.default_rng(3913); out = Path('/tmp/w/mh3/hu'); out.mkdir(parents=True, exist_ok=True); P, C = [], []; bad = {}
R = [r for r in csv.DictReader(gzip.open('/home/user/private-repo/organic/pools/bo1-dec27/mh3.tsv.gz', 'rt'), delimiter='\t') if r['split'] == 'train' and r['build'] == '0']
for i in rng.permutation(len(R)):
    c = D.parse(R[i]['cards']); miss = [k for k in c if k not in F]
    for k in miss: bad[k] = bad.get(k, 0) + 1
    if miss: continue
    p = out / f"{R[i]['deck']}.json"; D.write_deck(p, R[i]['deck'], c); P.append(str(p)); C.append(c)
    if len(P) == 16000: break
n = int(sys.argv[1]); json.dump(P, open('/tmp/w/mh3_t0.json', 'w')); json.dump(C, open('/tmp/w/mh3_t0_cards.json', 'w')); np.savez('/tmp/w/mh3_t0.npz', a=rng.integers(0, len(P), n), b=rng.integers(0, len(P), n), s=rng.integers(1, 2 ** 60, n)); print(len(P), 'decks; names not in packs', bad)

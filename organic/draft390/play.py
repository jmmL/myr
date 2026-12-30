"""play.py DECKS.json DEALS.npz OUT.npz : c1's network, no search, on both seats, all in Go. deals: a,b,seed (deck indices). win = 1 if deck a won, .5 draw, nan refused"""
import sys, json, time, numpy as np
from env import Env, OPP_SELF
decks = json.load(open(sys.argv[1])); z = np.load(sys.argv[2]); a, b, s = z['a'], z['b'], z['s']
import os; net = os.environ.get('NET') or '/home/user/private-repo/organic/bots/345/avg5-27dec.orgw'
sh, of = int(sys.argv[4]), int(sys.argv[5]); mine = np.arange(len(a))[sh::of]
deals = [(int(a[i]), int(b[i]), int(s[i]), int(i % 2)) for i in mine]
env = Env(decks, batch=64, seed=1, opp=OPP_SELF, deals=deals, mulligans=2, workers=1, extra={"search": True, "go_net": [net, net], "deal_rng": True, "split_seats": True,
    "all_options": True, "opp_all_options": True, "keep_hand": [True, True], "go_threads": 1})
env.bind_search(); obs = env.search_reset(); w = np.full(len(deals), np.nan); turns = np.zeros(len(deals)); t0 = time.time()
while True:
    for i in np.nonzero(obs["end_game"] >= 0)[0]:
        d = int(obs["end_deal"][i]); w[d] = .5 if obs["end_code"][i] != 1 else float(obs["end_winner"][i] == 0); turns[d] = obs["end_turns"][i]
    st = env.stats()
    if np.isfinite(w).sum() + st["BadDeals"] >= len(deals): break
    obs = env.search_step()
np.savez(f"{sys.argv[3]}.{sh}.npz", i=mine, w=w, t=turns)
print(json.dumps(dict(shard=sh, games=int(np.isfinite(w).sum()), bad=int(st["BadDeals"]), seat0=round(float(np.nanmean(w)), 3), turns=round(float(turns.mean()), 1), s=round(time.time() - t0, 1))), flush=True)
import os; os._exit(0)

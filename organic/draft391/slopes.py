"""slopes.py (DSET=mh3): how much of each judge's opinion holds in people's matches (log-odds in people's matches per log-odds of the judge), training and held-out drafts; the people's judge of half B beside judge 4"""
from people_judge import *; import both
def J(p): z = np.load(p); return z['v'][:t.nb], z['w'], z['e'], z['kw']
if __name__ == '__main__':
    H = humans.load(); tr = rows(H, lambda r: r['split'] == 'train'); te = rows(H, lambda r: r['split'] != 'train'); lg = lambda w: np.log(w / (1 - w)); both.halves() if not os.path.exists(both.F_ + 'people_half.npz') else None; q = np.load(both.F_ + 'people_half.npz'); o = f'{W}old25/{SET}_j3.npz'
    for nm, p in ([('started from people', o)] if os.path.exists(o) else []) + [(f'judge {k}', f'{both.F_}j{k}.npz') for k in (1, 2, 3, 4) if os.path.exists(f'{both.F_}j{k}.npz')]:
        for g, d in (('training', tr), ('held-out', te)): s = fitj.score_X(t, d[0], J(p)); b_, e_ = glm(np.stack([np.ones(len(s)), lg(d[3]), s - s.mean()], 1), d[1], d[2]); print(f'{nm:20s} {g} {b_[2]:.3f} +-{1.96 * e_[2]:.3f}')
        s, u = fitj.score_X(t, te[0], (q['bv'], q['bw'], None, None)), fitj.score_X(t, te[0], J(p)); F = np.stack([np.ones(len(s)), lg(te[3]), s - s.mean(), u - u.mean()], 1); b_, e_ = glm(F[:, :3], te[1], te[2]); c_, g_ = glm(F, te[1], te[2]); print(f'   people judge alone {b_[2]:.2f} +-{1.96 * e_[2]:.2f}; beside it this judge adds {c_[3]:.3f} +-{1.96 * g_[3]:.3f}')

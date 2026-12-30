"""blend_games.py make|read: c1's games for the blended judges (same opponents and shuffles as compare.py's packs arms); alt = the same person/new/mtgda decks played by run 355's network"""
from compare import *
def make():
    z = np.load(W + 'cmp.npz'); F = json.load(open(W + 'cmp.json')); u = z['arm'] == 1; D = json.load(open(W + 'blend_decks.json')); rows = []; nm = ['blend 0', 'blend 0.25', 'blend 0.5']; G = list(F)
    for q, k in enumerate(nm): n0 = len(G); G += write(f'{W}bl_{q}', D[k]); rows.append(np.stack([n0 + z['deck'][u], z['b'][u], z['s'][u], np.full(u.sum(), q), z['deck'][u]], 1))
    R = np.concatenate(rows); R = R[np.random.default_rng(5).permutation(len(R))]; json.dump(G, open(W + 'bl.json', 'w')); np.savez(W + 'bl.npz', a=R[:, 0], b=R[:, 1], s=R[:, 2], arm=R[:, 3], deck=R[:, 4], names=nm); print(len(R))
    first = np.zeros(len(z['a']), bool); 
    for q in (0, 2, 4): i = np.nonzero(z['arm'] == q)[0]; i = i[np.lexsort((z['s'][i], z['deck'][i]))]; first[i.reshape(1200, 16)[:, :6].ravel()] = True
    np.savez(W + 'alt.npz', **{k: z[k][first] for k in ('a', 'b', 's', 'arm', 'deck')}, names=z['names']); os.system(f'cp {W}cmp.json {W}alt.json'); print(first.sum())
def read():
    c = lambda d: f'{100 * np.nanmean(d):5.1f} +-{196 * np.nanstd(d, ddof=1) / len(d) ** .5:.1f}'; g = lambda tag: (lambda z, w: {str(z['names'][q]): np.array([np.nanmean(w[(z['arm'] == q) & (z['deck'] == i)]) for i in range(1200)]) for q in np.unique(z['arm'])})(np.load(f'{W}{tag}.npz'), fitj.outs(f'{W}out/{tag}.*.npz', len(np.load(f'{W}{tag}.npz')['a']))); C = g('cmp')
    for k, d in g('bl').items(): print(k, c(d), 'v person', c(d - C['packs: person']), 'v new', c(d - C['packs: new']))
    a = g('alt'); [print('355 plays:', k, c(d), 'v person', c(d - a['packs: person'])) for k, d in a.items()]
if __name__ == '__main__': make() if sys.argv[1] == 'make' else read()

"""decks_kinds.py: what is in the decks of each same-packs arm (cards a deck, by kind), from compare.py make"""
from bots import *; from cards import kinds
if __name__ == '__main__':
    A = json.load(open(W + 'cmp_decks.json')); K = kinds(SET); nm = [q for q in A if q.startswith('packs')] + ['own: ratings bot']; ks = sorted({k for v in K.values() for k in v}); X = {q: fitj.counts(t, A[q]) for q in nm}; M = np.array([[k in K[n] for n in t.names] for k in ks], float); print('%-30s' % 'cards a deck', *[q.replace('packs: ', '')[:14].rjust(15) for q in nm])
    for k, m in zip(ks, M): print('%-30s' % k, *['%15.2f' % (X[q] @ m).mean() for q in nm])
    nl = 1 - t.land; print('%-30s' % 'mean mana value', *['%15.2f' % ((X[q] * nl) @ t.u[:, 3] / (X[q] @ nl)).mean() for q in nm]); print('%-30s' % 'lands', *['%15.2f' % (X[q] @ t.land).mean() for q in nm])
    pip = t.u[:, 4:9]; print('%-30s' % 'colours of 3+ cards', *['%15.2f' % ((X[q] @ (pip > 0)) >= 3).sum(1).mean() for q in nm])
    c = ['WUBRG'[i] + 'WUBRG'[j] for i in range(5) for j in range(i + 1, 5)]
    for q in nm: top = np.sort(np.argsort(-(X[q] @ pip), 1)[:, :2], 1); n = {}; [n.__setitem__('WUBRG'[a] + 'WUBRG'[b], n.get('WUBRG'[a] + 'WUBRG'[b], 0) + 1) for a, b in top]; print(q[:30], {k: round(100 * n.get(k, 0) / len(top)) for k in c})
    D = X['packs: new'].mean(0) - X['packs: person'].mean(0); o = np.argsort(D); print('more in people:', [(t.names[i], round(float(-D[i]), 2)) for i in o[:30] if not t.isb[i]]); print('more in ours:', [(t.names[i], round(float(D[i]), 2)) for i in o[::-1][:30] if not t.isb[i]])

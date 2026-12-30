"""cards.py: which cards our bot takes against top 17Lands players on the same views (their pack, their picks so far), and what c1's games say a card is worth against people's win rates. -> /tmp/w/cards.json"""
from bots import *; import humans, re
def kinds(set_):
    C = {c['name'].split(' // ')[0]: c for c in json.load(open('/tmp/bots/mtgda/cards.json'))}; K = {}
    for n in t.names:
        c = C[n.split(' // ')[0]]; f = (c.get('card_faces') or [c])[0]; x = (f.get('oracle_text') or c.get('oracle_text') or '').lower().replace(n.lower(), 'this'); ty = f.get('type_line') or c['type_line']; k = []; F = t.F[n]; sp = 'Instant' in ty or 'Sorcery' in ty; cre = F['cre']
        kill = re.search(r'(destroy|exile) target (?!.*(from|card in|card from) (a|your|an opponent).*graveyard)[^.]*(creature|permanent)|deals? [\dx]+ damage (divided as you choose )?[^.]*(target|any target)|target creature gets -|fights? |deals damage equal to its power to target|enchanted creature (can\'t|doesn\'t|loses)|return target [^.]*(creature|permanent)[^.]* to its owner|target opponent sacrifices|each opponent sacrifices a (nontoken )?creature|tap target creature[^.]*\. (it|that|put)', x)
        if F['land']: k.append('basic land' if t.isb[t.ix[n]] else 'other land')
        elif 'Planeswalker' in ty: k.append('planeswalker')
        elif cre:
            k.append('creature'); k.append('creature, 1-2 mana' if F['mv'] <= 2 else 'creature, 3-4 mana' if F['mv'] <= 4 else 'creature, 5+ mana')
            if re.search(r'(^|\n)[^\n.]*\bflying', x): k.append('flyer')
            if kill: k.append('creature that removes')
            if re.search(r'draw', x): k.append('creature that draws')
        elif 'counter target' in x and sp: k.append('counterspell')
        elif re.search(r'(destroy all|each creature|all creatures|creatures get -)', x) and sp: k.append('sweeper')
        elif re.search(r'target creature[^.]*gets? \+|target creature you control (gains|gets)', x) and sp and not kill: k.append('combat trick')
        elif kill and (sp or 'Aura' in ty or 'Enchantment' in ty or 'Artifact' in ty): k.append('removal spell')
        elif re.search(r'draws? (two|three|four|x|\d|a) cards?|draw a card', x) and sp: k.append('card draw spell')
        elif 'Aura' in ty or 'Equipment' in ty: k.append('aura or equipment')
        else: k.append('other spell' if sp else 'other artifact or enchantment')
        k.append({0: 'colourless', 1: 'one colour'}.get(sum(p > 0 for p in F['pips']), 'two or more colours')); K[n] = k
    return K
if __name__ == '__main__':
    H = humans.load(); r = np.random.default_rng(2); i = np.nonzero((H['wr'] >= .62) & (H['g'] >= 100))[0]; i = r.permutation(i)[:int(sys.argv[1])]; P_, K_ = H['packs'][i], H['picks'][i]; Kd = kinds(SET); S = {'person': (P_ == K_[:, :, None]).argmax(2)}; S['mtgda'] = Mtgda(t).whole(P_, K_).argmax(2)
    for q, b in (('new', new_bot()[0]), ('390', old_bot()[0])):
        d = Replay(P_, K_, False); b.start(d); s = []
        while d.k < 42: s.append(b.scores(d).argmax(1)); d.take(s[-1])
        S[q] = np.stack(s, 1)
    u = np.tile(np.arange(14) < 9, 3); PP = P_[:, u]; seen = np.bincount(PP[PP >= 0], minlength=t.n); T_ = {q: np.bincount(np.take_along_axis(P_, s[:, :, None], 2)[:, u, 0].ravel(), minlength=t.n) for q, s in S.items()}; early = np.tile(np.arange(14) < 4, 3); PE = P_[:, early]; se = np.bincount(PE[PE >= 0], minlength=t.n); E_ = {q: np.bincount(np.take_along_axis(P_, s[:, :, None], 2)[:, early, 0].ravel(), minlength=t.n) for q, s in S.items()}
    X, a, b, Y = dataset(3); v0, w0, _, _ = fitj.fit(t, X, a, b, Y, lam=270 / len(Y)); gih = {k: x['gih_wr'] for k, x in json.load(open('/home/user/gorge/draft/limited/pickbot/ratings/FDN.json'))['cards'].items()}
    json.dump(dict(names=t.names, seen=seen.tolist(), take={q: x.tolist() for q, x in T_.items()}, seen_early=se.tolist(), early={q: x.tolist() for q, x in E_.items()}, v0=v0.tolist(), gih=[gih.get(k) for k in t.names], kinds=Kd, drafts=len(i), agree={q: float((np.take_along_axis(P_, s[:, :, None], 2)[:, :, 0] == K_).mean()) for q, s in S.items()}), open('/tmp/w/cards.json', 'w'))

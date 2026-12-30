"""facts.py NAMES OUT: card facts for a set's draft cards from Forge scripts: type, mana value, pips, colours it needs (mask: a hybrid
pip needs only one of its colours, and is then counted by how it can be paid), and the colours a land gives (31 = any)"""
import json, re, sys
from pathlib import Path
want = [x for x in Path(sys.argv[1]).read_text().split('\n') if x]; idx = {}
for p in Path('/home/user/gorge/.cards/cardsfolder/').rglob('*.txt'):
    for l in open(p, errors='replace'):
        if l.startswith('Name:'): idx.setdefault(l[5:].strip(), p); break
F = {}; T = dict(Plains=0, Island=1, Swamp=2, Mountain=3, Forest=4)
for n in want + list(T):
    p = idx.get(n) or idx.get(n.split(' // ')[0])
    if not p: print('no script', n); continue
    t = re.split(r'^ALTERNATE', open(p, errors='replace').read(), flags=re.M)[0]; g = lambda k: (re.search(rf'^{k}:(.*)$', t, re.M) or [0, ''])[1].strip()
    mc, ty = g('ManaCost'), g('Types'); mv = 0; pips = [0] * 5; hyb = []
    for s in ([] if mc in ('', 'no cost') else mc.split()):
        if s.isdigit(): mv += int(s)
        elif s != 'X':
            mv += 1; c = [i for i, x in enumerate('WUBRG') if x in s]
            if len(c) == 1 and not re.search(r'[P2]', s): pips[c[0]] += 1
            elif c and 'P' not in s: hyb.append(c)
            for i in c if len(c) == 1 and '2' in s else []: pips[i] += 0
    L = 0
    if 'Land' in ty:
        if re.search(r'ChangeType\$ Basic|ChangeType\$ Land.Basic|Produced\$ (Combo )?Any', t): L = 31
        else:
            for m in re.findall(r'Produced\$ (?:Combo )?([WUBRGC ]+)', t): L |= sum(1 << i for i, x in enumerate('WUBRG') if x in m.split())
            for m in re.findall(r'ChangeType\$ ([A-Za-z,.]+)', t): L |= sum(1 << i for k, i in T.items() if k in m)
            for k, i in T.items(): L |= (k in ty.split()) << i
    F[n] = dict(mv=mv, pips=pips, hyb=hyb, land='Land' in ty, cre='Creature' in ty, lcol=L, cost=mc)
json.dump(F, open(sys.argv[2], 'w')); print(len(F), 'cards; hybrid:', [(k, v['cost']) for k, v in F.items() if v['hyb']][:40]); print({k: v['lcol'] for k, v in F.items() if v['land']})

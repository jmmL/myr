"""card facts for all FDN draft cards from Forge scripts: type, mana value, colours"""
import json,re,glob,os
names=set()
for d in 'abcd':
    for l in open(f'/tmp/dr_{d}/chunk-0000/decks.jsonl'):
        r=json.loads(l);names|=set(r['pool'])
for c in json.load(open('tr_cards.json')): names|=set(c)
from pathlib import Path
F={}
idx={}
for p in Path('/home/user/gorge/.cards/cardsfolder/').rglob('*.txt'):
    n=None
    for l in open(p,errors='replace'):
        if l.startswith('Name:'): n=l[5:].strip();break
    if n: idx[n]=p
miss=[]
for n in names:
    p=idx.get(n) or idx.get(n.split(' // ')[0])
    if not p: miss.append(n);continue
    t=open(p,errors='replace').read().split('ALTERNATE')[0];g=lambda k:(re.search(rf'^{k}:(.*)$',t,re.M) or [0,''])[1].strip()
    mc=g('ManaCost');ty=g('Types');mv=0;pips=[0]*5
    for s in ([] if mc in('','no cost') else mc.split()):
        if s.isdigit(): mv+=int(s)
        elif s!='X':
            mv+=1
            for i,c in enumerate('WUBRG'):
                if c in s: pips[i]+=1
    F[n]=dict(mv=mv,pips=pips,land='Land' in ty,cre='Creature' in ty,inst='Instant' in ty or 'Flash' in t)
json.dump(F,open('facts.json','w'));print(len(names),len(F),miss[:5],F.get('Llanowar Elves'))

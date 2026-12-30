from jx import *;import collections,sys
def desc(tag,R):
    D=[cards(r['path']) for r in R];pr=collections.Counter()
    for d in D:
        b=sorted(((d.get(x,0),i) for i,x in enumerate(B)),reverse=True)[:2];pr[''.join('WUBRG'[i] for i in sorted(i for _,i in b))]+=1
    n=len(D);m=lambda f:np.mean([sum(q for k,q in d.items() if f(k)) for d in D])
    print(tag,'basics %.1f creatures %.1f avg mana %.2f'%(m(lambda k:k in B),m(lambda k:k in F and F[k]['cre']),np.mean([sum(q*F[k]['mv'] for k,q in d.items() if k in F and k not in B)/sum(q for k,q in d.items() if k not in B) for d in D])),'three or more colours %.0f%%'%(100*np.mean([sum(x in d for x in B)>2 for d in D])),' '.join(f'{k} {100*v/n:.0f}%' for k,v in pr.most_common()))
L=lambda p:[dict(json.loads(l),path=f"{p}/chunk-0000/decks/{json.loads(l)['id']}.json") for l in open(p+'/chunk-0000/decks.jsonl')]
desc('new drafter, own table',L('/tmp/dst3'));desc('17Lands bot, own table',L('/tmp/dtb_t13'));desc('tuned bot, own table',L('/tmp/dtb_t12'))
H=json.load(open('hum_fdn.json'))[:600];desc('people',[dict(path=p) for p in H])

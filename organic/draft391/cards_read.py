"""cards_read.py FILE: tables from cards.py"""
import json, sys, numpy as np
d=json.load(open(sys.argv[1]));n=d['names'];s=np.array(d['seen'],float);T={k:np.array(v,float) for k,v in d['take'].items()};print(d['agree'],d['drafts'])
K={}
for i,k in enumerate(n):
    for x in d['kinds'][k]:K.setdefault(x,[]).append(i)
v=np.zeros(len(n));v[:len(d['v0'])]=d['v0'];g=np.array([np.nan if x is None else x for x in d['gih']],float);ok=np.isfinite(g)&(s>200)
z=lambda a:(a-np.nanmean(a[ok]))/np.nanstd(a[ok]);zv,zg=z(v),z(g);print('c1 value v people win rate: correlation',np.corrcoef(zv[ok],zg[ok])[0,1],ok.sum())
print('%-30s cards person   new   390 mtgda | c1 value z, 17L z, diff'%'')
for x,I in sorted(K.items(),key=lambda y:-len(y[1])):
    I=np.array(I);J=I[ok[I]]
    print('%-30s %4d '%(x,len(I)),*['%5.1f'%(100*T[q][I].sum()/s[I].sum()) for q in('person','new','390','mtgda')],'|',*(['%.2f'%zv[J].mean(),'%.2f'%zg[J].mean(),'%.2f +-%.2f'%((zv[J]-zg[J]).mean(),1.96*(zv[J]-zg[J]).std()/len(J)**.5)] if len(J) else []))
D=(T['new']-T['person'])/np.maximum(s,1);o=np.argsort(np.where(s>300,D,0))
for nm,I in(('people take, we leave',o[:24]),('we take, people leave',o[::-1][:24])):
    print(nm);[print('  %-32s person %3.0f new %3.0f  390 %3.0f c1z %.1f 17Lz %.1f gih %s %s'%(n[i],100*T['person'][i]/s[i],100*T['new'][i]/s[i],100*T['390'][i]/s[i],zv[i],zg[i],d['gih'][i],d['kinds'][n[i]])) for i in I]

"""tables.py JUDGE.json TAG SEED PODS: the drafter at three tables: own kind only, a mixed table, and each simple bot's own kind"""
from jx import *;from arena import *;import sys
e,tag,seed,pods=sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4]);JJ='judge:'+e;H=json.load(open('/tmp/w/hum_fdn.json'))[300:1500]
S={};C=[]
def add(nm,R,v,b): S[nm]=[r['path'] for r in R if r['variant']==v and r['builder']==b];
a=draft(f'/tmp/dtb_{tag}1',seed,pods//4,[JJ],[JJ]);add('all judge',a,JJ,JJ)
a=draft(f'/tmp/dtb_{tag}2',seed,pods//4,[K],['best23']);add('all tuned',a,K,'best23')
a=draft(f'/tmp/dtb_{tag}3',seed,pods//4,['committed'],['best23']);add('all 17Lands',a,'committed','best23')
a=draft(f'/tmp/dtb_{tag}4',seed,pods,[JJ,K,'committed','signals'],[JJ,'best23'])
add('mixed: judge',a,JJ,JJ);add('mixed: tuned',a,K,'best23');add('mixed: 17Lands',a,'committed','best23');add('mixed: 17Lands+signals',a,'signals','best23')
T=arena(tag,S,H,16,seed+1);show(T,np.repeat(np.arange(len(T['all judge'])//8),8))

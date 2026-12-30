"""final.py own|shared|p355 : last test, drafter frozen in final.judge.json; packs from seed 777000, opponents = held-out people's decks never used before"""
from jx import *;from arena import *;import sys,os
e='/tmp/w/final.judge.json';J='judge:'+e;w=sys.argv[1];H=json.load(open('/tmp/w/hum_fdn_final.json'));S={}
def add(nm,R,v,b): S[nm]=[r['path'] for r in R if r['variant']==v and r['builder']==b]
if w=='own':
    for i,(nm,v,b) in enumerate((('own table: new',J,J),('own table: 17Lands','committed','best23'),('own table: tuned',K,'best23'))): add(nm,draft(f'/tmp/df_own{i}',777000,150,[v],[b]),v,b)
    T=arena('f_own',S,H,16,777);show(T,np.repeat(np.arange(150),8),'own table: 17Lands')
if w=='shared':
    for i,(o,v) in enumerate((('tuned',K),('17Lands','committed'))):
        R=draft(f'/tmp/df_sh{i}',778000+i*1000,100,[J,v],[J,'best23']);add('v '+o+': new',R,J,J);add('v '+o+': '+o,R,v,'best23')
    T=arena('f_sh',S,H,16,778);show({k:T[k] for k in list(T)[:2]},np.repeat(np.arange(100),4),'v tuned: tuned');show({k:T[k] for k in list(T)[2:]},np.repeat(np.arange(100),4),'v 17Lands: 17Lands')
if w=='p355':
    os.environ['NET']=sys.argv[2]
    for i,(nm,v,b) in enumerate((('own table: new',J,J),('own table: 17Lands','committed','best23'))): add(nm,draft(f'/tmp/df_o3{i}',779000,50,[v],[b]),v,b)
    T=arena('f_355',S,H,16,779);show(T,np.repeat(np.arange(50),8),'own table: 17Lands')

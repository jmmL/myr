"""does the judge need the two outside ratings? same games, judge fitted without them; own-kind tables, dev opponents"""
from jx import *;from arena import *
import importlib.util as iu;sp=iu.spec_from_file_location('rd','/tmp/w/round.py');sys_argv=__import__('sys');sys_argv.argv=['x','4','0'];rd=iu.module_from_spec(sp);sp.loader.exec_module(rd)
X,a,b,w=rd.data(3);X2=X.copy();X2[:,nb:nb+2]=0;nl=U[:,0]>0;S={};H=json.load(open('/tmp/w/hum_fdn.json'))[300:1500]
for nm,x in(('with ratings',X),('without',X2)):
    j=train(x,a,b,w)
    if nm=='without': j=Judge(np.where(np.isin(np.arange(len(j.t)),(nb,nb+1)),0,j.t))
    f=f'/tmp/w/np_{nm.replace(' ','_')}.json';export(j,f,12,1,1,float(np.quantile(j.v[nl],.35)),np.load('/tmp/w/fill.npy'));S[nm]=[r['path'] for r in draft('/tmp/dnp_'+nm.replace(' ','_'),632000,60,['judge:'+f],['judge:'+f])];v=j.v if nm!='without' else np.corrcoef(v,j.v)[0,1]
print('card values agree r',round(float(v),3),flush=True);T=arena('nop',S,H,16,633);show(T,np.repeat(np.arange(60),8),'with ratings')

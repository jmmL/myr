"""Re-encode card and ability tables for the verified engine. No policy updates."""
import os
import sys
from pathlib import Path

import numpy as np

from .common import ROOT, CROWN, read, sha


def prepare_networks(out):
    import torch
    sys.path.insert(0,str(ROOT/"organic"))
    from avg_saves import average
    from card_rows import widen,probe
    from export_go import export
    from model import load
    from value_213 import read_orgw
    torch.set_num_threads(int(float(os.environ["CORES"])))
    src=ROOT/"organic/runs/284-c1-saves"
    out.mkdir(parents=True,exist_ok=True)
    saves=sorted(src.glob("g0*.pt"))
    if len(saves)!=5:raise ValueError("missing c1 source saves")
    average(out/"c1.pt",saves)
    env=probe()
    try:
        cards=env.cards()
        for bot,pt in [("c1",out/"c1.pt"),("k2",src/"k2.pt"),("a10",src/"a10.pt")]:
            ck=torch.load(pt,map_location="cpu",weights_only=False)
            ck["extra"]={}
            widen(ck,len(env.spec["names"])+1)
            torch.save(ck,out/(bot+".pt"))
            net=load(out/(bot+".pt"),env.spec,cards).eval()
            export(net,out/(bot+".orgw"))
        # Refuse a reconstructed checkpoint if any non-card tensor differs.
        old=read_orgw(ROOT/read(CROWN)["net"])[2]
        new=read_orgw(out/"c1.orgw")[2]
        for k,v in old.items():
            if k not in ("card","ab") and not np.allclose(v,new[k],atol=1e-6,rtol=1e-6):
                raise ValueError("c1 reconstruction differs: "+k)
        for k in ("c1","a10","k2"):
            print("network",k,sha(out/(k+".orgw")),flush=True)
    finally:
        env.close()


if __name__=="__main__":
    prepare_networks(Path(os.environ["C1_NETS"]))

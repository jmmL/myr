"""Queue-only entry point. The build and verified deck lists are explicit inputs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from organic.c1studies.release import IDS, LIB, check
from organic.c1studies.common import prepare, read, sha

def setup(out,lib,lists):
    check(out/"ready")
    if any(read(ROOT/"organic/bots/current.json")[s]["bot"]!="c1" for s in ("foundations","mh3")):
        raise ValueError("rebase the studies on the current champion")
    os.environ.update(ORGANIC_LIB=str(lib),GORGE_CARDS=str(out/"ready/tables"),
        ORGANIC_SET="fdnblbmh3",ORGANIC_PLCTR="1",ORGANIC_GONET="vecblas",VECLIB_MAXIMUM_THREADS="1",
        C1_NETS=str(out/"networks"),C1_REGENERATE_348="1",C1_POOLS=str(out/"pools"),PYTHONDONTWRITEBYTECODE="1")
    marker=out/"pools/verified.json"
    hashes=[sha(lib)]+[sha(lists/(s+".tsv.gz")) for s in ("fdn","mh3")]
    if not marker.exists():
        subprocess.run([sys.executable,"-m","organic.c1studies.networks"],check=True)
        prepare(lists)
        marker.write_text(json.dumps(hashes))
    if read(marker)!=hashes:raise ValueError("prepared pool changed")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("exp", choices=IDS)
    p.add_argument("stage", choices=["pilot","screen","export","fit"])
    a=p.parse_args()
    if not os.environ.get("QUEUE_JOB_ID"):raise SystemExit("use the experiment queue")
    out=ROOT/"organic/runs"/IDS[a.exp]
    out.mkdir(parents=True,exist_ok=True)
    lib=out/"ready"/LIB
    lists=out/"ready/lists"
    smoke=a.stage=="pilot"
    os.environ["GOMAXPROCS"]=os.environ["CORES"]
    if a.stage!="fit":
        setup(out,lib,lists)
    start=time.monotonic()
    if a.stage=="screen":
        prerequisite=read(out/"pilot.json")
        if not prerequisite["feasible"]:
            (out/"screen.json").write_text(json.dumps(dict(passed=False,reason="pilot did not clear feasibility")))
            print("No screen: pilot did not clear feasibility")
            return
    if a.exp=="284":
        stage="feasibility" if smoke else "screen"
        subprocess.run([sys.executable,"-m","organic.c1studies.combat","--out",str(out),"--engine",str(lib),
            "--stage",stage,"--hours",".40" if smoke else "3.35","--parallel",os.environ["CORES"].split(".")[0]],
            check=True,env=dict(os.environ,C1_STUDY="combat"))
        result=read(out/(stage+".json"))
        result.update(feasible=result["pass_gate"],passed=not smoke and result["pass_gate"])
    elif a.exp=="233":
        from organic.c1studies import rival
        result=rival.run(out/a.stage,smoke)
        if smoke:result["feasible"]=result["projected_seconds"]<3*3600
    elif a.exp=="286":
        from organic.c1studies import teacher
        result=teacher.run(out/a.stage,smoke)
        if smoke:
            result["feasible"]=min(result["roots"].values())>=16 and result["projected_seconds"]<4.5*3600
    elif smoke:
        from organic.c1studies.teacher import pilot
        result=pilot(out)
    elif a.stage=="export":
        from organic.c1studies.teacher import export
        result=export(out)
    elif a.stage=="fit":
        from organic.c1studies.fit import fit
        path=out/"pairs.jsonl"
        if read(out/"export.json")["sha256"]!=sha(path):raise ValueError("modified labels")
        fit(path,out/"arithmetic",True)
        result=fit(path,out/"matched",False)
    else:raise ValueError(a)
    result["elapsed_seconds"]=time.monotonic()-start
    (out/(a.stage+".json")).write_text(json.dumps(result,indent=2))
    print(json.dumps(result)[:1200],flush=True)


if __name__=="__main__":main()

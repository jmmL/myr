"""Generate queue submissions for the verified MH3 release. Never launch games here."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import os
import subprocess
import tempfile

IDS={"284":"284-c1-combat","233":"233-c1-rival","286":"286-c1-teacher","231":"231-c1-pairs"}
THREAD="cmsg_c1studies27"
RUNS=Path("organic/runs")
LIB="liborganic-284-c1full.dylib"


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1048576),b""):
            h.update(chunk)
    return h.hexdigest()


def verify(root):
    for s,n in (("fdn",286),("mh3",326)):
        r=json.loads((root/"lists"/(s+".report.json")).read_text())
        if (r["booster_cards"]!=n or r["playable"]!=n or r["not_playable"] or
            r["playable_but_in_no_training_deck"] or r["random_match_ups_refused"] or
            r["sha256"]!=digest(root/"lists"/(s+".tsv.gz"))):
            raise ValueError("incomplete or changed release "+s)
    if not (root/LIB).is_file() or not any((root/"tables").iterdir()):
        raise ValueError("missing library or tables")
    return {str(p.relative_to(root)):digest(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p!=root/"verified.json"}


def check(root):
    record=json.loads((root/"verified.json").read_text())
    if not record["engine"] or record["files"]!=verify(root):
        raise ValueError("release verification failed")
    return record


def copy_ready(source,dest):
    if dest.exists():
        raise ValueError("destination already exists")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ready-",dir=dest.parent) as temp:
        work=Path(temp)/"ready"
        shutil.copytree(source,work)
        check(work)
        work.rename(dest)


def stage(master, record):
    for name in list(IDS.values())[1:]:
        dest=RUNS/name/"ready"
        if not dest.exists():
            copy_ready(master,dest)
        if check(dest)!=record:
            raise ValueError("inconsistent worker release")


def queued_verify():
    """After training sign-off, build the study overlay in a disposable checkout."""
    if not os.environ.get("QUEUE_JOB_ID"):
        raise ValueError("use the queue")
    root=Path.cwd()
    current=json.loads((root/"organic/bots/current.json").read_text())
    if any(current[s]["bot"]!="c1" for s in ("foundations","mh3")):
        raise ValueError("rebase on current champion first")
    signed=json.loads((RUNS/"355-full-mh3/verified.json").read_text())
    if signed.get("training_verified") is not True:
        raise ValueError("missing full training sign-off")
    commit=signed["engine_commit"]
    import re
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("full engine commit required")
    package=(root/signed["package"]).resolve()
    if not package.is_relative_to((root/RUNS).resolve()):
        raise ValueError("package outside results")
    for rel, expected in signed["files"].items():
        path=(package/rel).resolve()
        if not path.is_relative_to(package) or digest(path)!=expected:
            raise ValueError("changed signed package")
    required={str(p.relative_to(package)) for d in ("tables","lists") for p in (package/d).rglob("*") if p.is_file()}
    if not required or required!=set(signed["files"]):
        raise ValueError("sign-off must pin all tables and lists")
    master=RUNS/IDS["284"]/"ready"
    if master.exists():
        record=check(master)
        if record["engine"]!=commit:
            raise ValueError("different verified engine")
        stage(master,record)
        return
    engine=root/"gorge-dz"         # the store of the old engine branches; gorge-organic/ is a folder of this repository now
    command=["git","-C",str(engine)]
    if subprocess.run([*command,"cat-file","-e",commit+"^{commit}"],capture_output=True).returncode:
        subprocess.run([*command,"fetch","--no-tags","private",commit],check=True)
    subprocess.run([*command,"cat-file","-e",commit+"^{commit}"],check=True)
    with tempfile.TemporaryDirectory(prefix="c1-verify-",dir=root/"organic/runs") as tmp:
        work=Path(tmp)
        # The top code is the same pinned study implementation already in the queue.
        for repo, rev, dest in ((root,"4db1092a73",work),(engine,commit,work/"gorge-src")):
            dest.mkdir(exist_ok=True)
            archive=work/"source.tar"
            with archive.open("wb") as out:
                subprocess.run(["git","-C",str(repo),"archive",rev],stdout=out,check=True)
            subprocess.run(["tar","-xf",str(archive),"-C",str(dest)],check=True)
            archive.unlink()
        (work/"draft-zero").mkdir(exist_ok=True)
        (work/"draft-zero/.venv").symlink_to(root/"draft-zero/.venv")
        (work/"organic/runs/284-c1-combat").mkdir(parents=True,exist_ok=True)
        env=dict(os.environ,C1_QUEUE_ARCHIVE_COMMIT=commit,QUEUE_SUBMITTED="1",
                 GOCACHE=str(root/"queue-src/.go-build"))
        # Use the revised verifier, which supports the checked archive.
        subprocess.run(["bash",str(root/"organic/c1studies/verify.sh"),str(package),commit],
                       cwd=work,env=env,check=True)
        ready=work/"organic/runs/284-c1-combat/ready"
        record=check(ready)
        copy_ready(ready,master)
    stage(master,record)

def publish_verified(package,commit):
    """Final output of the full-MH3 training verification workflow."""
    import re
    if not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("full engine commit required")
    root=Path.cwd()
    package=Path(package).resolve()
    if not package.is_relative_to(root/RUNS):
        raise ValueError("package outside results")
    # Require full coverage in the source package as well as the later overlay.
    for name,count in (("fdn",286),("mh3",326)):
        report=json.loads((package/"lists"/(name+".report.json")).read_text())
        if (report["booster_cards"]!=count or report["playable"]!=count or report["not_playable"]
                or report["playable_but_in_no_training_deck"] or report["random_match_ups_refused"]
                or report["sha256"]!=digest(package/"lists"/(name+".tsv.gz"))):
            raise ValueError("incomplete source package "+name)
    files={str(p.relative_to(package)):digest(p) for d in ("tables","lists") for p in (package/d).rglob("*") if p.is_file()}
    if not any(p.startswith("tables/") for p in files):
        raise ValueError("missing tables")
    record=dict(training_verified=True,engine_commit=commit,package=str(package.relative_to(root)),files=files)
    marker=RUNS/"355-full-mh3/verified.json"
    marker.parent.mkdir(parents=True,exist_ok=True)
    if marker.exists():
        if json.loads(marker.read_text())!=record:
            raise ValueError("a different release is already published")
        return
    with tempfile.NamedTemporaryFile(mode="w",dir=marker.parent,delete=False) as fp:
        json.dump(record,fp,sort_keys=True)
    Path(fp.name).rename(marker)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["prepare","seal","release","queued-verify","publish-verified"])
    p.add_argument("--branch")
    p.add_argument("--commit")
    p.add_argument("--package")
    p.add_argument("--sha256")
    a=p.parse_args()
    master=RUNS/IDS["284"]/"ready"
    spec=dict(thread=THREAD,title="Verify full MH3 for the three c1 studies")
    if a.action=="publish-verified":
        publish_verified(a.package,a.commit)
        return
    if a.action=="queued-verify":
        queued_verify()
        return
    if a.action=="prepare":
        if not all((a.branch,a.commit,a.package,a.sha256)):p.error("provide engine branch, commit, package and digest")
        spec["jobs"]=[dict(id="284-c1-verify-"+a.commit[:8],exp_id="2026-12-21_284_value-guided-combat-plans",
            results=str(master.parent),stage="prepare",resource="mac-cpu",cores=6,mem_gb=10,mem_from=dict(first_run=True),
            wall_cap_h=.5,cpu_cap_h=3,speedcheck=False,engine_source=dict(branch=a.branch,commit=a.commit),
            needs=[dict(path=a.package,sha256=a.sha256)],command=["bash","organic/c1studies/verify.sh",a.package,a.commit])]
    elif a.action=="seal":
        record=dict(engine=a.commit,files=verify(master))
        (master/"verified.json").write_text(json.dumps(record,sort_keys=True))
        return
    else:
        record=check(master)
        if record["engine"]!=a.commit:raise ValueError("specify the verified engine commit")
        for name in list(IDS.values())[1:]:
            dest=RUNS/name/"ready"
            if not dest.exists():copy_ready(master,dest)
            if check(dest)!=record:raise ValueError("inconsistent worker release")
        spec["do"]=[{"release":"284-c1-pilot"}]
    print(json.dumps(spec,indent=2))


if __name__=="__main__":main()

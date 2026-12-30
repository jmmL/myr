"""Colab side of exp 206, run through `colab exec` by organic/cloud/colab_206.py.
ACTION: check | start | status | sync | pause | selftest, each printing one line RESULT_JSON {...}.

The machine closes itself, whoever opened it: GUARD ends the runtime when the Mac has not asked for its status for
GUARD_S seconds, or HARD_H hours after the start whatever happens. It does what google.colab.runtime.unassign() does (a
POST to the machine's own management address), without that function's last step, which needs a notebook page."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

TOP = Path("/content/x206")
WORK = TOP / "mtg-rl"
RUN = WORK / "organic/runs/206-long-horizon/run"
DRIVER = "/usr/lib64-nvidia"   # Colab keeps libcuda.so.1 here and names it only in LD_LIBRARY_PATH
KEEP = ("progress.json", "state.json", "latest.pt", "trainer.log", "supervisor.log")


def out(**kw):
    print("RESULT_JSON " + json.dumps(kw), flush=True)


def smi():
    r = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=20)
    return r.stdout.strip()


def trainer_env():
    """The environment the trainer runs in. LD_LIBRARY_PATH is added to, never replaced: without Colab's own entry torch
    can't find the GPU driver, although nvidia-smi still lists the GPU (22 Dec: the first L4 crashed on this)."""
    old = [p for p in os.environ.get("LD_LIBRARY_PATH", "").split(":") if p]
    if os.path.isdir(DRIVER) and DRIVER not in old:
        old.append(DRIVER)
    env = dict(os.environ, PY=sys.executable, ORGANIC_LIB=str(TOP / "libs/liborganic.so"),
               LD_LIBRARY_PATH=":".join([str(TOP / "libs"), *old]), GORGE_CARDS=str(WORK / "gorge-organic/.cards"),
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", VM_ARGS=os.environ.get("VM_ARGS", "").replace(",", " "))
    env.pop("MPLBACKEND", None)
    return env


GPU_CHECK = """
import platform, torch
assert float(torch.ones(8, device="cuda").sum()) == 8
print("torch", torch.__version__, "python", platform.python_version(), "libc", platform.libc_ver()[1])
"""
ENGINE_CHECK = """
import sys
from pathlib import Path
sys.path.insert(0, "organic")
import torch
from env import Env
p = Path("draft-zero/data/gorge/pool.tsv")
d = p.parent / "decks" / (p.read_text().splitlines()[1].split("\t")[0] + ".json")
e = Env([d, d], batch=1)
e.cards()
e.close()
assert float(torch.ones(8, device="cuda").sum()) == 8
print("engine loads")
"""


def fresh(code, cwd):
    """Runs code in a new Python with the trainer's environment: (worked, what it printed last)."""
    try:
        r = subprocess.run([sys.executable, "-c", code], env=trainer_env(), cwd=cwd, capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        return False, "no answer in 150 s"
    return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr).strip()[-600:]


def check():
    """Before anything is uploaded: the right GPU, and a fresh Python in the trainer's environment that computes on it."""
    gpu = smi()
    if os.environ["GPU"] not in gpu:
        return out(ok=False, why=f"asked for {os.environ['GPU']}, got {gpu or 'no GPU'}")
    ok, said = fresh(GPU_CHECK, "/content")
    if not ok:
        return out(ok=False, why=f"torch can't use the GPU (LD_LIBRARY_PATH={trainer_env()['LD_LIBRARY_PATH']}): {said}")
    flags = Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else ""
    out(ok=True, gpu=gpu, threads=os.cpu_count(), torch=said, slow_forward=[f for f in ("avx2", "fma", "bmi2") if f" {f}" not in flags])


GUARD = r"""
import os, sys, time, urllib.request
t0, contact, quiet, hard = time.time(), sys.argv[1], float(sys.argv[2]), 3600 * float(sys.argv[3])
give_up = float(sys.argv[4]) if len(sys.argv) > 4 else 86400.0
def last_contact():
    try:
        return os.stat(contact).st_mtime
    except OSError:   # no file: nobody can be in contact, so close
        return 0.0
while time.time() - t0 < hard and time.time() - last_contact() < quiet:
    time.sleep(min(20, quiet / 5))
# Ask until the machine is gone. A fault that passes doesn't end this: it gives up only after give_up seconds in a row without any
# answer. A day is as long as Colab keeps a machine at all, so a real one never outlives its guard; a stand-in's guard does end.
reached = time.time()
while time.time() - reached < give_up:
    try:
        q = urllib.request.Request("http://" + os.environ["TBE_RUNTIME_ADDR"] + "/unassign", data=b"", method="POST")
        print("closing this machine:", urllib.request.urlopen(q, timeout=30).status, flush=True)
        reached = time.time()
    except Exception as ex:
        print("closing failed:", ex, flush=True)
        if hasattr(ex, "code"):   # an answer, though not the right one: the machine is still there
            reached = time.time()
    time.sleep(min(30, give_up / 10))
print("gave up: no answer for", round(give_up), "seconds, so there is no machine left to close", flush=True)
"""


def start_guard():
    """False when this machine has no management address: then only the Mac can close it."""
    if not os.environ.get("TBE_RUNTIME_ADDR"):
        return False
    TOP.mkdir(exist_ok=True)
    (TOP / "contact").touch()
    with open(TOP / "guard.log", "a") as log:
        subprocess.Popen([sys.executable, "-c", GUARD, str(TOP / "contact"), os.environ["GUARD_S"], os.environ["HARD_H"],
                          os.environ.get("GUARD_GIVE_UP_S", "86400")],
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    return True


def selftest():
    out(ok=start_guard())


def start():
    gpu, threads = smi(), os.cpu_count()
    guarded = start_guard()
    with open(TOP / "bundle.tar", "wb") as f:
        for p in sorted(glob.glob("/content/x206_part_*")):
            f.write(Path(p).read_bytes())
            os.unlink(p)
    with tarfile.open(TOP / "bundle.tar") as tf:
        tf.extractall(TOP, filter="data")
    (TOP / "bundle.tar").unlink()
    with tarfile.open(TOP / "box.tar.gz") as tf:
        tf.extractall(TOP, filter="data")
    new = [p for p in (TOP / "new").rglob("*") if p.is_file()]
    for p in new:   # colab_206.py's GATHER: newer files over the box's
        shutil.copyfile(p, WORK / p.relative_to(TOP / "new"))
    RUN.parent.mkdir(parents=True, exist_ok=True)
    if (TOP / "resume").exists():
        shutil.copytree(TOP / "resume", RUN, dirs_exist_ok=True)
    ok, said = fresh(ENGINE_CHECK, WORK)   # the same steps as the trainer's first ones, GPU and game library in one process
    if not ok:
        return out(ok=False, why=f"the trainer's environment doesn't work: {said}")
    RUN.mkdir(exist_ok=True)
    (RUN / "state.json").unlink(missing_ok=True)   # an earlier machine's
    cmd, env = ["bash", "organic/run_206.sh", "vm"], trainer_env()
    if os.environ.get("PROFILE") == "1":   # prof_206.py first, at most 8 minutes, then the run whatever came of it
        cmd = ["bash", "-c", 'ORGANIC_GONET=vec timeout -k 10 480 "$PY" "$PROF" "$OUT"; exec bash organic/run_206.sh vm']
        env.update(PROF=str(TOP / "prof_206.py"), OUT=str(RUN / "profile"))
    with open(RUN / "supervisor.log", "a") as log:
        p = subprocess.Popen(cmd, cwd=WORK, env=env, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
    (TOP / "pid").write_text(str(p.pid))
    out(ok=True, gpu=gpu, threads=threads, pid=p.pid, closes_itself=guarded, new_files=len(new))


def status():
    (TOP / "contact").touch()
    pid = (TOP / "pid").read_text()
    if Path("/proc/self/stat").exists():
        try:
            alive = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            alive = False
    else:   # the test on a Mac
        ps = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
        alive = bool(ps) and not ps.startswith("Z")
    # read after the check above: it may have just finished
    st = json.loads((RUN / "state.json").read_text()) if (RUN / "state.json").exists() else {"phase": "starting"}
    tail = ""
    if not alive and st["phase"] not in ("done", "stopped", "too slow"):
        tail = "".join((RUN / f).read_text()[-1200:] for f in ("supervisor.log", "trainer.log") if (RUN / f).exists())
    out(state=st, alive=alive, gpu=smi(), load=os.getloadavg()[0], tail=tail, now=time.time())


def sync():
    """Everything a later machine or the Mac needs: newest weights, learning-curve copies, logs."""
    ps = [RUN / k for k in KEEP] + sorted((RUN / "curve").glob("*.pt")) + sorted(RUN.glob("seg*/log.jsonl")) + sorted(
        (RUN / "match").glob("*.json")) + sorted((RUN / "profile").glob("*.*")) + sorted((RUN / "profile/go").glob("*"))
    have = set(filter(None, os.environ.get("HAVE", "").split(",")))   # curve files the Mac already holds
    ps = [p for p in ps if p.is_file() and p.name not in have]
    with tarfile.open("/content/x206_sync.tar.gz", "w:gz") as tf:
        for p in ps:
            tf.add(p, arcname=str(p.relative_to(RUN)))
    out(files=len(ps), bytes=os.path.getsize("/content/x206_sync.tar.gz"))


def pause():
    (RUN / "PAUSE").touch()
    out(ok=True)


{"check": check, "start": start, "status": status, "sync": sync, "pause": pause, "selftest": selftest}[os.environ["ACTION"]]()

# Exp 334, the machine's side. Not run on its own: colab_334.py puts it after colab_206_remote.py and colab_300_remote.py (each
# without its last line), so check, GUARD, status, sync and pause are 206's and guard300 is 300's. They read TOP, WORK and RUN from here.
TOP = Path("/content/x300")   # where 300's upload and guard put things
WORK = TOP / "mtg-rl"
RUN = WORK / "organic/runs/334-scaling/run"
KEEP = (*KEEP, "gradients.json", "gradients.log")
_env206 = trainer_env


def trainer_env():
    return dict(_env206(), ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1", ORGANIC_GONET="vec", ORGANIC_LEANROW="1", ORGANIC_AVX512="1")


def start334():
    (TOP / "contact").touch()
    if (TOP / "pid").exists():
        return out(ok=True)
    with open(TOP / "bundle.tar", "wb") as f:
        for p in sorted(glob.glob("/content/x300_part_*")):
            f.write(Path(p).read_bytes())
            os.unlink(p)
    with tarfile.open(TOP / "bundle.tar") as tf:
        tf.extractall(TOP, filter="data")
    (TOP / "bundle.tar").unlink()
    with tarfile.open(TOP / "box.tar.gz") as tf:
        tf.extractall(TOP, filter="data")
    if " avx512f" not in Path("/proc/cpuinfo").read_text() and not os.environ.get("NO_AVX512_OK"):
        return out(ok=False, why="this machine's processor has no 512-bit vectors: self-play would be slow")
    ok, said = fresh(ENGINE_CHECK, WORK)
    if not ok:
        return out(ok=False, why=f"the trainer's environment doesn't work: {said}")
    RUN.mkdir(parents=True, exist_ok=True)
    if (TOP / "resume").exists():
        shutil.copytree(TOP / "resume", RUN, dirs_exist_ok=True)
    cmd = [sys.executable, "organic/watch_334.py", "--out", str(RUN), "--init", "start.pt", "--hours", os.environ["HOURS"],
           "--goal", os.environ["GOAL"], "--lib-sha", os.environ["LIB_SHA"]]
    with open(RUN / "supervisor.log", "a") as log:
        p = subprocess.Popen(cmd, cwd=WORK, env=trainer_env(), stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    (TOP / "pid").write_text(str(p.pid))
    out(ok=True)


def check334():
    (TOP / "contact").touch()   # the quiet time starts again
    check()


START_S, SILENT_S = 600, 3600   # the longest silence of a healthy run is the check at 2M games: two matches of 25 minutes at most


def status334():
    """A start that never came through or failed, and a supervisor that hangs, count as gone: the Mac then closes this machine."""
    if not (TOP / "pid").exists():
        (TOP / "contact").touch()
        waiting = TOP / "waiting"   # since the first question without a running supervisor
        if not waiting.exists():
            waiting.touch()
        return out(state={"phase": "starting"}, alive=time.time() - waiting.stat().st_mtime < START_S, gpu=smi(), load=os.getloadavg()[0],
                   tail="the start never came through or failed", now=time.time())
    p = RUN / "state.json"
    if p.exists():
        st = json.loads(p.read_text())
        if st["phase"] not in ("done", "stopped", "too slow", "failed") and time.time() - max(st.get("updated", 0), (TOP / "pid").stat().st_mtime) > SILENT_S:
            (TOP / "contact").touch()
            return out(state=st, alive=False, gpu=smi(), load=os.getloadavg()[0], tail="the supervisor has been silent for an hour", now=time.time())
    status()


def sync334():
    (TOP / "contact").touch()   # a last copy that is tried for a while must not run into the guard
    sync()


{"guard": guard300, "check": check334, "start": start334, "status": status334, "sync": sync334, "pause": pause}[os.environ["ACTION"]]()

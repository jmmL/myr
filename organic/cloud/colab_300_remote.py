# Exp 300's test, the machine's side. Not run on its own: colab_300.py puts it after colab_206_remote.py (without that
# file's last line), so check, the GUARD that closes the machine and the trainer's environment are 206's.
TOP = Path("/content/x300")
WORK = TOP / "mtg-rl"
OUTDIR = WORK / "organic/runs/300-learner-ops/colab"


def guard300():
    """The first thing on the machine: 206's GUARD, running, and the address it closes the machine through answers."""
    import urllib.error
    import urllib.request
    if not start_guard():
        return out(ok=False, why="no management address")
    try:
        urllib.request.urlopen("http://" + os.environ["TBE_RUNTIME_ADDR"] + "/", timeout=20)
    except urllib.error.HTTPError:
        pass   # it answers
    except OSError as ex:
        return out(ok=False, why=f"the management address doesn't answer: {ex}")
    time.sleep(1)
    alive = subprocess.run(["pgrep", "-f", str(TOP / "contact")], capture_output=True).returncode == 0
    out(ok=alive, why="" if alive else "the guard ended: " + (TOP / "guard.log").read_text()[-300:])


def check300():
    (TOP / "contact").touch()   # the quiet time starts again, so check and upload together don't use it up
    check()


def start300():
    (TOP / "contact").touch()
    gpu = smi()
    with open(TOP / "bundle.tar", "wb") as f:
        for p in sorted(glob.glob("/content/x300_part_*")):
            f.write(Path(p).read_bytes())
            os.unlink(p)
    with tarfile.open(TOP / "bundle.tar") as tf:
        tf.extractall(TOP, filter="data")
    (TOP / "bundle.tar").unlink()
    with tarfile.open(TOP / "box.tar.gz") as tf:
        tf.extractall(TOP, filter="data")
    for p in [p for p in (TOP / "new").rglob("*") if p.is_file()]:   # this branch's code over the box's
        (WORK / p.relative_to(TOP / "new")).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, WORK / p.relative_to(TOP / "new"))
    ok, said = fresh(ENGINE_CHECK, WORK)
    if not ok:
        return out(ok=False, why=f"the trainer's environment doesn't work: {said}")
    OUTDIR.mkdir(parents=True, exist_ok=True)
    env = dict(trainer_env(), MINUTES=os.environ["MINUTES"])
    with open(OUTDIR / "run.log", "a") as log:
        p = subprocess.Popen([sys.executable, "organic/cloud/run_300.py"], cwd=WORK, env=env, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
    (TOP / "pid").write_text(str(p.pid))
    out(ok=True, gpu=gpu, threads=os.cpu_count())


def status300():
    (TOP / "contact").touch()
    pid = (TOP / "pid").read_text()
    try:
        alive = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        ps = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
        alive = bool(ps) and not ps.startswith("Z")   # the test on a Mac
    # read after the check above: it may have just finished
    st = json.loads((OUTDIR / "state.json").read_text()) if (OUTDIR / "state.json").exists() else {"phase": "running", "done": 0}
    tail = "" if alive or st["phase"] == "done" else (OUTDIR / "run.log").read_text()[-1500:]
    out(state=st, alive=alive, tail=tail)


def sync300():
    ps = [p for p in OUTDIR.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".log")]
    with tarfile.open("/content/x300_sync.tar.gz", "w:gz") as tf:
        for p in ps:
            tf.add(p, arcname=str(p.relative_to(OUTDIR)))
    out(files=len(ps))


{"guard": guard300, "check": check300, "start": start300, "status": status300, "sync": sync300}[os.environ["ACTION"]]()

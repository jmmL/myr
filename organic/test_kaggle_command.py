"""Kaggle "command" mode (branch claude/kaggle-command-mode): run_kaggle.py MODE command, push.sh's RUN_* patching,
pack.sh EXTRA_FILES, and the KaggleAdapter pushing/collecting a command job. Nothing reaches Kaggle: push.sh runs
with a stub `kaggle` binary (KAGGLE=...), the adapter with the stub push script, and the kernel code runs locally
against a temporary box."""
import ast
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from expq import kaggle as kg
from test_bundles import packed_modules

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
STUBS = HERE / "expq" / "stubs"
RUN_KAGGLE = HERE / "cloud" / "kaggle" / "run_kaggle.py"
PUSH = HERE / "cloud" / "kaggle" / "push.sh"
PACK = HERE / "cloud" / "pack.sh"
JOBS = HERE / "runs" / "kcmd" / "jobs_17x.json"


def load_rk(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("run_kaggle_cmd", RUN_KAGGLE)
    rk = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **kw: None)  # module top level makes /kaggle/working
    spec.loader.exec_module(rk)
    monkeypatch.undo()
    work, out = tmp_path / "mtg-rl", tmp_path / "working"
    (work / "organic").mkdir(parents=True)
    out.mkdir()
    rk.WORK, rk.OUT = work, out
    rk.RUN_HOURS = 5.0
    return rk, work, out


def test_command_runs_with_env_wrapper_and_copies(monkeypatch, tmp_path):
    rk, work, out = load_rk(monkeypatch, tmp_path)
    (work / "env.sh").write_text("export ORGANIC_LIB=/box/prebuilt/liborganic.so\n")
    monkeypatch.delenv("CORES", raising=False)
    rk.RUN_CMD = ("mkdir -p organic/runs/x/G/ckpt && echo $ORGANIC_LIB $HOURS $CPU_HOURS $CORES > organic/runs/x/G/env.txt"
                  " && draft-zero/.venv/bin/python -c 'print(\"pyok\")' && echo u1 > organic/runs/x/G/ckpt/u1.pt"
                  " && echo hello-log")
    rk.RUN_OUT = "organic/runs/x/G"
    rk.RUN_ENV = "HOURS=7.25 CPU_HOURS=28"
    rc = rk.run_command(time.time())
    assert rc == 0
    got = (out / "out/organic/runs/x/G/env.txt").read_text().split()
    assert got[:3] == ["/box/prebuilt/liborganic.so", "7.25", "28"] and int(got[3]) >= 1
    assert (out / "out/organic/runs/x/G/ckpt/u1.pt").exists()
    log = (out / "command.log").read_text()
    assert "pyok" in log and "hello-log" in log
    st = json.loads((out / "command_status.json").read_text())
    assert st["rc"] == 0 and not st["stopped_at_deadline"]


def test_command_keeps_explicit_cores_and_returns_rc(monkeypatch, tmp_path):
    rk, work, out = load_rk(monkeypatch, tmp_path)
    monkeypatch.setenv("CORES", "3")
    rk.RUN_CMD = "echo cores=$CORES; exit 7"
    rk.RUN_OUT = ""
    assert rk.run_command(time.time()) == 7
    assert "cores=3" in (out / "command.log").read_text()


def test_command_periodic_copy_survives_later_delete(monkeypatch, tmp_path):
    rk, work, out = load_rk(monkeypatch, tmp_path)
    rk.RUN_COPY_MIN = 0.002  # 0.12 s
    rk.RUN_CMD = "mkdir -p r && echo a > r/early.pt && sleep 1.5 && rm r/early.pt && echo b > r/late.pt"
    rk.RUN_OUT = "r"
    assert rk.run_command(time.time()) == 0
    assert (out / "out/r/early.pt").exists() and (out / "out/r/late.pt").exists()


def test_command_stopped_at_deadline(monkeypatch, tmp_path):
    rk, work, out = load_rk(monkeypatch, tmp_path)
    rk.RUN_HOURS = 0.1  # deadline = start + 6 min - 10 min: already passed
    rk.RUN_CMD = "mkdir -p r && echo x > r/a && sleep 60"
    rk.RUN_OUT = "r"
    t = time.time()
    assert rk.run_command(time.time()) == 124
    assert time.time() - t < 30
    assert (out / "out/r/a").exists()
    assert json.loads((out / "command_status.json").read_text())["stopped_at_deadline"]


@pytest.mark.parametrize("cmd,out_,env", [("", "r", ""), ("true", "../x", ""), ("true", "r", "NOTKV")])
def test_command_refuses_bad_config(monkeypatch, tmp_path, cmd, out_, env):
    rk, work, out = load_rk(monkeypatch, tmp_path)
    rk.RUN_CMD, rk.RUN_OUT, rk.RUN_ENV = cmd, out_, env
    with pytest.raises(SystemExit):
        rk.run_command(time.time())


# ---- push.sh ---------------------------------------------------------------------------------------------------
def fake_kaggle(tmp_path):
    cap = tmp_path / "captured"
    cap.mkdir()
    k = tmp_path / "kaggle"
    k.write_text(f"""#!/bin/bash
# stub kaggle CLI: `kernels push -p DIR ...` copies DIR to {cap}; anything else fails
if [ "$1 $2 $3" = "kernels push -p" ]; then cp "$4"/* "{cap}/"; echo pushed; exit 0; fi
echo "stub kaggle: unsupported $*" >&2; exit 3
""")
    k.chmod(k.stat().st_mode | stat.S_IEXEC)
    return k, cap


def push_kernel(push, tmp_path, mode, extra_env, args=("slug-x", "8.0", "21730")):
    k, cap = fake_kaggle(tmp_path)
    env = {kk: v for kk, v in os.environ.items() if not kk.startswith(("RUN_", "EVAL_"))}
    env.update(KAGGLE=str(k), KAGGLE_USERNAME="u", ENABLE_GPU="false", DS_SLUG="mtg-rl-box-test", **extra_env)
    r = subprocess.run(["bash", str(push), "kernel", mode, *args], env=env, capture_output=True, text=True)
    return r, cap


def consts(path):
    tree = ast.parse(Path(path).read_text())
    return {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
            and isinstance(n.value, ast.Constant)}


def test_push_patches_command_constants(tmp_path):
    r, cap = push_kernel(PUSH, tmp_path, "command", {
        "RUN_CMD": "bash organic/run_175.sh 0.01 0", "RUN_OUT": "organic/runs/175-entropy-league/e0.01_m0",
        "RUN_ENV": "HOURS=3.75 CPU_HOURS=14", "RUN_COPY_MIN": "15"})
    assert r.returncode == 0, r.stderr
    c = consts(cap / "run_kaggle.py")
    assert c["MODE"] == "command" and c["RUN_HOURS"] == 8.0 and c["BASE_SEED"] == 21730
    assert c["RUN_CMD"] == "bash organic/run_175.sh 0.01 0"
    assert c["RUN_OUT"] == "organic/runs/175-entropy-league/e0.01_m0"
    assert c["RUN_ENV"] == "HOURS=3.75 CPU_HOURS=14" and c["RUN_COPY_MIN"] == 15
    meta = json.loads((cap / "kernel-metadata.json").read_text())
    assert meta["enable_gpu"] is False and meta["is_private"] is True
    assert meta["dataset_sources"] == ["u/mtg-rl-box-test"]


@pytest.mark.parametrize("bad", ['echo "hi"', "a | b", "a & b", "a\\b"])
def test_push_refuses_unsafe_run_cmd(tmp_path, bad):
    r, cap = push_kernel(PUSH, tmp_path, "command", {"RUN_CMD": bad})
    assert r.returncode != 0 and not list(cap.iterdir())


def test_push_eval_search_output_unchanged_vs_main(tmp_path):
    """The kernel push.sh writes for eval_search / build_libs equals what main's push.sh + run_kaggle.py write, except
    the added command-mode lines (proof that existing modes are unchanged)."""
    old = tmp_path / "old" / "organic" / "cloud" / "kaggle"
    old.mkdir(parents=True)
    mb = subprocess.run(["git", "-C", str(REPO), "merge-base", "HEAD", "main"], capture_output=True, text=True)
    base = mb.stdout.strip() or "main"  # the branch point, so later edits on main don't move the baseline
    for name in ("push.sh", "run_kaggle.py"):
        r = subprocess.run(["git", "-C", str(REPO), "show", f"{base}:organic/cloud/kaggle/{name}"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            pytest.skip("main not available")
        (old / name).write_text(r.stdout)
    ev = {"EVAL_MODEL0": "a6", "EVAL_MODEL1": "a6", "EVAL_TOTAL_PAIRS": "2000", "EVAL_CHUNK": "10",
          "EVAL_WORKERS": "2", "EVAL_TAG": "main",
          "EVAL_EXTRA": "--open-net organic/model/open134.json --bottom-net organic/model/bottom134.json"}
    for mode, extra in (("eval_search", ev), ("build_libs", {"ENABLE_INTERNET": "true"})):
        outs = []
        for i, push in enumerate((old / "push.sh", PUSH)):
            d = tmp_path / f"{mode}{i}"
            d.mkdir()
            r, cap = push_kernel(push, d, mode, extra, args=("slug-y", "9.0", "21340", "200", "400"))
            assert r.returncode == 0, r.stderr
            outs.append(((cap / "run_kaggle.py").read_text().splitlines(), (cap / "kernel-metadata.json").read_text()))
        (old_lines, old_meta), (new_lines, new_meta) = outs
        assert old_meta == new_meta
        it = iter(new_lines)
        assert all(any(ln == nl for nl in it) for ln in old_lines)  # old is a subsequence of new: only additions
        added = len(new_lines) - len(old_lines)
        assert 0 <= added < 200   # 0 on main itself, where the baseline is the same commit
        oc, nc = consts(tmp_path / f"{mode}0" / "captured" / "run_kaggle.py"), consts(
            tmp_path / f"{mode}1" / "captured" / "run_kaggle.py")
        assert {k: v for k, v in nc.items() if k in oc} == oc
        assert nc["MODE"] == mode and nc["RUN_CMD"] == ""


# ---- pack.sh EXTRA_FILES -------------------------------------------------------------------------------------------
def test_pack_extra_files(tmp_path):
    if not shutil.which("go"):
        pytest.skip("go not installed (BUILD_INFO asks go for its version)")
    root = tmp_path / "repo"
    (root / "organic" / "cloud").mkdir(parents=True)
    shutil.copy2(PACK, root / "organic" / "cloud" / "pack.sh")
    for f in packed_modules(PACK):
        (root / "organic" / f"{f}.py").write_text("# stub\n")
    for f in ("setup.sh", "speedtest.sh", "bench_gpu_train.sh", "colab.ipynb", "README.md", "utillog.py"):
        (root / "organic" / "cloud" / f).write_text("# stub\n")
    for f in ("formats.json", "card_rows/x.npz", "sealed/mh3.tsv", "sealed/mh3-30dec.tsv", "sealed/fdn-30dec.tsv", "runs/280-searched-anchors/crown_decks.tsv", "rivals/held_out.json",
              "cloud/check_332.py", "cloud/check_compile_300.py"):            # the data and checks that pack.sh names
        (root / "organic" / f).parent.mkdir(parents=True, exist_ok=True)
        (root / "organic" / f).write_text("stub\n")
    g = root / "gorge-organic"
    (g / "organic").mkdir(parents=True)
    (g / "organic" / "x.go").write_text("package organic\n")
    (g / ".cards").mkdir()
    (g / ".cards" / "cards.lock").write_text("lock\n")
    for c in (["init", "-q"], ["add", "organic"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(g), *c], check=True, capture_output=True)
    (root / "draft-zero" / "assets" / "sample" / "decks").mkdir(parents=True)
    (root / "draft-zero" / "data" / "gorge" / "decks").mkdir(parents=True)
    (root / "draft-zero" / "data" / "gorge" / "pool.tsv").write_text("deck_id\tsplit\nd1\ttrain\nd2\teval\n")
    for d in ("d1", "d2"):
        (root / "draft-zero" / "data" / "gorge" / "decks" / f"{d}.json").write_text("{}")
    (root / "organic" / "runs" / "J").mkdir(parents=True)
    (root / "organic" / "runs" / "J" / "final.pt").write_text("ckpt")
    (root / "organic" / "runs" / "J" / "final.orgw").write_text("orgw")
    (root / "organic" / "run_173.sh").write_text("#!/bin/bash\n")
    py = tmp_path / "py"
    py.write_text('#!/bin/bash\n# stub python: export_go writes its output; -c prints a version\n'
                  'if [ "$1" = "-c" ]; then echo 0.0; else echo orgw > "$3"; fi\n')
    py.chmod(0o755)
    out = tmp_path / "box.tar.gz"
    env = dict(os.environ, PY=str(py), CKPT=str(root / "organic/runs/J/final.pt"), NAME="a6", INCLUDE_EVAL="1",
               ORGANIC_LIB="/nonexistent.dylib",
               EXTRA_FILES="organic/run_173.sh organic/runs/J/final.pt organic/runs/J/final.orgw")
    r = subprocess.run(["bash", str(root / "organic/cloud/pack.sh"), str(out)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    names = subprocess.run(["tar", "-tzf", str(out)], capture_output=True, text=True).stdout.split()
    for f in ("organic/run_173.sh", "organic/runs/J/final.pt", "organic/runs/J/final.orgw", "organic/model/a6.pt"):
        assert f"mtg-rl/{f}" in names
    info = subprocess.run(["tar", "-xzOf", str(out), "mtg-rl/BUILD_INFO"], capture_output=True, text=True).stdout
    assert "extra_files=organic/run_173.sh" in info
    env["EXTRA_FILES"] = "../escape"
    assert subprocess.run(["bash", str(root / "organic/cloud/pack.sh"), str(out)], env=env,
                          capture_output=True).returncode != 0
    env["EXTRA_FILES"] = "organic/missing.sh"
    assert subprocess.run(["bash", str(root / "organic/cloud/pack.sh"), str(out)], env=env,
                          capture_output=True).returncode != 0


# ---- KaggleAdapter -------------------------------------------------------------------------------------------------
def test_adapter_pushes_and_collects_command_job(tmp_path, monkeypatch):
    fk = tmp_path / "fakek"
    fk.mkdir()
    monkeypatch.setenv("FAKE_KAGGLE_DIR", str(fk))
    stub = tmp_path / "push_env.sh"  # records the env push.sh would patch in, then behaves as fake_push.sh
    stub.write_text(f'#!/usr/bin/env bash\n[ "$1" = kernel ] && echo "$RUN_CMD|$RUN_OUT|$RUN_ENV|$DS_SLUG" >> "{fk}/env.log"\n'
                    f'exec bash "{STUBS / "fake_push.sh"}" "$@"\n')
    clock = [1_800_000_000.0]
    a = kg.KaggleAdapter(root=tmp_path, push_script=str(stub), clock=lambda: clock[0], status_poll_s=0.0)
    spec = json.loads(JOBS.read_text())["attach"]["173-G"]["set"] if JOBS.exists() else None
    if spec is None:
        pytest.skip("jobs_17x.json not present")
    job = {"id": "173-G", "attempt_id": "a1", "resource": "kaggle-cpu", "status": "running", **spec}
    job["kaggle"] = dict(job["kaggle"], out_dir=str(tmp_path / "out"))
    res = a.start(job, None, shards=(0,))
    assert res.ok
    job.update(res.runtime)

    def step():
        for _ in range(2):
            r = a.poll(job)
            job.update(r.runtime)
            assert a.wait_idle()
        return r

    step()
    pl = (fk / "pushes.log").read_text().splitlines()
    assert pl == ["mtg-rl-173-g kernel command mtg-rl-173-g 8.0 21730 0 0"]
    assert (fk / "env.log").read_text().strip() == (
        "bash organic/run_173.sh G|organic/runs/173-gumbel-search-selfplay/G|HOURS=7.25 CPU_HOURS=28|mtg-rl-box-17x")
    (fk / "mtg-rl-173-g.status").write_text("running\n")
    clock[0] += 300
    step()
    (fk / "mtg-rl-173-g.status").write_text("complete\n")
    clock[0] += 300
    r = step()
    r = step()
    assert r.state == "exited"
    assert a.collect(job).rc == 0
    assert (tmp_path / "out" / "mtg-rl-173-g" / "result.jsonl").exists()  # downloaded under out_dir/<slug>/


def test_jobs_17x_consistent():
    if not JOBS.exists():
        pytest.skip("jobs_17x.json not present")
    d = json.loads(JOBS.read_text())
    ids = [j["id"] for j in d["add"]]
    assert ids == ["k17x-box", "k17x-libs", "k17x-libs-up"]
    box = d["add"][0]["command"][2]
    assert "GORGE_REV=40872b1ea5" in box and "BOX_LIB=organic/liborganic-173.dylib" in box
    for f in ("organic/run_173.sh", "organic/run_174.sh", "organic/run_175.sh",
              "organic/runs/098-judge-credit/kaggle/J/final.pt", "organic/runs/098-judge-credit/kaggle/J/final.orgw",
              "organic/runs/069-speed/a3.orgw", "organic/runs/074-a4/A/final.orgw", "organic/runs/080-a5/L/final.orgw"):
        assert f in box
    scripts = {s: (HERE / f"run_{s}.sh").read_text() for s in ("173", "174", "175")}
    for p in ("organic/runs/069-speed/a3.orgw", "organic/runs/074-a4/A/final.orgw", "organic/runs/080-a5/L/final.orgw"):
        assert p in scripts["175"]  # the league pool the box must carry
    assert set(d["attach"]) == {"173-G", "173-P", "174-H"} | {f"175-e{e}-m{m}" for e in ("0.01", "0.05", "0.1", "0.2")
                                                             for m in "01"}
    for jid, a in d["attach"].items():
        k = a["set"]["kaggle"]
        assert k["mode"] == "command" and k["shards"] == 1 and k["hours"] <= 11
        assert a["set"]["wall_cap_h"] > k["hours"] and a["depends_on_add"] == ["k17x-libs-up"]
        assert a["set"]["env"] == {"DS_SLUG": "mtg-rl-box-17x"}
        e = k["extra_env"]
        assert e["RUN_CMD"].startswith("bash organic/run_17") and e["RUN_OUT"].startswith("organic/runs/17")
        hours = float(e["RUN_ENV"].split()[0].split("=")[1])
        assert hours <= k["hours"] - 0.5  # trainer stops well before the kernel's own stop (hours - 10 min)
        assert not set('"\\|&') & set("".join(e.values()))

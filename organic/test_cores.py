"""Tests for organic/cores.py (the per-job CPU budget). Run: python3 -m pytest -q organic/test_cores.py

The end-to-end test builds a tiny Go c-shared library and checks that the budget reaches Go's GOMAXPROCS, which an
in-process os.environ change cannot do (Go reads the environment the process started with)."""
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cores  # noqa: E402

HERE = Path(__file__).resolve().parent


@pytest.fixture(autouse=True)
def _own_environment():
    """cores.setup writes thread settings into os.environ for its children; they must not reach the next test's."""
    with mock.patch.dict(os.environ):
        yield


def test_budget_from_cores_env():
    assert cores.budget({"CORES": "3"}) == (3, "CORES")
    assert cores.budget({"CORES": "2.6"})[0] == 2
    assert cores.budget({"CORES": "0"})[0] == 1
    n, src = cores.budget({"CORES": "lots"})
    assert src in ("machine", "cgroup") and n >= 1


def test_plan_env_keeps_explicit_settings():
    want = cores.plan_env({"GOMAXPROCS": "5", "OMP_NUM_THREADS": "4"}, 3)
    assert "GOMAXPROCS" not in want and "OMP_NUM_THREADS" not in want
    assert want["OPENBLAS_NUM_THREADS"] == "1" and want["MKL_NUM_THREADS"] == "1"
    assert cores.plan_env({}, 3)["GOMAXPROCS"] == "3"


def test_share_cli():
    out = subprocess.run([sys.executable, str(HERE / "cores.py"), "--share", "4"], env=dict(os.environ, CORES="10"),
                         capture_output=True, text=True, check=True).stdout
    assert out.strip() == "2"


@pytest.fixture(scope="module")
def probe_lib(tmp_path_factory):
    if not shutil.which("go"):
        pytest.skip("no go toolchain")
    d = tmp_path_factory.mktemp("gmp")
    (d / "go.mod").write_text("module gmp\ngo 1.25\n")
    (d / "main.go").write_text(textwrap.dedent("""\
        package main
        import "C"
        import "runtime"
        //export procs
        func procs() C.int { return C.int(runtime.GOMAXPROCS(0)) }
        func main() {}
        """))
    ext = "dylib" if sys.platform == "darwin" else "so"
    lib = d / f"libgmp.{ext}"
    subprocess.run(["go", "build", "-buildmode=c-shared", "-o", str(lib), "."], cwd=d, check=True,
                   env=dict(os.environ, GOFLAGS="-mod=mod"))
    return lib


def _run(tmp_path, lib, env):
    script = tmp_path / "probe.py"
    script.write_text(textwrap.dedent(f"""\
        import ctypes, os, sys
        sys.path.insert(0, {str(HERE)!r})
        import cores
        st = cores.setup()
        import torch
        t = cores.threads(None, old=5)
        print("go", ctypes.CDLL({str(lib)!r}).procs(), "torch", torch.get_num_threads(), "budget", st["cores"],
              "gothreads", cores.go_threads(None, old=1), "blas", os.environ.get("OPENBLAS_NUM_THREADS"))
        """))
    clean = {k: v for k, v in os.environ.items() if k not in ("GOMAXPROCS", "CORES", "CORES_REEXEC")}
    r = subprocess.run([sys.executable, str(script)], env=dict(clean, **env), capture_output=True, text=True,
                       check=True)
    return r.stdout.split(), r.stderr


def test_budget_reaches_go_and_torch(tmp_path, probe_lib):
    pytest.importorskip("torch")
    out, err = _run(tmp_path, probe_lib, {"CORES": "3"})
    assert out == ["go", "3", "torch", "3", "budget", "3", "gothreads", "3", "blas", "1"], (out, err)
    assert "[cores] budget=3 (CORES)" in err and "GOMAXPROCS=3" in err


def test_explicit_gomaxprocs_wins(tmp_path, probe_lib):
    pytest.importorskip("torch")
    out, err = _run(tmp_path, probe_lib, {"CORES": "3", "GOMAXPROCS": "2"})
    assert out[:2] == ["go", "2"] and out[3] == "3", (out, err)


def test_in_process_environ_does_not_reach_go(tmp_path, probe_lib):
    """Why cores.setup re-executes: setting GOMAXPROCS inside Python is too late for Go."""
    script = tmp_path / "late.py"
    script.write_text(f"import os, ctypes\nos.environ['GOMAXPROCS'] = '1'\n"
                      f"print(ctypes.CDLL({str(probe_lib)!r}).procs())\n")
    clean = {k: v for k, v in os.environ.items() if k != "GOMAXPROCS"}
    out = subprocess.run([sys.executable, str(script)], env=clean, capture_output=True, text=True, check=True).stdout
    if (os.cpu_count() or 1) > 1:
        assert out.strip() != "1"


def test_without_cores_nothing_changes(tmp_path, probe_lib):
    """No CORES: Go keeps its own default, flags keep their pre-2026-12-14 defaults, no BLAS pinning, no re-exec."""
    pytest.importorskip("torch")
    out, err = _run(tmp_path, probe_lib, {})
    assert out[1] == str(os.cpu_count()), (out, err)  # Go's default on this (uncontained) machine
    assert out[3] == "5" and out[7] == "1" and out[9] == "None", (out, err)
    assert "(Go default)" in err


def test_pick_semantics(monkeypatch):
    monkeypatch.delenv("CORES", raising=False)
    assert not cores.active()
    assert cores.pick(None, 4) == 4 and cores.pick(2, 4) == 2 and cores.go_threads(None, old=1) == 1
    monkeypatch.setenv("CORES", "6")
    assert cores.active()
    cores._state.clear()
    assert cores.pick(None, 4) == 6 and cores.pick(2, 4) == 2 and cores.go_threads(None, old=1) == 6
    cores._state.clear()

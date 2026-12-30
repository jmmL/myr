import datetime
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "software"))
import check as c  # noqa: E402
import versions as v  # noqa: E402

LOCK = """- conda: https://conda.anaconda.org/conda-forge/linux-64/gcc_linux-64-16.2.0-h0ab548f_4.conda
  sha256: aa
- pypi: https://files.pythonhosted.org/packages/a/torch-2.16.0-cp315-linux.whl
  name: torch
  version: 2.16.0
- pypi: https://files.pythonhosted.org/packages/a/networkx-3.7-py3-none-any.whl
  name: networkx
  version: '3.7'
"""
LIST = """[dependencies]
python = "*"
[target.linux-64.dependencies]
gcc_linux-64 = "*"
sysroot = "2.28.*"
[feature.torch.pypi-dependencies]
torch = { version = "*" }
"""


def test_reads_the_list_and_the_lock():
    assert c.declared(LIST) == {"python": ("conda", None), "gcc_linux-64": ("conda", None), "sysroot": ("conda", "2.28.*"), "torch": ("pypi", None)}
    assert c.locked(LOCK) == {"gcc_linux-64": {"16.2.0"}, "torch": {"2.16.0"}, "networkx": {"3.7"}}
    assert c.requirements(LOCK).splitlines()[1:] == ["networkx==3.7", "torch==2.16.0"]
    assert c.torch_pin('A = 1\nVERSION = "2.15.0"\n', "2.16.0") == 'A = 1\nVERSION = "2.16.0"\n'


def test_a_file_that_names_its_own_version_is_found():
    files = [("organic/a.sh", "pip install torch\n"), ("organic/b.py", "x = 1\nGO = 'go1.27.4'\n"), ("organic/run_1.sh", "pip install x"),
             ("organic/c.py", "pip = 3  # torch 2.16 is fine in words\n"), ("organic/d.sh", "apt-get update && apt-get install -y libopenblas-dev")]
    assert [(p, n) for p, n, _ in c.own_versions(files, ["organic/run_[0-9]*.sh"])] == [("organic/a.sh", 1), ("organic/b.py", 2), ("organic/d.sh", 1)]


def repo(tmp_path, look_again="2027-01-05"):
    for d in ("organic", "tools/software"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "pixi.toml").write_text('[dependencies]\ngcc_linux-64 = "16.*"\n[pypi-dependencies]\ntorch = "*"\n')
    (tmp_path / "pixi.lock").write_text(LOCK)
    (tmp_path / "organic/torch216.py").write_text('VERSION = "2.16.0"\n')
    (tmp_path / "requirements-lock.txt").write_text(c.requirements(LOCK))
    (tmp_path / "tools/software/exceptions.json").write_text(json.dumps({"limits": {"gcc_linux-64": {"why": "x", "look_again": look_again}}, "files": []}))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_limits_need_a_reason_that_has_not_run_out(tmp_path):
    root, day = repo(tmp_path), datetime.date
    assert c.problems(root) == [] == c.notes(root, day(2027, 1, 5))
    assert "looked at again" in c.notes(root, day(2027, 1, 6))[0]     # said, but nobody's push is stopped for it
    (root / "tools/software/exceptions.json").write_text('{"limits": {}, "files": []}')
    assert "gives no reason" in c.problems(root)[0]


def test_generated_files_must_match_the_lock(tmp_path):
    root = repo(tmp_path)
    (root / "organic/torch216.py").write_text('VERSION = "2.15.0"\n')
    assert "organic/torch216.py doesn't match" in c.problems(root)[0]


def test_versions_are_read_from_a_library(tmp_path):
    lib = tmp_path / "x.so"
    lib.write_bytes(b"go1.20.1\0junk\xff Go buildinf:\x08\x02\0go1.27.5\0GCC: (conda-forge gcc 16.2.0-10) 16.2.0\0")
    (tmp_path / "libopenblas.so.0").write_bytes(b"OpenBLAS 0.3.34 ")
    assert v.record([lib])["libraries"][1]["openblas"] == "0.3.34"
    got = v.library(lib)
    assert got["go"] == "go1.27.5" and got["c"] == ["GCC: (conda-forge gcc 16.2.0-10) 16.2.0"]
    assert v.record([tmp_path / "none.so"])["libraries"][0]["error"]

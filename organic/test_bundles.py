"""Cloud bundles carry every local module their Python needs (2026-12-15 regression: 35c5344ee7 made env.py and
model.py import heavy_guard, pack.sh didn't pack it, and every Kaggle job died with ModuleNotFoundError).

For each bundle builder (organic/cloud/pack.sh for Kaggle and Modal) this reads the organic
Python files its `cp` lines copy, then:
  1. static closure: every import in those files that names a module or package in organic/ is itself in the bundle,
     unless it sits under `try: ... except ImportError` (an optional import);
  2. pack.sh only: packs those files into a tar.gz the way pack.sh does, extracts it into a clean temp dir and imports
     env.py and model.py there in a fresh isolated interpreter (python -I) whose only local path is the bundle;
  3. the same import with heavy_guard.py left out and sys.platform set to linux, so the guard stays optional off the
     Mac.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ORGANIC = Path(__file__).resolve().parent
CLOUD = ORGANIC / "cloud"
PACKERS = ["pack.sh"]


def packed_modules(script: Path) -> set[str]:
    """Organic .py module names a packer's `cp` lines copy into organic/ (brace lists and single paths)."""
    names: set[str] = set()
    for line in script.read_text().splitlines():
        if not line.lstrip().startswith("cp "):
            continue
        for group in re.findall(r"organic/\{([^}]*)\}\.py", line):
            names.update(n.strip() for n in group.split(","))
        names.update(re.findall(r"organic/(\w+)\.py", line))
    return names


def _optional(node: ast.AST, parents: dict) -> bool:
    """True if node sits in the body of a try whose handlers catch ImportError/ModuleNotFoundError (or everything)."""
    child, cur = node, parents.get(node)
    while cur is not None:
        if isinstance(cur, ast.Try) and child in cur.body:
            for h in cur.handlers:
                t = h.type
                caught = [] if t is None else (list(t.elts) if isinstance(t, ast.Tuple) else [t])
                if t is None or any(isinstance(c, ast.Name) and c.id in ("ImportError", "ModuleNotFoundError",
                                                                          "Exception") for c in caught):
                    return True
        child, cur = cur, parents.get(cur)
    return False


def local_imports(path: Path) -> set[str]:
    """Top-level names of organic/ modules or packages that `path` imports unconditionally."""
    tree = ast.parse(path.read_text())
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods = [node.module]
        else:
            continue
        if _optional(node, parents):
            continue
        for m in mods:
            top = m.split(".")[0]
            if (ORGANIC / f"{top}.py").exists() or (ORGANIC / top / "__init__.py").exists():
                out.add(top)
    return out


@pytest.mark.parametrize("packer", PACKERS)
def test_packer_closure(packer):
    script = CLOUD / packer
    packed = packed_modules(script)
    assert {"env", "model"} & packed, f"{packer}: found no organic modules in its cp lines (parser out of date?)"
    for name in sorted(packed):
        assert (ORGANIC / f"{name}.py").exists(), f"{packer} packs organic/{name}.py, which does not exist"
    missing = {}
    for name in sorted(packed):
        need = local_imports(ORGANIC / f"{name}.py") - packed
        if need:
            missing[f"{name}.py"] = sorted(need)
    assert not missing, f"{packer} packs files whose local imports it leaves out: {missing}"


def test_env_and_model_import_from_pack_bundle(tmp_path):
    names = packed_modules(CLOUD / "pack.sh")
    _import_check(tmp_path, names, platform=None)


def test_heavy_guard_optional_off_mac(tmp_path):
    names = packed_modules(CLOUD / "pack.sh") - {"heavy_guard"}
    _import_check(tmp_path, names, platform="linux")


def _import_check(tmp_path: Path, names: set[str], platform: str | None) -> None:
    pytest.importorskip("numpy")
    pytest.importorskip("torch")
    tgz = tmp_path / "box.tar.gz"
    with tarfile.open(tgz, "w:gz") as tf:  # the way pack.sh lays it out: mtg-rl/organic/<name>.py
        for n in sorted(names):
            tf.add(ORGANIC / f"{n}.py", arcname=f"mtg-rl/organic/{n}.py")
    box = tmp_path / "box"
    box.mkdir()
    with tarfile.open(tgz) as tf:
        tf.extractall(box, filter="data")
    bdir = box / "mtg-rl" / "organic"
    prelude = f"import sys; sys.platform = {platform!r}; " if platform else ""
    code = (prelude + f"import sys; sys.path.insert(0, {str(bdir)!r}); import env, model; "
            f"assert env.__file__.startswith({str(bdir)!r}), env.__file__; "
            f"assert model.__file__.startswith({str(bdir)!r}), model.__file__; print('ok')")
    envv = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "CORES", "QUEUE_JOB_ID")}
    envv["PYTHONDONTWRITEBYTECODE"] = "1"
    # -I: no cwd, PYTHONPATH or user site on sys.path, so only the bundle supplies local modules
    r = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp_path, env=envv, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, f"import failed in a clean bundle:\n{r.stderr[-3000:]}"

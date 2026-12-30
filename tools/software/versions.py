#!/usr/bin/env python3
"""The versions a run really used, for its record. Standard library only; run it with the Python that runs the job.

    python tools/software/versions.py [--lib ENGINE_LIBRARY]... [--out software.json]

Reads what is installed, not what the lock file says, and the compilers from inside the built engine libraries.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
from importlib import metadata
from pathlib import Path

PACKAGES = ("torch", "numpy", "duckdb", "pyyaml", "coremltools", "mlx")


def package(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def library(path):
    """Which compilers built it, and a hash. A stripped Go library still holds both strings."""
    raw = Path(path).read_bytes()
    go = re.search(rb"\bgo1\.\d+(?:\.\d+)?(?:rc\d+)?\b", raw[max(0, raw.find(b"\xff Go buildinf:")):])
    c = sorted({m.decode(errors="replace") for m in re.findall(rb"(?:GCC: \([^)\0]{1,80}\) [\d.]+|(?:Apple )?clang version [^\0\n]{1,60})", raw)})
    blas = re.search(rb"OpenBLAS (\d+\.\d+\.\d+)", raw)
    return {"file": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "go": go and go[0].decode(), "c": c,
            **({"openblas": blas[1].decode()} if blas else {})}


def record(libs=()):
    lock = Path(__file__).resolve().parents[2] / "pixi.lock"
    out = {"python": platform.python_version(), "executable": sys.executable, "system": platform.platform(), "machine": platform.machine(),
           "environment": os.environ.get("PIXI_ENVIRONMENT_NAME"),
           "pixi_lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest() if lock.exists() else None,
           "packages": {n: v for n in PACKAGES if (v := package(n))}, "libraries": []}
    libs = [Path(p) for p in libs]
    beside = {f.resolve() for p in libs for f in p.parent.glob("libopenblas.so*")}     # our Linux engines carry it as a file of its own
    for p in [*libs, *sorted(beside - {p.resolve() for p in libs})]:
        try:
            out["libraries"].append(library(p))
        except OSError as e:
            out["libraries"].append({"file": str(p), "error": str(e)})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lib", action="append", default=[])
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    text = json.dumps(record(a.lib), indent=1)
    if a.out:
        a.out.write_text(text + "\n")
    else:
        print(text)

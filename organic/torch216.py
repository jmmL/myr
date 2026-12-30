"""PyTorch 2.16 for training on Colab and Kaggle (since 26 Dec 2026). train_a4.py calls use() before it imports torch.

2.16 is installed into its own folder and put first on the path, so the image's own torch is left as it is. If the install
fails, or 2.16 can't compute on every GPU, training goes on with the image's torch and the log says why. TORCH216=0 turns
it off. It does nothing anywhere else (the Mac's version is what draft-zero/.venv holds).
"""
from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

VERSION = "2.16.0"
TARGET = Path("/tmp/torch216")
PIP_S, CHECK_S = 360, 90     # together under the 600 s a supervisor waits for an update (watch_206.STALL_S)
CHECK = f"""
import torch
assert torch.__version__.startswith("{VERSION}"), torch.__version__
assert torch.cuda.device_count() > 0, "no GPU"
for i in range(torch.cuda.device_count()):
    x = torch.randn(64, 64, device=f"cuda:{{i}}", requires_grad=True)
    (x @ x).sum().backward()
    torch.cuda.synchronize(i)
"""


def say(msg: str) -> None:
    print(f"[torch216] {msg}", file=sys.stderr, flush=True)


def wanted() -> bool:
    cloud = os.path.isdir("/content") or os.path.isdir("/kaggle")
    return cloud and os.environ.get("TORCH216", "1") != "0" and shutil.which("nvidia-smi") is not None


def ran(cmd: list[str], seconds: int, env: dict | None = None) -> str:
    """"" if cmd worked, else the end of what it said."""
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=seconds)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)[-300:]
    return "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-300:] or f"exit {r.returncode}"


def install(target: Path) -> str:
    """"" once target holds a 2.16 that computes on the GPU, else why not. A failure is remembered for this machine."""
    good, bad = target / "GOOD", target / "BAD"
    target.mkdir(parents=True, exist_ok=True)
    with open(f"{target}.lock", "w") as lock:       # two arms on two GPUs start at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        if good.exists():
            return ""
        if bad.exists():
            return bad.read_text()
        bad.write_text("the install was cut off")     # a supervisor may kill us here: don't start over and be killed again
        why = ran([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "--target", str(target), f"torch=={VERSION}"], PIP_S)
        if not why:
            path = os.pathsep.join(p for p in (str(target), os.environ.get("PYTHONPATH", "")) if p)
            why = ran([sys.executable, "-c", CHECK], CHECK_S, dict(os.environ, PYTHONPATH=path))
        if why:
            bad.write_text(why)
        else:
            good.write_text("")
            bad.unlink()
        return why


def use(target: Path = TARGET) -> bool:
    """Puts 2.16 first for this process and the ones it starts. True if it did."""
    if not wanted():
        return False
    if "torch" in sys.modules:      # a parent put 2.16 on the path and the caller imported it, or it's too late
        if sys.modules["torch"].__version__.startswith(VERSION):
            return True
        say(f"NOT using {VERSION}: torch {sys.modules['torch'].__version__} was imported already")
        return False
    try:
        why = install(target)
    except OSError as e:
        why = str(e)
    if why:
        from importlib.metadata import version
        say(f"NOT using {VERSION}, staying on the image's torch {version('torch')}: {why}")
        return False
    sys.path.insert(0, str(target))
    os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (str(target), os.environ.get("PYTHONPATH", "")) if p)
    say(f"using torch {VERSION} from {target}")
    return True


def off(target: Path = TARGET) -> None:
    """Back to the image's torch for this process and the ones it starts (after a crash or a stall on 2.16)."""
    os.environ["TORCH216"] = "0"
    keep = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != str(target)]
    os.environ["PYTHONPATH"] = os.pathsep.join(keep)
    sys.path[:] = [p for p in sys.path if p != str(target)]


if __name__ == "__main__":      # for shell scripts: installs, and prints the folder to put on PYTHONPATH if it's usable
    if use():
        print(TARGET)

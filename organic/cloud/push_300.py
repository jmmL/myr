#!/usr/bin/env python3
"""Push exp 300's screen as one private Kaggle GPU kernel on the existing mtg-rl-box-206s dataset (no upload):
run_kaggle.py in command mode, with screen_300.py written into the unpacked box and the box's newer trainer files
(mtg-rl/new/organic) laid over the old ones.

  KAGGLE_USERNAME=... python organic/cloud/push_300.py [--second] [--build-only DIR]

--second: screen_300b.py (what slows learning) as kernel mtg-rl-300-why.
--third: screen_300c.py (eager against torch.compile) as kernel mtg-rl-300-compile, capped under an hour.
--fourth: check_compile_300.py (does --compile train the same on a GPU) as kernel mtg-rl-300-check, the same cap.
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SLUG, DATASET = "mtg-rl-300-screen", "mtg-rl-box-206s"


def build(d: Path, user: str, script="screen_300.py", slug=SLUG, result="result.json", hours="1.5", extra=()):
    src = (HERE / "kaggle/run_kaggle.py").read_text()
    for name, value in (("MODE", '"command"'), ("RUN_HOURS", hours),
                        ("RUN_CMD", '"cp new/organic/*.py organic/ && $PY organic/cloud/screen.py"'),
                        ("RUN_OUT", f'"organic/runs/300-learner-ops/{result}"')):
        src, n = re.subn(rf"(?m)^{name} = .*$", lambda _: f"{name} = {value}", src, count=1)
        assert n == 1, name
    screen = base64.b64encode((HERE / script).read_bytes()).decode()
    opts = base64.b64encode((HERE.parent / "learner_opts.py").read_bytes()).decode()
    add = (f"\n_setup_206 = setup\n\n\ndef setup():\n    _setup_206()\n    import base64\n"
           f"    (WORK / 'organic/cloud/screen.py').write_bytes(base64.b64decode('{screen}'))\n"
           # the box holds older trainer files; RUN_CMD lays new/organic over organic/, so this goes there
           f"    (WORK / 'new/organic/learner_opts.py').write_bytes(base64.b64decode('{opts}'))\n\n\n")
    for name in extra:   # trainer files newer than the box's
        data = base64.b64encode((HERE.parent / name).read_bytes()).decode()
        add = add.rstrip() + f"\n    (WORK / 'new/organic/{name}').write_bytes(base64.b64decode('{data}'))\n\n\n"
    src, n = re.subn(r'(?m)^if __name__ == "__main__":', lambda m: add + m.group(0), src, count=1)
    assert n == 1, "main guard"
    compile(src, "run_kaggle.py", "exec")
    (d / "run_kaggle.py").write_text(src)
    (d / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{user}/{slug}", "title": slug.replace("-", " "), "code_file": "run_kaggle.py", "language": "python",
        "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": False,
        "machine_shape": "NvidiaTeslaT4", "dataset_sources": [f"{user}/{DATASET}"], "competition_sources": [],
        "kernel_sources": []}, indent=1))


def main():
    user = os.environ["KAGGLE_USERNAME"]
    kw = dict(script="screen_300b.py", slug="mtg-rl-300-why", result="result_b.json") if "--second" in sys.argv else {}
    if "--third" in sys.argv:
        kw = dict(script="screen_300c.py", slug="mtg-rl-300-compile", result="result_c.json", hours="0.9")
    if "--fourth" in sys.argv:
        kw = dict(script="check_compile_300.py", slug="mtg-rl-300-check", result="check_compile.json", hours="0.9",
                  extra=("train_a4.py", "rollout.py", "compiled_learner.py", "verify_273.py", "verify_244.py",
                         "bench_train.py", "play_nice.py"))
    if "--build-only" in sys.argv:
        return build(Path(sys.argv[sys.argv.index("--build-only") + 1]), user, **kw)
    with tempfile.TemporaryDirectory() as t:
        build(Path(t), user, **kw)
        limit = ["--timeout", "3600"] if "--third" in sys.argv or "--fourth" in sys.argv else []   # Kaggle's own limit on the session
        subprocess.run(["kaggle", "kernels", "push", "-p", t, "--accelerator", "NvidiaTeslaT4", *limit], check=True)


if __name__ == "__main__":
    main()

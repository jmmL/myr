"""Exp 273 stage 1: decide once whether the trainer moves to 250's fastest validated learner settings.

  python organic/adopt_273.py stage1          # called by run_239.sh train1/train2 (inside the queue job)

t216_b8all = torch 2.16 (250's venv) + 8 length chunks + per-chunk backward (244) + fused Adam + non-blocking copies
+ SDPA attention. Adopted only when all hold:
  1. 244-smoke passed (organic/runs/244-trainer-memory/PASS: per-chunk backward checked on M2, memory measured);
  2. 250's learner arms (full run, else the smoke) show t216_b8all >= MIN_RATIO x production (t215_b32) steady rows/s
     with the same losses on the same batch;
  3. the torch 2.16 venv imports and sees the GPU;
  4. organic/verify_273.py stage1 on the GPU passes: production settings vs the candidate (fused Adam really on,
     SDPA, 8 chunks, per-chunk backward), same gradients, stats and weights within MPS tolerance.
Writes organic/runs/273-packed-learner/STAGE1 (adopted) or STAGE1.declined, a JSON object with the numbers and the
reason; run_239.sh reads STAGE1, only with WITH_273=1. Never fails the calling job: any error is a decline with its reason.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "organic/runs/273-packed-learner"
PASS_244 = ROOT / "organic/runs/244-trainer-memory/PASS"
R250 = ROOT / "organic/runs/250-resource-profile"
V216 = Path(os.environ.get("V216", R250 / "venv216"))
MIN_RATIO = 1.5
LOSS_TOL = 2e-3   # 250 logs losses to 4 decimals; both arms read the same batch


def arms_250() -> tuple[dict, str]:
    for sub in ("all", "smoke"):
        f = R250 / sub / "arms.jsonl"
        if f.exists():
            rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
            return {r.get("tag"): r for r in rows if not r.get("failed")}, sub
    return {}, ""


def check_250() -> tuple[bool, dict]:
    arms, src = arms_250()
    base, cand = arms.get("t215_b32"), arms.get("t216_b8all")
    info: dict = {"source": src}
    if not base or not cand:
        return False, {**info, "why": "250 has no t215_b32 / t216_b8all arm"}
    ratio = cand["steady_rows_per_s"] / max(base["steady_rows_per_s"], 1)
    info.update({"t215_b32_rows_s": base["steady_rows_per_s"], "t216_b8all_rows_s": cand["steady_rows_per_s"],
                 "ratio": round(ratio, 3), "t216_b8all_mps_peak_gb": cand.get("peak_dev_alloc_gb"),
                 "t216_b8all_footprint_gb": cand.get("peak_footprint_gb")})
    diffs = {k: abs(base["check"][k] - cand["check"][k]) for k in ("pi_loss", "v_loss", "entropy")}
    info["loss_diffs"] = diffs
    if ratio < MIN_RATIO:
        return False, {**info, "why": f"t216_b8all only {ratio:.2f}x production (< {MIN_RATIO})"}
    if max(diffs.values()) > LOSS_TOL:
        return False, {**info, "why": f"losses differ by up to {max(diffs.values()):.4f}"}
    return True, info


def run(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)
    except Exception as e:  # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}"


def stage1() -> dict:
    out: dict = {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "settings": "t216_b8all",
                 "flags": ["--len-chunks 8", "--chunk-backward", "--malloc-relief", "--fused-adam", "--nb-copies",
                           "--sdpa"], "venv": str(V216)}
    if not PASS_244.exists():
        return {**out, "adopted": False, "why": "244-smoke has not passed (no PASS file)"}
    ok, info = check_250()
    out["exp250"] = info
    if not ok:
        return {**out, "adopted": False, "why": info["why"]}
    py = V216 / "bin/python"
    rc, txt = run([str(py), "-c", "import torch, sys; print(torch.__version__, torch.backends.mps.is_available()); "
                   "sys.exit(not (torch.__version__.startswith('2.16') and torch.backends.mps.is_available()))"], 120)
    out["venv_check"] = txt.strip()[-200:]
    if rc != 0:
        return {**out, "adopted": False, "why": f"torch 2.16 venv not usable ({py}): {txt.strip()[-200:]}"}
    rc, txt = run([str(py), "organic/verify_273.py", "stage1", "--device", "mps"], 900)
    out["verify_rc"] = rc
    try:
        v = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
        out["verify"] = {k: v["stage1"].get(k) for k in ("ok", "grad_rel_err_max", "grad_worst", "weight_diff_max",
                                                         "weight_step_max", "stat_rel_err_max")}
    except (ValueError, KeyError):
        out["verify"] = {"tail": txt.strip()[-600:]}
    if rc != 0:
        return {**out, "adopted": False, "why": "verify_273 stage1 on the GPU did not pass"}
    return {**out, "adopted": True, "why": "244 passed, 250 shows the speed with equal losses, GPU parity passed"}


def main():
    if sys.argv[1:] != ["stage1"]:
        raise SystemExit(__doc__)
    try:
        res = stage1()
    except Exception as e:  # noqa: BLE001 - a decline, never a failed training job
        res = {"adopted": False, "why": f"gate error {type(e).__name__}: {e}"}
    OUT.mkdir(parents=True, exist_ok=True)
    name = "STAGE1" if res.get("adopted") else "STAGE1.declined"
    if not res.get("adopted") and "244-smoke has not passed" in res.get("why", ""):
        name = "stage1_waiting.json"   # not a decision: asked again at the next train job
    (OUT / name).write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(f"[273] stage 1: {'adopted' if res.get('adopted') else 'not adopted'}: {res.get('why')} -> {OUT / name}",
          flush=True)


if __name__ == "__main__":
    main()

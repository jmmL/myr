#!/bin/bash
# Exp 304: self-play's threads at a low CPU priority (train_a4 --play-nice 19, organic/play_nice.py), on 301's box with 303's Linux engine.
#   test    Kaggle GPU, about 20 min: 301's trainer from J2 with the setting off, on, on, off (4 updates each), 302's and
#           303's switches on in every arm -> $O/test.json. Exit 0 only if every check below passes.
# The checks were fixed on 23 Dec, before any GPU run: experiments/2026-12-23_304_play-nice.md, section 4.
set -euo pipefail
cd "$(dirname "$0")/.."
O=${O:-organic/runs/304-play-nice/test}
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_LEANROW=1 CORES=${CORES:-4}
export ORGANIC_AVX512=${ORGANIC_AVX512:-$(grep -qw avx512f /proc/cpuinfo && echo 1 || echo 0)}

case "${1:-}" in
test)
  for k in off1 on1 on2 off2; do
    case $k in on*) n=${NICE:-19} ;; *) n=0 ;; esac
    rm -rf "${O:?}/$k"
    PLAY_NICE=$n BASE=$O/$k IN=/nonexistent STEPS=large HOURS=0.3 UPDATES=${UPDATES:-4} bash organic/run_301.sh train
  done
  $PY - "$O" "${NICE:-19}" <<'PYEOF'
import json, sys
from pathlib import Path
from statistics import mean
o, nice = Path(sys.argv[1]), int(sys.argv[2])
arms = ("off1", "on1", "on2", "off2")
t = {k: [json.loads(x) for x in open(o / k / "K/log.jsonl") if x.startswith('{"update"')] for k in arms}
# from the end of the first update to the end of the last
sec = {k: 3600 * (v[-1]["wall_h"] - v[0]["wall_h"]) / (len(v) - 1) for k, v in t.items()}
part = lambda f: {k: round(mean(f(r) for r in v[1:]), 4) for k, v in t.items()}
out = {"seconds an update": {k: round(s, 1) for k, s in sec.items()},
       **{k: part(lambda r: r[k]) for k in ("train_s", "wait_s", "rows", "games", "kl", "entropy", "v_loss")},
       **{k: part(lambda r: r["sched"].get(k, -1)) for k in ("learner_cpu_s", "learner_queue_s", "play_cpu_s")},
       "priorities": {k: [r["sched"].get("play_nice") for r in v] for k, v in t.items()}, "engine": t["on1"][0].get("build")}
ratio = lambda d: (d["on1"] + d["on2"]) / (d["off1"] + d["off2"])
out["learning, off / on"], out["whole update, off / on"] = round(1 / ratio(out["train_s"]), 3), round(1 / ratio(sec), 3)
near = lambda k: abs(ratio(out[k]) - 1) < .05
out["checks"] = {"self-play's threads were lowered, and only when asked": all(p == ([nice] if k[:2] == "on" else None) for k, v in out["priorities"].items() for p in v),
                 "rows an update within 5%": near("rows"), "entropy within 5%": near("entropy"),
                 "learning at least 1.10x": out["learning, off / on"] >= 1.10, "whole update at least 1.03x": out["whole update, off / on"] >= 1.03}
out["pass"] = all(out["checks"].values())
(o / "test.json").write_text(json.dumps(out, indent=1)); print("[304] test:", json.dumps(out), flush=True)
sys.exit(0 if out["pass"] else 1)
PYEOF
  ;;
kaggle)  # 303's bench first: which CPU this machine has, and whether 303 gives the same rows and is faster here
  grep -m1 'model name' /proc/cpuinfo; grep -om1 avx512f /proc/cpuinfo || echo "no avx512f"
  SWITCH=ORGANIC_AVX512 O=$(dirname "$O")/bench303 timeout -k 20 480 bash organic/run_302.sh bench && b=0 || b=$?
  echo "[304] 303's bench: exit $b"; [ $b = 0 ] || export ORGANIC_AVX512=0
  exec bash organic/run_304.sh test ;;
*) echo "usage: run_304.sh test|kaggle" >&2; exit 2 ;;
esac

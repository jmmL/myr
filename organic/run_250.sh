#!/bin/bash
# Exp 250: where our compute goes, mode by mode (experiments/2026-12-20_250_resource-profile.md). Measurement only:
# each phase runs our own scripts as production runs them, watched by organic/profile_250.py (whole-Mac CPU, GPU busy
# %, per-process CPU and footprint every second; macOS `sample` stack snapshots of the busiest process).
#   smoke   ~10 min: every phase at toy size (samplers, snapshots, the torch 2.16 install, one arm of each kind)
#   all     ~50 min: full size, on a quiet Mac (exclusive, timing-sensitive; no Claude device VM: needs_no_vm)
#   report  [smoke|all]: summary.json + summary.md
# Phases (all):
#   live     239's trainer exactly (lib 228b, FDN+MH3, 2,000 games/update, 32 length chunks, CORES 3, MPS cap 2.5 GB),
#            4 updates from 234's M2, eval every 2: snapshots while self-play runs alone and in update 3's learner step
#   floor    self-play alone on every core (bench_train collect, 2,000 MH3 games): the collection floor; its batch
#            feeds the learner arms
#   learner  one update (1 pass) of that batch per arm, torch 2.15: length chunks 32/16/8/4, per-chunk backward,
#            fused Adam, non-blocking copies, PyTorch attention (SDPA), bf16, all fixes together, a repeat, a host-op
#            table; then torch 2.16 (own venv under the run folder) for the attention (default and forced Metal
#            backend) and bf16 arms. MPS cap 8 GB so
#            the arms show their real GPU memory (one arm at the production cap 2.5 GB)
#   search   a8 vs a8 on the crown library (as bench_142_a8: cap 64, 202's look, 200's rules), 8 training-deck pairs
#   raw      a raw match as trainers' evals run it (raw_match.sh: one process per core), M2 vs A-x-fbm on MH3, 1,000 pairs
# Run by the queue only. No set -e: one failed arm must not stop the rest; every step's exit code is logged.
set -uo pipefail
cd "$(dirname "$0")/.."
MODE=${1:?usage: run_250.sh smoke|all|report [smoke|all]}
PY=${PY:-draft-zero/.venv/bin/python}
BASE=organic/runs/250-resource-profile
if [ "$MODE" = report ]; then exec $PY organic/profile_250.py report "$BASE/${2:-all}"; fi
N=${CORES:-10}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
M2=organic/runs/234-mh3-adaptation/M2/final.pt
A=organic/runs/228-mh3-pool/A-x-fbm/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
LIB=organic/liborganic-228b.dylib; [ -f $LIB ] || LIB=organic/liborganic-228.dylib
CROWN_LIB=organic/liborganic-214.dylib
OR=organic/runs/200-mulligan/open_fit/open_rule.json
BR=organic/runs/200-mulligan/bottom_fit/bottom_rule.json
V216=$BASE/venv216
OUT=$BASE/$MODE
[ -d "$OUT" ] && mv "$OUT" "$OUT.old.$(date +%s)"
mkdir -p "$OUT"
if [ "$MODE" = smoke ]; then
  LIVE_GAMES=200 LIVE_UPDATES=1 EVERY=1 EVAL_PAIRS=10 BATCH_GAMES=200 SEARCH_PAIRS=1 RAW_PAIRS=20 SNAP=4 ARM_SNAP_AT=20
  ARMS15="b32 b8all"; ARMS16="b8all"
else
  LIVE_GAMES=2000 LIVE_UPDATES=4 EVERY=2 EVAL_PAIRS=300 BATCH_GAMES=2000 SEARCH_PAIRS=8 RAW_PAIRS=1000 SNAP=12 ARM_SNAP_AT=30
  ARMS15="b32 b16 b8 b4 b32p b8p b8f b8n b8s b8bf b8all b4all b32all b8all_cap b32r b32ops"
  ARMS16="b32 b8 b8s b8se b8bf b8all b8allbf"
fi
step() { local name=$1; shift; echo "[250] $(date -u +%H:%M:%S) $name" >&2; "$@"; local rc=$?
  echo "{\"step\": \"$name\", \"rc\": $rc, \"t\": $(date +%s)}" >> "$OUT/steps.jsonl"; echo "[250] $name rc=$rc" >&2; }

{ sw_vers 2>/dev/null; sysctl -n machdep.cpu.brand_string hw.memsize 2>/dev/null; $PY -c "import torch, numpy; print('torch', torch.__version__, 'numpy', numpy.__version__)"
  for f in $LIB $CROWN_LIB; do echo "$f $(shasum -a 256 $f 2>/dev/null | cut -c1-16)"; done; git log --oneline -1; } > "$OUT/env.txt" 2>&1
pmset -g therm > "$OUT/therm_start.txt" 2>&1
$PY organic/profile_250.py sysmon --out "$OUT/sysmon.jsonl" &
SM=$!
trap 'kill $SM 2>/dev/null; pmset -g therm > "$OUT/therm_end.txt" 2>&1' EXIT
sleep 3

# ---- live: 239's trainer, unchanged ----------------------------------------------------------------------------------
R=$OUT/live/run; mkdir -p "$R"
step live env CORES=3 QUEUE_JOB_MEM_GB=2.5 ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 \
  $PY organic/profile_250.py live --out "$OUT/live" --run "$R" --snap-secs $SNAP -- \
  $PY organic/train_a4.py --run "$R" --init $M2 --init-go "${M2%.pt}.orgw" --deck-pool $MH3 --deck-pool2 $FDN --share2 0.5 \
  --games $LIVE_GAMES --slots 128 --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --len-chunks 32 --eval-every $EVERY \
  --ckpt-tail 1 --eval-pairs $EVAL_PAIRS --eval-seed 23904 --plateau 100000 --updates $LIVE_UPDATES --hours 0.6 \
  --cpu-hours 5 --collectors 1 --lr 7.5e-5 --seed 25000
rm -rf "$R/ckpt" "$R/go"   # checkpoints of a 4-update profile are not kept

# ---- floor: self-play alone on every core; its batch feeds the learner arms --------------------------------------------
B=$OUT/batch.npz
step floor env CORES=$N ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 \
  $PY organic/profile_250.py run --out "$OUT/floor" --snap-cpu 4 --snap-at 8 --snap-secs $((SNAP / 2 + 2)) -- \
  $PY organic/bench_train.py collect "$B" --ckpt $M2 --go "${M2%.pt}.orgw" --deck-pool $MH3 --games $BATCH_GAMES \
  --slots 128 --go-threads $N

# ---- learner arms ------------------------------------------------------------------------------------------------------
arm() {  # tag python
  local tag=$1 py=$2 cap=8 x=()
  case $tag in
    b32|b32r) x=(--len-chunks 32) ;;  b16) x=(--len-chunks 16) ;;  b8) x=(--len-chunks 8) ;;  b4) x=(--len-chunks 4) ;;
    b32p) x=(--len-chunks 32 --chunk-backward) ;;  b8p) x=(--len-chunks 8 --chunk-backward) ;;
    b8f) x=(--len-chunks 8 --fused-adam) ;;  b8n) x=(--len-chunks 8 --nb-copies) ;;  b8s) x=(--len-chunks 8 --sdpa) ;;
    b8bf) x=(--len-chunks 8 --amp bf16) ;;  b8se) x=(--len-chunks 8 --sdpa --sdpa-backend EFFICIENT_ATTENTION) ;;
    b8all) x=(--len-chunks 8 --chunk-backward --fused-adam --nb-copies --sdpa) ;;
    b8allbf) x=(--len-chunks 8 --chunk-backward --fused-adam --nb-copies --sdpa --amp bf16) ;;
    b4all) x=(--len-chunks 4 --chunk-backward --fused-adam --nb-copies --sdpa) ;;
    b32all) x=(--len-chunks 32 --chunk-backward --fused-adam --nb-copies --sdpa) ;;
    b8all_cap) cap=2.5; x=(--len-chunks 8 --chunk-backward --fused-adam --nb-copies --sdpa) ;;
    b32ops) x=(--len-chunks 32 --profile-ops "$OUT/learner/ops_t$3.txt" --profile-steps 8) ;;
    *) echo "unknown arm $tag" >&2; return 2 ;;
  esac
  local d=$OUT/learner/t$3_$tag
  QUEUE_JOB_MEM_GB=$cap CORES=$N ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 \
    $PY organic/profile_250.py run --out "$d" --snap-at $ARM_SNAP_AT --snap-secs 8 -- \
    $py organic/bench_train.py time "$B" --device mps --ckpt $M2 --deck-pool $MH3 --epochs 1 --breakdown 0 \
    --mem-trace 25 --tag "t$3_$tag" "${x[@]}"
  local rc=$?
  grep '^{"device"' "$d/stdout.log" | tail -1 | grep . >> "$OUT/arms.jsonl" || \
    echo "{\"tag\": \"t$3_$tag\", \"failed\": true, \"rc\": $rc, \"err\": $(tail -3 "$d/stdout.log" | $PY -c 'import json,sys; print(json.dumps(sys.stdin.read()[-300:]))')}" >> "$OUT/arms.jsonl"
  return $rc
}
if [ -f "$B" ]; then
  for t in $ARMS15; do step "learner-215-$t" arm $t $PY 215; done
  # torch 2.16 in its own venv (the production venv stays on 2.15)
  if ! $V216/bin/python -c "import torch, sys; sys.exit(not torch.__version__.startswith('2.16'))" 2>/dev/null; then
    NPV=$($PY -c "import numpy; print(numpy.__version__)")
    rm -rf $V216
    { $PY -m venv $V216 && $V216/bin/python -m pip install -q "torch==2.16.0" "numpy==$NPV"; } > "$OUT/venv216.log" 2>&1 || \
      { command -v uv >/dev/null && uv venv -q --python "$($PY -c 'import sys; print(sys.executable)')" $V216 && \
        uv pip install -q --python $V216/bin/python "torch==2.16.0" "numpy==$NPV"; } >> "$OUT/venv216.log" 2>&1
  fi
  if $V216/bin/python -c "import torch, sys; print(torch.__version__); sys.exit(not torch.backends.mps.is_available())" >> "$OUT/venv216.log" 2>&1; then
    for t in $ARMS16; do step "learner-216-$t" arm $t $V216/bin/python 216; done
  else
    echo "[250] torch 2.16 venv not usable: see $OUT/venv216.log" >&2
  fi
else
  echo "[250] no batch: learner arms skipped" >&2
fi

# ---- search: a8 vs a8 on the crown library -----------------------------------------------------------------------------
X="{\"open_rule\": [\"$OR\", \"$OR\"], \"bottom_rule\": [\"$BR\", \"$BR\"], \"playout_look_tau\": [0.03, 0.03], \"playout_look_k\": 1}"
step search env CORES=$N ORGANIC_LIB=$CROWN_LIB \
  $PY organic/profile_250.py run --out "$OUT/search" --snap-at 25 --snap-secs $SNAP -- \
  $PY organic/look_202.py search --split train --tau 0 --cap 64 --crown-cap 64 --pairs 1000 --seed 25040 --from 0 \
  --to $SEARCH_PAIRS --chunk $SEARCH_PAIRS --go-threads $N --hours 1 --out "$OUT/search/recs.jsonl" --extra "$X"

# ---- raw: a raw match as trainers' evals run it --------------------------------------------------------------------------
step raw env CORES=$N ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 MATCH_DECK_POOL=$MH3 \
  $PY organic/profile_250.py run --out "$OUT/raw" --snap-at 15 --snap-secs $((SNAP / 2 + 2)) -- \
  bash organic/raw_match.sh prof250 $M2 $A $RAW_PAIRS 25050 "$OUT/raw/match"

sleep 2
kill $SM 2>/dev/null; wait $SM 2>/dev/null
if [ "$MODE" = all ] && [ -f "$B" ]; then
  # kept (21 Dec): 255's op traces and the learner replays 259/260/264/266 all reuse this exact batch; digest for pins
  mv "$B" "$BASE/batch_2000.npz" && shasum -a 256 "$BASE/batch_2000.npz" > "$BASE/batch_2000.sha256"
else
  rm -f "$B"   # the smoke's batch is regenerable
fi
$PY organic/profile_250.py report "$OUT" > /dev/null
echo "[250] done: $OUT/summary.md" >&2
if [ "$MODE" = smoke ]; then  # gate for the full run: every phase ran and each torch gave at least one learner arm
  $PY - "$OUT" <<'PYEOF'
import json, sys
from pathlib import Path
o = Path(sys.argv[1])
steps = {}
for ln in (o / "steps.jsonl").read_text().splitlines():
    s = json.loads(ln)
    steps[s["step"]] = s["rc"]
arms = [json.loads(ln) for ln in (o / "arms.jsonl").read_text().splitlines()] if (o / "arms.jsonl").exists() else []
ok = {t: any(not a.get("failed") and a.get("tag", "").startswith(t) for a in arms) for t in ("t215", "t216")}
snaps = [m for r in o.rglob("run.json") for m in json.loads(r.read_text()).get("marks", [])]
bad = [k for k in ("live", "floor", "search", "raw") if steps.get(k) != 0] + [t for t, v in ok.items() if not v]
print(json.dumps({"steps": steps, "arms_ok": ok, "snapshots_ok": sum(m.get("ok", False) for m in snaps),
                  "snapshots": len(snaps), "failed": bad}))
sys.exit(1 if bad else 0)
PYEOF
fi

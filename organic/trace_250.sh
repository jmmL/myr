#!/bin/bash
# Exp 250b: Instruments traces of the trainer's learner step and of a8's search (they need Xcode, installed 2026-12-20). Complements run_250.sh's samplers with what only Instruments shows: the GPU timeline (how busy the GPU is
# between the learner's command buffers, and what the CPU threads do while it waits) and per-core CPU profiles.
#   learner  bench_train.py time on a 1,000-game MH3 batch, Metal System Trace: production settings (32 length
#            chunks, torch 2.15), all fixes at 8 chunks on torch 2.15, the same on torch 2.16 (run_250.sh's venv)
#   learner  the production settings again under Time Profiler (CPU stacks for the main and autograd threads)
#   search   a8 vs a8 on the crown library (as run_250.sh's search phase), Time Profiler
# Each trace is cut at its time limit (steady state; the whole run is not needed). Outputs in
# organic/runs/250-resource-profile/trace/: <name>.trace (open in Instruments), <name>.toc.xml, and the GPU tables
# exported as XML for organic/profile_250.py. xctrace runs from Xcode by full path: xcode-select stays on the Command
# Line Tools so Go/cgo builds keep their compiler. Run by the queue only (exclusive: timing).
set -uo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-draft-zero/.venv/bin/python}
X=/Applications/Xcode.app/Contents/Developer/usr/bin/xctrace
BASE=organic/runs/250-resource-profile
OUT=${TRACE_OUT:-$BASE/trace}
V216=$BASE/venv216
N=${CORES:-10}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
M2=organic/runs/234-mh3-adaptation/M2/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
LIB=organic/liborganic-228b.dylib; [ -f $LIB ] || LIB=organic/liborganic-228.dylib
CROWN_LIB=organic/liborganic-214.dylib
OR=organic/runs/200-mulligan/open_fit/open_rule.json
BR=organic/runs/200-mulligan/bottom_fit/bottom_rule.json
GAMES=${TRACE_GAMES:-1000}
LIMIT=${TRACE_LIMIT:-75s}
[ -d "$OUT" ] && mv "$OUT" "$OUT.old.$(date +%s)"
mkdir -p "$OUT"
[ -x "$X" ] || { echo "[250b] no xctrace at $X" >&2; exit 2; }
# xctrace's raw recordings in the per-user temp dir: deleted after each trace's export and on exit or kill (xctrace_tmp.sh)
. organic/xctrace_tmp.sh
xt_start
xt_trap
"$X" version > "$OUT/env.txt" 2>&1; git log --oneline -1 >> "$OUT/env.txt" 2>&1
step() { local name=$1; shift; echo "[250b] $(date -u +%H:%M:%S) $name" >&2; "$@"; local rc=$?
  echo "{\"step\": \"$name\", \"rc\": $rc, \"t\": $(date +%s)}" >> "$OUT/steps.jsonl"; echo "[250b] $name rc=$rc" >&2; }
# A launched target gets a fresh environment: pass the queue's markers and budgets explicitly.
ENVV=(/usr/bin/env "QUEUE_JOB_ID=${QUEUE_JOB_ID:-250-trace}" "QUEUE_JOB_MEM_GB=8" "CORES=$N" "ORGANIC_LIB=$LIB"
      "ORGANIC_SET=fdnblbmh3" "ORGANIC_PLCTR=1" "PATH=$PATH" "HOME=$HOME")
trace() {  # name template -- command...
  local name=$1 tpl=$2; shift 3
  rm -rf "$OUT/$name.trace"
  "$X" record --template "$tpl" --time-limit "$LIMIT" --no-prompt --output "$OUT/$name.trace" --launch -- "$@" \
    > "$OUT/$name.log" 2>&1
  local rc=$?
  # 54: the target was still running at the time limit (expected for search): the trace is complete
  [ $rc = 54 ] && grep -q "Reached specified time limit" "$OUT/$name.log" && rc=0
  "$X" export --input "$OUT/$name.trace" --toc > "$OUT/$name.toc.xml" 2>> "$OUT/$name.log"
  # export the GPU / Metal tables (small) for the parser; CPU sample tables stay in the trace (large)
  $PY - "$X" "$OUT/$name" <<'PYEOF' >> "$OUT/$name.log" 2>&1
import re, subprocess, sys
from pathlib import Path
x, stem = sys.argv[1], Path(sys.argv[2])
toc = Path(f"{stem}.toc.xml").read_text(errors="replace")
schemas = sorted(set(re.findall(r'<table[^>]*schema="([^"]+)"', toc)))
print("schemas:", " ".join(schemas))
for s in schemas:
    # the GPU timeline tables only: the counter tables are hundreds of MB a minute (smoke: 236 MB in 15 s)
    if s in ("metal-gpu-state-intervals", "metal-application-command-buffer-submissions", "metal-gpu-intervals",
             "gpu-performance-state-intervals", "device-thermal-state-intervals", "metal-driver-intervals"):
        out = Path(f"{stem}.{s}.xml")
        r = subprocess.run([x, "export", "--input", f"{stem}.trace", "--output", str(out), "--xpath",
                            f'/trace-toc/run[@number="1"]/data/table[@schema="{s}"]'], capture_output=True, text=True)
        size = out.stat().st_size if out.exists() else 0
        print(f"export {s}: rc={r.returncode} {size // 1024} KB {r.stderr.strip()[:200]}")
        if size > 300 * 2**20:
            out.unlink()
            print(f"  dropped {s}: over 300 MB")
PYEOF
  du -sh "$OUT/$name.trace" >> "$OUT/$name.log" 2>&1
  xt_clean 2>> "$OUT/$name.log"
  [ -f "$OUT/$name.metal-gpu-state-intervals.xml" ] && \
    $PY organic/profile_250.py gpu-trace "$OUT/$name" >> "$OUT/gpu_summary.jsonl" 2>> "$OUT/$name.log"
  return $rc
}
learner() {  # name template python chunk-args...
  local name=$1 tpl=$2 py=$3; shift 3
  trace "$name" "$tpl" -- "${ENVV[@]}" "$py" organic/bench_train.py time "$B" --device mps --ckpt $M2 \
    --deck-pool $MH3 --epochs 1 --breakdown 0 --tag "trace_$name" "$@"
}

B=$OUT/batch.npz
step collect env CORES=$N ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 \
  $PY organic/bench_train.py collect "$B" --ckpt $M2 --go "${M2%.pt}.orgw" --deck-pool $MH3 --games $GAMES \
  --slots 128 --go-threads $N
ALL=(--len-chunks 8 --chunk-backward --fused-adam --nb-copies --sdpa)
if [ -f "$B" ]; then
  step learner-b32-metal learner learner_b32_metal 'Metal System Trace' $PY --len-chunks 32
  step learner-b8all-metal learner learner_b8all_metal 'Metal System Trace' $PY "${ALL[@]}"
  if $V216/bin/python -c "import torch, sys; sys.exit(not torch.__version__.startswith('2.16'))" 2>/dev/null; then
    step learner-216-b8all-metal learner learner_216_b8all_metal 'Metal System Trace' $V216/bin/python "${ALL[@]}"
  else
    echo "[250b] no torch 2.16 venv at $V216: 2.16 trace skipped" >&2
  fi
  step learner-b32-time learner learner_b32_time 'Time Profiler' $PY --len-chunks 32
else
  echo "[250b] no batch: learner traces skipped" >&2
fi
XJ="{\"open_rule\": [\"$OR\", \"$OR\"], \"bottom_rule\": [\"$BR\", \"$BR\"], \"playout_look_tau\": [0.03, 0.03], \"playout_look_k\": 1}"
step search-time trace search_time 'Time Profiler' -- /usr/bin/env "QUEUE_JOB_ID=${QUEUE_JOB_ID:-250-trace}" "CORES=$N" \
  "ORGANIC_LIB=$CROWN_LIB" "PATH=$PATH" "HOME=$HOME" \
  $PY organic/look_202.py search --split train --tau 0 --cap 64 --crown-cap 64 --pairs 1000 --seed 25041 --from 0 \
  --to 8 --chunk 8 --go-threads $N --hours 0.2 --out "$OUT/search_recs.jsonl" --extra "$XJ"
rm -f "$B"   # regenerable
echo "[250b] done: $OUT" >&2

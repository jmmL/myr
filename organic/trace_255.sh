#!/bin/bash
# Exp 255: which PyTorch operations make the learner's ~0.1 ms GPU bursts (250b: GPU active 13-19% of the step).
# Each arm runs bench_train.py time on 250's saved 2,000-game MH3 batch under a Metal System Trace with the os_signpost
# instrument added; bench_train --mps-signposts makes PyTorch's MPS profiler emit one signpost interval per op and copy
# (subsystem PyTorchMPS) and marks every minibatch boundary with a [7, 4099] marker op, so organic/profile_255.py can
# cut the trace at complete post-warm-up steps. ioreg "Device Utilization %" is sampled every second throughout
# (profile_250.py sysmon) for 257's calibration against the trace's own GPU active share.
# Signposts cost time: arms are diagnostic and never timed against each other (250-profile's arms are the timing).
#   env  TRACE_ARMS   arms to run (default "b32 b8all b8all216 wide"):
#          b32        production: 32 length chunks, torch 2.15
#          b8all      250's all-fixes arm: 8 chunks + chunk-backward + fused Adam + non-blocking copies + SDPA (2.15)
#          b8all216   the same on torch 2.16 (250's venv; skipped if missing)
#          wide       4,096-row minibatches in 4 chunks with all fixes: bigger kernels, a higher GPU share for 257
#          fast       TRACE_FAST's flags (250-profile's fastest numerically validated arm), on TRACE_FAST_PY
#        TRACE_BATCH  batch file (default 250's batch_2000.npz); TRACE_GAMES > 0 collects a fresh one (smoke)
#        TRACE_STEPS, TRACE_SECS  each arm stops at the first minibatch boundary with >= TRACE_STEPS complete
#                     minibatches and >= TRACE_SECS s run (default 14 and 15: >= 10 post-warm-up steps for the op
#                     table, >= 12 s for 257's three 6 s calibration windows); 0 0 runs the whole update
#        TRACE_LIMIT  per-arm recording limit (default 40s); TRACE_OUT output dir
# Size caps (21 Dec: the first full run's b32 arm wrote an 11 GB trace in its 90 s, ~120 MB/s at 2,048-row
# minibatches, against ~12 MB/s in the 256-row smoke, and the queue held the Mac on disk):
#        TRACE_MAX_MB  stop a recording (Ctrl-C: the trace is kept up to there) once it, or the fall in free disk
#                      since it started, passes this (default 3000)
#        disk          an arm starts only with free disk >= the queue's hold line (QUEUE.json memguard
#                      hold_disk_gb, 20) + 2 x TRACE_MAX_MB (the temp recording and the bundle xctrace copies it
#                      into) + 1 GB; else it is skipped and the summary says so
#        temp files    xctrace's raw instruments*.ktrace recordings in the per-user temp dir (11.8 GB from that run, left
#                      behind) are deleted after each arm's export and on exit or kill (organic/xctrace_tmp.sh)
#        TRACE_KEEP    1 keeps each arm's .trace bundle (open in Instruments); default 0 deletes it once its tables
#                      are exported (the exports are what profile_255.py reads)
#        TRACE_MB     minibatch rows for every arm but wide (default the bench's 2,048; the smoke uses 256 for steps)
# Run by the queue only (exclusive, needs_no_vm). xctrace by full path: xcode-select stays on the Command Line Tools.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-draft-zero/.venv/bin/python}
X=/Applications/Xcode.app/Contents/Developer/usr/bin/xctrace
BASE=organic/runs/255-mps-op-markers
OUT=${TRACE_OUT:-$BASE/trace}
V216=organic/runs/250-resource-profile/venv216
N=${CORES:-10}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
M2=organic/runs/234-mh3-adaptation/M2/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
LIB=organic/liborganic-228b.dylib; [ -f $LIB ] || LIB=organic/liborganic-228.dylib
B=${TRACE_BATCH:-organic/runs/250-resource-profile/batch_2000.npz}
GAMES=${TRACE_GAMES:-0}
LIMIT=${TRACE_LIMIT:-40s}
STEPS=${TRACE_STEPS:-14}
SECS=${TRACE_SECS:-15}
MAXMB=${TRACE_MAX_MB:-3000}
KEEP=${TRACE_KEEP:-0}
HOLD_GB=$($PY -c "import json; print(int(float(json.load(open('experiments/QUEUE.json')).get('defaults', {}).get('memguard', {}).get('hold_disk_gb', 20))))" 2>/dev/null || echo 20)
free_mb() { df -Pk . | awk 'NR==2 {print int($4 / 1024)}'; }
ARMS=${TRACE_ARMS:-"b32 b8all b8all216 wide"}
FAST=${TRACE_FAST:-}
FAST_PY=${TRACE_FAST_PY:-215}
MB=${TRACE_MB:-}
[ -d "$OUT" ] && mv "$OUT" "$OUT.old.$(date +%s)"
mkdir -p "$OUT"
[ -x "$X" ] || { echo "[255] no xctrace at $X" >&2; exit 2; }
. organic/xctrace_tmp.sh
xt_start
SM=""
xt_trap '[ -n "$SM" ] && kill $SM 2>/dev/null'
{ "$X" version; git log --oneline -1; echo "lib $LIB"; } > "$OUT/env.txt" 2>&1
step() { local name=$1; shift; echo "[255] $(date -u +%H:%M:%S) $name" >&2; "$@"; local rc=$?
  echo "{\"step\": \"$name\", \"rc\": $rc, \"t\": $(date +%s)}" >> "$OUT/steps.jsonl"; echo "[255] $name rc=$rc" >&2; }

# the signpost instrument, by the name this Xcode lists (added to the Metal System Trace template)
SPI=$("$X" list instruments 2>/dev/null | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -i -m1 -x 'os_signpost' || true)
echo "signpost instrument: ${SPI:-none listed}" >> "$OUT/env.txt"

# ioreg + whole-Mac CPU every second for the whole job (257's calibration reads the trace windows out of it)
$PY organic/profile_250.py sysmon --out "$OUT/ioreg_255.jsonl" --interval 1 &
SM=$!

if [ "$GAMES" -gt 0 ]; then
  B=$OUT/batch.npz
  step collect env CORES=$N ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 \
    $PY organic/bench_train.py collect "$B" --ckpt $M2 --go "${M2%.pt}.orgw" --deck-pool $MH3 --games $GAMES \
    --slots 128 --go-threads $N
fi
if [ ! -f "$B" ]; then
  echo "[255] no batch at $B" >&2; kill $SM 2>/dev/null; exit 3
fi
[ "$GAMES" -gt 0 ] || { [ -f "${B%.npz}.sha256" ] && cat "${B%.npz}.sha256" >> "$OUT/env.txt"; }

# a launched target gets a fresh environment: pass the queue's markers and budgets explicitly
ENVV=(/usr/bin/env "QUEUE_JOB_ID=${QUEUE_JOB_ID:-255-trace}" "QUEUE_JOB_MEM_GB=8" "CORES=$N" "ORGANIC_LIB=$LIB"
      "ORGANIC_SET=fdnblbmh3" "ORGANIC_PLCTR=1" "PATH=$PATH" "HOME=$HOME")
record() {  # name -- command...
  local name=$1; shift 2
  local args=(record --template 'Metal System Trace' --time-limit "$LIMIT" --no-prompt --output "$OUT/$name.trace")
  [ -n "$SPI" ] && args+=(--instrument "$SPI")
  rm -rf "$OUT/$name.trace"
  capped "$name" "$X" "${args[@]}" --launch -- "$@" > "$OUT/$name.log" 2>&1
  local rc=$?
  if [ $rc != 0 ] && [ $rc != 54 ] && [ -n "$SPI" ] && grep -qi "instrument" "$OUT/$name.log" \
     && ! grep -q "size cap" "$OUT/$name.log"; then
    echo "[255] $name: retry without --instrument (signposts may be missing)" | tee -a "$OUT/$name.log" >&2
    rm -rf "$OUT/$name.trace"
    capped "$name" "$X" record --template 'Metal System Trace' --time-limit "$LIMIT" --no-prompt \
      --output "$OUT/$name.trace" --launch -- "$@" >> "$OUT/$name.log" 2>&1
    rc=$?
  fi
  grep -q "size cap" "$OUT/$name.log" && rc=0   # stopped on purpose: complete up to there
  # 54: still running at the time limit: the trace is complete up to there
  [ $rc = 54 ] && grep -q "Reached specified time limit" "$OUT/$name.log" && rc=0
  "$X" export --input "$OUT/$name.trace" --toc > "$OUT/$name.toc.xml" 2>> "$OUT/$name.log"
  $PY - "$X" "$OUT/$name" <<'PYEOF' >> "$OUT/$name.log" 2>&1
import re, subprocess, sys
from pathlib import Path
x, stem = sys.argv[1], Path(sys.argv[2])
toc = Path(f"{stem}.toc.xml").read_text(errors="replace")
schemas = sorted(set(re.findall(r'<table[^>]*schema="([^"]+)"', toc)))
print("schemas:", " ".join(schemas))
keep = ("metal-gpu-state-intervals", "metal-application-command-buffer-submissions", "metal-driver-intervals")
for s in schemas:
    # GPU timeline and the launched process's own signposts only (target-pid SINGLE: not the system's Metal and
    # Core Animation signpost tables); the counter tables are hundreds of MB a minute
    if s in keep or s in ("os-signpost", "os-signpost-interval"):
        out = Path(f"{stem}.{s}.xml")
        sel = f'@schema="{s}"' + (' and @target-pid="SINGLE"' if "signpost" in s else "")
        r = subprocess.run([x, "export", "--input", f"{stem}.trace", "--output", str(out), "--xpath",
                            f'/trace-toc/run[@number="1"]/data/table[{sel}]'], capture_output=True, text=True)
        size = out.stat().st_size if out.exists() else 0
        print(f"export {s}: rc={r.returncode} {size // 1024} KB {r.stderr.strip()[:200]}")
        if "signpost" in s and size:   # ~14 MB/s of XML at b32's 17k signposts/s; profile_255 reads .xml.gz
            subprocess.run(["gzip", "-1", "-f", str(out)])
            gz = Path(f"{out}.gz")
            print(f"  gzip: {gz.stat().st_size // 1024 if gz.exists() else 0} KB")
        elif size > 600 * 2**20:
            out.unlink()
            print(f"  dropped {s}: over 600 MB")
PYEOF
  du -sh "$OUT/$name.trace" >> "$OUT/$name.log" 2>&1
  xt_clean 2>> "$OUT/$name.log"
  [ "$KEEP" = 1 ] || { rm -rf "$OUT/$name.trace"; echo "trace bundle deleted (TRACE_KEEP=1 keeps it)" >> "$OUT/$name.log"; }
  return $rc
}
capped() {  # name command...: a recording, stopped with Ctrl-C once its bundle or the fall in free disk passes MAXMB
  local name=$1; shift
  $PY organic/profile_255.py capped --watch "$OUT/$name.trace" --max-mb "$MAXMB" -- "$@"
}
arm() {  # name python flags...
  local name=$1 py=$2; shift 2
  rm -f "$OUT/$name.marks.jsonl"
  record "$name" -- "${ENVV[@]}" "$py" organic/bench_train.py time "$B" --device mps --ckpt $M2 --deck-pool $MH3 \
    --epochs 1 --breakdown 0 --mps-signposts --marks "$OUT/$name.marks.jsonl" --tag "trace255_$name" \
    --max-steps "$STEPS" --min-secs "$SECS" ${MB:+--minibatch $MB} "$@"
}
has216() { $V216/bin/python -c "import torch, sys; sys.exit(not torch.__version__.startswith('2.16'))" 2>/dev/null; }
ALL=(--len-chunks 8 --chunk-backward --fused-adam --nb-copies --sdpa)
for a in $ARMS; do
  need=$(( HOLD_GB * 1024 + 2 * MAXMB + 1024 ))
  if [ "$(free_mb)" -lt "$need" ]; then
    echo "[255] $a skipped: free disk $(free_mb) MB < $need MB (hold line ${HOLD_GB} GB + 2 x cap + 1 GB)" >&2
    echo "{\"step\": \"$a\", \"rc\": 75, \"skipped\": \"disk\", \"t\": $(date +%s)}" >> "$OUT/steps.jsonl"
    continue
  fi
  case $a in
    b32) step b32 arm b32 $PY --len-chunks 32 ;;
    b8all) step b8all arm b8all $PY "${ALL[@]}" ;;
    b8all216) if has216; then step b8all216 arm b8all216 $V216/bin/python "${ALL[@]}"
              else echo "[255] no torch 2.16 venv at $V216: b8all216 skipped" >&2; fi ;;
    wide) step wide arm wide $PY --minibatch 4096 --len-chunks 4 --chunk-backward --fused-adam --nb-copies --sdpa ;;
    fast) if [ -z "$FAST" ]; then echo "[255] TRACE_FAST unset: fast skipped" >&2
          elif [ "$FAST_PY" = 216 ]; then has216 && step fast arm fast $V216/bin/python $FAST
          else step fast arm fast $PY $FAST; fi ;;
    *) echo "[255] unknown arm $a" >&2 ;;
  esac
  sleep 3   # a few idle ioreg samples between arms
done
kill $SM 2>/dev/null; wait $SM 2>/dev/null; SM=""
[ "$GAMES" -gt 0 ] && rm -f "$B"   # a smoke's batch is regenerable; 250's is kept
# --strict: exit 1 if any arm lacks markers, GPU intervals or enough steps (the smoke must show all three work)
$PY organic/profile_255.py summary --strict "$OUT" > "$OUT/summary.json" 2> "$OUT/summary.err"
rc=$?
cat "$OUT/summary.json" | head -c 3000 >&2
echo "[255] done: $OUT (summary rc=$rc)" >&2
exit $rc

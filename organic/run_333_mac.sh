#!/bin/bash
# Exp 333's Mac trace: where the learning step's time goes on the Mac. Runs the real trainer with today's recipe (327's,
# without the board outputs) from the MH3 bot's network, and, once two updates are done, records Apple's Metal System
# Trace (graphics card timeline) and then Time Profiler (processor stacks by thread) for a window inside learning.
# Through the queue, alone on the Mac, about 10 minutes. Nothing trained here is kept. No memory bandwidth measurement.
#   bash organic/run_333_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/333-mac
PY=${PY:-draft-zero/.venv/bin/python}
X=/Applications/Xcode.app/Contents/Developer/usr/bin/xctrace
N=${CORES:-8}; N=${N%.*}
K2=organic/runs/301-mh3-joint-more/K2/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
export CORES=$N ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_LEANROW=1 ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
export ORGANIC_LIB=organic/liborganic-305.dylib
rm -rf "$OUT/trace" "$OUT/run"; mkdir -p "$OUT/trace"
T=$OUT/trace
[ -x "$X" ] || { echo "[333] no xctrace at $X" >&2; exit 2; }
. organic/xctrace_tmp.sh
xt_start || true   # its find can return 1 on an entry it may not read, which set -e would turn into a silent end
TP=
trap 'if [ -n "$TP" ]; then kill $TP 2>/dev/null || true; fi; xt_clean || true' EXIT
trap 'exit 143' TERM INT HUP
# recordings take gigabytes: don't start below the queue's disk line (QUEUE.json defaults.memguard.hold_disk_gb)
$PY organic/expq/hostmem.py --disk-check || { echo "[333] not enough free disk" >&2; exit 6; }
# can xctrace record at all from inside this job? Fail in seconds, before anything is trained
"$X" record --template 'Time Profiler' --time-limit 3s --no-prompt --output "$T/probe.trace" --launch -- /bin/sleep 2 \
  > "$T/probe.log" 2>&1 || { rc=$?; [ $rc = 54 ] || { echo "[333] xctrace cannot record here (rc $rc):" >&2; tail -20 "$T/probe.log" >&2; exit 3; }; }
rm -rf "$T/probe.trace"
cp "$K2" "$T/k2.pt"
$PY - "$T/k2.pt" <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, "organic")
from env import Env
from export_go import export
from model import load
pool = Path("draft-zero/data/gorge/pool.tsv")
deck = pool.parent / "decks" / (pool.read_text().splitlines()[1].split("\t")[0] + ".json")
env = Env([deck, deck], batch=1)
export(load(sys.argv[1], env.spec, env.cards()).eval(), Path(sys.argv[1]).with_suffix(".orgw"))
PYEOF
env -u PYTORCH_MPS_HIGH_WATERMARK_RATIO -u PYTORCH_MPS_LOW_WATERMARK_RATIO QUEUE_JOB_MEM_GB=5 GOGC=50 \
$PY organic/train_a4.py --run "$OUT/run" --init "$T/k2.pt" --init-go "$T/k2.orgw" \
  --deck-pool "$MH3" --deck-pool2 "$FDN" --share2 0.5 --games 1000 --slots 256 --collectors 1 --collectors2 1 \
  --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --minibatch 4096 --lr 1.5e-4 --len-chunks 8 --train-device mps --eval-device cpu \
  --data-device --chunk-backward --lean-rows --nb-copies --sdpa --eval-every 1000 --eval-pairs 1 --eval-threads 1 \
  --plateau 100000 --mem-trace 0.5 --updates 60 --hours 0.5 --cpu-hours 20 --seed 333000 > "$T/trainer.log" 2>&1 &
TP=$!
done_updates() { grep -c '^{"update"' "$OUT/run/log.jsonl" 2>/dev/null || true; }
waitfor() {  # that many updates logged
  while [ "$(done_updates)" -lt "$1" ] 2>/dev/null || [ -z "$(done_updates)" ]; do
    kill -0 $TP 2>/dev/null || { echo "[333] the trainer ended early:" >&2; tail -30 "$T/trainer.log" >&2; exit 4; }
    sleep 2
  done
}
record() {  # name template seconds: attached to the trainer, or if that is refused, the whole machine
  local name=$1 tpl=$2 secs=$3 rc=0
  kill -0 $TP 2>/dev/null || { echo "[333] the trainer is gone: no $name recording" >&2; return 0; }
  "$X" record --template "$tpl" --time-limit "$secs" --no-prompt --output "$T/$name.trace" --attach $TP > "$T/$name.log" 2>&1 || rc=$?
  if [ $rc != 0 ] && [ $rc != 54 ] && kill -0 $TP 2>/dev/null; then
    echo "[333] attach refused (rc $rc), recording all processes" >> "$T/$name.log"; rm -rf "$T/$name.trace"; rc=0
    "$X" record --template "$tpl" --time-limit "$secs" --no-prompt --output "$T/$name.trace" --all-processes >> "$T/$name.log" 2>&1 || rc=$?
  fi
  echo "[333] $name recorded, rc $rc" >&2
}
export_tables() {  # name schema...
  local name=$1; shift
  "$X" export --input "$T/$name.trace" --toc > "$T/$name.toc.xml" 2>> "$T/$name.log" || true
  local s
  for s in "$@"; do
    "$X" export --input "$T/$name.trace" --output "$T/$name.$s.xml" \
      --xpath "/trace-toc/run[@number=\"1\"]/data/table[@schema=\"$s\"]" >> "$T/$name.log" 2>&1 || true
    if [ -f "$T/$name.$s.xml" ] && [ "$(du -m "$T/$name.$s.xml" | cut -f1)" -gt 300 ]; then
      echo "[333] dropped $s: over 300 MB" >&2; rm -f "$T/$name.$s.xml"
    fi
  done
  rm -rf "$T/$name.trace"; xt_clean || true
}
# 35 s is about one update (32 s of learning): shares are what is wanted, and a longer recording takes more disk
waitfor 2
record gpu 'Metal System Trace' 35s
export_tables gpu metal-gpu-state-intervals metal-gpu-intervals metal-application-command-buffer-submissions
waitfor 5
record cpu 'Time Profiler' 30s
export_tables cpu time-profile
$PY organic/profile_250.py gpu-trace "$T/gpu" > "$T/gpu_summary.json" || echo "[333] no GPU summary" >&2
$PY organic/summarise_333.py "$T" > "$T/summary.json" || echo "[333] no summary" >&2
waitfor 8
kill $TP 2>/dev/null || true
wait $TP 2>/dev/null || true; TP=
# keep what can be read elsewhere: tables compressed, raw recordings and weights deleted
for f in "$T"/*.xml; do [ -f "$f" ] && gzip -f "$f"; done
rm -rf "$T"/*.trace "$T/k2.pt" "$T/k2.orgw"; find "$OUT/run" \( -name '*.pt' -o -name '*.orgw' \) -delete; rm -rf "$OUT/run/belief"
xt_clean
[ -s "$T/gpu_summary.json" ] && ! grep -q '"error"' "$T/gpu_summary.json" || { echo "[333] no GPU timeline" >&2; exit 5; }

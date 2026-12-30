#!/usr/bin/env bash
# Exp 134 (amended 2026-12-14: the bundle on a6). One stage per call; the experiment queue runs each stage as its own
# job (experiments/QUEUE.json, 134-*), which wraps it in run_logged.sh and takes the CPU lock.
#
#   bash organic/launch_134.sh dealer   # a6 + unbiased dealer vs a6 + old dealer, cheap search, 200 pairs, seed 21341
#   bash organic/launch_134.sh select   # organic/select_134.py -> components.json (after dealer and 144's evals)
#   bash organic/launch_134.sh main1    # the 134 bundle vs a6, cheap search both seats, pairs [0, 1000), seed 21340
#   bash organic/launch_134.sh main2    # pairs [1000, 2000) (the queue runs it only if main1 scored >= 0.500)
#
# Match stages run 4 processes over disjoint pair ranges (the Mac's limit, exp 133), one thread each, and
# save every 25 pairs; a rerun of a stage resumes nothing but its ranges' outputs are kept (new tag suffix if needed).
set -euo pipefail
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-134.dylib}
export GODEBUG=asyncpreemptoff=1  # exp 090: must be set before the library loads
# exp 178: with a queue budget, each of the 4 match processes gets a quarter of it (no CORES: unchanged)
if [ -n "${CORES:-}" ]; then export CORES=$(python3 organic/cores.py --share 4); fi
PY=draft-zero/.venv/bin/python
A6=organic/runs/098-judge-credit/kaggle/J/final
OUT=organic/runs/134-bundle-candidate
SEARCH=(--playout 144 --vs playout --opp-playout 144 --stop-z 2 --stop-eq 0.005 --stop-step 8 --opp-stop-z 2
        --opp-stop-eq 0.005 --rows   8 --tau 0.02 --turns 2 --depth 40 --opp-turns 2 --opp-depth 40 --cap 16
        --go-threads 1 --threads 1)

# ranges DIR TAG SEED TOTAL FROM TO HOURS ARGS...: 4 parallel playout_eval processes over [FROM, TO)
ranges() {
  local dir=$1 tag=$2 seed=$3 total=$4 from=$5 to=$6 hours=$7
  shift 7
  mkdir -p "$dir"
  local span=$(( (to - from) / 4 )) pids=() k p0 p1
  for k in 0 1 2 3; do
    p0=$(( from + k * span )); p1=$(( k == 3 ? to : from + (k + 1) * span ))
    nice -n 5 $PY organic/playout_eval.py --ckpt $A6.pt --go $A6.orgw --opp-ckpt $A6.pt --opp-go $A6.orgw \
      "${SEARCH[@]}" "$@" --pairs "$total" --start-pair $p0 --end-pair $p1 --chunk 25 --seed "$seed" \
      --hours "$hours" --out "$dir" --tag "${tag}_p$(printf %04d $p0)" > "$dir/${tag}_p$(printf %04d $p0).log" 2>&1 &
    pids+=($!)
  done
  local rc=0
  for p in "${pids[@]}"; do wait "$p" || rc=1; done
  return $rc
}

# small DIR TAG SEED TOTAL FROM TO ARGS...: one playout_eval process per 25 pairs, at most MAX (default 3) at once,
# skipping 25-pair ranges already saved in any DIR/*_s<seed>.jsonl. Added 2026-12-14 22:30: long-lived match
# processes grew to 4-5 GB each (main2, 4 processes, Mac swapping), so each process now lives for one chunk only.
small() {
  local dir=$1 tag=$2 seed=$3 total=$4 from=$5 to=$6
  shift 6
  mkdir -p "$dir"
  local have p rc=0 pids=()
  have=$($PY -c "
import glob,json,sys
s=set()
for f in glob.glob(sys.argv[1]+'/*_s'+sys.argv[2]+'.jsonl'):
    for l in open(f):
        if l.strip():
            r=json.loads(l); s.update(range(r['pairs_from'], r['pairs_from']+r['pairs']))
print(' '.join(str(p) for p in range(int(sys.argv[3]), int(sys.argv[4]), 25) if all(q in s for q in range(p, p+25))))
" "$dir" "$seed" "$from" "$to")
  for ((p = from; p < to; p += 25)); do
    [[ " $have " == *" $p "* ]] && continue
    while [ "$(jobs -rp | wc -l)" -ge "${MAX:-3}" ]; do sleep 10; done
    nice -n 5 $PY organic/playout_eval.py --ckpt $A6.pt --go $A6.orgw --opp-ckpt $A6.pt --opp-go $A6.orgw \
      "${SEARCH[@]}" "$@" --pairs "$total" --start-pair $p --end-pair $((p + 25)) --chunk 25 --seed "$seed" \
      --hours 3 --out "$dir" --tag "${tag}_r$(printf %04d $p)" > "$dir/${tag}_r$(printf %04d $p).log" 2>&1 &
    pids+=($!)
    echo "[134] $(date -u +%FT%TZ) started pairs $p-$((p + 25))"
  done
  for p in "${pids[@]}"; do wait "$p" || rc=1; done
  return $rc
}

comp() { $PY -c "import json,sys; c=json.load(open('$OUT/components.json')); print(c.get(sys.argv[1]) or '')" "$1"; }

bundle_args() {
  local args=() on bn
  on=$(comp open_net); bn=$(comp bottom_net)
  [ -n "$on" ] && args+=(--open-net "$on")
  [ -n "$bn" ] && args+=(--bottom-net "$bn")
  [ "$(comp unbiased_deal)" = "True" ] && args+=(--unbiased-deal)
  echo "${args[@]}"
}

case "${1:?stage: dealer | select | main1 | main2}" in
  dealer) ranges $OUT/dealer dealer 21341 200 0 200 3.0 --unbiased-deal ;;
  select) $PY organic/select_134.py ;;
  main1|main2)
    [ -f $OUT/components.json ] || { echo "no components.json: run the select stage first" >&2; exit 1; }
    read -r -a B <<< "$(bundle_args)"
    echo "bundle args: ${B[*]}"
    if [ "$1" = main1 ]; then ranges $OUT/main main 21340 2000 0 1000 7.5 ${B[@]+"${B[@]}"}
    else small $OUT/main main 21340 2000 1000 2000 ${B[@]+"${B[@]}"}; fi ;;
  *) echo "unknown stage $1" >&2; exit 2 ;;
esac

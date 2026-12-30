#!/bin/bash
# Exp 201 (experiments/2026-12-17_201_finish-recipe.md), stage 1: averaged checkpoints of a7, raw, no training.
#   s1      average tail / wide / blend; entropy guard sample; each arm vs a7, 20,000 held-out pairs (seed 22010).
#           CORES single-thread processes at a time (3 arms x CORES shards + the entropy job); resumable.
#   replay  pick the best arm that passes the entropy guard; replay it vs a7 on 20,000 fresh pairs (seed 22011);
#           export its .orgw (for the later search check); result.json (keep: score >= 0.505 and low end > 0.500).
#   s2-train  stage 2 arm Z: a7's recipe (train_a4, as 197's arms: lr 7.5e-5, vf 1.0, lam 0.95, 2,000 games/update,
#           seed 19700) with the step falling in a line to zero over 41 updates, checkpoints after each of the last 5.
#           Arm K = 197's C2 (a7 at the constant step, same recipe and seed) at its 41-update checkpoint u00040.
#   s2-eval Z's last five checkpoints averaged (Zavg); Z vs K, Z vs a7, Zavg vs a7, 20,000 held-out pairs each
#           (seed 22015); stage2/pick.json: the overall winner (stage 1's pick if its replay passed, Z, Zavg) among
#           those whose low 95% end vs a7 is above 0.500 (gate: a winner exists).
#   box | search | final             the winner's search check on Kaggle: model 0 = winner + crowned search, model 1
#           = the crown (a7 + crowned search), 1,000 held-out pairs (seed 22016) in one wave, lib 202 with the look off.
# Run by the queue only (heavy_guard). Library: the corrected game a7 was trained on, with the C forward (154b).
set -euo pipefail
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-154b.dylib}
export DECK_RESULTS=${DECK_RESULTS:-0}
PY=${PY:-draft-zero/.venv/bin/python}
BASE=${BASE:-organic/runs/201-finish-recipe}
OUT=${OUT:-$BASE/stage1}
S2=${S2:-$BASE/stage2}
K=${K_CKPT:-organic/runs/197-depth-clean/kaggle/mtg-rl-197-train/out/organic/runs/197-depth-clean/C2/ckpt/u00040.pt}
A7PT=organic/runs/170-retrain-corrected/pick/final.pt
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
PAIRS=${PAIRS:-20000}
ENT_PAIRS=${ENT_PAIRS:-1000}
mkdir -p "$OUT"

shards() {  # tag net seed k [dir] [opp] -> one task line per shard not yet done
  local tag=$1 net=$2 seed=$3 k=$4 dir=${5:-$OUT} opp=${6:-$A7PT} step=$(( (PAIRS + $4 - 1) / $4 )) a b
  for ((a = 0; a < PAIRS; a += step)); do
    b=$(( a + step > PAIRS ? PAIRS : a + step ))
    [ -f "$dir/shards/$tag/s${seed}_$(printf %06d $a)_$(printf %06d $b).npy" ] && continue
    echo "match --net $net --opp $opp --tag $tag --seed $seed --pairs $PAIRS --start $a --end $b --out $dir"
  done
}

run_tasks() {  # each line = one avg_201.py call, CORES=1, N at a time
  xargs -P "$N" -L 1 sh -c 'CORES=1 nice -n 5 '"$PY"' organic/avg_201.py "$@" 2>>'"$OUT"'/shards.log' _
}

case "${1:-}" in
s1)
  [ -f "$OUT/manifest.json" ] || $PY organic/avg_201.py average --out "$OUT"
  {
    [ -f "$OUT/entropy.json" ] || echo "entropy --out $OUT --pairs $ENT_PAIRS"
    for t in tail wide blend; do shards $t "$OUT/$t.pt" 22010 "$N"; done
  } | run_tasks
  $PY organic/avg_201.py merge --out "$OUT" --tags tail,wide,blend --seed 22010 --pairs "$PAIRS"
  $PY organic/avg_201.py pick --out "$OUT"
  ;;
replay)
  NET=$($PY -c "import json;print(json.load(open('$OUT/pick.json'))['net'] or '')")
  [ -n "$NET" ] || { echo "[201] no arm passed the entropy guard"; exit 0; }
  shards replay "$NET" 22011 "$N" | run_tasks
  $PY organic/avg_201.py merge --out "$OUT" --tags replay --seed 22011 --pairs "$PAIRS"
  $PY organic/avg_201.py read --out "$OUT"
  $PY organic/export_go.py "$NET" "${NET%.pt}.orgw" >/dev/null
  ;;
s2-train)
  export ORGANIC_LIB=${TRAIN_LIB:-organic/liborganic-173b.dylib}  # the build a7 and 197's C2 trained on
  mkdir -p "$S2/Z"
  CORES=$N $PY organic/train_a4.py --run "$S2/Z" --init $A7PT --init-go ${A7PT%.pt}.orgw \
    --games ${GAMES:-2000} --slots ${SLOTS:-256} --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --len-chunks 8 \
    --eval-every 5 --eval-pairs 300 --eval-seed 19701 --plateau 100000 --updates ${UPDATES:-41} \
    --hours ${HOURS:-7} --cpu-hours ${CPU_HOURS:-60} --collectors 1 --lr 7.5e-5 --lr-end 0 --ckpt-tail 5 \
    --seed ${SEED:-19700} ${TRAIN_ARGS:-}
  [ -f "$S2/Z/final.pt" ] || { echo "[201] Z has no final.pt" >&2; exit 1; } ;;
s2-eval)
  [ -f "$K" ] || { echo "[201] arm K checkpoint missing: $K (197-train's C2)" >&2; exit 1; }
  U=$(( ${UPDATES:-41} - 1 ))
  cp "$S2/Z/final.pt" "$S2/Z.pt"
  [ -f "$S2/Zavg.pt" ] || $PY organic/avg_201.py avg --net "$S2/Zavg.pt" \
    --files $(for u in $(seq $(( U - 4 )) $U); do printf "$S2/Z/ckpt/u%05d.pt " $u; done)
  {
    shards z_k "$S2/Z.pt" 22015 "$N" "$S2" "$K"
    shards z_a7 "$S2/Z.pt" 22015 "$N" "$S2"
    shards zavg_a7 "$S2/Zavg.pt" 22015 "$N" "$S2"
  } | run_tasks
  $PY organic/avg_201.py merge --out "$S2" --tags z_k,z_a7,zavg_a7 --seed 22015 --pairs "$PAIRS"
  $PY organic/avg_201.py s2pick --out "$BASE"
  NET=$($PY -c "import json;print(json.load(open('$S2/pick.json'))['net'] or '')")
  [ -z "$NET" ] || $PY organic/export_go.py "$NET" "${NET%.pt}.orgw" >/dev/null ;;
box)
  REV=$($PY -c "import json;print(json.load(open('organic/runs/202-lookahead-player/build.json'))['gorge'])")
  NET=$($PY -c "import json;n=json.load(open('$S2/pick.json'))['net'];print(n[:-3]+'.orgw' if n else '')")
  [ -n "$NET" ] || { echo "[201] no winner" >&2; exit 1; }
  D=organic/runs/kcmd/201-box DS_SLUG=mtg-rl-box-201 GORGE_REV=$REV BOX_LIB=organic/liborganic-202.dylib \
    PREBUILT_LIBS=organic/runs/kcmd/17x-box/mtg-rl-build-libs-17x/ubuntu24_libs_a5 \
    EXTRA_FILES="organic/heavy_guard.py organic/kaggle_tee.sh organic/look_202.py organic/run_201.sh organic/stoprule.py ${A7PT%.pt}.orgw $NET $S2/pick.json" \
    bash organic/launch_kaggle_box.sh box ;;
search)
  export ORGANIC_LIB=${ORGANIC_LIB_SEARCH:-$ORGANIC_LIB}
  NET=$($PY -c "import json;n=json.load(open('$S2/pick.json'))['net'];print(n[:-3]+'.orgw')")
  base=${SPAIRS%%-*}
  lo=$(( base + ${PAIR_START:-0} )); hi=$(( base + ${PAIR_END:-${SPAIRS##*-}} ))
  mid=$(( (lo + hi) / 2 )); H=$(( N / 2 > 0 ? N / 2 : 1 ))
  mkdir -p "$S2/search"
  run() { CORES=$H $PY organic/look_202.py search --net0 "$NET" --tau 0 --cap 144 --pairs 1000 --seed 22016 \
    --hours ${HOURS:-5.5} --go-threads $H "$@"; }
  run --from $lo --to $mid --out $S2/search/search_${lo}_${mid}.jsonl > $S2/search/search_${lo}.log 2>&1 &
  p1=$!
  run --from $mid --to $hi --out $S2/search/search_${mid}_${hi}.jsonl > $S2/search/search_${mid}.log 2>&1 &
  p2=$!
  tail -f $S2/search/search_${lo}.log $S2/search/search_${mid}.log --pid $p2 2>/dev/null | grep --line-buffered PROGRESS || true
  wait $p1 || true; wait $p2 ;;
final)
  $PY organic/look_202.py read --look final --kaggle-dir $BASE/kaggle --min-pairs ${MIN_PAIRS:-950} --out $S2/search_result.json ;;
*) echo "usage: run_201.sh s1|replay|s2-train|s2-eval|box|search|final" >&2; exit 2 ;;
esac

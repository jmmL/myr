#!/bin/bash
# Exp 339: long joint training on the Mac that learns only from the rows that teach most (experiments/2026-12-25_339_mac-long-run.md).
# The Mac plays far more games than it can learn from, so 307's --pick-rows turns spare self-play into training.
#   bench        Mac, alone, about 40 min: whole updates (self-play and learning together) with all rows, a third and a quarter, from the start
#                network -> $BASE/bench/bench.json; the share that rule_339.py picks -> $BASE/bench/share. Exit 3 if neither is worth it, too slow for
#                a leg's time limit or too large for the Mac. The Mac is warmed up first, so timings reflect its sustained speed
#   train LEGS   legs of UPDATES x GAMES games (400,000) until LEGS are done, each from the last one's save with its optimizer state -> $BASE/gNN/final.pt.
#                Started again, it goes on after the last finished leg. Not before 334 is scored, and not if 334 had stopped growing
#   match LEG OPP TAG   Mac, all cores: no search, both sets, held-out decks -> $BASE/match. OPP: start, or the number of an earlier leg
#   check LEG [PREV]    LEG against the start, and against leg PREV, by rule_339.py: exit 3 = stop
# Only ever started by the queue. START: 334's last save (.pt without the ending).
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=${BASE:-organic/runs/339-mac-long-run}
START=${START:?334s last save, without .pt}
MH3=${MH3:-draft-zero/data/gorge-mh3/pool.tsv}
# From leg NEW_FROM on, training draws decks from the new pool, all best-of-one draft decks (report 7c): POOL2 holds fdn.tsv.gz and mh3.tsv.gz. Each leg
# draws its own DRAW decks a set, and a match gets two more parts, on the new pool's held-out decks. Empty: the old lists throughout
POOL2=${POOL2:-}; NEW_FROM=${NEW_FROM:-6}; DRAW=${DRAW:-50000}
FDN=${FDN:-draft-zero/data/gorge/pool.tsv}
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_LIB=${ORGANIC_LIB:?the game library of 337} ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_LEANROW=1
if [ "$(uname)" = Darwin ]; then export ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1; else export ORGANIC_GONET=vec; fi
UPDATES=${UPDATES:-400}; GAMES=${GAMES:-1000}; CAP=${CAP:-20}
mkdir -p "$BASE"
OLD=${OLD:-$(dirname "$(cd "$BASE" && pwd -P)")/334-scaling}     # read only. A job's checkout links only its own results: 334's lie beside them

trainer() {  # run folder, init without .pt, seed, updates, share ("" = every row), further flags
  local run=$1 init=$2 seed=$3 n=$4 share=$5; shift 5
  # Every row: 327's setting, steps of 4,096 rows in 8 groups of 512 (4.6 GB of GPU memory at most). A share: it keeps a third or a quarter of 8,192
  # rows, in groups of exactly 512. The first bench (25 Dec) learned from about 900 rows a group, a new number each time, and ran out of its 5.5 GB
  # in the first update, though every row in groups of 1,024 had fitted (4.9 GB)
  local pick=(--minibatch "${MB_ALL:-4096}")
  [ -z "$share" ] || pick=(--minibatch "${MB:-8192}" --pick-rows "$share" --pick-cap "$CAP" --pick-group "${GROUP:-512}")
  env -u PYTORCH_MPS_HIGH_WATERMARK_RATIO -u PYTORCH_MPS_LOW_WATERMARK_RATIO QUEUE_JOB_MEM_GB=${GPU_GB:-5.5} GOGC=${GOGC:-50} \
  $PY organic/train_a4.py --run "$run" --init "$init.pt" --init-go "$init.orgw" \
    --deck-pool "$MH3" --deck-pool2 "$FDN" --share2 0.5 --games "$GAMES" --slots 256 --collectors 1 --collectors2 1 --rounds 16 \
    --all-options --keep-hand --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --lr 1.5e-4 --len-chunks 8 \
    --train-device "${DEV:-mps}" --eval-device cpu --data-device --chunk-backward --lean-rows --fused-adam --nb-copies --sdpa \
    --eval-every "${EVAL_EVERY:-200}" --eval-pairs "${EVAL_PAIRS:-100}" --eval-seed 33990 --plateau 1000000 --mem-trace 0.5 \
    --updates "$n" --hours "${HOURS:-5}" --cpu-hours 200 --seed "$seed" "${pick[@]}" "$@"
}

start() {
  [ -f "$BASE/start.pt" ] || { cp "$START.pt" "$BASE/start.part"; mv "$BASE/start.part" "$BASE/start.pt"; }
  $PY organic/rule_339.py optimizer "$BASE/start.pt"      # the trainer would begin with a fresh Adam without a word
  cmp -s "$START.pt" "$BASE/start.pt" || { echo "[339] $BASE/start.pt is not $START.pt" >&2; exit 4; }
  [ -f "$BASE/start.orgw" ] || $PY organic/export_go.py "$BASE/start.pt"
  [ -f "$BASE/start.orgw" ] || { echo "[339] no start.orgw" >&2; exit 4; }
}

case "${1:-}" in
bench)
  start
  [ ! -e "$BASE/bench" ] || mv "$BASE/bench" "$BASE/bench.old.$(date +%s)"
  mkdir -p "$BASE/bench"
  i=0
  for share in warm all 0.33 0.25 0.25 0.33 all; do            # warm: not counted. Then each setting twice, in mirrored order
    d=$BASE/bench/$i; s=$share; n=${BENCH_UPDATES:-12}
    case $s in warm|all) s=""; n=${BENCH_UPDATES_ALL:-7} ;; esac
    if ! EVAL_EVERY=1000000 trainer "$d" "$BASE/start" $((339900 + i)) "$n" "$s" > "$BASE/bench/$i.txt" 2>&1; then
      tail -5 "$BASE/bench/$i.txt" >&2
      [ -n "$s" ] && grep -q "MPS backend out of memory" "$BASE/bench/$i.txt" || exit 5
      mkdir -p "$d"; touch "$d/too_large"                      # this share is out; the other may still do
    fi
    [ "$share" = warm ] || echo "$share" > "$d/share"
    i=$((i + 1))
  done
  $PY organic/rule_339.py bench "$BASE/bench" ;;
train)
  start; $PY organic/rule_339.py ready "$OLD" "$BASE"; share=$(cat "$BASE/bench/share"); prev=$BASE/start
  for ((k = 1; k <= ${2:?legs}; k++)); do
    leg=$BASE/$(printf g%02d "$k")
    if [ ! -f "$leg/final.pt" ]; then
      if [ -d "$leg.part" ]; then mv "$leg.part" "$leg.part.old.$(date +%s)"; fi      # a leg that was cut off begins again
      if [ -n "$POOL2" ] && [ "$k" -ge "$NEW_FROM" ]; then
        dk=$BASE/decks/$(printf g%02d "$k")
        $PY organic/draw_decks.py "$POOL2/mh3.tsv.gz" train "$DRAW" $((339000 + k)) "$dk/mh3" "$MH3"
        $PY organic/draw_decks.py "$POOL2/fdn.tsv.gz" train "$DRAW" $((339000 + k)) "$dk/fdn" "$FDN"
        MH3=$dk/mh3/pool.tsv FDN=$dk/fdn/pool.tsv trainer "$leg.part" "$prev" $((339000 + k)) "$UPDATES" "$share"
        rm -rf "$dk/mh3/decks" "$dk/fdn/decks"      # drawn above from the pool and this leg's number; pool.tsv keeps which
      else
        trainer "$leg.part" "$prev" $((339000 + k)) "$UPDATES" "$share"
      fi
      $PY organic/rule_339.py leg "$leg.part" "$UPDATES" "$share"
      mv "$leg.part" "$leg"
    fi
    [ -f "$leg/final.orgw" ] || $PY organic/export_go.py "$leg/final.pt"
    prev=$leg/final
  done ;;
match)
  leg=$BASE/$(printf g%02d "${2:?leg}")/final.pt; opp=${3:?start or a leg}; tag=${4:?tag}
  if [ "$opp" = start ]; then opp=$BASE/start.pt; else opp=$BASE/$(printf g%02d "$opp")/final.pt; fi
  export MATCH_EXTRA=$($PY -c 'import json; print(json.dumps(json.load(open("organic/setup_334.json"))["match_extra"]))')
  MATCH_DECK_POOL=$MH3 bash organic/raw_match.sh "${tag}_mh3" "$leg" "$opp" "${PAIRS:-20000}" 33901 "$BASE/match"
  if [ -n "$POOL2" ] && [ "$2" -ge "$NEW_FROM" ]; then
    for s in mh3 fdn; do
      [ -f "$BASE/decks/held/$s/pool.tsv" ] || $PY organic/draw_decks.py "$POOL2/$s.tsv.gz" held 2000 339 "$BASE/decks/held/$s"
      MATCH_DECK_POOL=$BASE/decks/held/$s/pool.tsv bash organic/raw_match.sh "${tag}_${s}new" "$leg" "$opp" "${PAIRS:-20000}" 33901 "$BASE/match"
    done
  fi
  if [ -n "${FDN_EVAL:-}" ]; then export MATCH_DECK_POOL=$FDN_EVAL; else unset MATCH_DECK_POOL; fi     # as in run_334.sh: the ladders' decks, which only the Mac holds
  bash organic/raw_match.sh "${tag}_fdn" "$leg" "$opp" "${PAIRS:-20000}" 33901 "$BASE/match" ;;
check) $PY organic/rule_339.py check "$BASE" "${@:2}" ;;
sharper)      # after leg 5 only: the average of the run's last five saves (1.2M to 2M games) against the average of 334's last five, on other deals (report 7d)
  mkdir -p "$BASE/match"
  g=$BASE/g0; avg=$BASE/match/avg5; old=${AVG334:-organic/bots/339/avg334.pt}
  $PY organic/avg_saves.py "$avg.pt" ${g}3/final.pt ${g}4/ckpt/u00200.pt ${g}4/final.pt ${g}5/ckpt/u00200.pt ${g}5/final.pt
  export MATCH_EXTRA=$($PY -c 'import json; print(json.dumps(json.load(open("organic/setup_334.json"))["match_extra"]))')
  MATCH_DECK_POOL=$MH3 bash organic/raw_match.sh avg5_mh3 "$avg.pt" "$old" "${PAIRS:-40000}" 33902 "$BASE/match"
  if [ -n "${FDN_EVAL:-}" ]; then export MATCH_DECK_POOL=$FDN_EVAL; else unset MATCH_DECK_POOL; fi
  bash organic/raw_match.sh avg5_fdn "$avg.pt" "$old" "${PAIRS:-40000}" 33902 "$BASE/match"
  $PY organic/rule_339.py sharper "$BASE" ;;
*) echo "usage: run_339.sh bench | train LEGS | match LEG OPP TAG | check LEG [PREV] | sharper" >&2; exit 2 ;;
esac

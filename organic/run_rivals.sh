#!/bin/bash
# One-habit rivals (Neon's review of 27 Dec 2026, points 4.2 and 4.5): make them, try the method on a planted weakness, and the panel that judges.
# Plan and marks: experiments/handoff/2026-12-27/TRAINING_VARIETY.md. Only ever started by the queue; stage and spend need approval there.
#   positions        BASE's own games on both sets: training decks (to make rivals from) and held-out ones (to check them)
#   make             the four training rivals, and a random-change control for each -> $OUT/rivals/*.orgw
#   worth            each training rival and its control against BASE, no search: does the habit itself win or lose games? -> $OUT/worth
#   judges           the four rivals that only judge; adds them to organic/rivals/held_out.json, which is then committed
#   plant            the planted test's networks: S attacks as if nobody blocked, and never blocks. RIVAL: S, but it blocks. CONTROL: S, with
#                    other cards left uncast at random
#   arm NAME         one planted arm of GAMES games from S: self | rival | control | old (15% of games against BASE itself)
#   judge            every arm against BASE and against S, no search, PAIRS pairs a set, on the same deals -> $OUT/judge
#   panel NET.pt     NET and BASE each against the four judges, on the same deals -> $OUT/panel
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-organic/runs/rivals}
BASE=${BASE:-organic/bots/339/avg334.pt}         # c1's network
pool() { python3 -c 'import sys; sys.path.insert(0, "organic"); import formats; print(formats.pool(sys.argv[1]))' "$1"; }
FDN=${FDN:-$(pool fdn)} MH3=${MH3:-$(pool mh3)}
PY=${PY:-draft-zero/.venv/bin/python}
DEV=${DEV:-cpu}; STEPS=${STEPS:-1500}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_LEANROW=1
P=$OUT/positions
TRAIN="$P/train-fdn.npz $P/train-mh3.npz" HELD="$P/held-fdn.npz $P/held-mh3.npz"

rival() {   # NAME BASE more...     a rival that misses its marks (exit 1) is kept, and named: nothing else should use it
  local name=$1 base=$2; shift 2
  [ -f "$OUT/rivals/$name.json" ] || $PY organic/rival_make.py "$OUT/rivals/$name" --base "$base" --positions $TRAIN --check $HELD --steps "$STEPS" ${ROWS:+--rows "$ROWS"} --device "$DEV" "$@" \
    || { [ -f "$OUT/rivals/$name.json" ] || { echo "[rivals] $name: the maker crashed" >&2; exit 1; }; echo "[rivals] $name missed its marks"; }
}
made() { [ -f "$OUT/rivals/$1.json" ] || { echo "[rivals] $1 was never made" >&2; exit 1; }; }
good() { made "$1"; $PY -c 'import json, sys; sys.exit(not json.load(open(sys.argv[1]))["ok"])' "$OUT/rivals/$1.json" || { [ -n "${ANYWAY:-}" ] || { echo "[rivals] $1 missed its marks" >&2; exit 1; }; }; }
match() {   # TAG NET OPP SEED DIR
  local s; for s in fdn mh3; do
    local pool=$FDN; [ $s = fdn ] || pool=$MH3
    MATCH_DECK_POOL=$pool MATCH_EXTRA='{"all_options": true, "opp_all_options": true, "keep_hand": [true, true]}' bash organic/raw_match.sh "$1-$s" "$2" "$3" "${PAIRS:-3000}" "$4" "$5"
  done
}

case "${1:-}" in
positions)
  mkdir -p "$P"; [ -f "${BASE%.pt}.orgw" ] || $PY organic/export_go.py "$BASE"
  for s in fdn mh3; do
    pool=$FDN; [ $s = fdn ] || pool=$MH3
    [ -f "$P/train-$s.npz" ] || $PY organic/habits.py positions "$P/train-$s.npz" --train-decks --set $s --player "${BASE%.pt}.orgw" --pool "$pool" --games "${GAMES:-1000}" --seed 35601
    [ -f "$P/held-$s.npz" ] || $PY organic/habits.py positions "$P/held-$s.npz" --set $s --player "${BASE%.pt}.orgw" --pool "$pool" --games "${CHECK_GAMES:-300}" --seed 35602
  done ;;
make) for h in wait_flash after_combat guard respect_tricks; do rival $h "$BASE" --habit $h; rival $h-control "$BASE" --habit $h --control; done ;;
worth) for h in wait_flash after_combat guard respect_tricks; do for c in "" -control; do made $h$c; (good $h$c) || continue; match "$h$c" "$OUT/rivals/$h$c.pt" "$BASE" 35615 "$OUT/worth"; done; done ;;
judges) for h in all_in never_block small_first hoard; do rival judge-$h "$BASE" --habit $h; done ;;
plant)
  rival plant-S "$BASE" --habit all_in+never_block --plant
  rival plant-RIVAL "$BASE" --habit all_in --plant
  rival plant-CONTROL "$OUT/rivals/plant-S.pt" --habit small_first --control ;;
arm)
  a=${2:?self, rival, control or old}; x=()
  case $a in self) ;; rival) good plant-RIVAL; x=("$OUT/rivals/plant-RIVAL.orgw") ;; control) good plant-CONTROL; x=("$OUT/rivals/plant-CONTROL.orgw") ;; old) x=("${BASE%.pt}.orgw") ;; *) echo "no arm $a" >&2; exit 2 ;; esac
  good plant-S; R=$OUT/arm-$a; [ ! -f "$R/final.pt" ] || exit 0; rm -rf "$R"
  read -ra more <<< "${FLAGS:---minibatch 8192 --slots 256 --compile --rounds 16 --nb-copies --sdpa}"
  $PY organic/train_a4.py --run "$R" --init "$OUT/rivals/plant-S.pt" --init-go "$OUT/rivals/plant-S.orgw" --deck-pool "$MH3" --deck-pool2 "$FDN" --share2 0.5 --games "${UPDATE_GAMES:-2000}" \
    --updates $(( ${GAMES:-300000} / ${UPDATE_GAMES:-2000} )) --collectors 1 --collectors2 1 --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --lr 1.5e-4 --len-chunks 8 --train-device "$DEV" --data-device --chunk-backward \
    --lean-rows --fused-adam --eval-every "${EVERY:-10}" --eval-pairs 20 --plateau 100000 --seed 35610 --hours "${HOURS:-3}" --all-options --keep-hand "${more[@]}" \
    ${x[@]+--pool-share 0.15 --pool-floor 1 --snap-every 0 --pool-paths "${x[@]}"}
  $PY organic/avg_saves.py "$R/avg.pt" --run "$R" ;;
judge)
  for a in self rival control old; do
    [ -f "$OUT/arm-$a/avg.pt" ] || continue
    match "$a-v-base" "$OUT/arm-$a/avg.pt" "$BASE" 35620 "$OUT/judge"; match "$a-v-S" "$OUT/arm-$a/avg.pt" "$OUT/rivals/plant-S.pt" 35621 "$OUT/judge"
  done ;;
panel)
  net=${2:?NET.pt}; n=$(shasum -a 256 "$net" | cut -c1-10); b=$(shasum -a 256 "$BASE" | cut -c1-10)
  for h in all_in never_block small_first hoard; do
    made judge-$h; (good judge-$h) || continue; for w in "$n $net" "$b $BASE"; do match "$h-${w%% *}" "${w#* }" "$OUT/rivals/judge-$h.pt" 35630 "$OUT/panel"; done
  done ;;
*) sed -n 2,14p "$0"; exit 2 ;;
esac

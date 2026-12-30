#!/bin/bash
# Exp 305: 206's network with a8's search against a8 (experiments/2026-12-23_305_long-run-crown-match.md;
# organic/match_305.py). WHICH=m2: the 2-million network, a stand-in that tests every step; WHICH=final: the real one.
#   pick    Mac: 206's own two final matches (kept for 206-score, which finds them done), then the choice by 206's rule
#   open    Mac: refit exp 200's keep-or-redraw rule to the new network (it reads the network's inner numbers), check it
#           without search, and play the old rule on the same deals for comparison
#   timing  Mac: 100 pairs, both bots timed in the same games; sets the number of imagined worlds (the score isn't used)
#   box     Mac, light: Kaggle CPU package = 288's Linux engine + both networks + plan.json. ~1 GB of disk for minutes
#   play    Kaggle CPU or Mac: TAG=match|early, pairs PAIR_START-PAIR_END of the block PAIRS=lo-hi, one game per core
#   read    LOOK=1000|2000; exits 1 when the match is over at that look
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
WHICH=${WHICH:?m2 or final}; OUT=organic/runs/305-crown-206; D=$OUT/$WHICH; TAG=${TAG:-match}
export DECK_RESULTS=${DECK_RESULTS:-0}
if [ "$(uname)" = Darwin ]; then
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-305.dylib} ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
  LC_ALL=C grep -aq gonetCMode "$ORGANIC_LIB" || { echo "$ORGANIC_LIB lacks 295's forward" >&2; exit 1; }
else
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec
  case $ORGANIC_LIB in *.dylib) ORGANIC_LIB=${ORGANIC_LIB%.dylib}.so ;; esac
fi
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$D"
OLD=organic/runs/200-mulligan
case "${1:?pick|open|timing|box|play|read}" in
pick)
  if [ "$WHICH" = m2 ]; then $PY organic/match_305.py pick --set $D --stand-in; exit; fi
  R=organic/runs/206-long-horizon; A7=organic/runs/170-retrain-corrected/pick/final.pt
  last=$(ls $R/run/curve/g0*.pt | tail -1); mid=$(ls $R/run/curve/gate*.pt | head -1)
  (  # exactly 206-score's first two matches: its library and the Mac's own forward
    unset ORGANIC_GONET VECLIB_MAXIMUM_THREADS; export ORGANIC_LIB=${LIB206:?the library 206-score uses}
    bash organic/raw_match.sh final "$last" $A7 20000 22061 $R/score
    bash organic/raw_match.sh final-vs-mid "$last" "$mid" 40000 22062 $R/score )
  $PY organic/match_305.py pick --set $D ;;
open)
  T=$D/open_table; HANDS=${HANDS:-100000}; P=$(( N / 2 > 0 ? N / 2 : 1 )); pids=() rc=0
  rm -rf "$T" "$D/open_fit"; mkdir -p "$T"
  nch=$(( (HANDS + 2499) / 2500 ))
  for ((i = 0; i < P; i++)); do
    c0=$(( nch * i / P )); c1=$(( nch * (i + 1) / P )); [ "$c1" -gt "$c0" ] || continue
    CORES=$(( N / P )) $PY organic/open_table_200.py open --net $D/net.orgw --out "$T" --hands $HANDS --seed 30503 --chunk 2500 --slots 128 \
      --start $(( c0 * 2500 )) --count $(( (c1 - c0) * 2500 )) --hours 1 --cpu-hours 10 \
      --bottom-rule $OLD/bottom_fit/bottom_rule.json > "$T/shard_$i.log" 2>&1 & pids+=($!)
  done
  for p in "${pids[@]}"; do wait "$p" || rc=1; done
  tail -n 2 "$T"/shard_*.log | cut -c1-400
  [ $rc = 0 ] && [ "$(ls "$T"/chunk_*.npz | wc -l | tr -d ' ')" = $nch ] || { echo "the table is incomplete" >&2; exit 1; }
  CORES=$N $PY organic/fit_200.py open --table "$T" --out $D/open_fit --bottom-pick $OLD/bottom_fit/bottom_pick.json | tail -5 | cut -c1-600
  for x in "open_eval $D/open_fit/open_rule.json" "open_eval_old $OLD/open_fit/open_rule.json"; do
    set -- $x
    CORES=$N $PY organic/eval_200.py raw --net $D/net.orgw --pairs ${EVAL_PAIRS:-10000} --seed 30504 --open-rule "$2" \
      --bottom-rule $OLD/bottom_fit/bottom_rule.json --out $D/$1.json
  done
  $PY organic/match_305.py rules --set $D
  rm -f "$T"/chunk_*.npz ;;   # ~1 GB; the fit, the logs and the checks stay
timing)
  $PY organic/match_305.py play --set $D --tag time --from 0 --to 100 --workers $N --hours 2 | sed 's/score=[^ ]* ci95=[^ ]* ssl=[^ ]* //'
  $PY organic/match_305.py worlds --set $D ;;
box)
  $PY -c "import json,sys; p=json.load(open('$D/plan.json')); sys.exit('plan.json has no worlds' if '$WHICH' == 'final' and 'worlds' not in p else 0)"
  K=organic/runs/288-look-worlds-raw/kaggle-box   # base289.tgz: built in the cloud for 289, private-repo 4fae8c1eb1
  ( cd "$K" && shasum -a 256 -c base289.sha256 )
  T=$(mktemp -d /tmp/box305.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$T/libs"
  tar -xzf "$K/base289.tgz" -C "$T"
  mv "$T"/base/libs/* "$T/libs/"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"   # the runner loads a second library; never used here
  cp organic/*.py organic/run_305.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh "$S/organic/cloud/"
  for f in organic/runs/170-retrain-corrected/pick/final.orgw organic/runs/280-searched-anchors/crown_decks.tsv \
    $OLD/open_fit/open_rule.json $OLD/bottom_fit/bottom_rule.json organic/runs/209-lookahead-anatomy/rule.json \
    $D/plan.json $D/net.orgw $(ls $D/open_rule_*.json 2>/dev/null); do
    mkdir -p "$S/$(dirname "$f")"; cp -L "$f" "$S/$f"
  done
  P=draft-zero/data/gorge   # the whole pool: held-out decks to play, training decks for the imagined opponents
  mkdir -p "$S/$P/decks"; cp -L $P/pool.tsv "$S/$P/"
  awk -F'\t' 'NR > 1 {print $1 ".json"}' $P/pool.tsv > "$T/decks.txt"
  tar -C "$P/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$P/decks" -xf -
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=c392ee5864+205r+295 (vec)"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=305-$WHICH"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  rm -rf "$S"; ls -lh "$T/box.tar.gz"
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-305-$WHICH DS_TITLE="mtg-rl box 305 $WHICH"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$D DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
play)
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  rc=0
  $PY organic/match_305.py play --set $D --tag $TAG --from $a --to $b --workers $N --hours ${HOURS:-9.3} || rc=$?
  [ $rc = 0 ] || [ $rc = 3 ] || exit $rc ;;   # 3: out of time; the pairs played count
read) $PY organic/match_305.py read --set $D --tag $TAG --look ${LOOK:-2000} ;;
esac

#!/bin/bash
# Exp 313: opening rules (keep or redraw, which card to put back) for MH3, fitted to the MH3 bot's network
# (experiments/2026-12-24_313_mh3-opening-rules.md). The same recipe as 305's `open` stage, on another set's decks.
#   WHICH=auto   311's winner (default); or k2, j2; or a name of your own with NET=path/to/net.orgw
#   SET=mh3      mh3 (default) or fdn: the decks the rules are fitted and checked on
#   MATCH_EXTRA  engine settings both seats play with, for a network trained with them: '{"all_options": true, "opp_all_options": true,
#                "keep_hand": [true, true]}' (exp 345; all_options alone reaches one seat). Use a new OUT if it changes: finished tables are reused
# Steps: table (100,000 opening hands, each played kept and redrawn, twice) -> fit -> does Go read the rule as Python
# does -> 10,000 pairs with the rules against the same network without -> rules.json. No GPU, no paid hours.
# The decks come from the complete lists (LISTS), never the old pools. NOW_RULE=open_rule.json also scores the bot's present rules.
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-draft-zero/.venv/bin/python}; OUT=${OUT:-organic/runs/313-mh3-opening}; SET=${SET:-mh3}; WHICH=${WHICH:-auto}
export DECK_RESULTS=${DECK_RESULTS:-0} ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
if [ "$(uname)" = Darwin ]; then
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-305.dylib} ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
else
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec
fi
[ -z "${GORGE_CARDS:-}" ] || export GORGE_CARDS="$(cd "$GORGE_CARDS" && pwd)"
LC_ALL=C grep -aq gonetCMode "$ORGANIC_LIB" || { echo "$ORGANIC_LIB lacks 295's forward" >&2; exit 1; }
for k in $(printf %s "${MATCH_EXTRA:-}" | grep -oE '"[a-z_]+" *:' | tr -d '": '); do   # how both seats play (exp 345); an unknown name would be ignored
  LC_ALL=C grep -aq "$k" "$ORGANIC_LIB" || { echo "$ORGANIC_LIB lacks $k" >&2; exit 1; }
done
[ "$WHICH" != auto ] || WHICH=$($PY organic/open_313.py net)
case $WHICH in
k2) NET=organic/runs/301-mh3-joint-more/K2/final.orgw ;;
j2) NET=organic/runs/239-mh3-joint/J2/final.orgw ;;
*) : "${NET:?set NET to an .orgw file}" ;;
esac
case $SET in mh3|fdn) ;; *) echo "SET=mh3 or fdn" >&2; exit 2 ;; esac
OLD=organic/runs/200-mulligan/bottom_fit
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
D=$OUT/$SET-$WHICH; LISTS=${LISTS:-organic/pools/bo1-dec27}; T=$D/open_table; HANDS=${HANDS:-100000}; CHUNK=${CHUNK:-2500}
for f in "$NET" "$LISTS/$SET.tsv.gz" $OLD/bottom_rule.json; do [ -f "$f" ] || { echo "missing $f" >&2; exit 1; }; done
if [ -f "$D/rules.json" ] && { [ -z "${NOW_RULE:-}" ] || [ -f "$D/now_eval.json" ]; }; then echo "done before: $(cat "$D/rules.json")"; exit 0; fi
echo "network $WHICH ($NET), set $SET, $HANDS hands, $N cores"
mkdir -p "$T"
# The decks the rules are fitted on (train) and checked on (held out), drawn from the complete list; the same seed, the same decks.
POOL=$D/pool/pool.tsv
if [ ! -f "$D/pool.done" ] || [ ! -d "$D/pool/decks" ]; then
  $PY organic/draw_decks.py "$LISTS/$SET.tsv.gz" held "${HELD_DECKS:-2000}" 31300 "$D/pool-held"
  $PY organic/draw_decks.py "$LISTS/$SET.tsv.gz" train "${TRAIN_DECKS:-20000}" 31300 "$D/pool" "$D/pool-held/pool.tsv"
  rm -rf "$D/pool-held"; touch "$D/pool.done"
fi
P=$(( N / 2 > 0 ? N / 2 : 1 )); pids=() rc=0
nch=$(( (HANDS + CHUNK - 1) / CHUNK ))
for ((i = 0; i < P; i++)); do   # finished chunks are kept, so a stopped job goes on where it was
  c0=$(( nch * i / P )); c1=$(( nch * (i + 1) / P )); [ "$c1" -gt "$c0" ] || continue
  CORES=$(( N / P > 0 ? N / P : 1 )) $PY organic/open_table_200.py open --net "$NET" --deck-pool "$POOL" --out "$T" --hands "$HANDS" --seed 31301 \
    --chunk "$CHUNK" --slots 128 --start $(( c0 * CHUNK )) --count $(( (c1 - c0) * CHUNK )) --hours 1 --cpu-hours 10 \
    --bottom-rule $OLD/bottom_rule.json > "$T/shard_$i.log" 2>&1 & pids+=($!)
done
for p in "${pids[@]}"; do wait "$p" || rc=1; done
tail -n 2 "$T"/shard_*.log | cut -c1-500
[ $rc = 0 ] && [ "$(ls "$T"/chunk_????.npz | wc -l | tr -d ' ')" = $nch ] || { echo "the table is incomplete" >&2; exit 1; }
CORES=$N $PY organic/fit_200.py open --table "$T" --out "$D/open_fit" --seed 31302 | tail -12 | cut -c1-600
CORES=$N $PY organic/fit_200.py parity --table "$T" --out "$D/parity" --net "$NET" --deck-pool "$POOL" | tail -2
$PY -c "import json,sys; sys.exit(0 if json.load(open('$D/parity/parity.json'))['pass'] else 'Go does not read the rule as Python does')"
CORES=$N $PY organic/eval_200.py raw --net "$NET" --deck-pool "$POOL" --pairs "${EVAL_PAIRS:-10000}" --seed 31303 \
  --open-rule "$D/open_fit/open_rule.json" --bottom-rule $OLD/bottom_rule.json --out "$D/open_eval.json"
$PY organic/open_313.py rules --dir "$D" --net "$NET"
# For information: the rules the bot has now (fitted on the old decks), on the same deals, so the two scores compare.
if [ -n "${NOW_RULE:-}" ]; then
  CORES=$N $PY organic/eval_200.py raw --net "$NET" --deck-pool "$POOL" --pairs "${EVAL_PAIRS:-10000}" --seed 31303 \
    --open-rule "$NOW_RULE" --bottom-rule $OLD/bottom_rule.json --out "$D/now_eval.json"
fi
rm -f "$T"/chunk_????.npz   # about 1 GB; the fit, the logs and the checks stay

#!/bin/bash
# One match on both sets, Foundations and MH3 (organic/match_sets.py). PLAN=organic/matches/NAME.json says everything.
#   check   the files and the engine have what the plan names
#   anchors our earlier networks in the joint format -> organic/runs/joint-anchors (a9's is needed for any match against a9)
#   ladder  BOT=organic/bots/NAME.json: the raw ladder on both sets (organic/ladder_sets.py); ONLY=a7,NAME plays just those. No PLAN needed for these two
#   gate    BOT=organic/bots/NAME.json: the cheap check every candidate gets (organic/gate.py); LISTS=folder checks cards too
#   all     one machine: check, both sets, read. For matches without search (minutes) and small ones
#   box     Mac, light: the Kaggle package = ENGINE.tgz (path without .tgz; .sha256 and .rev beside it) + bots + decks
#   pack    the same package written to the match's folder (box.tar.gz, box_libs), not uploaded: for a submitted job, whose
#           next job is the queue's own upload (organic/expq/AUTOPILOT.md)
#   play    Kaggle or Mac: SET=fdn|mh3, pairs PAIR_START-PAIR_END of the block PAIRS=lo-hi
#   hbot    Kaggle or Mac: one bot against gorge's hand-written bot (organic/match_hbot.py). BOT=organic/bots/NAME.json, SET, ARM=raw|open|search|
#           all, pairs as in play; PLAN names the folder and the package only. hbot-read [AGAINST=folder of exp 329's]: the scores
#   read    LOOK=N (default the last): both sets, the average, the verdict. Exits 1 when the match is over at that look
# Jobs: python organic/match_sets.py jobs --plan P --exp-id E --engine PATH > experiments/queue_specs/NAME_jobs.json
#   or, submitted from any thread: ... jobs --submit --thread cmsg_... --title "..." > NAME.json, then tools/queue submit NAME.json
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in anchors|ladder|gate) PLAN=${PLAN:-ladder} ;; esac
PLAN=${PLAN:?set PLAN=organic/matches/NAME.json}; NAME=$(basename "$PLAN" .json); OUT=${OUT:-organic/runs/$NAME}
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 DECK_RESULTS=${DECK_RESULTS:-0}
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
if [ "$(uname)" = Darwin ]; then
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-305.dylib} ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
else
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec ORGANIC_AVX512=${ORGANIC_AVX512:-1}   # same bits, faster (337)
  case $ORGANIC_LIB in *.dylib) ORGANIC_LIB=${ORGANIC_LIB%.dylib}.so ;; esac
fi
case "${1:-}" in anchors|ladder|gate) ;; *) mkdir -p "$OUT" ;; esac
sets() { $PY organic/match_sets.py "$@"; }
play() {   # set, from, to
  local rc=0
  sets play --plan "$PLAN" --out "$OUT" --set "$1" --from "$2" --to "$3" --workers "$N" --hours "${HOURS:-9.0}" || rc=$?
  [ $rc = 0 ] || [ $rc = 3 ] || exit $rc   # 3: out of time; the pairs played count
}
case "${1:?check|anchors|ladder|gate|all|box|pack|play|hbot|hbot-read|read}" in
check) sets check --plan "$PLAN" ;;
anchors) $PY organic/ladder_sets.py anchors ;;
ladder)
  $PY organic/ladder_sets.py anchors
  $PY organic/ladder_sets.py run --bot "${BOT:?set BOT=organic/bots/NAME.json}" --pairs "${PAIRS:-2000}" --exp-id "${EXP_ID:--}" ${ONLY:+--only "$ONLY"} ;;
gate)
  $PY organic/ladder_sets.py anchors
  $PY organic/gate.py cheap --bot "${BOT:?set BOT=organic/bots/NAME.json}" --pairs "${PAIRS:-2000}" ${LISTS:+--lists "$LISTS"} ;;
all)
  sets check --plan "$PLAN"
  SIDES=$(sets sets --plan "$PLAN")   # on its own line, so that a failure stops the run
  for S in $SIDES; do play "$S" 0 0; done
  sets read --plan "$PLAN" ;;
box|pack)
  E=${ENGINE:?set ENGINE to the engine package without .tgz}
  if [ "$1" = pack ]; then BOX_ONLY=$OUT/box.tar.gz; else : "${DS_SLUG:?set DS_SLUG}"; fi
  ( cd "$(dirname "$E")" && shasum -a 256 -c "$(basename "$E").sha256" )
  T=$(mktemp -d /tmp/boxsets.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$T/libs"
  tar -xzf "$E.tgz" -C "$T"
  mv "$T"/base/libs/* "$T/libs/"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  for k in opp_belief_pools stall_skip gonetCMode PoSeatNanos open_rule; do
    LC_ALL=C grep -aq $k "$T/libs/liborganic.so" || { echo "the engine lacks $k" >&2; exit 1; }
  done
  cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"   # the runner loads a second library; never used here
  cp organic/*.py organic/formats.json organic/run_sets.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh "$S/organic/cloud/"
  sets files --plan "$PLAN" > "$T/files.txt"
  { cat "$T/files.txt"; echo "$PLAN"; echo organic/runs/280-searched-anchors/crown_decks.tsv
    ls organic/boosters/FDN.tsv organic/boosters/MH3.tsv organic/boosters/closed_drafts.tsv 2>/dev/null || true   # the loaders check decks against them
    ls organic/runs/209-lookahead-anatomy/rule.json 2>/dev/null || true; } |      # only an old look-ahead tool reads it, no match does
  while read -r f; do mkdir -p "$S/$(dirname "$f")"; cp -L "$f" "$S/$f"; done
  POOLS=$(python3 organic/formats.py pools)   # on its own line, so that a failure stops the packing
  for P in $POOLS; do   # whole pools: held-out decks to play, training decks for imagined opponents
    mkdir -p "$S/$P/decks"; cp -L $P/pool.tsv "$S/$P/"
    awk -F'\t' 'NR > 1 {print $1 ".json"}' $P/pool.tsv > "$T/decks.txt"
    tar -C "$P/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$P/decks" -xf -
  done
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$(head -c 200 "$E.rev")"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=$NAME"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  ls -lh "$T/box.tar.gz"
  if [ -n "${BOX_ONLY:-}" ]; then   # pack, don't upload
    cp "$T/box.tar.gz" "$BOX_ONLY"
    [ "$1" = box ] || { rm -rf "$OUT/box_libs"; mkdir "$OUT/box_libs"; cp -L "$T"/libs/*.so* "$OUT/box_libs/"; }
    exit 0
  fi
  rm -rf "$S" "$T/base"
  export TARBALL=$T/box.tar.gz DS_SLUG DS_TITLE="mtg-rl box ${DS_SLUG#mtg-rl-box-}"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$OUT DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
play)
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  play "${SET:?set SET=fdn or mh3}" $a $b ;;
hbot)
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  hbot() {   # arm, from, to
    local rc=0
    $PY organic/match_hbot.py play --bot "${BOT:?set BOT=organic/bots/NAME.json}" --out "$OUT/hbot" --set "${SET:?set SET=fdn or mh3}" --arm "$1" \
      --from "$2" --to "$3" --workers "$N" --hours "${HOURS:-9.0}" || rc=$?
    [ $rc = 0 ] || [ $rc = 3 ] || bad=$rc   # the other arms are still played
  }
  bad=0
  if [ "${ARM:?raw, open, search or all}" != all ]; then hbot "$ARM" $a $b
  else   # the two arms without search take minutes: the first part plays them whole
    if [ $a = 0 ]; then hbot raw 0 0; hbot open 0 0; fi
    hbot search $a $b
  fi
  exit $bad ;;
hbot-read) $PY organic/match_hbot.py read --out "$OUT/hbot" ${AGAINST:+--against "$AGAINST"} ;;
read) sets read --plan "$PLAN" --out "$OUT" --look "${LOOK:-0}" ;;
*) echo "usage: run_sets.sh check|anchors|ladder|gate|all|box|pack|play|hbot|hbot-read|read" >&2; exit 2 ;;
esac

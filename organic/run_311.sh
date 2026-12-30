#!/bin/bash
# Exp 311: 301's final network against 239's J2, both with the MH3 bot's search (experiments/2026-12-23_311_mh3-bot-match.md;
# organic/match_311.py). Everything is played on Kaggle CPUs with one Linux engine.
#   box     Mac, light: the Kaggle package = engine311 (gorge claude/305-seat-time ded9a0cb8c) + both networks + decks
#   play    Kaggle: TAG=mh3|fdn, pairs PAIR_START-PAIR_END of the block PAIRS=lo-hi, one pair per core
#   read    TAG=mh3 LOOK=600|1200 (exits 1 when the match is over at that look), or TAG=fdn
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/311-mh3-bot-match; TAG=${TAG:-mh3}; PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
K2=organic/runs/301-mh3-joint-more/K2/final.orgw J2=organic/runs/239-mh3-joint/J2/final.orgw
mkdir -p "$OUT"
case "${1:?box|play|read}" in
box)
  E=$OUT/box/engine311
  ( cd "$OUT/box" && shasum -a 256 -c engine311.sha256 )
  grep -q ded9a0cb8c "$E.rev" || { echo "engine311.rev doesn't name ded9a0cb8c" >&2; exit 1; }
  T=$(mktemp -d /tmp/box311.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$T/libs"
  tar -xzf "$E.tgz" -C "$T"
  mv "$T"/base/libs/* "$T/libs/"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  for k in opp_belief_pools stall_skip gonetCMode PoSeatNanos; do
    LC_ALL=C grep -aq $k "$T/libs/liborganic.so" || { echo "the engine lacks $k" >&2; exit 1; }
  done
  cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"   # the runner loads a second library; never used here
  cp organic/*.py organic/run_311.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh "$S/organic/cloud/"
  for f in $K2 $J2 organic/runs/280-searched-anchors/crown_decks.tsv organic/runs/209-lookahead-anatomy/rule.json; do
    mkdir -p "$S/$(dirname "$f")"; cp -L "$f" "$S/$f"
  done
  for P in draft-zero/data/gorge-mh3 draft-zero/data/gorge; do   # whole pools: held-out decks to play, training decks for imagined opponents
    mkdir -p "$S/$P/decks"; cp -L $P/pool.tsv "$S/$P/"
    awk -F'\t' 'NR > 1 {print $1 ".json"}' $P/pool.tsv > "$T/decks.txt"
    tar -C "$P/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$P/decks" -xf -
  done
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$(head -c 200 "$E.rev")"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=311"
    shasum -a 256 $K2 $J2 "$T/libs/liborganic.so" | sed "s#$T/##"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  rm -rf "$S" "$T/base"; ls -lh "$T/box.tar.gz"
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-311 DS_TITLE="mtg-rl box 311"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$OUT DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
play)
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec
  case $ORGANIC_LIB in *.dylib) ORGANIC_LIB=${ORGANIC_LIB%.dylib}.so ;; esac
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  rc=0
  $PY organic/match_311.py play --tag "$TAG" --from $a --to $b --workers $N --hours "${HOURS:-9.0}" || rc=$?
  [ $rc = 0 ] || [ $rc = 3 ] || exit $rc ;;   # 3: out of time; the pairs played count
read) $PY organic/match_311.py read --tag "$TAG" --look "${LOOK:-1200}" ;;
*) echo "usage: run_311.sh box|play|read" >&2; exit 2 ;;
esac

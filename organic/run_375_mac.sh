#!/bin/bash
# solver-check-c1's Foundations half on the Mac, in place of its Kaggle part. Same plan, pairs, seed and bots; the engine is the match's own commit, dd6b6d05ca.
#   build   the card tables and the library from gorge-src, then 4 pairs of another plan (open decks, other deals), never counted
#   trial   the four uncounted pairs alone, with their records kept in OUT/mac-trial
#   play    run_sets.sh play with that library and those tables (PLAN, SET, PAIRS, HOURS as on Kaggle)
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "[375] only for the Mac" >&2; exit 4; }
WANT=dd6b6d05ca; LIB=organic/liborganic-375.dylib; OUT=organic/runs/solver-check-c1; CARDS=$PWD/$OUT/mac-cards
export ORGANIC_LIB=$LIB GORGE_CARDS=$CARDS
case ${1:-} in
build)
  case $(git -C gorge-src rev-parse HEAD) in $WANT*) ;; *) echo "[375] gorge-src is not at $WANT" >&2; exit 4 ;; esac
  [ ! -e "$LIB" ] || { echo "[375] $LIB is there already" >&2; exit 4; }
  N=${CORES:-4}; export CGO_ENABLED=1 GOFLAGS= GOWORK=off GOMAXPROCS=${N%.*} GOTOOLCHAIN=${GOTOOLCHAIN:-go1.27.4}
  rm -rf "$CARDS"; mkdir -p "$CARDS"; C=$(cd cards/cardsfolder && pwd -P)      # the corpus itself is only read
  ln -s "$C" "$CARDS/cardsfolder"; cp cards/cards.lock "$CARDS/"; cp -RL cards/tokenscripts "$CARDS/"
  ln -s "$CARDS" gorge-src/.cards
  (cd gorge-src; mkdir -p build; go build -o build/kgen375 ./dirac/cmd/kgen; build/kgen375 -tables)      # exit 3 would mean that it changed the engine's files: then nothing goes on
  git -C gorge-src diff --quiet || { echo "[375] the card tables changed the engine's own files" >&2; exit 5; }
  (cd gorge-src; go build -trimpath -buildvcs=false -buildmode=c-shared -o "$OLDPWD/$LIB" ./organic/cmd/liborganic)
  rm -f "${LIB%.*}.h"; shasum -a 256 "$LIB"; ls "$CARDS" "$CARDS/kernel-tables"; du -sh "$CARDS"
  PLAN=organic/matches/375-mac-smoke.json SET=fdn PAIRS=0-4 HOURS=0.2 bash organic/run_sets.sh play
  echo "[375] build and trial done" ;;
play) exec bash organic/run_sets.sh play ;;
trial)      # the four uncounted pairs again, with what happened in them kept: games played, refused, stopped, crashes, seconds
  PLAN=organic/matches/375-mac-smoke.json SET=fdn PAIRS=0-4 HOURS=0.4 bash organic/run_sets.sh play
  mkdir -p "$OUT/mac-trial"; cp organic/runs/375-mac-smoke/s/fdn/p_*.jsonl "$OUT/mac-trial/pairs.jsonl"
  python3 -c 'import json, sys
for x in map(json.loads, open(sys.argv[1])): print("[375]", {k: v for k, v in x.items() if k not in ("score", "worst", "key")})' "$OUT/mac-trial/pairs.jsonl" ;;
*) echo "usage: run_375_mac.sh build | trial | play" >&2; exit 2 ;;
esac

#!/usr/bin/env bash
# Speed and strength of the same search on gorge (DraftZero's dzgorge at the pin) and on dirac (gorge-up's
# locally extended dplay), on DraftZero's FDN eval decks against the sbtactical heuristic.
#
#   tools/dirac_bench.sh OUTDIR [GAMES] [NET]
#
# Both engines: 100 simulations, cpuct 0.25, closed list over the train split, 2 London mulligans by land count,
# 8 workers. dzgorge plays GAMES/2 pairs in both seat orders; dplay plays GAMES pairs once each, the searcher as
# seat A. The two drivers deal different pairs from the eval split, so compare rates, not games.
set -euo pipefail
OUT=${1:?outdir}; GAMES=${2:-200}; NET=${3:-}
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
ROOT=$(cd "$(dirname "$0")/.." && pwd)
DZ=$ROOT/draft-zero/data/gorge
GORGE=$ROOT/gorge-dz
UP=$ROOT/gorge-up
mkdir -p "$OUT"
SPEC="az:sims=100:autopay:oppnodes:oppfull:morekinds:closedlist:cpuct=0.25:topk=6"

run_gorge() { # name spec
  local name=$1 spec=$2
  { /usr/bin/time -p "$GORGE/bin/dzgorge" play -a "$spec" -b sbtactical -pairs $((GAMES / 2)) \
      -cards "$GORGE/.cards" -decks "$DZ/decks" -pool "$DZ/pool.tsv" -split eval -seed 3131 \
      -mulligans 2 -mull-heuristic -workers 8 -out "$OUT/$name.games.jsonl" ; } > "$OUT/$name.log" 2>&1
}

run_dirac() { # name seat [extra flags]
  local name=$1 seat=$2; shift 2
  { /usr/bin/time -p "$UP/bin/dplay" -a "$seat" -b sbt "$@" -pairs "$GAMES" \
      -decks "$DZ/decks" -pool "$DZ/pool.tsv" -split eval -seed 3131 -sims 100 -cpuct 0.25 -belief 28366 \
      -mulligans 2 -mulligan-policy lands -workers 8 -out "$OUT/$name.games.jsonl" -summary "$OUT/$name.summary.json" ; } \
    > "$OUT/$name.log" 2>&1
}

echo "heuristic leaf: gorge";  run_gorge gorge-az "$SPEC"
echo "heuristic leaf: dirac";  (cd "$UP" && run_dirac dirac-az az)
if [ -n "$NET" ]; then
  echo "network: gorge"; run_gorge gorge-aznet "$SPEC:gonet=$NET"
  echo "network: dirac"; (cd "$UP" && run_dirac dirac-aznet aznet -net "$NET")
fi
echo done

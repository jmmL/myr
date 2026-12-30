#!/bin/bash
# Do old decks still play move for move the same with a new engine and new cards? The same network, the same fixed deals, both engines.
#   same_play_308.sh OLD NEW NET.pt OUT POOL.tsv...      GAMES=4000 a pool
# OLD, NEW: engine folders with libs/liborganic.so and cards/ (an unpacked engine package's base/). The new engine gets NET with a row for each
# new card (card_rows.py). For each pool: how many games differ, in how many the winner does, and the first deals to look into. Exit 1 if any
# differs or is refused by one engine only: every one needs a named cause. Decks must hold only cards that both engines play.
set -euo pipefail
cd "$(dirname "$0")/.."
OLD=$1 NEW=$2 NET=$3 OUT=$4; shift 4
PY=${PY:-draft-zero/.venv/bin/python}; mkdir -p "$OUT"
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_LEANROW=1 ORGANIC_GONET=vec ORGANIC_AVX512=${ORGANIC_AVX512:-0}
X=$($PY -c 'import json; print(json.dumps(json.load(open("organic/setup_308.json"))["match_extra"]))')
on() { local d=$1; shift; ORGANIC_LIB=$d/libs/liborganic.so GORGE_CARDS=$d/cards LD_LIBRARY_PATH=$d/libs "$@"; }
export_net() { on "$1" $PY -c 'import sys
sys.path.insert(0, "organic")
import card_rows
from export_go import export
from model import load
env = card_rows.probe()
export(load(sys.argv[1], env.spec, env.cards()).eval(), __import__("pathlib").Path(sys.argv[2]))' "$2" "$3"; }
export_net "$OLD" "$NET" "$OUT/old.orgw"
on "$NEW" $PY organic/card_rows.py widen "$NET" "$OUT/new.pt"; export_net "$NEW" "$OUT/new.pt" "$OUT/new.orgw"
rc=0
for pool; do
  t=$OUT/$(basename "$(dirname "$pool")")
  on "$OLD" $PY organic/games_337.py play "$OUT/old.orgw" "$pool" "$t.old.jsonl" --games "${GAMES:-4000}" --seed "${SEED:-3350}" --all-decks --extra "$X"
  on "$NEW" $PY organic/games_337.py play "$OUT/new.orgw" "$pool" "$t.new.jsonl" --games "${GAMES:-4000}" --seed "${SEED:-3350}" --all-decks --extra "$X"
  $PY organic/games_337.py same "$t.old.jsonl" "$t.new.jsonl" || rc=1
done
exit $rc

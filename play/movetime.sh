#!/usr/bin/env bash
# How long c1 takes for a move in one game with 8 threads, on crowded late MH3 boards, with the search's imagined games shared
# evenly between the threads (as Battlesphere plays) and not: play/aline's TestMoveTime, read by play/movetime.py. Started by the
# queue, alone on the machine; the engine is gorge-src, at the commit play/battlesphere.json names.
#
#   OUT=organic/runs/NAME play/movetime.sh      HOURS=2 POSITIONS=1200 THREADS=8 TURN=10 PERMANENTS=16
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; mkdir -p "${OUT:?set OUT=organic/runs/NAME}"; OUT=$(cd "$OUT" && pwd)
ENGINE=$(cd "${ENGINE:-gorge-src}" && pwd); CARDS=${CARDS:-$ROOT/gorge-organic/.cards}; DECKS=${DECKS:-$ROOT/draft-zero/data/gorge-mh3}
PY=${PY:-draft-zero/.venv/bin/python}
WANT=$(python3 -c 'import json; print(json.load(open("play/battlesphere.json"))["engine"]["commit"])')
HAVE=$(git -C "$ENGINE" rev-parse HEAD)
[ ! -f "$ENGINE/gorge-organic/go.mod" ] || ENGINE=$ENGINE/gorge-organic   # a commit that holds the engine as a folder
[ "$WANT" = "$HAVE" ] || { echo "the engine is at $HAVE, play/battlesphere.json names $WANT" >&2; exit 1; }
T=$(mktemp -d "${TMPDIR:-/tmp}/movetime.XXXXXX"); trap 'chmod -R u+w "$T"; rm -rf "$T"' EXIT
export CGO_ENABLED=1 GOFLAGS= GOWORK=off GOCACHE=$T/gocache   # the queue's own build cache is read-only to a job like this

# This engine's card tables go into a copy of the card folder: the shared one's checksum is named by queued jobs.
if [ "$(uname)" = Darwin ]; then cp -RLc "$CARDS" "$T/cards"; else cp -RL "$CARDS" "$T/cards"; fi
export GORGE_CARDS=$T/cards
make -C "$ENGINE" dirac-tables CARDS_DIR="$T/cards" BIN_DIR="$T/bin" > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log" >&2; exit 1; }

# The files the bot reads. DECKS: the folder of its MH3 closed list (play/make_mh3_decks.py).
D=$T/data; mkdir -p "$D/draft-zero/data/gorge-mh3-58" "$D/gorge-organic" "$D/organic/runs"
cp "$DECKS/pool.tsv" "$D/draft-zero/data/gorge-mh3-58/"; ln -s "$DECKS/decks" "$D/draft-zero/data/gorge-mh3-58/decks"
ln -s "$T/cards" "$D/gorge-organic/.cards"; ln -s "$ROOT/organic/bots" "$D/organic/bots"
ln -s "$ROOT/organic/runs/200-mulligan" "$D/organic/runs/200-mulligan"

sed "s#=> ../../gorge-organic#=> $ENGINE#; s#=> ../botlist#=> $ROOT/play/botlist#" play/aline/go.mod > "$T/go.mod"
[ ! -f play/aline/go.sum ] || cp play/aline/go.sum "$T/go.sum"
(cd play/aline && go test -c -tags exp310,exp297 -modfile="$T/go.mod" -o "$T/aline.test" .)
# The network's arithmetic is Battlesphere's (play-aline.sh on the Mac), unless ORGANIC_GONET says otherwise.
if [ "$(uname)" != Darwin ]; then export ORGANIC_GONET=${ORGANIC_GONET:-vec} ORGANIC_AVX512=1
else export ORGANIC_GONET=${ORGANIC_GONET:-vecblas} VECLIB_MAXIMUM_THREADS=${VECLIB_MAXIMUM_THREADS:-1}; fi
export DATA=$D MOVETIME=$OUT/positions.jsonl THREADS=${THREADS:-8} ENGINE_COMMIT=$HAVE
{ echo "engine=$HAVE"; echo "mtg_rl=$(git rev-parse HEAD)"; echo "arithmetic=${ORGANIC_GONET:-default}"; echo "threads=$THREADS"; uname -sm; } | tee "$OUT/BUILD_INFO"
(cd play/aline && "$T/aline.test" -test.run '^(TestC1AsCrowned|TestMoveTime)$' -test.v -test.timeout 0) 2>&1 | tee "$OUT/run.log"
grep -q -- '--- PASS: TestMoveTime' "$OUT/run.log"
"$PY" play/movetime.py "$OUT/positions.jsonl" --json "$OUT/result.json"

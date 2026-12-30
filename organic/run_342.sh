#!/bin/bash
# Exp 342's free check: is a learned row worth more after a decision that matters? (experiments/2026-12-25_342_decisions-that-matter.md, section 5)
# Engine: 337's joined engine (tree ba96f435ef) + organic/patches/342-probe (probe342.go, probe342_test.go, fork268.patch), built as one test binary:
#   go test -tags openblas -ldflags="-s -w" -c -o probe342.bin ./organic
#   pack   cloud: the Kaggle package from the binary (BIN), card data (CARDS), libraries (LIBS), the two deck pools (FDN, MH3), sample decks (DECKS) and the network (NET) -> DEST
#   play   Kaggle CPU: one process a core, half on each set, HOURS long
#   read   every games file under DIR -> result.json (organic/read_342.py, fixed before the run)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/342-decisions-that-matter
PY=${PY:-python3}
case "${1:?pack|play|read}" in
pack)
  T=$(mktemp -d /tmp/box342.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$S/$OUT" "$S/draft-zero/data" "$DEST/libs"
  cp "$LIBS"/libgfortran.so.5 "$LIBS"/libopenblas.so.0 "$LIBS"/liborganic.so "$DEST/libs/"
  cp "$LIBS/liborganic.so" "$DEST/libs/liborganic-torch.so"      # the runner wants both names; not used here
  cp -rL "$CARDS" "$S/gorge-organic/.cards"
  cp organic/*.py organic/run_342.sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  cp "$BIN" "$S/organic/probe342.bin"; chmod +x "$S/organic/probe342.bin"
  mkdir -p "$S/gorge-organic/organic" "$S/draft-zero/assets/sample/decks"      # the program starts in the first and skips itself without the second
  find -L "$DECKS" -maxdepth 1 -name '*.json' | sort | head -4 | while read -r f; do cp -L "$f" "$S/draft-zero/assets/sample/decks/"; done
  cp -L "$NET" "$S/$OUT/net.orgw"
  cp -rL "$FDN" "$S/draft-zero/data/gorge"; cp -rL "$MH3" "$S/draft-zero/data/gorge-mh3"
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=ba96f435ef+342-probe"; echo "mtg_rl=$(git rev-parse HEAD)"
    echo "model=342"; ( cd "$S" && sha256sum organic/probe342.bin "$OUT/net.orgw" ); } | tee "$S/BUILD_INFO"
  tar -czf "$DEST/box.tar.gz" -C "$T" mtg-rl
  ( cd "$DEST" && sha256sum box.tar.gz libs/* > SHA256SUMS ); ls -lh "$DEST" ;;
play)
  [ -f organic/kaggle_tee.sh ] && . organic/kaggle_tee.sh
  N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
  LIBDIR=${LIBDIR:-$(dirname "$(realpath "${ORGANIC_LIB:-organic/prebuilt/liborganic.so}")")}
  export LD_LIBRARY_PATH=$LIBDIR:${LD_LIBRARY_PATH:-} GORGE_CARDS=${GORGE_CARDS:-$PWD/gorge-organic/.cards} OPENBLAS_NUM_THREADS=1 GOMAXPROCS=1
  export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_GONET=vec ORGANIC_LEANROW=1 ORGANIC_AVX512=1
  export P_NET=$PWD/$OUT/net.orgw P_GAMES=100000 P_SHARE=-1 P_REPS=32 P_LOOK=8      # -1: the program's own chances, by kind of decision
  mkdir -p "$OUT/games"
  end=$(( $(date +%s) + $(awk "BEGIN {printf \"%d\", ${HOURS:-8.5} * 3600}") ))
  one() {   # set, process number. A crash ends the process, not the session: the next one goes on with new seeds
    local s=$1 j=$2 t=0 seed left rc pool=$PWD/draft-zero/data/gorge/pool.tsv
    [ "$s" = fdn ] || pool=$PWD/draft-zero/data/gorge-mh3/pool.tsv
    while left=$(( end - $(date +%s) )); [ $left -gt "${LEAST:-120}" ]; do
      seed=$(( ${SEED:-1000} + j * 100 + t )); rc=0
      P_POOL=$pool P_OUT=$PWD/$OUT/games/$s-$seed.jsonl P_SEED=$seed P_SECS=$left \
        timeout $(( left + ${TAIL:-1800} )) env -C gorge-organic/organic "$PWD/organic/probe342.bin" -test.run 'TestProbe342$' -test.timeout 0 -test.v || rc=$?
      echo "$s seed $seed ended with $rc"
      t=$(( t + 1 )); [ $t -lt 20 ] || break
    done
  }
  pids=()
  for (( j = 0; j < N; j++ )); do
    s=mh3; [ $(( j % 2 )) != 0 ] || s=fdn
    ( one "$s" "$j" ) 2>&1 | sed -u "s/^/[$s-$j] /" & pids+=($!)
  done
  while kill -0 "${pids[@]}" 2>/dev/null; do   # until the first process has ended; `wait` then waits for the others
    sleep "${BEAT:-300}"
    echo "PROGRESS mh3=$(cat "$OUT"/games/mh3-*.jsonl 2>/dev/null | grep -c '"end"' || true) fdn=$(cat "$OUT"/games/fdn-*.jsonl 2>/dev/null | grep -c '"end"' || true) games"
  done
  wait
  $PY organic/read_342.py "$OUT/games" --out "$OUT/result.json" --least "${LEAST_GAMES:-300}" ;;
read)
  $PY organic/read_342.py "${DIR:-$OUT/games}" --out "${RESULT:-$OUT/result.json}" --least "${LEAST_GAMES:-300}" ;;
*) echo "usage: run_342.sh pack|play|read" >&2; exit 2 ;;
esac

#!/bin/bash
# Exp 340's cheaper test: play on only from the moves that longer thinking changes (experiments/2026-12-25_340_thinking-time.md, section 5).
# Engine: 337's joined engine (tree ba96f435ef) + organic/patches/340-changed-moves.patch, built as one test binary:
#   go test -tags openblas -ldflags="-s -w" -c -o moves340.bin ./organic
#   pack   cloud: the Kaggle package from an unpacked match package (RIG), the binary (BIN) and libraries (LIBS) -> DEST
#   play   Kaggle CPU: one process a core, half on each set, HOURS long; this session's own seeds come from PAIR_START
#   read   every rows file under DIR -> result.json (organic/read_340m.py, fixed before the run)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/340-changed-moves
PLAN=organic/matches/340-c1-limits-16x.json
PY=${PY:-python3}
case "${1:?pack|play|read}" in
pack)
  T=$(mktemp -d /tmp/box340m.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$DEST/libs"
  cp "$LIBS"/libgfortran.so.5 "$LIBS"/libopenblas.so.0 "$LIBS"/liborganic.so "$LIBS"/liborganic-torch.so "$DEST/libs/"   # the runner wants the last two; not used here
  cp -r "$RIG/gorge-organic/.cards" "$S/gorge-organic/.cards"
  cp organic/*.py organic/run_340m.sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  cp "$BIN" "$S/organic/moves340.bin"; chmod +x "$S/organic/moves340.bin"
  { $PY organic/match_sets.py files --plan "$PLAN"; echo "$PLAN"; } > "$T/files.txt"
  while read -r f; do mkdir -p "$S/$(dirname "$f")"; cp -L "$(if [ -e "$f" ]; then echo "$f"; else echo "$RIG/$f"; fi)" "$S/$f"; done < "$T/files.txt"
  mkdir -p "$S/draft-zero/data"; cp -r "$RIG/draft-zero/data/gorge" "$RIG/draft-zero/data/gorge-mh3" "$S/draft-zero/data/"
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=ba96f435ef+340-changed-moves"; echo "mtg_rl=$(git rev-parse HEAD)"
    echo "model=340m"; ( cd "$S/organic" && sha256sum moves340.bin ); } | tee "$S/BUILD_INFO"
  tar -czf "$DEST/box.tar.gz" -C "$T" mtg-rl
  ( cd "$DEST" && sha256sum box.tar.gz libs/* > SHA256SUMS ); ls -lh "$DEST" ;;
play)
  . organic/kaggle_tee.sh
  N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
  a=${PAIR_START:-0}; b=${PAIR_END:-1000}; [ "$b" -gt "$a" ] || { echo "set PAIR_START and PAIR_END (total_pairs 5000 in 5 shards)" >&2; exit 2; }
  SHARD=$(( a / (b - a) ))
  LIBDIR=${LIBDIR:-$(dirname "$(realpath "${ORGANIC_LIB:-organic/prebuilt/liborganic.so}")")}
  export LD_LIBRARY_PATH=$LIBDIR:${LD_LIBRARY_PATH:-} ORGANIC_GONET=vec ORGANIC_AVX512=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=1
  export B_TIMES=16 B_RAW=${B_RAW:-128} B_C=${B_C:-12} B_K=8 B_T=1 B_E=48 ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
  mkdir -p "$OUT/rows"
  for s in fdn mh3; do mkdir -p "/tmp/m340cfg/$s"; $PY organic/moves_340.py cfg --set $s --out "/tmp/m340cfg/$s/cfg.json"; done
  end=$(( $(date +%s) + $(awk "BEGIN {printf \"%d\", ${HOURS:-8.2} * 3600}") ))
  # the first CONTROL_H hours: the check on a known answer (search against no search, see control340), in files named control-*
  mid=$(( $(date +%s) + $(awk "BEGIN {printf \"%d\", ${CONTROL_H:-0.5} * 3600}") ))
  known() {
    local seed=$(( ${SEED:-3410000} + 900000 + SHARD * 1000 + $2 * 100 )) rc=0
    [ $(( mid - $(date +%s) )) -gt 60 ] || return 0
    B_CONTROL=1 B_RAW=8 H_CFG=/tmp/m340cfg/$1/cfg.json H_OUT=$PWD/$OUT/rows/control-$1-$seed.jsonl H_SEED=$seed H_SEC=$(( mid - $(date +%s) )) \
      timeout 5400 organic/moves340.bin -test.run "TestMoves340$" -test.timeout 0 -test.v || rc=$?
    echo "control $1 seed $seed ended with $rc"
  }
  one() {   # set, process number. A crash ends the process, not the session: the next one goes on with new seeds
    local s=$1 j=$2 t=0 seed left
    while left=$(( end - $(date +%s) )); [ $left -gt 120 ]; do
      seed=$(( ${SEED:-3410000} + SHARD * 1000 + j * 100 + t ))
      rc=0
      H_CFG=/tmp/m340cfg/$s/cfg.json H_OUT=$PWD/$OUT/rows/$s-$seed.jsonl H_SEED=$seed H_SEC=$left \
        timeout $(( left + ${TAIL:-2700} )) organic/moves340.bin -test.run "TestMoves340$" -test.timeout 0 -test.v || rc=$?
      echo "$s seed $seed ended with $rc"
      t=$(( t + 1 )); [ $t -lt 20 ] || break
    done
  }
  pids=()
  for (( j = 0; j < N; j++ )); do
    s=fdn; [ $(( j % 2 )) = 0 ] || s=mh3
    ( known "$s" "$j"; one "$s" "$j" ) 2>&1 | sed -u "s/^/[$s-$j] /" & pids+=($!)
  done
  while kill -0 "${pids[@]}" 2>/dev/null; do   # until the first process has ended; `wait` then waits for the others
    sleep "${BEAT:-300}"
    echo "PROGRESS positions=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"s":' || true) games=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"winner"' || true)"
  done
  wait ;;
read)
  mapfile -t C < <(find "${DIR:-$OUT}" -name 'control-*.jsonl' -path '*rows*' | sort)
  mapfile -t F < <(find "${DIR:-$OUT}" -name '*.jsonl' ! -name 'control-*' -path '*rows*' | sort)
  $PY organic/read_340m.py "${C[@]}" --control --out "$OUT/control.json"
  $PY organic/read_340m.py "${F[@]}" --out "$OUT/result.json" ;;
*) echo "usage: run_340m.sh pack|play|read" >&2; exit 2 ;;
esac

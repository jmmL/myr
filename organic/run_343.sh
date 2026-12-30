#!/bin/bash
# Exp 343: does casting instants on its own turn cost our bot games? (experiments/2026-12-25_343_instant-timing.md)
# Engine: 337's joined engine (tree ba96f435ef) + organic/patches/343-hold-instants.patch, built as one test binary:
#   go test -tags openblas -ldflags="-s -w" -c -o hold340.bin ./organic
#   pack   cloud: the Kaggle package from an unpacked match package (RIG), the binary (BIN), libraries (LIBS) and MH3's opening rule (OR3) -> DEST
#   play   Kaggle CPU: one process a core, half on each set, HOURS long; this session's own seeds come from PAIR_START
#   read   every rows file under DIR -> result.json (organic/read_343.py, fixed before the run)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/343-instant-timing
PY=${PY:-python3}
case "${1:?pack|play|read}" in
pack)
  T=$(mktemp -d /tmp/box343.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$DEST/libs"
  cp "$LIBS"/libgfortran.so.5 "$LIBS"/libopenblas.so.0 "$LIBS"/liborganic.so "$LIBS"/liborganic-torch.so "$DEST/libs/"   # the runner wants the last two; not used here
  cp -r "$RIG/gorge-organic/.cards" "$S/gorge-organic/.cards"
  cp organic/*.py organic/run_343.sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  cp "$BIN" "$S/organic/hold340.bin"; chmod +x "$S/organic/hold340.bin"
  for f in organic/runs/305-crown-206/final/net.orgw organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json \
           organic/runs/301-mh3-joint-more/K2/final.orgw organic/runs/200-mulligan/bottom_fit/bottom_rule.json; do
    mkdir -p "$S/$(dirname "$f")"; cp -L "$RIG/$f" "$S/$f"
  done
  mkdir -p "$S/organic/runs/313-mh3-opening/mh3-k2"; cp "$OR3" "$S/organic/runs/313-mh3-opening/mh3-k2/open_rule_3950f871bf45.json"
  mkdir -p "$S/draft-zero/data"; cp -r "$RIG/draft-zero/data/gorge" "$RIG/draft-zero/data/gorge-mh3" "$S/draft-zero/data/"
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=ba96f435ef+343-hold-instants"; echo "mtg_rl=$(git rev-parse HEAD)"
    echo "model=343"; ( cd "$S/organic" && sha256sum hold340.bin ); } | tee "$S/BUILD_INFO"
  tar -czf "$DEST/box.tar.gz" -C "$T" mtg-rl
  ( cd "$DEST" && sha256sum box.tar.gz libs/* > SHA256SUMS ); ls -lh "$DEST" ;;
play)
  . organic/kaggle_tee.sh
  N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
  a=${PAIR_START:-0}; b=${PAIR_END:-1000}; [ "$b" -gt "$a" ] || { echo "set PAIR_START and PAIR_END (total_pairs 5000 in 5 shards)" >&2; exit 2; }
  SHARD=$(( a / (b - a) ))
  LIBDIR=${LIBDIR:-$(dirname "$(realpath "${ORGANIC_LIB:-organic/prebuilt/liborganic.so}")")}
  export LD_LIBRARY_PATH=$LIBDIR:${LD_LIBRARY_PATH:-} ORGANIC_GONET=vec ORGANIC_AVX512=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=1
  export H_RAW=64 H_C=2 H_K=16 H_T=3 H_E=16
  mkdir -p "$OUT/rows"
  for s in fdn mh3; do mkdir -p "/tmp/h340cfg/$s"; $PY organic/hold_343.py cfg --set $s --root "$PWD" --out "/tmp/h340cfg/$s/cfg.json"; done
  end=$(( $(date +%s) + $(awk "BEGIN {printf \"%d\", ${HOURS:-8.5} * 3600}") ))
  one() {   # set, process number. A crash ends the process, not the session: the next one goes on with new seeds
    local s=$1 j=$2 t=0 seed left
    while left=$(( end - $(date +%s) )); [ $left -gt 120 ]; do
      seed=$(( ${SEED:-340000} + SHARD * 1000 + j * 100 + t ))
      rc=0
      H_CFG=/tmp/h340cfg/$s/cfg.json H_OUT=$PWD/$OUT/rows/$s-$seed.jsonl H_SEED=$seed H_SEC=$left \
        timeout $(( left + ${TAIL:-2700} )) organic/hold340.bin -test.run "TestHold340$" -test.timeout 0 -test.v || rc=$?
      echo "$s seed $seed ended with $rc"
      t=$(( t + 1 )); [ $t -lt 20 ] || break
    done
  }
  pids=()
  for (( j = 0; j < N; j++ )); do
    s=fdn; [ $(( j % 2 )) = 0 ] || s=mh3
    ( one "$s" "$j" ) 2>&1 | sed -u "s/^/[$s-$j] /" & pids+=($!)
  done
  while kill -0 "${pids[@]}" 2>/dev/null; do   # until the first process has ended; `wait` then waits for the others
    sleep "${BEAT:-300}"
    echo "PROGRESS positions=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"card"' || true) games=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"winner"' || true)"
  done
  wait ;;
read)
  mapfile -t F < <(find "${DIR:-$OUT}" -name '*.jsonl' -path '*rows*' | sort)
  $PY organic/read_343.py "${F[@]}" --out "$OUT/result.json" ;;
*) echo "usage: run_343.sh pack|play|read" >&2; exit 2 ;;
esac

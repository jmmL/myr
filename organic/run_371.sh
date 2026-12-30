#!/bin/bash
# Exp 371: does c1 cast too early? Its main-phase casts are played on both ways, before and after combat (experiments/2026-12-28_371_before-or-after-combat.md).
# Engine: 337's joined engine (tree ba96f435ef), as in c1's matches, + organic/patches/340-changed-moves.patch + 371-after-combat.patch, built as one test binary:
#   go test -tags openblas -ldflags="-s -w" -c -o after371.bin ./organic
#   pack   cloud: the Kaggle package from an unpacked match package (RIG), the binary (BIN) and libraries (LIBS) -> DEST
#   play   Kaggle CPU: one process a core, 7 of the 20 on Foundations and 13 on MH3 (its games take longer), HOURS long; this session's own seeds come from PAIR_START
#   read   every rows file under DIR -> result.json (organic/read_371.py, fixed before the run)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/371-after-combat
PLAN=organic/matches/340-c1-limits-16x.json
PY=${PY:-python3}
case "${1:?pack|play|read}" in
pack)
  T=$(mktemp -d /tmp/box371.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$DEST/libs"
  cp "$LIBS"/libgfortran.so.5 "$LIBS"/libopenblas.so.0 "$LIBS"/liborganic.so "$LIBS"/liborganic-torch.so "$DEST/libs/"   # the runner wants the last two; not used here
  cp -r "$RIG/gorge-organic/.cards" "$S/gorge-organic/.cards"
  cp organic/*.py organic/run_371.sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  cp "$BIN" "$S/organic/after371.bin"; chmod +x "$S/organic/after371.bin"
  { $PY organic/match_sets.py files --plan "$PLAN"; echo "$PLAN"; echo organic/after_371_kinds.json; echo organic/formats.json; echo organic/boosters/FDN.tsv; echo organic/boosters/MH3.tsv; } > "$T/files.txt"
  while read -r f; do mkdir -p "$S/$(dirname "$f")"; cp -L "$(if [ -e "$f" ]; then echo "$f"; else echo "$RIG/$f"; fi)" "$S/$f"; done < "$T/files.txt"
  mkdir -p "$S/draft-zero/data"; cp -r "$RIG/draft-zero/data/gorge" "$RIG/draft-zero/data/gorge-mh3" "$S/draft-zero/data/"
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=ba96f435ef+340-changed-moves+371-after-combat"; echo "mtg_rl=$(git rev-parse HEAD)"
    echo "model=371"; ( cd "$S/organic" && sha256sum after371.bin ); } | tee "$S/BUILD_INFO"
  tar -czf "$DEST/box.tar.gz" -C "$T" mtg-rl
  ( cd "$DEST" && sha256sum box.tar.gz libs/* > SHA256SUMS ); ls -lh "$DEST" ;;
play)
  . organic/kaggle_tee.sh
  N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
  a=${PAIR_START:-0}; b=${PAIR_END:-1000}; [ "$b" -gt "$a" ] || { echo "set PAIR_START and PAIR_END (total_pairs 5000 in 5 shards)" >&2; exit 2; }
  SHARD=$(( a / (b - a) ))
  LIBDIR=${LIBDIR:-$(dirname "$(realpath "${ORGANIC_LIB:-organic/prebuilt/liborganic.so}")")}
  export LD_LIBRARY_PATH=$LIBDIR:${LD_LIBRARY_PATH:-} ORGANIC_GONET=vec ORGANIC_AVX512=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=1
  export H_RAW=${H_RAW:-24} H_C=${H_C:-8} H_K=8 H_T=0 H_E=32 ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
  mkdir -p "$OUT/rows"
  for s in fdn mh3; do mkdir -p "/tmp/c371/$s"; $PY organic/moves_340.py cfg --set $s --plan "$PLAN" --out "/tmp/c371/$s/cfg.json"; done
  $PY organic/after_371.py kinds --out /tmp/c371/kinds.json; export H_KINDS=/tmp/c371/kinds.json
  end=$(( $(date +%s) + $(awk "BEGIN {printf \"%d\", ${HOURS:-8.2} * 3600}") ))
  one() {   # set, process number. A crash ends the process, not the session: the next one goes on with new seeds
    local s=$1 j=$2 t=0 seed left
    while left=$(( end - $(date +%s) )); [ $left -gt 120 ]; do
      seed=$(( ${SEED:-3710000} + SHARD * 1000 + j * 100 + t ))
      rc=0
      H_CFG=/tmp/c371/$s/cfg.json H_OUT=$PWD/$OUT/rows/$s-$seed.jsonl H_SEED=$seed H_SEC=$left \
        timeout $(( left + ${TAIL:-2700} )) organic/after371.bin -test.run "TestAfter371$" -test.timeout 0 -test.v || rc=$?
      echo "$s seed $seed ended with $rc"
      t=$(( t + 1 )); [ $t -lt 20 ] || break
    done
  }
  pids=()
  for (( j = 0; j < N; j++ )); do
    s=mh3; [ $(( (SHARD * N + j) % 3 )) != 0 ] || s=fdn
    ( one "$s" "$j" ) 2>&1 | sed -u "s/^/[$s-$j] /" & pids+=($!)
  done
  while kill -0 "${pids[@]}" 2>/dev/null; do   # until the first process has ended; `wait` then waits for the others
    sleep "${BEAT:-300}"
    echo "PROGRESS positions=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"kind"' || true) games=$(cat "$OUT"/rows/*.jsonl 2>/dev/null | grep -c '"winner"' || true)"
  done
  wait ;;
read)
  mapfile -t F < <(find "${DIR:-$OUT}" -name '*.jsonl' -path '*rows*' | sort)
  $PY organic/read_371.py "${F[@]}" --out "$OUT/result.json" ;;
*) echo "usage: run_371.sh pack|play|read" >&2; exit 2 ;;
esac

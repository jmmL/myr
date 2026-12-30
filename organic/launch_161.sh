#!/bin/bash
# Exp 161: replay of 133's deciding match (a6 = 098 arm J vs a5, both on the cheap play-out search) on a library
# with the encoder leak fix (exp 122/146; Codex 1df0a64173), so the crown is measured without private card identities
# in the inputs. Same 1,000 held-out pairs (seed 21330) and settings as 133; only the library differs:
# organic/liborganic-161.dylib = gorge-organic 6a5370a2b9 (133's engine) + the encoder fix files only (see the report).
#   bash organic/launch_161.sh smoke   # 2 pairs, one process: checks the library loads and plays
#   bash organic/launch_161.sh main    # 1,000 pairs, 4 processes (the Mac's measured best, 133/memory rule)
# Resumable: playout_eval saves every 25 pairs and skips saved pairs with the same tag.
set -euo pipefail
cd "$(dirname "$0")/.."
export ORGANIC_LIB=organic/liborganic-161.dylib
OUT=organic/runs/161-crown-replay
mkdir -p "$OUT"
A6=organic/runs/098-judge-credit/kaggle/J/final
A5=organic/runs/080-a5/L/final
want=4262ffc0005e3faab0f2ae96f5482cf155fa65226796ddc1324324486a986787
got=$(shasum -a 256 "$ORGANIC_LIB" | cut -d' ' -f1)
[ "$got" = "$want" ] || { echo "library hash $got, expected $want"; exit 2; }
play() { # tag start end hours
  nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py \
    --ckpt "$A6.pt" --go "$A6.orgw" --playout 144 --vs playout --opp-playout 144 --opp-ckpt "$A5.pt" --opp-go "$A5.orgw" \
    --stop-z 2 --stop-eq 0.005 --stop-step 8 --opp-stop-z 2 --opp-stop-eq 0.005 \
    --rows 128 --tau 0.02 --turns 2 --depth 40 --opp-turns 2 --opp-depth 40 --cap 16 --go-threads 1 --threads 1 \
    --pairs 1000 --start-pair "$2" --end-pair "$3" --chunk 25 --seed 21330 --hours "$4" --out "$OUT" --tag "$1" \
    > "$OUT/$1.log" 2>&1
}
case "${1:-}" in
  smoke) play smoke 0 2 0.5 ;;
  main)
    for r in 0-250 250-500 500-750 750-1000; do play "A6vA5-${r}" "${r%-*}" "${r#*-}" "${HOURS:-6}" & done
    wait ;;
  *) echo "usage: $0 smoke|main"; exit 2 ;;
esac

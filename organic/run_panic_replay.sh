#!/bin/bash
# Replays saved crash records (PANIC_REPLAY log lines, one JSON a line in RECS) on an engine worktree with TestPanicReplay, each in its
# own process: does the crash still happen there? Small: one core, about 1.2 GB for the build. Only started by the queue.
#   WT=wt-arena-next RECS=organic/runs/arena-next/panic-replay/records.jsonl bash organic/run_panic_replay.sh
set -uo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD
WT=$ROOT/${WT:-wt-arena-next}; RECS=$ROOT/${RECS:-organic/runs/arena-next/panic-replay/records.jsonl}; OUT=$(dirname "$RECS")
export GOWORK=off GOFLAGS=-p=1 GOTOOLCHAIN=go1.27.4 GOMAXPROCS=1 GOMEMLIMIT=900MiB
echo "engine $(git -C "$WT" log -1 --format='%h %s')"
(cd "$WT" && nice -n 15 go test -c -o "$OUT/organic.test" ./organic) || exit 1
: > "$OUT/results.tsv"; n=$(grep -c . "$RECS"); cd "$WT/organic"
for i in $(seq 1 "$n"); do
  for mull in 6 0 2; do   # the record doesn't say how many mulligans were allowed: take the first count under which its moves fit, or 2
    RP_FILE=$RECS RP_LINE=$i RP_MULL=$mull RP_ROOT=$ROOT nice -n 15 "$OUT/organic.test" -test.run '^TestPanicReplay$' -test.v > "$OUT/r$i.log" 2>&1
    if grep -q 'without a panic' "$OUT/r$i.log"; then v="no crash"
    elif grep -q 'panic after' "$OUT/r$i.log"; then v="still crashes"
    elif grep -q 'desync' "$OUT/r$i.log"; then v="moves no longer fit"
    else v="other"; fi
    [ "$v" = "moves no longer fit" ] || break
  done
  printf '%s\t%s\t%s\t%s\n' "$i" "$v" "$mull" "$(grep -m1 -oE '(panic after|move [0-9]+|replayed|FAIL|panic:).{0,150}' "$OUT/r$i.log")" >> "$OUT/results.tsv"
done
rm -f "$OUT/organic.test"; cut -f2 "$OUT/results.tsv" | sort | uniq -c

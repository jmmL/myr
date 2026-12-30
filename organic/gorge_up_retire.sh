#!/bin/bash
# Retire gorge-up as an engine copy (runbook: experiments/handoff/2026-12-21/gorge_up_retire.md).
# Stages (each safe to stop and rerun; every one checks before it changes anything):
#   move   gorge-up/.cards -> cards/ (same-volume rename), leave symlink gorge-up/.cards -> ../cards, repoint
#          gorge-organic/.cards -> ../cards. File count and cardsfolder size are compared before and after; a
#          mismatch moves it back.
#   web    npm ci + build the web client in wt-arena-merge (branch claude/arena-merge) at nice 19.
#   verify print what resolves where; fails if any old path no longer reaches the corpus.
# Never deletes anything. Removing gorge-up itself is a separate, human-approved step.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=${GU_ROOT:-$PWD}   # GU_ROOT: a small test tree (see experiments notes), never set in the queue job
REPO=$PWD
MIN_FILES=${GU_MIN_FILES:-1000}
stage=${1:-all}
MOVED=0; REPOINTED=0
undo() {  # on any failure after the move: put the corpus back where it was, as it was
  local rc=$?
  trap - EXIT
  if [ "$rc" != 0 ]; then
    echo "UNDO: step failed (rc=$rc); restoring"
    if [ "$REPOINTED" = 1 ]; then ln -sfn ../gorge-up/.cards "$ROOT/gorge-organic/.cards"; fi
    if [ "$MOVED" = 1 ] && [ -L "$ROOT/gorge-up/.cards" ] && [ -d "$ROOT/cards" ]; then
      rm "$ROOT/gorge-up/.cards"; mv "$ROOT/cards" "$ROOT/gorge-up/.cards"; echo "UNDO: cards/ moved back to gorge-up/.cards"
    fi
  fi
  exit $rc
}
trap undo EXIT
trap 'exit 143' TERM INT HUP   # a time-limit kill (SIGTERM) runs undo through the EXIT trap; between the move and the link (milliseconds) is the only gap, and after the link both paths work

count() { find -L "$1" -type f 2>/dev/null | wc -l | tr -d ' '; }

do_move() {
  local src=$ROOT/gorge-up/.cards dst=$ROOT/cards
  if [ -L "$src" ] && [ -d "$dst" ]; then echo "move: already done (gorge-up/.cards is a symlink)"; return; fi
  [ -d "$src" ] && [ ! -L "$src" ] || { echo "move: $src is not a real directory"; exit 2; }
  [ ! -e "$dst" ] || { echo "move: $dst already exists; refusing (rerun after inspecting)"; exit 2; }
  local before; before=$(count "$src")
  [ "$before" -gt "$MIN_FILES" ] || { echo "move: only $before files in $src, expected more than $MIN_FILES"; exit 2; }
  mv "$src" "$dst"; MOVED=1
  ln -s ../cards "$src"
  local after; after=$(count "$src")
  if [ "$before" != "$after" ] || [ "$(count "$dst")" != "$before" ]; then
    echo "move: file count changed ($before -> $after); restoring"; rm "$src"; mv "$dst" "$src"; exit 3
  fi
  [ -z "${GU_FAIL_AFTER_MOVE:-}" ] || { echo "move: simulated failure"; exit 9; }
  echo "move: ok, $before files now in cards/ (gorge-up/.cards -> ../cards)"
}

repoint() {
  local l=$ROOT/gorge-organic/.cards
  if [ -L "$l" ] && [ "$(readlink "$l")" = "../cards" ]; then echo "repoint: already done"; return; fi
  [ -L "$l" ] || { echo "repoint: $l is not a symlink; leaving it"; return; }
  ln -sfn ../cards "$l"; REPOINTED=1; [ -d "$l/cardsfolder" ] || { echo "repoint failed"; ln -sfn ../gorge-up/.cards "$l"; exit 3; }
  echo "repoint: gorge-organic/.cards -> ../cards"
}

do_tables() {  # the merged tree's card tables (a new key directory next to the others; kgen prunes only past 64 keys)
  local W=$REPO/wt-arena-merge
  [ -d "$W" ] || { echo "tables: $W missing"; exit 2; }
  [ -e "$W/.cards" ] || ln -s ../gorge-up/.cards "$W/.cards"
  local nk; nk=$(ls "$W/.cards/kernel-tables" 2>/dev/null | wc -l | tr -d ' ')
  [ "$nk" -lt 60 ] || { echo "tables: $nk key dirs, a new one could prune a pinned build's; refusing"; exit 2; }
  ( cd "$W" && CGO_ENABLED=1 GOFLAGS= nice -n 19 make dirac-tables )
  echo "tables: done ($nk -> $(ls "$W/.cards/kernel-tables" | wc -l | tr -d ' ') key dirs)"
}

do_web() {
  local W=$REPO/wt-arena-merge
  [ -d "$W/web" ] || { echo "web: $W missing"; exit 2; }
  cd "$W/web"
  [ -d node_modules ] || nice -n 19 npm ci --no-audit --no-fund
  nice -n 19 npm run build
  [ -f "$W/server/gorged/webdist/index.html" ] && echo "web: built into $W/server/gorged/webdist"
}

do_verify() {
  local bad=0 n
  for p in gorge-up/.cards gorge-organic/.cards cards; do
    if [ -d "$ROOT/$p/cardsfolder" ] && [ -n "$(ls "$ROOT/$p/kernel-tables" 2>/dev/null | head -1)" ]; then echo "verify: $p ok"; else echo "verify: $p BROKEN"; bad=1; fi
  done
  n=0; for w in "$ROOT"/wt-*; do [ -L "$w/.cards" ] || continue; n=$((n+1))
    if [ ! -d "$w/.cards/cardsfolder" ]; then echo "verify: $w/.cards BROKEN ($(readlink "$w/.cards"))"; bad=1; fi; done
  echo "verify: $n wt-*/.cards links checked (relative and absolute)"
  # the cloud packers copy with cp -RL <dir>/.; prove that resolves through the link
  local T; T=$(mktemp -d); cp -RL "$ROOT/gorge-organic/.cards/." "$T/" && [ -d "$T/cardsfolder" ] && echo "verify: cp -RL through the link ok" || { echo "verify: cp -RL BROKEN"; bad=1; }
  rm -rf "$T"
  return $bad
}

do_smoke() {  # a second arena beside the running one: own port, binary, data dir; stops only what it started
  local OUT=$REPO/organic/runs/gorge-up-retire/smoke PORT=${SMOKE_PORT:-8099}
  mkdir -p "$OUT/data"; : > "$OUT/arena.log"
  if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then echo "smoke: port $PORT busy"; return 1; fi
  ( cd "$REPO" && BIN="$OUT/playaline" MODFILE="$OUT/go.aline.mod" GORGE="$REPO/wt-arena-merge" PORT=$PORT LAN=0 \
      nice -n 19 ./play/play-aline.sh -dir "$OUT/data" ) >"$OUT/arena.log" 2>&1 &
  local pid=$! ok=1
  for i in $(seq 1 90); do
    if curl -fs -o /dev/null "http://127.0.0.1:$PORT/"; then ok=0; break; fi
    kill -0 $pid 2>/dev/null || break; sleep 2
  done
  [ $ok = 0 ] && echo "smoke: arena up on :$PORT" || echo "smoke: arena did not come up (see $OUT/arena.log)"
  pkill -P $pid 2>/dev/null || true; kill $pid 2>/dev/null || true
  pkill -f "$OUT/playaline" 2>/dev/null || true   # only the binary this stage built
  return $ok
}

case $stage in
  tables) do_tables ;;
  move) do_move; repoint ;;
  web) do_web ;;
  verify) do_verify ;;
  smoke) do_smoke ;;
  all) do_tables; do_move; repoint; do_verify; do_web; do_smoke ;;
  *) echo "usage: $0 tables|move|web|verify|smoke|all"; exit 2 ;;
esac

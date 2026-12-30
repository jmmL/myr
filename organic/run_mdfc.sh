#!/bin/bash
# MH3 arena options (21 Dec 2026, experiments/notes/2026-12-21_mdfc-arena-options.md): a modal DFC's land back face
# (Boggart Trawler) was hidden behind the hand card's CAST chip and named as the front; a cast through an alternative
# cost (Flare of Malice's sacrifice) carried the plain cast's label. dirac offered both all along: arena only.
#   bash organic/run_mdfc.sh apply-arena  # job mdfc-arena (local-light): git am organic/patches/mdfc-arena.patch onto
#                                         # wt-arena-mh3 (gorge claude/arena-mh3 56a6e0f885), push private
#                                         # gorge/claude/arena-mh3; apply organic/patches/mdfc-web.patch to gorge-up's
#                                         # web (commit those 2 files only) and rebuild the web client
#   bash organic/run_mdfc.sh apply-scen   # job mdfc-scen (local-light, after 284b-apply): worktree wt-mdfc = wt-284b +
#                                         # organic/patches/mdfc-scen.patch (scenario suite + cast/alt offer key),
#                                         # push private gorge/claude/mdfc-scen
#   bash organic/run_mdfc.sh check-arena  # job mdfc-check-arena (2 cores, ~10 min): adapter label tests + the MH3
#                                         # option sweep on wt-arena-mh3
#   bash organic/run_mdfc.sh check-scen   # job mdfc-check-scen (2 cores, ~5 min): cardcov + scenario suite on wt-mdfc
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; OUT=$ROOT/organic/runs/mdfc-arena-options; mkdir -p "$OUT"
ARENA=$ROOT/wt-arena-mh3; UP=$ROOT/gorge-up; WT=$ROOT/wt-mdfc; B284=$ROOT/wt-284b
AMARK="arena: modal DFC land faces and alternative-cost casts are told apart"
SMARK="MH3 modal DFC land faces, Flare alternative costs"
N=${CORES:-2}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
gam() { git -C "$1" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q "$2" || { git -C "$1" am --abort; echo "git am failed in $1: left as it was" >&2; exit 1; }; }

case "${1:?apply-arena|apply-scen|check-arena|check-scen}" in
  apply-arena)
    paths="dirac/adapter web/src/components/HandFan.svelte web/src/components/HandFan.svelte.test.ts"
    if git -C "$ARENA" log --oneline -10 | grep -F "$AMARK" >/dev/null; then
      echo "arena fix already on wt-arena-mh3"
    else
      git -C "$ARENA" merge-base --is-ancestor 56a6e0f885 HEAD || { echo "wt-arena-mh3 lacks 56a6e0f885" >&2; exit 1; }
      [ -z "$(git -C "$ARENA" status --porcelain -- $paths)" ] || { echo "wt-arena-mh3 has edits under $paths" >&2; exit 1; }
      gam "$ARENA" "$ROOT/organic/patches/mdfc-arena.patch"
      for i in 1 2 3 4; do git -C "$ARENA" push private HEAD:refs/heads/gorge/claude/arena-mh3 && break || sleep $((i*10)); done
    fi
    git -C "$ARENA" log --oneline -2
    # the web client play-aline.sh serves is built in gorge-up (dirac-local): mdfc-web.patch is two commits on
    # dirac-local 073a796e96 (the worded cast chips commit the arena branch has, then the hand fan fix)
    W="web/src/components/HandFan.svelte web/src/components/HandFan.svelte.test.ts web/src/components/HandFan.geometry.ts"
    if grep -q "isCastVariant" "$UP/web/src/components/HandFan.svelte"; then
      echo "hand fan fix already in gorge-up"
    else
      git -C "$UP" merge-base --is-ancestor 073a796e96 HEAD || { echo "gorge-up lacks dirac-local 073a796e96: not touched" >&2; exit 1; }
      [ -z "$(git -C "$UP" status --porcelain -- $W)" ] || { echo "gorge-up has edits under $W: not touched" >&2; exit 1; }
      git -C "$UP" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$ROOT/organic/patches/mdfc-web.patch" \
        || { git -C "$UP" am --abort; echo "web patch does not apply to gorge-up: left as it was" >&2; exit 1; }
      git -C "$UP" log --oneline -2
    fi
    cd "$UP/web"
    [ -d node_modules ] || npm ci --no-audit --no-fund
    npm run build > "$OUT/web_build.log" 2>&1 || { tail -30 "$OUT/web_build.log"; exit 1; }
    tail -3 "$OUT/web_build.log"
    echo "restart the arena (play/play-aline.sh) to pick up the adapter labels and the new web client"
    ;;
  apply-scen)
    if [ -d "$WT" ] && git -C "$WT" log --oneline -5 | grep -F "$SMARK" >/dev/null; then
      echo "scenario commit already on wt-mdfc"
    else
      [ -d "$B284" ] && git -C "$B284" log --oneline -3 | grep "exp 284b" >/dev/null || { echo "wt-284b (284b-apply) missing" >&2; exit 1; }
      [ -d "$WT" ] || git -C "$B284" worktree add --detach "$WT" HEAD
      gam "$WT" "$ROOT/organic/patches/mdfc-scen.patch"
    fi
    git -C "$WT" branch -f claude/mdfc-scen HEAD
    for i in 1 2 3 4; do git -C "$WT" push private HEAD:refs/heads/gorge/claude/mdfc-scen && break || sleep $((i*10)); done
    [ -e "$WT/.cards" ] || ln -s "$UP/.cards" "$WT/.cards"
    git -C "$WT" log --oneline -3
    ;;
  check-arena)
    export GOWORK=off GOMAXPROCS=$N
    cd "$ARENA"
    git log --oneline -1
    nice -n 5 make dirac-tables > "$OUT/tables_arena.log" 2>&1 || { tail -20 "$OUT/tables_arena.log"; exit 1; }
    DIRAC_ROUTES_OUT="$OUT/mh3_routes.tsv" nice -n 5 go test -count=1 -timeout 30m \
      -run 'TestModalLandAndAltCostLabels|TestCharmModeLabelsFollowTheKernelMode|TestHandAbilityLabelsNameTheAbility|TestMH3OptionsTellApart' -v ./dirac/adapter \
      | grep -E "^(---|ok|FAIL|PASS)|_test.go" | tail -40
    ;;
  check-scen)
    export GOWORK=off GOMAXPROCS=$N
    cd "$WT"
    git log --oneline -1
    nice -n 5 make dirac-tables > "$OUT/tables_scen.log" 2>&1 || { tail -20 "$OUT/tables_scen.log"; exit 1; }
    nice -n 5 go test -count=1 ./testkit/cardcov ./dirac/oracle/scensuite
    nice -n 5 go run ./dirac/oracle/cmd/scenbridge -suite -out "$OUT/suite.tsv" | tail -3
    ;;
esac

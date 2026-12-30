#!/usr/bin/env bash
# Battlesphere has one codebase and two versions: the Mac's server (play-aline.sh, port 8081) and the web page that works
# offline (https://jmml.github.io/battlesphere/). This makes the web version from what play/battlesphere.json names.
#
#   play/battlesphere.sh all       engine, check, webcheck, decks, build, test and site, one after the other: the usual way to a release
#   play/battlesphere.sh engine    the engine commit of battlesphere.json, its cards, card tables and page packages
#   play/battlesphere.sh check     the two versions agree (seconds, no build)
#   play/battlesphere.sh webcheck  web lint, type-check, ESLint rule tests and prompt geometry tests
#   play/battlesphere.sh decks     every pairing of the lobby decks starts and ends (80 s; ROUNDS=12 for new decks: 16 minutes)
#   play/battlesphere.sh cards     after the engine got new cards: a place for them in the bots' networks, named in
#                                  battlesphere.json (build stops without it). Needs torch and the bots' checkpoints
#   play/battlesphere.sh build     the web version, into $OUT
#   play/battlesphere.sh test      whole games in a browser: online, offline, an update with a game in progress
#   play/battlesphere.sh site      the build into $SITE, scanned and committed there. It never pushes: read the diff, then
#                                  git -C $SITE push origin main
#   play/battlesphere.sh status    what is published, and what this folder would publish
#
# ENGINE  checkout of the engine to use (default ../battlesphere-engine beside this repository). For a commit of top/main it holds
#         the whole repository, and the engine is its folder gorge-organic
# DATA    folder with the bots' files at the paths of battlesphere.json (default: this repository, which has them on the Mac;
#         in the cloud unpack shared/webapp-build/bot-files.tar.gz)
# OUT     default ../battlesphere-build        SITE  clone of the public site's repository, default ../battlesphere
# PYTHON  a Python with torch, for cards (default: the one the Mac's server uses)
# Needs Go, Node, clang with wasm-ld, Python 3 and Playwright's Chromium.
set -euo pipefail
PLAY="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$PLAY/.." && pwd)"
BESIDE="$(dirname "$ROOT")"
ENGINE="${ENGINE:-$BESIDE/battlesphere-engine}"
DATA="${DATA:-$ROOT}"
OUT="${OUT:-$BESIDE/battlesphere-build}"
SITE="${SITE:-$BESIDE/battlesphere}"
REMOTE="${REMOTE:-$(git -C "$ROOT" remote | grep -x private || echo origin)}" # the private repository, which the Mac calls "private"
field() { python3 -c "import json; print(json.load(open('$PLAY/battlesphere.json'))$1)"; }
COMMIT="$(field "['engine']['commit']")"
say() { echo "== $*" >&2; }
CHECKOUT="$ENGINE"
inside() { # the engine is a folder of the repository since it moved into top/main; before, it was all of it
  ENGINE="$CHECKOUT"; [ ! -f "$CHECKOUT/gorge-organic/go.mod" ] || ENGINE="$CHECKOUT/gorge-organic"
}
inside
at_commit() {
  [ "$(git -C "$ENGINE" rev-parse HEAD 2>/dev/null)" = "$COMMIT" ] || { echo "$ENGINE is not at $COMMIT: run play/battlesphere.sh engine" >&2; exit 1; }
  [ -z "$(git -C "$ENGINE" status --porcelain)" ] || { echo "$ENGINE has uncommitted changes: commit them, and name the commit in battlesphere.json" >&2; exit 1; }
}

engine() {
  say "engine $COMMIT"
  git -C "$ROOT" cat-file -e "$COMMIT^{commit}" 2>/dev/null || git -C "$ROOT" fetch -q "$REMOTE" "$(field "['engine']['branch']")"
  git -C "$ROOT" cat-file -e "$COMMIT^{commit}" 2>/dev/null || { echo "the engine commit is not on $REMOTE's $(field "['engine']['branch']"): push it there" >&2; exit 1; }
  [ -e "$CHECKOUT" ] || git -C "$ROOT" worktree add -q --detach "$CHECKOUT" "$COMMIT"
  [ -z "$(git -C "$CHECKOUT" status --porcelain)" ] || { echo "$CHECKOUT has uncommitted changes" >&2; exit 1; }
  [ "$(git -C "$CHECKOUT" rev-parse HEAD)" = "$COMMIT" ] || git -C "$CHECKOUT" checkout -q --detach "$COMMIT"
  inside
  (cd "$ENGINE" && make fetch-cards compile-cards dirac-tables)
  [ -z "$(git -C "$ENGINE" status --porcelain)" ] || { echo "making the card tables changed tracked files" >&2; exit 1; }
  (cd "$ENGINE/web" && { [ -L node_modules ] || { [ -f node_modules/.package-lock.json ] && [ ! package-lock.json -nt node_modules/.package-lock.json ]; } || npm ci; })
}

check() {
  say "the two versions agree"
  python3 -m unittest -q "$PLAY/test_battlesphere.py"
  node --test "$PLAY"/webapp/test/*.test.js >/dev/null || { node --test "$PLAY"/webapp/test/*.test.js; exit 1; }
}

webcheck() {
  at_commit
  say "web lint, type-check and geometry tests"
  (cd "$ENGINE/web" && npm run lint && npm run check && npx vitest run src/test/eslint-rules.test.ts src/components/PromptDock.geometry.test.ts src/components/AttackTrails.geometry.test.ts)
}

decks() {
  at_commit
  say "lobby decks: every pairing starts and ends"
  python3 "$PLAY/lobby_games.py" --engine "$ENGINE" --rounds "${ROUNDS:-1}"
}

aline() { # tests of play/aline against the engine
  local mod rc=0; mod="$(mktemp -d)"
  sed "s#=> ../../gorge-organic#=> $ENGINE#" "$PLAY/aline/go.mod" > "$mod/go.mod"
  (cd "$PLAY/aline" && DATA="$DATA" GORGE_CARDS="$ENGINE/.cards" go test -tags exp310,exp297 -modfile="$mod/go.mod" -count=1 -run "$1" .) || rc=$?
  rm -r "$mod"
  return $rc
}

cards() {
  at_commit
  DATA="$(cd "$DATA" && pwd)"
  local tmp out py="${PYTHON:-$ROOT/draft-zero/.venv/bin/python}"
  "$py" -c 'import torch, numpy' || { echo "PYTHON needs torch and numpy (in the cloud: a venv with pip install torch==2.5.1 numpy)" >&2; exit 1; }
  tmp="$(mktemp -d)"
  # New places for cards are refused; cards that the engine describes in a new way are for a person to look at first.
  if ! out="$(CHANGED="$tmp/changed" aline CardsAsTrained 2>&1)" && { [ ! -f "$tmp/changed" ] || { [ -s "$tmp/changed" ] && [ -z "${ACCEPT:-}" ]; }; }; then
    echo "$out" >&2; exit 1
  fi
  say "networks"
  (cd "$ENGINE" && go build -trimpath -buildvcs=false -buildmode=c-shared -o "$tmp/liborganic" ./organic/cmd/liborganic)
  "$py" "$PLAY/widen_bots.py" --engine "$ENGINE" --lib "$tmp/liborganic" --data "$DATA" --changed "$tmp/changed"
  rm -r "$tmp"
  LIST=write aline CardsAsTrained
  git -C "$ROOT" status --short -- play >&2
  echo "commit battlesphere.json and play/cards-read. A new network is not in git: put it where the other bots' files are (the Mac, bot-files.tar.gz)" >&2
}

build() {
  at_commit
  DATA="$(cd "$DATA" && pwd)"
  say "bots' settings, as in their matches, and their cards, as in the engine"
  aline 'C1|Cards'
  say "its games: every menu, choice and search as in the evaluator (the browser tests do the same with the build)"
  ORGANIC_GONET=cloop aline Parity
  say "card facts, as the Mac's server gives them"
  ENGINE="$ENGINE" node --test "$PLAY/webapp/test/facts.test.js" >/dev/null || { ENGINE="$ENGINE" node --test "$PLAY/webapp/test/facts.test.js"; exit 1; }
  say "build into $OUT"
  [ ! -e "$OUT" ] || [ -f "$OUT/battlesphere/engine.json" ] || { echo "$OUT is there and is not an earlier build" >&2; exit 1; }
  rm -rf "$OUT.new"; mkdir -p "$OUT.new"
  ENGINE="$ENGINE" DATA="$DATA" OUT="$OUT.new/battlesphere" "$PLAY/webapp/build.sh"
  rm -rf "$OUT"; mv "$OUT.new" "$OUT"
}

tests() { # the browser tests, two at a time; each serves its own copy
  say "browser tests (about 6 minutes)"
  local log; log="$(mktemp -d)"
  export BUILD="$OUT/battlesphere" SHOTS="$log" OLD=""
  if [ -d "$SITE/.git" ]; then # the release that is out, to update from
    OLD="$log/old/battlesphere"; mkdir -p "$OLD"; git -C "$SITE" fetch -q origin main; git -C "$SITE" archive origin/main | tar -x -C "$OLD"; export OLD
  fi
  (cd "$PLAY/webapp/test" && node run.js) || { echo "logs and pictures: $log" >&2; exit 1; }
  echo "pictures: $log" >&2
}

site() {
  say "site $SITE"
  [ -d "$SITE/.git" ] || { echo "clone the public site's repository into $SITE first" >&2; exit 1; }
  [ -z "$(git -C "$SITE" status --porcelain)" ] || { echo "$SITE has uncommitted changes" >&2; exit 1; }
  git -C "$SITE" fetch -q origin main
  # A release that was prepared and never pushed is replaced; anything else that isn't published stays.
  [ -z "$(git -C "$SITE" log --format=%an origin/main..main | grep -vx battlesphere)" ] || { echo "$SITE has commits of someone else's that are not published" >&2; exit 1; }
  git -C "$SITE" log --format='replacing the unpublished %h %s' origin/main..main >&2
  git -C "$SITE" checkout -q main && git -C "$SITE" reset -q --hard origin/main
  python3 -I "$PLAY/webapp/release/scan.py" "$OUT/battlesphere"
  python3 -I "$PLAY/webapp/release/compose.py" "$OUT/battlesphere" "$SITE"
  python3 -I "$PLAY/webapp/release/scan.py" "$SITE"
  git -C "$SITE" add -A
  ! git -C "$SITE" diff --cached --quiet || { echo "nothing to publish: the site already has this build" >&2; exit 0; }
  # The public history has one author, which names nobody, and no time zone or signature.
  TZ=UTC GIT_AUTHOR_NAME=battlesphere GIT_AUTHOR_EMAIL=battlesphere@users.noreply.invalid GIT_COMMITTER_NAME=battlesphere \
    GIT_COMMITTER_EMAIL=battlesphere@users.noreply.invalid git -C "$SITE" -c commit.gpgsign=false commit -q -m "${MESSAGE:-New version}"
  git -C "$SITE" log -1 --format='%h %an <%ae> %cn %s%b'
  echo "ready: git -C $SITE push origin main" >&2
}

status() {
  echo "this folder: $(python3 "$PLAY/webapp/made.py")"
  echo "published:   $(curl -fsS "${URL:-https://jmml.github.io/battlesphere/}version.json" || echo 'no version.json')"
  [ ! -d "$ROOT/wt-arena-next" ] || echo "Mac:         engine $(git -C "$ROOT/wt-arena-next" rev-parse --short=12 HEAD)"
}

case "${1:-}" in
  engine|check|webcheck|decks|cards|build|site|status) "$1" ;;
  test) tests ;;
  all) engine; check; webcheck; decks; build; tests; site ;;
  *) sed -n '2,/^set -/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2 ;;
esac

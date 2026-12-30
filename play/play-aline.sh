#!/usr/bin/env bash
# Battlesphere on the dirac engine with the a-line bots (models that make every decision themselves).
#
#   ./play/play-aline.sh          then open http://127.0.0.1:8081
#
# The bots come from play/battlesphere.json, which the web version is built from too: change them there. Today that is c1
# on both card sets (exp 345), its Foundations seat on a copy of the network without the other sets' cards
# (play/cut_bot.py). Earlier bots are no longer offered (since 27 Dec 2026); their networks and results are kept, and
# finished games against them stay in the history. This file adds what only the Mac has: the address and folders.
# Card set toggle (FDN / MH3): the lobby shows FDN and MH3 when the deck folder holds both (play/make_arena_decks.py --mh3).
# FDN games play on the fdn card tables, MH3 games on fdnblbmh3. GORGE=<gorge tree> builds against another checkout.
# -sbv2: the script seat routes, so a program can sit at a table (play/opus_seat.py: Claude Opus plays you;
# play/llm_seat.py: a local LLM plays a bot). They need the seat's token, like the browser.
set -euo pipefail

PLAY_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$PLAY_DIR/.." && pwd)"
# wt-arena-next: the checkout of the engine commit that play/battlesphere.json names.
GORGE="${GORGE:-$ROOT/wt-arena-next}"
# A checkout of a commit that holds the engine as its folder gorge-organic/ (tools/join/PLAN.md): the engine is that folder.
[ ! -f "$GORGE/gorge-organic/go.mod" ] || GORGE="$GORGE/gorge-organic"
BIN="${BIN:-$PLAY_DIR/bin/playaline}" # BIN=<path> builds a second copy (a test Battlesphere beside the running one)

for old in KEEP_BEST FAST MH3 MH3_GO MH3_AS_PLAYED ONLY; do
  [ -z "${!old:-}" ] || { echo "error: $old no longer does anything: the bots in use and the rules are set in play/battlesphere.json (a server flag given to this script still wins, for example -human-keep-best=false)" >&2; exit 1; }
done
# The server holds the page in server/gorged/webdist/, which git ignores: build it whenever it isn't the page of this commit.
PAGE="$GORGE/server/gorged/webdist"
SOURCE="$(git -C "$GORGE" rev-parse HEAD:./web 2>/dev/null || true)"
[ -z "$(git -C "$GORGE" status --porcelain -- web 2>/dev/null)" ] || SOURCE="$SOURCE changed $( (cd "$GORGE" && git status --porcelain -- web && git diff HEAD -- web) | git hash-object --stdin)"
if [ ! -f "$PAGE/index.html" ] || [ "$(cat "$PAGE/.source" 2>/dev/null || true)" != "$SOURCE" ]; then
  echo "building the page of $GORGE..." >&2
  (cd "$GORGE/web" && { [ -L node_modules ] || { [ -f node_modules/.package-lock.json ] && [ ! package-lock.json -nt node_modules/.package-lock.json ]; } || npm ci; } && npm run build) >&2
  echo "$SOURCE" > "$PAGE/.source"
fi
echo "building playaline against $GORGE..." >&2
mkdir -p "$PLAY_DIR/bin"
MODFILE="${MODFILE:-$PLAY_DIR/bin/go.aline.mod}"
sed "s#=> ../../gorge-organic#=> $GORGE#" "$PLAY_DIR/aline/go.mod" > "$MODFILE"
grep -qs "LookExtRule" "$GORGE/organic/arena.go" || { echo "error: the engine in $GORGE is older than the bots of play/battlesphere.json" >&2; exit 1; }
TAGS=exp310,exp297
WANT="$(sed -n 's/.*"commit": "\([0-9a-f]*\)".*/\1/p' "$PLAY_DIR/battlesphere.json")"
HAVE="$(git -C "$GORGE" rev-parse HEAD 2>/dev/null || true)"
[ "$WANT" = "$HAVE" ] || echo "warning: $GORGE is at ${HAVE:-no commit}, play/battlesphere.json says $WANT: this is not what the web version runs" >&2
[ -z "$(git -C "$GORGE" status --porcelain 2>/dev/null)" ] || echo "warning: $GORGE has uncommitted changes, which the web version does not have" >&2
(cd "$PLAY_DIR/aline" && go build -tags "$TAGS" -ldflags "-X main.engine=${HAVE:0:12}" -modfile="$MODFILE" -o "$BIN" .)

[ -z "${BUILD_ONLY:-}" ] || exit 0

PORT="${PORT:-8081}"  # HOST=0.0.0.0 to reach it from the home network (phone)
# Battlesphere binds this Mac only; play/lan_forward.py (system Python, which the macOS firewall already allows; a
# rebuilt Battlesphere binary would be asked about again on every build) carries it to the home network on the same port,
# so a phone can play at http://<mac-name>.local:PORT. LAN=0 skips it.
if [ "${LAN:-1}" = "1" ] && ! pgrep -f "play/lan_forward.py $PORT" >/dev/null; then
  "$ROOT/organic/expq/start_detached.sh" "$PLAY_DIR/data-aline/lan-forward.log" -- /usr/bin/python3 "$PLAY_DIR/lan_forward.py" "$PORT" >/dev/null || echo "lan_forward did not start" >&2
fi
echo "Starting Battlesphere at http://127.0.0.1:$PORT (home network: http://$(scutil --get LocalHostName 2>/dev/null || hostname).local:$PORT) (loading the bot and the closed lists takes ~10 s)" >&2

BOT="${BOT:-$(sed -n 's/.*"name": "\(.*\)".*/\1/p' "$PLAY_DIR/battlesphere.json" | head -1)}" # the first bot of the list

# An engine folder with its own card folder (not a link) has its own card tables there. The shared folder's checksum is named by
# queued jobs, so tables made for Battlesphere mustn't be added to it (25 Dec 2026: two training runs were refused).
if [ ! -L "$GORGE/.cards" ] && [ -d "$GORGE/.cards/kernel-tables" ]; then export DIRAC_TABLES="$GORGE/.cards/kernel-tables"; fi
# The network's arithmetic: experiment 295's vector maths with Accelerate's products, on one Accelerate thread, as our
# matches use it (a searched move 1.21x as fast in the Mac's matches; an exact tie between two options can fall the other
# way). The engine's own choice: ORGANIC_GONET=c.
export ORGANIC_GONET="${ORGANIC_GONET:-vecblas}" VECLIB_MAXIMUM_THREADS="${VECLIB_MAXIMUM_THREADS:-1}"
cd "$GORGE"
set -- \
  -root "$ROOT" \
  -battlesphere "$PLAY_DIR/battlesphere.json" \
  -dirac-sets fdn,fdnblbmh3 \
  -addr "${HOST:-127.0.0.1}:$PORT" \
  -cards "$ROOT/gorge-organic/.cards" \
  -dir "$PLAY_DIR/data-aline" \
  -decks "$PLAY_DIR/decks-aline" \
  -art-dir "$PLAY_DIR/art" \
  -sbv2 \
  -history \
  -bot-policy "$BOT" \
  -site-name "Battlesphere (a-line)" \
  "$@"
exec "$BIN" "$@"

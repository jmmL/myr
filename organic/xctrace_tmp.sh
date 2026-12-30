# Sourced by trace_250.sh and trace_255.sh (bash 3.2 safe). xctrace records into raw instruments*.ktrace files in the
# per-user temp dir (getconf DARWIN_USER_TEMP_DIR, /var/folders/../T) and leaves them there after copying them into
# the .trace bundle. 21 Dec: ~28 GB of them from 250-trace and 255-trace (11.8 GB from the killed 255 run alone) put
# the Mac under the queue's disk hold.
#   xt_start  sweep orphans (only when no xctrace or Instruments is running: a live recording's files are left alone),
#             then note what is there
#   xt_clean  delete the recordings that appeared since xt_start: after each arm's export, and from the EXIT trap
#   xt_trap   EXIT trap running xt_clean, with INT/TERM/HUP turned into exits so it runs on a kill too. The queue's
#             SIGKILL (10 s after its SIGTERM) skips every trap: the next run's xt_start sweeps those.
XT_TMP=$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null || true)
XT_TMP=${XT_TMP:-${TMPDIR:-/tmp}}
XT_TMP=${XT_TMP%/}
XT_BEFORE=""
xt_list() { find "$XT_TMP" -maxdepth 2 -name 'instruments*.ktrace' 2>/dev/null | sort; }
xt_rm() {  # paths on stdin
  local f mb
  while IFS= read -r f; do
    [ -n "$f" ] && [ -e "$f" ] || continue
    mb=$(du -sm "$f" 2>/dev/null | cut -f1)
    rm -rf -- "$f" && echo "[xctrace] removed temp recording $f (${mb:-?} MB)" >&2
  done
}
xt_busy() { pgrep -x xctrace >/dev/null 2>&1 || pgrep -x Instruments >/dev/null 2>&1; }
xt_start() {
  if xt_busy; then
    echo "[xctrace] xctrace or Instruments already running: no orphan sweep of $XT_TMP" >&2
  else
    xt_list | xt_rm
  fi
  XT_BEFORE=$(xt_list)
}
xt_clean() { comm -13 <(printf '%s\n' "$XT_BEFORE" | sort) <(xt_list) | xt_rm; }
xt_trap() {  # extra commands for the EXIT trap (optional)
  trap "xt_clean; $*" EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  trap 'exit 129' HUP
}

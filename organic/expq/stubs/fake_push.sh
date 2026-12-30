#!/usr/bin/env bash
# Stand-in for organic/cloud/kaggle/push.sh (exp 171 tests). State lives in $FAKE_KAGGLE_DIR:
#   <slug>.status  one of queued|running|complete|error (absent = 404)
#   pushes.log     one line per push: "<slug> <args...>"
#   CAP            optional file with an integer: pushes fail with the session-cap error while this many
#                  slugs are queued/running
#   KEEP_STATUS    if present, a push does not overwrite <slug>.status (simulates a stale "complete" lagging)
#   OFFLINE        if present, every call fails as it does without a network
#   REFUSE_RC0     with CAP: the refusal is printed as the real CLI does, and the exit code is 0
#   LOSE_REPLY     if present, the next push lands but its reply is lost
#   DROP_BEFORE    if present, the network drops before the next push is sent; BAD_GATEWAY: it lands but answers 502
#   SERVER_ERROR   if present, `status` fails with a 500
#   DENIED         if present, a kernel that does not exist gets the kaggle tool's "kernels.get was denied" answer
#   LIST_FAILS     if present, `mine` fails; LIST_SHORT: it ends without its last line
#   <slug>.private `status` is denied although the kernel exists (it stays in `mine`)
#   RATE_LIMIT     if present, `output` is refused with a 429
#   FAIL_OUTPUT    if present, `output` fails
#   DEADLINE_STOP  if present, `output` also writes command_status.json with stopped_at_deadline
set -u
D=${FAKE_KAGGLE_DIR:?FAKE_KAGGLE_DIR not set}
CMD=${1:-}
if [ -f "$D/OFFLINE" ]; then
  echo "requests.exceptions.ConnectionError: Max retries exceeded with url: /v1/IntrospectToken (Caused by NameResolutionError(\"Failed to resolve 'api.kaggle.com'\"))" >&2; exit 1
fi
case "$CMD" in
  kernel)
    SLUG=$3
    [ -f "$D/DROP_BEFORE" ] && { rm "$D/DROP_BEFORE"; echo "NameResolutionError: Failed to resolve 'api.kaggle.com'" >&2; exit 1; }
    echo "Pushing PRIVATE kernel $SLUG"
    if [ -f "$D/CAP" ]; then
      CAPN=$(cat "$D/CAP"); LIVE=0
      for f in "$D"/*.status; do [ -e "$f" ] || continue
        case "$(cat "$f")" in queued|running) LIVE=$((LIVE+1));; esac; done
      if [ "$LIVE" -ge "$CAPN" ]; then
        echo "Maximum batch CPU session count of $CAPN reached." >&2; echo "$SLUG CAP" >> "$D/cap_hits.log"
        [ -f "$D/REFUSE_RC0" ] && { echo "Kernel push error: Maximum batch CPU session count of $CAPN reached."; exit 0; }; exit 1
      fi
    fi
    echo "$SLUG $*" >> "$D/pushes.log"
    [ -f "$D/KEEP_STATUS" ] || echo queued > "$D/$SLUG.status"
    [ -f "$D/BAD_GATEWAY" ] && { rm "$D/BAD_GATEWAY"; echo "502 Server Error: Bad Gateway for url" >&2; exit 1; }
    [ -f "$D/LOSE_REPLY" ] && { rm "$D/LOSE_REPLY"; echo "('Connection aborted.', RemoteDisconnected())" >&2; exit 1; }
    echo "Kernel version 7 successfully pushed. Check ... $SLUG"
    ;;
  status)
    SLUG=$2
    [ -f "$D/SERVER_ERROR" ] && { echo "500 Server Error: Internal Server Error" >&2; exit 1; }
    if [ -f "$D/$SLUG.private" ] || { [ -f "$D/DENIED" ] && [ ! -f "$D/$SLUG.status" ]; }; then
      echo "Cannot access kernel 'user/$SLUG' (Permission 'kernels.get' was denied). The most likely cause is a wrong kernel slug. The benchmark_task_slug returned by get_benchmark_leaderboard differs from the actual kernel slug. It can also occur if the notebook is private." >&2; exit 1; fi
    if [ ! -f "$D/$SLUG.status" ]; then echo "404 Client Error: Not Found for $SLUG" >&2; exit 1; fi
    echo "user/$SLUG has status \"KernelWorkerStatus.$(tr a-z A-Z < "$D/$SLUG.status")\""
    ;;
  mine)
    [ -f "$D/LIST_FAILS" ] && { echo "500 Server Error" >&2; exit 1; }
    for f in "$D"/*.status; do [ -e "$f" ] && basename "$f" .status; done
    [ -f "$D/LIST_SHORT" ] || echo "LIST COMPLETE"
    ;;
  output)
    DEST=$2; SLUG=$3
    [ -f "$D/RATE_LIMIT" ] && { echo "429 Client Error: Too Many Requests for url: https://api.kaggle.com" >&2; exit 1; }
    [ -f "$D/FAIL_OUTPUT" ] && { echo "download error" >&2; exit 1; }
    mkdir -p "$DEST"; echo "{\"slug\": \"$SLUG\"}" > "$DEST/result.jsonl"
    [ -f "$D/DEADLINE_STOP" ] && echo '{"rc": 124, "stopped_at_deadline": true}' > "$DEST/command_status.json"
    echo "$SLUG" >> "$D/outputs.log"
    ;;
  *) echo "unknown $CMD" >&2; exit 2;;
esac

"""The hourly cloud check's look at the queue's board (autopilot.py): one TELL line for each thing a person or a thread
should hear about since the last check, with the thread that owns it. Quiet otherwise. Part of kcloud.py's run."""
from __future__ import annotations

from typing import Any

from .kshare import Share

KINDS = {"result": "RESULT", "finished": "FINISHED", "failed": "FAILED", "stall": "STALLED", "dry": "RUNNING DRY", "held": "HELD", "copy": "MAC'S COPY", "called off": "CALLED OFF", "refused": "REFUSED", "approval": "NEEDS APPROVAL", "byhand": "STOP BY HAND", "ended": "STOPPED ON KAGGLE"}
AWAY_S = 3 * 3600.0
MOST = 15


def line(e: dict[str, Any]) -> str:
    who = f"thread {e['thread']}" + (f" ({e['title']})" if e.get("title") else "") if e.get("thread") else "no thread noted"
    return f"TELL: {KINDS[e['kind']]} | {e.get('exp_id') or '-'} | {e.get('job') or '-'} | {who} | {e['text']}"


def check(board: Share, kaggle: Share, now: float, dry: bool = False) -> list[str]:
    b = board.read()
    if not b.get("ts"):
        return []                    # the Mac has never published a board
    told = (kaggle.read().get("cloud") or {}).get("told") or {}
    last = int(told.get("seq") or 0)
    top = max([e["seq"] for e in b.get("events", [])], default=0)
    if top < last:                   # the Mac's record was started afresh
        last = 0
    new = [e for e in b.get("events", []) if e["seq"] > last and e["kind"] in KINDS]
    out = [line(e) for e in new[-MOST:]]
    if len(new) > MOST:
        out.insert(0, f"TELL: MORE | - | - | no thread noted | {len(new) - MOST} earlier ones left out; tools/queue status shows them")
    todo = len(b.get("running", [])) + len(b.get("waiting", []))
    away = now - b["ts"] > AWAY_S and todo > 0
    if away and told.get("away") != b["ts"]:
        out.append(f"TELL: MAC AWAY | - | - | no thread noted | the Mac was last seen {(now - b['ts']) / 3600:.0f} hours ago, with "
                   f"{len(b.get('running', []))} jobs running and {len(b.get('waiting', []))} waiting")
    want = {"seq": top, "away": b["ts"] if away else None}
    if not dry and want != {k: told.get(k) for k in want}:
        kaggle.update(lambda d: d.setdefault("cloud", {}).update(told=want))
    return out

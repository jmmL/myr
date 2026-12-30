#!/usr/bin/env python3
"""Where a Claude Code session's tokens went, by kind of work. Reads the session's own transcript; prints totals only.

    python3 tools/session_effort.py [TRANSCRIPT.jsonl ...] [--since 2026-12-24T00:00] [--json]

No path: the newest transcript of this folder's project. Each model call is counted once and put under the kind of its
first matching tool call (order below); calls without one take the kind of the call before. "weighted" puts the token kinds on one scale
by list-price ratio: fresh input 1, cache write 1.25, cache read 0.1, output 5. The kinds are a rough sort by
pattern, so read them as shares, not to the percent.
"""
import argparse
import collections
import json
import re
from pathlib import Path

KINDS = [   # first match wins
    ("tell people", r"post_message|message_coordinator|message_thread|update_progress|request_decision|\breact\b"),
    ("write up", r"INDEX\.tsv|audit\.py|exp_results|CROWNED_BOT|CANDIDATES|experiments/\d{4}-\d\d-\d\d_|memory_(write|append|str)"),
    ("merge and commit", r"git (\S+ \S+ )*(merge|commit|push|fetch|cherry-pick|apply|bundle|rebase)"),
    ("add or edit jobs", r"exp_queue\.py['\" ]+(add|edit|move|approve|reset|disable|kill|archive)|queue_specs|_jobs?\.json"),
    ("read results", r"result\w*\.json|expq\.gates|run_\w+\.sh['\" ]+read|time\.json"),
    ("look at the queue", r"exp_queue\.py|supervisor\.log|memguard|QUEUE\.json|queue_events|queue_\w+\.log"),
    ("code and tests", r"pytest|\.py\b|\.sh\b|\.go\b|\.patch\b"),
]
WEIGHT = {"input_tokens": 1, "cache_creation_input_tokens": 1.25, "cache_read_input_tokens": 0.1, "output_tokens": 5}


def kind_of(content):
    text = " ".join(c.get("name", "") + " " + json.dumps(c.get("input", {})) for c in content
                    if isinstance(c, dict) and c.get("type") == "tool_use")
    if not text:
        return None
    return next((k for k, rx in KINDS if re.search(rx, text)), "other")


def read(paths, since=""):
    calls, order = {}, []
    for p in paths:
        for ln in open(p, errors="replace"):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            m = r.get("message") or {}
            if r.get("type") != "assistant" or not m.get("usage") or (r.get("timestamp") or "") < since:
                continue
            c = calls.get(m.get("id"))
            if c is None:   # one call is written as several lines, one a block, each with the same usage
                c = calls[m.get("id")] = {"t": r["timestamp"], "content": [], "usage": {}}
                order.append(c)
            c["content"] += m.get("content") or []
            for k in WEIGHT:
                c["usage"][k] = max(c["usage"].get(k, 0), m["usage"].get(k) or 0)
    return sorted(order, key=lambda c: c["t"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--since", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.files:
        d = Path.home() / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path(__file__).resolve().parent.parent))
        a.files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[-1:]
        if not a.files:
            raise SystemExit("no transcript found; give its path")
    calls = read(a.files, a.since)
    if not calls:
        raise SystemExit("no model calls in that range")
    by, last = collections.defaultdict(collections.Counter), "other"
    for c in calls:
        last = kind_of(c["content"]) or last
        by[last].update(calls=1, **c["usage"])
        by[last]["weighted"] += round(sum(c["usage"][k] * w for k, w in WEIGHT.items()))
    total = sum(by.values(), collections.Counter())
    if a.json:
        print(json.dumps({"from": calls[0]["t"], "to": calls[-1]["t"], "total": total, "by": by}, indent=1))
        return
    print(f"{calls[0]['t'][:16]} to {calls[-1]['t'][:16]}, {len(calls)} model calls")
    print(f"{'':20}{'calls':>7}{'fresh+write':>13}{'cache read':>13}{'output':>10}{'weighted':>12}{'share':>7}")
    for k, v in [*sorted(by.items(), key=lambda x: -x[1]["weighted"]), ("all", total)]:
        print(f"{k:20}{v['calls']:7,}{v['input_tokens'] + v['cache_creation_input_tokens']:13,}{v['cache_read_input_tokens']:13,}"
              f"{v['output_tokens']:10,}{v['weighted']:12,}{v['weighted'] / total['weighted']:7.0%}")


if __name__ == "__main__":
    main()

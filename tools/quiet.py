#!/usr/bin/env python3
"""Run a build or test command quietly: full output to a log file, a short summary to the terminal (token saving).

  tools/quiet -- go test ./organic/            go test: per-package ok/FAIL + output of failing tests only
  tools/quiet --log build.log -- go build ./...
  tools/quiet -- python3 -m pytest organic/test_store.py   (pytest.ini already adds -q)
  tools/quiet --tail 60 -- bash organic/build_xyz.sh

On success it prints one line: `OK (12.3s) <cmd> | log: <path>`. On failure: the failing go tests' output (go test),
otherwise the last --tail lines of the log, then `FAIL exit N ...`. The exit code is the command's.
Default log: organic/runs/quiet/<name>-<UTC time>.log (git- and search-ignored); override with --log or QUIET_LOG_DIR.
Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_FAIL_LINES = 60   # per failing go test
DEFAULT_MAX_CHARS = 7000


def print_summary(text: str, limit: int) -> None:
    if limit > 0 and len(text) > limit:
        half = limit // 2
        text = text[:half] + "\n… summary truncated; complete output in the log …\n" + text[-half:]
    print(text)


def default_log(cmd: list[str]) -> Path:
    base = Path(os.environ.get("QUIET_LOG_DIR") or ROOT / "organic" / "runs" / "quiet")
    name = "-".join(re.sub(r"[^A-Za-z0-9_.]+", "_", Path(c).name) for c in cmd[:2]).strip("_")[:40] or "cmd"
    return base / f"{name}-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}.log"


def is_go_test(cmd: list[str]) -> bool:
    return len(cmd) >= 2 and Path(cmd[0]).name == "go" and cmd[1] == "test"


def go_test_cmd(cmd: list[str]) -> list[str]:
    """Add -json (once) so output can be split per test."""
    return cmd if "-json" in cmd else cmd[:2] + ["-json"] + cmd[2:]


class GoJSON:
    """Collects `go test -json` events: per-test output, per-package result. Non-JSON lines (build errors) are kept."""

    def __init__(self) -> None:
        self.out: "OrderedDict[tuple[str, str], list[str]]" = OrderedDict()
        self.failed: list[tuple[str, str]] = []
        self.pkgs: "OrderedDict[str, tuple[str, float | None]]" = OrderedDict()
        self.other: list[str] = []

    def feed(self, line: str) -> str:
        """Parse one line; return the human-readable text to write to the log."""
        try:
            ev = json.loads(line)
        except ValueError:
            self.other.append(line.rstrip("\n"))
            return line
        if not isinstance(ev, dict):
            return line
        pkg, test, action = ev.get("Package", ""), ev.get("Test", ""), ev.get("Action")
        if action == "output":
            text = ev.get("Output", "")
            self.out.setdefault((pkg, test), []).append(text)
            return text
        if action in ("pass", "fail", "skip"):
            if test and action == "fail":
                self.failed.append((pkg, test))
            elif not test:
                self.pkgs[pkg] = (action, ev.get("Elapsed"))
        if action == "build-output":
            text = ev.get("Output", "")
            self.other.append(text.rstrip("\n"))
            return text
        return ""

    def summary(self) -> list[str]:
        lines: list[str] = []
        for pkg, test in self.failed:
            # skip a parent test whose subtest already failed (its output repeats the child's)
            if any(p == pkg and t.startswith(test + "/") for p, t in self.failed):
                continue
            body = "".join(self.out.get((pkg, test), [])).splitlines()
            if len(body) > MAX_FAIL_LINES:
                body = body[:MAX_FAIL_LINES // 2] + [f"… {len(body) - MAX_FAIL_LINES} lines cut (see log) …"] + \
                    body[-MAX_FAIL_LINES // 2:]
            lines.append(f"--- FAIL {test} ({pkg})")
            lines += [f"    {b}" for b in body]
        failed_pkgs = [p for p, (a, _) in self.pkgs.items() if a == "fail"]
        for p in failed_pkgs:   # package failed with no failing test: build error, panic in init, timeout
            if not any(fp == p for fp, _ in self.failed):
                body = "".join(self.out.get((p, ""), [])).splitlines()[-MAX_FAIL_LINES:]
                lines.append(f"--- FAIL package {p}")
                lines += [f"    {b}" for b in body]
        if self.other:
            lines += self.other[-MAX_FAIL_LINES:]
        n_ok = sum(1 for a, _ in self.pkgs.values() if a == "pass")
        n_skip = sum(1 for a, _ in self.pkgs.values() if a == "skip")
        lines.append(f"go test: {n_ok} package(s) ok, {len(failed_pkgs)} failed, {n_skip} without tests; "
                     f"{len(self.failed)} failing test(s)")
        return lines


def run(cmd: list[str], log: Path, tail: int, max_chars: int = DEFAULT_MAX_CHARS) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    go = GoJSON() if is_go_test(cmd) else None
    real = go_test_cmd(cmd) if go else cmd
    t0 = time.monotonic()
    with open(log, "w") as f:
        f.write(f"$ {' '.join(real)}\n")
        f.flush()
        try:
            p = subprocess.Popen(real, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                 bufsize=1)
        except OSError as exc:
            print(f"FAIL could not start {cmd[0]}: {exc}")
            return 127
        assert p.stdout is not None
        for line in p.stdout:
            f.write(go.feed(line) if go else line)
        rc = p.wait()
        f.write(f"\n[exit {rc}]\n")
    secs = time.monotonic() - t0
    shown = " ".join(" ".join(cmd).split())
    shown = shown if len(shown) <= 80 else shown[:79] + "…"
    if rc == 0:
        extra = f" [{sum(1 for a, _ in go.pkgs.values() if a == 'pass')} go package(s) ok]" if go else ""
        print(f"OK ({secs:.1f}s) {shown}{extra} | log: {log}")
        return 0
    if go:
        print_summary("\n".join(go.summary()), max_chars)
    else:
        lines = log.read_text(errors="replace").splitlines()[1:]
        while lines and (not lines[-1].strip() or lines[-1].startswith("[exit ")):
            lines.pop()
        cut = len(lines) - tail
        if cut > 0:
            print(f"… {cut} earlier lines in the log …")
        print_summary("\n".join(lines[-tail:]), max_chars)
    print(f"FAIL exit {rc} ({secs:.1f}s) {shown} | log: {log}")
    return rc


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        i = argv.index("--")
        opts, cmd = argv[:i], argv[i + 1:]
    else:
        opts, cmd = [], argv
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0], usage="quiet [--log FILE] [--tail N] -- CMD...")
    ap.add_argument("--log", type=Path)
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="maximum failure summary characters (0 for unlimited)")
    ap.add_argument("--tail", type=int, default=40, help="log lines shown on failure (non go-test commands)")
    a = ap.parse_args(opts)
    if not cmd:
        ap.print_usage()
        return 2
    return run(cmd, a.log or default_log(cmd), a.tail, a.max_chars)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Declarative experiment queue runner for mtg-rl (exp 137; split into the organic/expq/ package by exp 171).

This file is a facade: the code lives in organic/expq/ (store, locks, gates, planner, local, kaggle, modal,
scheduler, cli; see organic/expq/INTERFACES.md). It re-exports every name the single-file runner had, so
`import exp_queue as q` in queue_add.py, anchor_ladder.py, select_134.py, hand_chain.py, tools/ and the tests keeps
working, and `python3 organic/exp_queue.py ...` runs the CLI as before.

Note: the names here are bindings to the package's objects. Rebinding one on this module (monkeypatching
`exp_queue.X`) does not change what the package calls internally; patch the owning module (`expq.store.X`, ...)
instead.

Runs pre-approved, bounded experiments back-to-back with:
  - LOTO coordination through experiments/LOCKS.tsv (refuses to overlap active Mac CPU/GPU locks,
    acquires a lock, refreshes heartbeats every 30 min, and always releases on exit/signal).
  - Automatic wrapping via experiments/run_logged.sh (when use_run_logged=true).
  - Wall-time caps and stale-log watchdogs (terminates the full process group cleanly).
  - Built-in 3-stage gate checks (json, jsonl_last, jsonl_agg across sharded playout_eval outputs,
    pair_jsonl, stdout_regex) that automatically skip downstream jobs if an upstream screen fails.
  - Native Kaggle CPU/GPU sharded dispatch via organic/cloud/kaggle/push.sh.

Standard library only (safe to run with system python3 or draft-zero/.venv/bin/python).

Examples:
  python3 organic/exp_queue.py --status
  python3 organic/exp_queue.py --dry-run
  python3 organic/exp_queue.py --approve 133-search-rr
  python3 organic/exp_queue.py --once --no-wait
  python3 organic/exp_queue.py --run
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ORGANIC = _os.path.dirname(_os.path.abspath(__file__))
if _ORGANIC not in _sys.path:
    _sys.path.insert(0, _ORGANIC)

# Standard-library names the single-file runner exposed (kept so `q.json`, `q.Path`, ... still resolve).
import argparse  # noqa: E402,F401
import contextlib  # noqa: E402,F401
import csv  # noqa: E402,F401
import datetime as dt  # noqa: E402,F401
import fcntl  # noqa: E402,F401
import glob  # noqa: E402,F401
import json  # noqa: E402,F401
import math  # noqa: E402,F401
import os  # noqa: E402,F401
import re  # noqa: E402,F401
import signal  # noqa: E402,F401
import subprocess  # noqa: E402,F401
import sys  # noqa: E402,F401
import time  # noqa: E402,F401
import uuid  # noqa: E402,F401
from pathlib import Path  # noqa: E402,F401
from typing import Any  # noqa: E402,F401

from expq.cli import main, print_status  # noqa: E402,F401
from expq.gates import OPS, _get_dotted, aggregate_playout_jsonl, evaluate_gate  # noqa: E402,F401
from expq.kaggle import KAGGLE_PUSH, run_kaggle_job  # noqa: E402,F401
from expq.local import newest_mtime, terminate_process_group  # noqa: E402,F401
from expq.locks import (LockHandle, _scopes_overlap, _split_scopes, active_lock_conflicts, read_locks,  # noqa: E402,F401
                        write_locks)
from expq.planner import EXCLUSIVE_RESOURCES, select_next_job  # noqa: E402,F401
from expq.scheduler import execute_job, record_audit_note, run_serial  # noqa: E402,F401
from expq.store import (AUDIT_PY, DEFAULT_AUDIT_LOCK, DEFAULT_LOCKS, DEFAULT_QUEUE, ROOT, RUN_LOGGED,  # noqa: E402,F401
                        RUNTIME_FIELDS, TERMINAL_STATUSES, LivePathError, atomic_write, cascade_skips, claim_job,
                        deps_satisfied, file_lock, guard_test_path, is_foreign, load_queue, mutate_queue,
                        resolve_path, save_job, save_queue, in_test_mode, utc_now)

if __name__ == "__main__":
    raise SystemExit(main())

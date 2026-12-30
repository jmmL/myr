"""Experiment queue package (exp 137 runner, split into modules by exp 171).

Named `expq`, not `queue`: organic/ is on sys.path for every script here, and a package named `queue` would shadow
the standard library's `queue` module (used by concurrent.futures, multiprocessing, ...).

Entry point and legacy import surface: organic/exp_queue.py (a facade re-exporting every name it had before the
split). Module map and contracts: INTERFACES.md.
"""

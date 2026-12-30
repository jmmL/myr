#!/usr/bin/env python3
"""Exp 284: which dirac keyword functions that 17,664 MH3 lockstep games never ran do the scenarios run.

usage: scenbridge_cov_284.py <never_run.txt> <covdata func output> <out.tsv>
Matches by file and function name (the receiver dropped: covdata writes *State.f, the games list f).
"""
import sys


def key(path_line, fn):
    return path_line.rsplit(":", 2)[0], fn.split(".")[-1]


never = [l.split() for l in open(sys.argv[1]) if l.strip()]
cov = {}
for l in open(sys.argv[2]):
    p = l.split()
    if len(p) >= 3 and p[-1].endswith("%"):
        cov[key(p[0], p[1])] = float(p[-1][:-1])
hit = sorted((key(p[0], p[1]), cov[key(p[0], p[1])]) for p in never if cov.get(key(p[0], p[1]), 0) > 0)
with open(sys.argv[3], "w") as f:
    for (path, fn), v in hit:
        f.write(f"{path}\t{fn}\t{v}%\n")
print(f"{len(never)} keyword functions never run in games; {len(hit)} run by the scenarios; {len(never) - len(hit)} still never")

#!/usr/bin/env python3
"""Exp 325's Kaggle CPU profile: where processor time goes on a free 4-thread session, in self-play and in MH3 searched
play, with Go's profiler. From the root of the box of kaggle_t4_profile.py plus assets297/ (p297.so.xz, libs.tar.xz and
cards297-extra.tar.xz from exp 325's assets). Uses no GPU hours and nothing of 308's.

  self-play  bench_331.py, one decision a call and 16, Go CPU profile of each, on 308's start A (301's network)
  search     search_325.py mh3: the MH3 bot's search on the 297 engine, one game a thread, seconds 60 to 180"""
import json
import lzma
import os
import shutil
import tarfile
import time
from pathlib import Path

from kaggle_t4_profile import OUT, POOLS, PY, ROOT, STARTS, call, engine_env

A = ROOT / "assets297"
SMALL = os.environ.get("SMALL") == "1"


def setup297():
    libs, cards = ROOT / "libs297", ROOT / "cards297"
    libs.mkdir(exist_ok=True)
    (libs / "liborganic.so").write_bytes(lzma.decompress((A / "p297.so.xz").read_bytes()))
    with tarfile.open(A / "libs.tar.xz") as tf:
        tf.extractall(libs, filter="data")
    if not cards.exists():
        shutil.copytree(ROOT / "gorge-organic/.cards", cards)
        with tarfile.open(A / "cards297-extra.tar.xz") as tf:
            tf.extractall(cards, filter="data")
    env = dict(engine_env(), ORGANIC_LIB=str(libs / "liborganic.so"), GORGE_CARDS=str(cards))
    env["LD_LIBRARY_PATH"] = f"{libs}:{env.get('LD_LIBRARY_PATH', '')}"
    del env["ORGANIC_AVX512"], env["ORGANIC_LEANROW"]   # self-play's switches: the matches' search runs without them
    return env


def main():
    OUT.mkdir(parents=True)
    parts = []

    def run(name, cmd, env, limit):
        (OUT / f"{name}-pprof").mkdir()
        t, part = time.time(), {"name": name}
        try:
            call([*cmd, "--pprof", str(OUT / f"{name}-pprof")], OUT / f"{name}.log", env, limit)
            part.update(json.loads((OUT / f"{name}.json").read_text()))
        except Exception as ex:   # noqa: BLE001 - what did run is still worth having
            part["error"] = f"{type(ex).__name__}: {str(ex)[-1500:]}"
        part["minutes"] = round((time.time() - t) / 60, 2)
        parts.append(part)
        print("[cpu]", json.dumps(part)[:1500], flush=True)
        (OUT / "result.json").write_text(json.dumps({"cpu": Path("/proc/cpuinfo").read_text().split("model name")[1].split("\n")[0].strip(" \t:"),
                                                     "threads": os.cpu_count(), "parts": parts}, indent=1))

    for k in (1, 16):
        out = OUT / f"selfplay{k}.json"
        run(f"selfplay{k}", [PY, "organic/bench_331.py", str(STARTS / "A.orgw"), str(out), *POOLS, "--step-rounds", str(k),
                             "--warm", "32", "--rounds", os.environ.get("BENCH_ROUNDS", "1600")], engine_env(), 900)
    secs, warm = (30, 5) if SMALL else (180, 60)
    run("search-mh3", [PY, "organic/search_325.py", "mh3", str(STARTS / "A.orgw"), str(OUT / "search-mh3.json"),
                       "--games", "2" if SMALL else str(os.cpu_count()), "--secs", str(secs - warm), "--warm", str(warm)],
        setup297(), 900)
    shutil.rmtree(OUT / "belief", ignore_errors=True)   # thousands of small deck files the search writes for itself


if __name__ == "__main__":
    main()

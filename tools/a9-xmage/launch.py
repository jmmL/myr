"""Exp 329: start XMage's engine server or its minimax bot "Mad" for one game (called by match.py).

  launch.py prepare --runtime DIR             once per machine: pack the classes and write Java's class archive
  launch.py engine|mad --runtime DIR --work DIR

Each process gets its own working directory and its own copy of the card database, both deleted afterwards. The
Linux counterpart of tools/a4-spellbench/reference_runtime.py (exp 088), with the same Java settings. The class
archive only shortens the start of each process (14 s to 7 s on the cloud container): XMage loads every card it knows.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ENGINE = "mage.player.spellbench.server.EngineServer"
ENTRY = "mad7-s5"  # the published panel's entry: XMage's ComputerPlayer7 at skill 5, one sampled hidden world


PARTS = ("local", "core", "kit")


def java(rt, main, heap, extra=()):
    path = [str(rt / "jars" / f"{p}.jar") for p in PARTS] + [str(rt / "lib/*")]
    if not extra and (rt / "jars/classes.jsa").exists():
        extra = [f"-XX:SharedArchiveFile={rt}/jars/classes.jsa"]
    # -Xlog:disable: a note about the archive would go to stdout, which carries the protocol
    return [str(rt / "jdk/bin/java"), "-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", f"-Xmx{heap}", *extra,
            "-Xlog:disable", "-Dspellbench.stackText=true", "-cp", ":".join(path), main]


def prepare(rt):
    """The archive names its jars by path and time stamp, so it is made on the machine that uses it."""
    jars = rt / "jars"
    shutil.rmtree(jars, ignore_errors=True)
    jars.mkdir()
    for part in PARTS:
        root = rt / "classes" / part
        with zipfile.ZipFile(jars / f"{part}.jar", "w") as z:
            for f in sorted(p for p in root.rglob("*") if p.is_file()):
                z.write(f, f.relative_to(root))
    subprocess.run([str(rt / "jdk/bin/java"), "-Xshare:dump", "-Xlog:disable"], check=True, stdout=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory(dir=rt) as tmp:
        (Path(tmp) / "db").mkdir()
        shutil.copy(rt / "cards.h2.mv.db", Path(tmp) / "db")
        # the engine loads its cards, reads the end of its input and stops, which writes the archive
        subprocess.run(java(rt, ENGINE, "1g", [f"-XX:ArchiveClassesAtExit={jars}/classes.jsa"]), cwd=tmp, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=600)
    if not (jars / "classes.jsa").exists():
        raise SystemExit("Java wrote no class archive")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("prepare", "engine", "mad"))
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--work", type=Path)
    a = ap.parse_args()
    rt = a.runtime.resolve()
    for name in ("CLASSPATH", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS"):
        os.environ.pop(name, None)
    if a.mode == "prepare":
        return prepare(rt)
    work = a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{a.mode}-", dir=work) as tmp:
        (Path(tmp) / "db").mkdir()
        shutil.copy(rt / "cards.h2.mv.db", Path(tmp) / "db")
        if a.mode == "engine":
            return subprocess.call(java(rt, ENGINE, "1g"), cwd=tmp)
        front = java(rt, "spellbench.kit.core.Front", "128m")
        child = java(rt, "spellbench.kit.xmage.Runner", "1536m")
        log = work / "mad-log" / Path(tmp).name
        log.mkdir(parents=True)
        return subprocess.call([*front, "--entry", ENTRY, "--work", tmp, "--work-root", str(work), "--cleanup-work", "1",
                                "--log", str(log / "front.jsonl"), "--runner-log", str(log / "runner-stderr.log"),
                                "--", *child], cwd=tmp)


if __name__ == "__main__":
    raise SystemExit(main())

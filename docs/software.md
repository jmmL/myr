# Software policy

**We run the latest stable release of everything, everywhere, from one list.** A standing requirement since 30 Dec 2026, not a hypothesis to test.

## The rules

1. **Latest stable by default:** languages, compilers, libraries, packages and tools, our own and other people's. No nightly, beta or release candidate.
2. **No experiment and no benchmark to justify a routine upgrade.** It needs our normal tests to pass. If something then gets worse, look into that.
3. **One list.** `pixi.toml` names what we use, for the Mac, Kaggle, Colab and cloud sessions; `pixi.lock` holds the exact versions and file hashes.
   Nothing else names a version: no `pip install`, `apt install` or Go download in a script. What has to be a file of its own is generated from the lock
   (`tools/software/check.py --write`). So one PyTorch, one Python, one NumPy, one Go, one compiler and one OpenBLAS on every machine.
4. **An exception needs a shown incompatibility or regression.** It goes into `tools/software/exceptions.json` with the reason and a date to try again.
   The quick check and the weekly upgrade say so once that date has passed; it stops nobody's push.
5. **Upgrading is automatic.** `tools/upgrade/upgrade.py` runs weekly: `pixi update`, our tests, then a push. A failure is reported, not skipped quietly.
   New releases are taken at once; the five-day wait we had for PyTorch is gone on purpose (web packages keep theirs).
6. **Every run records what it really used:** `tools/software/versions.py --lib ENGINE --out software.json` (read from the installation, the engine file and the
   OpenBLAS beside it, not from the list).
7. **Finished and queued experiments keep their inputs.** Never upgrade under them. A commit's `pixi.lock` rebuilds its environment at any later time.
   New experiments use the current lock.
8. **Never two builds in one match.** A new compiler or maths library can change the last digits of a network's answers, so both seats and all blocks of a match use the same
   engine file, and a match that has begun is finished on what it began with.

Outside the list: git, gh, rsync, Node, uv and pixi itself, which Homebrew keeps current on the Mac through the same weekly upgrade, and the web page's packages (`web/package-lock.json`).

## Everyday use

```bash
pixi install --locked                       # builds .pixi/envs/default exactly as locked
pixi run --locked python organic/...        # or call .pixi/envs/default/bin/python
pixi install --locked -e match              # without PyTorch, for playing matches
pixi run --locked -e cloud kaggle ...       # the command-line tools of Kaggle, Modal and Colab
pixi update && pixi run --locked python tools/software/check.py --write      # upgrade everything
pixi run --locked python tools/software/check.py --latest                    # is anything newer out?
```

Adding a package: put it in `pixi.toml` with `"*"`, run `pixi lock`, commit both files. Installing pixi itself: `brew install pixi` on the Mac; on Linux the `pixi` package of conda-forge.

Why pixi and not uv, which we had begun to use: uv locks Python packages only. Go, GCC, Clang and OpenBLAS came from wherever each machine had them, and that is how they
fell behind. pixi locks both kinds in one file, for Linux and the Mac. Python packages still come from PyPI, through uv's own resolver.

## Audit of 30 Dec 2026

Latest versions: read from PyPI and conda-forge that evening, Python's from uv's list, Go's from Go's own module server.

| | Latest, now in `pixi.lock` | Mac (list of 26 Dec) | Kaggle and Colab images | Linux engine files (crown match) |
|---|---|---|---|---|
| Python | 3.15.3 | 3.12.13 | the image's own, not recorded | - |
| PyTorch | 2.16.0 | 2.16.0 | 2.11.0 (Kaggle), 2.14.1 (Colab); 2.16.0 put on top by `torch216.py` | - |
| NumPy | 2.6.0 | 2.5.5 | the image's own | - |
| DuckDB | 2.0.1 | not in the list | 1.4.4 where a script installs it | - |
| PyYAML | 6.0.5 | 6.0.4 | the image's own | - |
| Go | 1.27.5 | pinned to 1.27.4 in scripts and `go.mod` | 1.27.4 where a session builds | 1.27.5 |
| GCC | 16.2.0 | not used | 13.3 | 13.3 |
| Clang | 23.1.7 | Apple's, version not recorded | not used | not used |
| OpenBLAS | 0.3.34 | not used (Apple's Accelerate) | - | 0.3.26 |

What the audit found:

- **`torch216.py` can fail without stopping the run.** Exp 389's self-play logs say "NOT using 2.16.0", because torch 2.11.0 (Kaggle) or 2.14.1 (Colab) "was imported already". The image's version is a silent
  fallback, which rule 3 ends.
- **Go 1.27.4 is written into 30 scripts**, each on its own; Modal's image asks for PyTorch 2.6.0, and a Battlesphere hint for 2.5.1.
- **`uv.lock` was made to match the Mac's old environment** and never used. It and the older package list are kept in `experiments/notes/software-before-30-dec/`.
- **Compilers and OpenBLAS came from Ubuntu 24.04's packages**, so they were as old as Ubuntu 24.04.

## What moves when

| Step | State |
|---|---|
| The list, the lock, the check and these rules | with this document |
| Kaggle and Colab start new experiments from the lock; Linux engine files are built with it | next |
| Engine's `go.mod`, the Mac's environment and its builds | after the branches are joined on 31 Dec, in a quiet slot on the Mac |

Files that still name versions until then are listed in `tools/software/exceptions.json`.

"""tools/engine_cards.py on a toy engine: the copy is used only when everything it was built from is the same."""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("engine_cards", Path(__file__).with_name("engine_cards.py"))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)
pytestmark = pytest.mark.skipif(not shutil.which("go") or not shutil.which("make"), reason="needs go and make")

MAKE = """FORGE_REPO ?= https://example.invalid/forge.git
FORGE_REF  ?= aaa
.PHONY: fetch-cards compile-cards dirac-tables
fetch-cards:
\t@mkdir -p .cards; echo '{"ref": "$(FORGE_REF)"}' > .cards/cards.lock; echo x >> builds
compile-cards:
\t@echo ir > .cards/ir-1.img
dirac-tables:
\t@mkdir -p .cards/kernel-tables/k; echo table > .cards/kernel-tables/k/a.bin
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("FORGE_REF", raising=False)
    monkeypatch.delenv("FORGE_REPO", raising=False)

    def engine(name):
        r = tmp_path / name
        for d in ("cmd/forgec", "dirac/cmd/kgen", "lib"):
            (r / d).mkdir(parents=True)
        (r / "go.mod").write_text("module toy\n\ngo 1.21\n")
        (r / "Makefile").write_text(MAKE)
        (r / "lib/lib.go").write_text('package lib\n\nimport _ "embed"\n\n//go:embed ids.tsv\nvar IDs string\n')
        (r / "lib/ids.tsv").write_text("1\n")
        for d in ("cmd/forgec", "dirac/cmd/kgen"):
            (r / d / "main.go").write_text('package main\n\nimport _ "toy/lib"\n\nfunc main() {}\n')
        return r

    store = tmp_path / "store"

    def run(root, *flags):
        """(exit code, number of builds so far)"""
        rc = ec.main([str(root), "--store", str(store), *flags])
        return rc, len((root / "builds").read_text().split()) if (root / "builds").exists() else 0

    return engine, run, store


def test_second_checkout_uses_the_copy(env):
    engine, run, _ = env
    a, b = engine("a"), engine("b")
    assert run(a) == (0, 1)
    assert run(b) == (0, 0)
    assert ec.contents(a / ".cards") == ec.contents(b / ".cards")
    assert run(b) == (0, 0)
    assert not list(b.glob(".cards-new-*"))


@pytest.mark.parametrize("file,old,new", [
    ("Makefile", "aaa", "bbb"),                         # another pin of the card scripts
    ("cmd/forgec/main.go", "func main() {}", "func main() { println() }"),
    ("lib/lib.go", "IDs", "Names"),                     # a package both tools import
    ("lib/ids.tsv", "1", "2"),                          # an embedded file
])
def test_any_changed_input_rebuilds(env, file, old, new):
    engine, run, _ = env
    a, b = engine("a"), engine("b")
    run(a)
    (b / file).write_text((b / file).read_text().replace(old, new))
    assert run(b) == (0, 1)


def test_another_go_version_rebuilds(env, monkeypatch):
    engine, run, _ = env
    a, b = engine("a"), engine("b")
    run(a)
    real = ec.go
    monkeypatch.setattr(ec, "go", lambda r, *x: "go version go9.9 toy/toy" if x == ("version",) else real(r, *x))
    assert run(b) == (0, 1)


def test_damaged_or_mislabelled_copy_rebuilds(env):
    engine, run, store = env
    a, b, c = engine("a"), engine("b"), engine("c")
    run(a)
    tgz = next(store.glob("*.tgz"))
    good = tgz.read_bytes()
    tgz.write_bytes(good[:-20])
    assert run(b) == (0, 1)                             # and saves a good copy again
    # a copy built from other sources, filed under this key with a valid checksum
    (c / "lib/ids.tsv").write_text("2\n")
    run(c)
    k = ec.key_of(a)
    other = store / f"cards-{ec.key_of(c)}.tgz"
    shutil.copy(other, store / f"cards-{k}.tgz")
    (store / f"cards-{k}.json").write_text(json.dumps({"sha256": ec.digest(other)}))
    d = engine("d")
    assert run(d) == (0, 1)


def test_changed_cards_folder_is_not_trusted_or_saved(env):
    engine, run, store = env
    a = engine("a")
    run(a)
    saved = next(store.glob("*.tgz")).stat().st_mtime_ns
    (a / ".cards/kernel-tables/k/a.bin").unlink()       # e.g. make dirac-tables for another commit pruned it
    (a / ".cards/mine.txt").write_text("keep")
    assert run(a) == (0, 2)
    assert (a / ".cards/mine.txt").exists() and next(store.glob("*.tgz")).stat().st_mtime_ns == saved


def test_build_that_rewrites_its_sources_is_not_saved(env):
    engine, run, store = env
    a = engine("a")
    (a / "Makefile").write_text(MAKE + "\t@echo 9 > lib/ids.tsv\n")
    assert run(a) == (0, 1)
    assert not list(store.glob("*")) if store.exists() else True


def test_failed_build_is_reported_and_not_saved(env):
    engine, run, store = env
    a = engine("a")
    (a / "Makefile").write_text(MAKE + "\t@exit 1\n")
    assert run(a)[0] != 0
    assert not store.exists() and not (a / ".cards" / ec.STAMP).exists()

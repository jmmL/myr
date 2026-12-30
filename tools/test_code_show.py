"""tools/code_show: whole Go definitions by name, and nothing left out silently."""
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("go"), reason="needs go")

SRC = '''package p

// Pay pays.
func (s *State) Pay(a int) bool { // why `
\tif a == '`' {
\t\tgoto out
\t}
out:
\treturn s.ok
}

func (b Bot[T]) Pay() {}

/*
func Dead() {}
*/

var strength = one |
\ttwo

const ( // kinds
\tFirst Kind = iota // one
\tSecond
\tA, B = 1, 2
)

type (
\tBox[T any] struct {
\t\tv T
\t}
)

var text = `
func fake() {
}
`

func Long(
\ta int,
) (int, error) {
\treturn a, nil
}
'''


def run(tmp_path, *args, names):
    (tmp_path / "a.go").write_text(SRC)
    (tmp_path / "a_test.go").write_text("package p\n\nfunc OnlyTest() { Long(1) }\n")
    p = subprocess.run([str(Path(__file__).with_name("code_show")), *args, str(tmp_path), *names], capture_output=True, text=True)
    return p.returncode, p.stdout


def test_methods_and_receivers(tmp_path):
    rc, out = run(tmp_path, names=["Pay"])
    assert rc == 0 and "// Pay pays." in out and "out:\n\treturn s.ok\n}" in out and "func (b Bot[T]) Pay() {}" in out
    rc, out = run(tmp_path, names=["Bot.Pay"])
    assert rc == 0 and "return s.ok" not in out and "Bot[T]" in out


def test_whole_values_types_and_groups(tmp_path):
    rc, out = run(tmp_path, names=["strength", "Second", "B", "Box", "text", "Long"])
    assert rc == 0 and "one |\n\ttwo" in out and "First Kind = iota" in out and "A, B = 1, 2" in out
    assert "\t\tv T\n\t}" in out and "func fake() {\n}\n`" in out and "return a, nil\n}" in out


def test_missing_and_test_only_names_are_reported(tmp_path):
    rc, out = run(tmp_path, names=["Nope", "Dead", "fake", "OnlyTest"])
    assert rc == 1 and all(f"NOT FOUND: {n}" in out for n in ("Nope", "Dead", "fake", "OnlyTest"))
    assert "ALSO IN TEST FILES, not shown: OnlyTest, 1" in out
    assert run(tmp_path, "--tests", names=["OnlyTest"])[0] == 0


def test_what_is_cut_is_named(tmp_path):
    rc, out = run(tmp_path, "--max-chars", "190", names=["State.Pay", "Long"])
    assert rc == 0 and "return s.ok" in out and "return a, nil" not in out
    assert "NOT SHOWN" in out and "Long\n" in out.split("NOT SHOWN")[1]


def test_refs_count_every_name_and_mention_tests(tmp_path):
    rc, out = run(tmp_path, "--refs", names=["A", "B", "Long"])
    assert rc == 0 and "a.go:24: A, B = 1, 2" in out and "ALSO IN TEST FILES, not shown: Long, 1" in out


def test_broken_file_is_reported(tmp_path):
    (tmp_path / "b.go").write_text("package p\n\nfunc Pay( {\n")
    rc, out = run(tmp_path, names=["Pay"])
    assert rc == 1 and "NOT PARSED: b.go" in out and "// Pay pays." in out


def test_single_file_and_linked_folder(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    run(src, names=["Pay"])
    (tmp_path / "link").symlink_to(src)
    for path in (src / "a.go", tmp_path / "link"):
        p = subprocess.run([str(Path(__file__).with_name("code_show")), str(path), "strength"], capture_output=True, text=True)
        assert p.returncode == 0 and "\ttwo" in p.stdout

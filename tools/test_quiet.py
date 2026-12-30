"""tools/quiet.py: summary on the terminal, full output in the log (token-saving trial, 21 Dec)."""
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("quiet", Path(__file__).with_name("quiet.py"))
quiet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quiet)


def test_success_prints_one_line(tmp_path, capsys):
    log = tmp_path / "a.log"
    rc = quiet.main(["--log", str(log), "--", sys.executable, "-c", "for i in range(500): print(i)"])
    out = capsys.readouterr().out.splitlines()
    assert rc == 0 and len(out) == 1 and out[0].startswith("OK (") and str(log) in out[0]
    assert "499" in log.read_text()


def test_failure_shows_tail_and_exit_code(tmp_path, capsys):
    log = tmp_path / "b.log"
    rc = quiet.main(["--log", str(log), "--tail", "5", "--", sys.executable, "-c",
                     "import sys\nfor i in range(100): print(i)\nsys.exit(3)"])
    out = capsys.readouterr().out.splitlines()
    assert rc == 3 and out[-1].startswith("FAIL exit 3")
    assert out[-2] == "99" and "95" in out and "94" not in out and "earlier lines" in out[0]


def test_missing_command(tmp_path, capsys):
    assert quiet.main(["--log", str(tmp_path / "c.log"), "--", "no-such-command-xyz"]) == 127


def test_go_json_parsing():
    g = quiet.GoJSON()
    ev = [
        '{"Action":"output","Package":"p","Test":"TestA","Output":"=== RUN   TestA\\n"}',
        '{"Action":"output","Package":"p","Test":"TestA","Output":"    a_test.go:3: noisy log\\n"}',
        '{"Action":"pass","Package":"p","Test":"TestA"}',
        '{"Action":"output","Package":"p","Test":"TestB/sub","Output":"    b_test.go:9: boom\\n"}',
        '{"Action":"fail","Package":"p","Test":"TestB/sub"}',
        '{"Action":"fail","Package":"p","Test":"TestB"}',
        '{"Action":"fail","Package":"p"}',
        '{"Action":"pass","Package":"q"}',
        "# r\nr/x.go:1: syntax error\n",
    ]
    text = "".join(g.feed(e + ("" if e.endswith("\n") else "\n")) for e in ev)
    assert "noisy log" in text                       # the log keeps everything
    s = "\n".join(g.summary())
    assert "--- FAIL TestB/sub (p)" in s and "boom" in s
    assert "--- FAIL TestB (p)" not in s             # parent of a failing subtest is not repeated
    assert "noisy log" not in s                      # passing tests stay out of the summary
    assert "syntax error" in s
    assert "1 package(s) ok, 1 failed" in s


@pytest.mark.skipif(shutil.which("go") is None, reason="needs go")
def test_go_test_end_to_end(tmp_path, capsys):
    (tmp_path / "go.mod").write_text("module m\n\ngo 1.21\n")
    (tmp_path / "a_test.go").write_text('package m\nimport "testing"\n'
                                        'func TestOK(t *testing.T) { t.Log("quiet please") }\n'
                                        'func TestBad(t *testing.T) { t.Fatal("broken") }\n')
    import os
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        rc = quiet.main(["--log", str(tmp_path / "go.log"), "--", "go", "test", "./..."])
    finally:
        os.chdir(cwd)
    out = capsys.readouterr().out
    assert rc != 0 and "--- FAIL TestBad" in out and "broken" in out and "quiet please" not in out
    assert "quiet please" in (tmp_path / "go.log").read_text()

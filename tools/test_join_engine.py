"""tools/join/join_engine.py on two small branches without a common history."""
import subprocess
import sys
from pathlib import Path

JOIN = Path(__file__).resolve().parent / "join/join_engine.py"


def git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def join(cwd, *a):
    return subprocess.run([sys.executable, str(JOIN), *a], cwd=cwd, capture_output=True, text=True)


def commit(cwd, name, text):
    (cwd / name).parent.mkdir(parents=True, exist_ok=True)
    (cwd / name).write_text(text)
    git(cwd, "add", "-A")
    git(cwd, "commit", "-qm", name)


def test_join_bring_and_leave(tmp_path, monkeypatch):
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@t")
    r = tmp_path / "r"
    r.mkdir()
    git(r, "init", "-q", "-b", "top")
    commit(r, "README.md", "top\n")
    git(r, "checkout", "-q", "--orphan", "engine")
    git(r, "rm", "-rqf", ".")
    commit(r, "go.mod", "module x\n")
    commit(r, "dirac/a.go", "a\n")
    git(r, "checkout", "-qb", "older")
    commit(r, "dirac/b.go", "b\n")
    git(r, "checkout", "-q", "top")
    j = tmp_path / "j"
    assert "lacks the tools" in join(r, "join", str(j), "--top", "top", "--engine", "engine", "--no-patch").stderr
    commit(r, "tools/join/join_engine.py", "x\n")
    x = join(r, "join", str(j), "--top", "top", "--engine", "engine", "--no-patch")
    assert x.returncode == 0 and x.stdout.count("  yes  ") == 4, x.stderr
    assert git(j, "rev-parse", "HEAD:gorge-organic") == git(r, "rev-parse", "engine^{tree}")
    assert "has gorge-organic/ already" in join(j, "join", str(tmp_path / "k"), "--top", "HEAD", "--engine", "engine").stderr

    assert join(j, "bring", "older").returncode == 0
    assert (j / "gorge-organic/dirac/b.go").read_text() == "b\n" and git(j, "merge-base", "--is-ancestor", "older", "HEAD") == ""
    assert join(j, "check").stdout.count("  yes  ") == 4
    # a branch from the time before that merges it in: the join isn't on its first line, and is found all the same
    joined = git(j, "rev-parse", "HEAD")
    git(j, "checkout", "-qb", "thread", git(r, "rev-parse", "top"))
    commit(j, "note", "n\n")
    git(j, "merge", "-q", "--no-edit", joined)
    assert join(j, "check").stdout.count("  yes  ") == 4

    # a commit that changes the folder on its way in is no exact join
    git(r, "checkout", "-q", "--detach", "top")
    git(r, "merge", "-q", "-s", "ours", "--no-commit", "--allow-unrelated-histories", "engine")
    git(r, "read-tree", "--prefix=gorge-organic/", "-u", "engine")
    (r / "gorge-organic/dirac/a.go").write_text("changed\n")
    git(r, "commit", "-qam", "The engine moves into gorge-organic/")
    bad = join(r, "check")
    assert bad.returncode == 1 and "NO " in bad.stdout

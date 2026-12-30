"""smoke_gpu.py's verdicts and avg_saves.py's choice of saves (python -m pytest organic/test_smoke_gpu.py; seconds, no engine)."""
import copy
import json
import sys
from pathlib import Path

import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import avg_saves  # noqa: E402
import smoke_gpu as s  # noqa: E402


def legs():
    """A start with one parameter that has no optimizer state yet, and what two good updates of 7 steps make of it."""
    adam = lambda n: {"step": torch.tensor(float(n)), "exp_avg": torch.ones(3), "exp_avg_sq": torch.ones(3)}   # noqa: E731
    start = {"state": {"a": torch.ones(3), "new": torch.zeros(3), "ids": torch.arange(3)}, "extra": {"opt": {"state": {0: adam(100)}}}}
    end = {"state": {"a": torch.ones(3) + 4e-4, "new": torch.ones(3) * 1e-3, "ids": torch.arange(3)}, "extra": {"opt": {"state": {0: adam(107), 1: adam(7)}}}}
    rows = [{"pi_loss": .1, "v_loss": .1, "entropy": .3, "kl": .003, "compile": {"compiled": 50, "eager": 1, "graphs": 4}},
            {"pi_loss": .1, "v_loss": .1, "entropy": .3, "kl": .004, "compile": {"compiled": 50, "eager": 2, "graphs": 0}}]
    return rows, start, end


def failed(rows, start, end, **kw):
    return [k for k, c in s.judge(rows, start, end, 1e-4, ["a", "new"], compiled=True, **kw).items() if not c["ok"]]


def test_a_good_run_passes():
    assert failed(*legs()) == []
    got = s.judge(*legs(), 1e-4, ["a", "new"])
    assert got["steps"]["new"] == ["new"] and got["optimizer"]["new_parameters"] == 1


def edit(what):
    rows, start, end = legs()
    opt = end["extra"]["opt"]["state"]
    if what == "lost state":
        opt[0]["step"] = torch.tensor(7.0)
    elif what == "nan weight":
        end["state"]["a"][1] = float("nan")
    elif what == "nan loss":
        rows[1]["kl"] = float("nan")
    elif what == "far":
        rows[0]["kl"] = 0.2
    elif what == "one update":
        rows.pop()
    elif what == "jump":
        end["state"]["a"] = torch.ones(3) + 7 * 5e-4   # five times the step size a step
    elif what == "stood still":
        end["state"]["a"] = torch.ones(3)
    elif what == "no optimizer":
        start["extra"] = {}
        opt[0]["step"] = torch.tensor(7.0)
    elif what == "emptied state":
        start["extra"]["opt"]["state"][0]["exp_avg_sq"] = torch.zeros(3)
    elif what == "misplaced state":
        start["extra"]["opt"]["state"][0]["exp_avg_sq"] = torch.ones(4)
    elif what == "slow way":
        rows[1]["compile"]["eager"] = 20
    elif what == "compiles again":
        rows[1]["compile"]["graphs"] = 4
    return rows, start, end


@pytest.mark.parametrize("what,check", [("lost state", "optimizer"), ("nan weight", "training"), ("nan loss", "training"), ("far", "training"), ("one update", "training"),
                                        ("jump", "steps"), ("emptied state", "start"), ("misplaced state", "start"), ("stood still", "steps"), ("no optimizer", "start"), ("slow way", "speed"), ("compiles again", "speed")])
def test_what_it_catches(what, check):
    assert check in failed(*edit(what))


def test_fresh_optimizer_on_purpose():
    assert failed(*edit("no optimizer"), fresh_opt=True) == []


def test_a_run_that_hangs_is_reported(tmp_path):
    assert "stopped after" in s.call([sys.executable, "-c", "import time; time.sleep(9)"], tmp_path / "log", 0.01)
    assert s.call([sys.executable, "-c", "raise SystemExit(3)"], tmp_path / "log", 1) == 3


def test_covers_only_the_same_run(tmp_path, monkeypatch):
    lib, start, other = tmp_path / "lib.so", tmp_path / "a.pt", tmp_path / "b.pt"
    for f in (lib, start, other):
        f.write_bytes(f.name.encode())
    monkeypatch.setenv("ORGANIC_LIB", str(lib))
    argv = ["--run", "x", "--init", str(start), "--compile", "--lr", "1e-4", "--updates", "900", "--seed", "3"]
    rec = tmp_path / "smoke.json"
    rec.write_text(json.dumps({"ok": True, "what": s.key(argv)}))
    same = s.with_flags(argv, {"--run": "y", "--updates": 5, "--seed": 9})
    assert s.covers(rec, same) == 0 and s.covers(rec, ["--compile", *same[:0], *[x for x in same if x != "--compile"]]) == 0
    assert s.covers(rec, [*same, "--few-ops"]) == 1 and s.covers(rec, s.with_flags(same, {"--init": other})) == 1
    lib.write_bytes(b"new engine")
    assert s.covers(rec, same) == 1
    lib.write_bytes(b"lib.so")
    rec.write_text(json.dumps({"ok": False, "what": s.key(argv)}))
    assert s.covers(rec, same) == 1


def test_last_five_saves(tmp_path):
    every_10k = [(10_000 * k, f"u{k}") for k in range(1, 251)] + [(2_500_000, "final")]
    assert [g for g, _ in avg_saves.last_spaced(every_10k)] == [1_500_000, 1_750_000, 2_000_000, 2_250_000, 2_500_000]
    assert avg_saves.last_spaced(every_10k)[-1][1] == "final"
    short = avg_saves.last_spaced(every_10k[:40])   # 400,000 games: over its last half
    assert [g for g, _ in short] == [200_000, 250_000, 300_000, 350_000, 400_000]
    with pytest.raises(SystemExit):
        avg_saves.last_spaced(every_10k[:4])
    for run, n in (("one", 3), ("two", 4)):
        d = tmp_path / run / "ckpt"
        d.mkdir(parents=True)
        (tmp_path / run / "log.jsonl").write_text("".join(json.dumps({"update": u, "games": 100 * (u + 1)}) + "\n" for u in range(n)))
        for u in range(n + 1):   # one save more than the log has
            (d / f"u{u:05d}.pt").touch()
    (tmp_path / "two/final.pt").touch()
    got = sorted(avg_saves.saves_of([tmp_path / "one", tmp_path / "two"]))
    assert [g for g, _ in got] == [100, 200, 300, 400, 500, 600, 700, 700]


def test_average(tmp_path):
    for k in range(3):
        torch.save({"cfg": {"d": 1}, "state": {"cards.ids.weight": torch.full((2,), float(k)), "n": torch.tensor([4])}}, tmp_path / f"{k}.pt")
    avg_saves.average(tmp_path / "avg.pt", [tmp_path / f"{k}.pt" for k in range(3)])
    got = torch.load(tmp_path / "avg.pt", weights_only=False)
    assert got["state"]["cards.ids.weight"].tolist() == [1, 1] and got["state"]["n"].item() == 4
    with pytest.raises(SystemExit, match="same"):
        avg_saves.average(tmp_path / "avg.pt", [tmp_path / "1.pt", copy.copy(tmp_path / "1.pt")])

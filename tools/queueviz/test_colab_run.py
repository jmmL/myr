"""A running Colab job: "waiting for a machine" until its controller has reported, then its own games. Never a share of a
guessed time."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402

T = server.parse_ts
JOB = {"id": "334-colab", "status": "running", "started_utc": "2026-12-25T02:47:09Z", "wall_cap_h": 30,
       "command": ["draft-zero/.venv/bin/python", "organic/cloud/colab_334.py"]}


def status(tmp_path, job_id="334-colab", at="2026-12-25T04:00:00Z", state="running", games=700_000):
    """The file as the 334 controller that is already running writes it (organic/cloud/colab_334.py, show)."""
    p = tmp_path / "status.json"
    p.write_text(json.dumps({"session": {"state": state, "gpu": "L4"}, "compute_units": {"used": 3.0, "cap": 42.0},
                             "jobs": [{"id": job_id, "exp": "334", "state": "running", "progress": round(games / 8_000_000, 3),
                                       "progress_text": f"{games:,} of 8,000,000 games, 650,000 an hour",
                                       "eta_utc": "2026-12-25T15:00:00Z"}], "updated_utc": at}))
    server.COLAB_STATUS = p
    return server.read_colab(T("2026-12-25T04:01:00Z"))


def test_waiting_until_the_controller_has_reported(tmp_path):
    now = T("2026-12-25T04:01:00Z")
    for other in ({"job_id": "332-colab"}, {"at": "2026-12-25T01:00:00Z"}):
        assert server.colab_run(status(tmp_path, **other), JOB, now) == {"machine": False}
    server.COLAB_STATUS = tmp_path / "none.json"
    assert server.colab_run(server.read_colab(now), JOB, now) == {"machine": False}


def test_then_its_own_games(tmp_path):
    r = server.colab_run(status(tmp_path), JOB, T("2026-12-25T04:01:00Z"))
    assert r["machine"] and r["progress"] == 0.087 and r["progress_text"].startswith("700,000 of 8,000,000")
    assert r["eta"] == T("2026-12-25T15:00:00Z")


def test_a_controller_that_went_quiet_is_not_shown_as_on_a_machine(tmp_path):
    r = server.colab_run(status(tmp_path), JOB, T("2026-12-25T05:00:00Z"))
    assert not r["machine"] and r["quiet"] and r["eta"] is None and r["progress_text"]


def test_other_colab_runs_do_not_set_the_expected_time():
    hist = {"stage": {"colab": 1800.0}, "mode": {}, "kaggle_pairs_per_h": 1, "kaggle_rate_n": 0}
    assert server.estimate_duration(JOB, hist)[0] == 30 * 3600 * 0.6

"""What the tracker says a job waits for, and when it flags a hand-written hold as overtaken."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("qv_waits", Path(__file__).with_name("waits.py"))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

NOW = w._ts("2026-12-25T00:00:00Z")


def job(i, **kw):
    return dict({"id": i, "exp_id": "2026-12-23_308_x", "status": "pending", "approved": False}, **kw)


def ask(j, others=(), index=None, now=NOW):
    return w.waits_for(j, {o["id"]: o for o in (j, *others)}, index or {}, now)


def test_date_and_earlier_job_from_waits_for():
    r = ask(job("308-b1", depends_on=["308-a"], waits_for={"not_before": "2026-12-26T00:00:00Z"}), [job("308-a")])
    assert r["kind"] == "date" and r["waits"][0] == "after 308-a" and r["waits"][1].startswith("not before")
    assert not r["stale"]


def test_passed_date_is_flagged():
    r = ask(job("a", waits_for={"not_before": "2026-12-24T00:00:00Z"}))
    assert "has passed" in r["stale"][0]


def test_finished_job_it_named_is_flagged():
    done = job("x", status="done")
    r = ask(job("a", waits_for={"after_job": ["x"]}), [done])
    assert "x has finished" in r["stale"][0]


def test_hand_written_wait_for_a_finished_experiment_is_flagged():
    index = {"2026-12-23_305_m": {"status": "keep"}}
    j = job("238-match-b", note="HOLD 23 Dec: wait for 305 (does it become the crown?).")
    assert "305, which has finished" in ask(j, index=index)["stale"][0]
    assert not ask(j, index={"2026-12-23_305_m": {"status": "running"}})["stale"]


def test_held_description_is_quoted_and_approved_jobs_are_not_held():
    r = ask(job("308-a", description="HELD: tick only after 26 Dec. More text."))
    assert r["waits"] == ["tick only after 26 Dec"]
    assert ask(job("b", approved=True, description="HELD: old"))["kind"] == "ready"


def test_needs_approval_names_the_person():
    assert ask(job("g", needs_approval=["Kaggle GPU hours"]))["kind"] == "person"


def test_malformed_values_neither_crash_nor_make_a_held_job_look_ready():
    for bad in ("tomorrow", {"after_job": 5}, {"after_job": [1, {}]}, {"after_job": []}, {"not_before": "2026-99-99T99:99:99Z"},
                {"not_before": "0001-01-01T00:00:00Z"}, {"not_before": "9999-12-31T23:59:59Z"}):
        for key in ("waits_for", "approve_when"):
            r = ask(job("a", **{key: bad}))
            assert r["kind"] == "held" and r["waits"] == ["approval (no reason recorded)"], (key, bad, r)
    assert ask(job("a", approve_when={"if_verdict": [1]}))["kind"] == "held"


def test_a_condition_on_a_job_it_already_depends_on_is_not_a_missing_approval():
    r = ask(job("b", depends_on=["a"], approve_when={"after_job": ["a"]}), [job("a")])
    assert r["waits"] == ["after a"], r


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_mac_box_counts_what_running_jobs_book():
    import server
    gpu = {"id": "327-s2-with", "status": "running", "resource": "mac-gpu", "cores": 8, "mem_gb": 12}
    assert server.job_cores(gpu, 10) == 8
    assert server.mac_booked([gpu], 10) == (8.0, ["327-s2-with"])
    timing = {"id": "t", "status": "running", "resource": "mac-cpu", "timing_sensitive": True}
    done = dict(gpu, id="old", status="done")
    assert server.mac_booked([timing, done], 10) == (10.0, [])

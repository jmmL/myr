"""tools/bids.py: the sums, the choice, and the files."""
import itertools
import json
import random

import pytest

import bids

SET = bids.load_settings()
REC = bids.load_record()


def bid(i, value=1.0, gpu=3.0, **kw):
    b = {"id": i, "title": i, "type": "strength", "status": "open", "kind": "training", "measured": "search",
         "gain": {"mh3": value, "fdn": value}, "test_error": 0.1, "hours": {"kaggle-gpu": [gpu, gpu]}, "why": "w", "source": "s"}
    b.update(kw)
    return b


def price():
    return bids.prices(SET, [])


def worth(b, p=None):
    return bids.appraise(b, SET, REC, p or price())["value"]


def test_upside_matches_simulation():
    rng = random.Random(1)
    draws = [max(0.0, rng.gauss(-0.4, 1.3)) for _ in range(200000)]
    assert bids.upside(-0.4, 1.3) == pytest.approx(sum(draws) / len(draws), abs=0.01)
    assert bids.upside(0.7, 0) == 0.7 and bids.upside(-0.7, 0) == 0


def test_value_grows_with_gain_and_falls_with_noise_and_follow_on():
    for kind in bids.KINDS:
        values = [worth(bid("a", g, kind=kind)) for g in (0.3, 1, 2, 4)]
        assert values == sorted(values) and values[0] > 0
    assert worth(bid("a", test_error=5)) < worth(bid("a"))
    assert worth(bid("a", follow_on={"kaggle-gpu": 10})) < worth(bid("a"))
    assert worth(bid("a", measured="raw")) < worth(bid("a"))
    assert worth(bid("a", chance_ok=0.5)) == pytest.approx(worth(bid("a")) / 2)


def test_a_kind_that_never_worked_is_marked_down():
    assert worth(bid("a", kind="lessons")) < worth(bid("a", kind="network")) < worth(bid("a", kind="training"))


def test_training_gain_adds_up_and_flattens():
    whole = bids.training_gain(SET, "mh3-joint", 10)
    assert whole == pytest.approx(bids.training_gain(SET, "mh3-joint", 4) + bids.training_gain(SET, "mh3-joint", 6, already=4))
    assert bids.training_gain(SET, "mh3-joint", 1) > bids.training_gain(SET, "mh3-joint", 1, already=20)


def test_choice_is_the_best_of_all_subsets():
    rng = random.Random(3)
    for _ in range(40):
        pool = [bid(str(i), gpu=rng.choice([1, 2, 3.5, 5])) for i in range(7)]
        values = {b["id"]: rng.uniform(0, 0.5) for b in pool}
        have = {"kaggle-gpu": 8.0}

        def total(some):
            used = sum(b["hours"]["kaggle-gpu"][0] for b in some)
            return -1 if used > 8 else sum(values[b["id"]] for b in some) + bids.training_gain(SET, "mh3-joint", 8 - used)

        best = max(total(c) for n in range(8) for c in itertools.combinations(pool, n))
        won, spare = bids.choose(pool, values, SET, have)
        assert total(won) == pytest.approx(best)
        assert spare["kaggle-gpu"] == pytest.approx(8 - sum(b["hours"]["kaggle-gpu"][0] for b in won))


def test_approved_bids_stay_and_use_their_hours():
    small = bid("small", 0.1, 5, status="approved", approved_by="x")
    big = bid("big", 9, 5)
    won, spare = bids.choose([small, big], {"small": 0.0, "big": 5.0}, SET, {"kaggle-gpu": 8.0})
    assert won == [] and spare["kaggle-gpu"] == 3
    text = bids.rank_text(SET, REC, [small, big], {"kaggle-gpu": 8.0, "colab-l4": 0, "mac": 0, "kaggle-cpu": 0})
    assert "approved" in text and "loses" in text


def test_bid_that_needs_several_machines_must_fit_all():
    b = bid("two", 5, hours={"kaggle-gpu": [1, 1], "mac": [20, 30]})
    assert bids.choose([b], {"two": 1.0}, SET, {"kaggle-gpu": 8.0, "mac": 25.0})[0] == []
    assert bids.choose([b], {"two": 1.0}, SET, {"kaggle-gpu": 8.0, "mac": 30.0})[0] == [b]


def test_decide_strength():
    b = bid("a", 1.0)
    good = bids.decide_strength(b, SET, REC, [], {"mh3": (2.0, 0.3), "fdn": (2.0, 0.3)})
    bad = bids.decide_strength(b, SET, REC, [], {"mh3": (-1.0, 0.3), "fdn": (-1.0, 0.3)})
    assert good["adopt"] and good["wrong"] < 0.01 and 1.7 < good["mean"] < 2.0
    assert not bad["adopt"] and bad["regret"] < 0.01
    # a vague result moves the opinion less
    vague = bids.decide_strength(b, SET, REC, [], {"mh3": (-1.0, 6.0), "fdn": (-1.0, 6.0)})
    assert vague["mean"] > bad["mean"] and vague["regret"] > bad["regret"]


def test_small_measured_speed_up_is_adopted_and_slowdown_is_not():
    up = bids.decide_speed(SET, [], {"kaggle-gpu": (1.072, 1.051, 1.093)}, 0.3)
    down = bids.decide_speed(SET, [], {"kaggle-gpu": (0.98, 0.95, 1.01)}, 0.0)
    assert up["adopt"] and up["saved"][0] == pytest.approx(80 * (1 - 1 / 1.072) - 0.3)
    assert not down["adopt"]


def test_needed_scale_breaks_even():
    b = bid("a", 0.2, kind="network", measured="raw")
    scale = bids.needed_scale(b, SET, REC, price(), 0.3)
    assert bids.appraise(b, SET, REC, price(), scale)["value"] == pytest.approx(0.3, abs=1e-6)


def test_mistakes_are_caught():
    assert bids.problems(bid("a"), SET) == []
    assert bids.problems(bid("a", 0.0), SET)
    assert bids.problems(bid("a", 51.5), SET)
    assert bids.problems(bid("a", hours={"kaggle-gpu": [3, 2]}), SET)
    assert bids.problems(bid("a", hours={"tpu": [1, 1]}), SET)
    assert bids.problems(bid("a", status="approved"), SET)
    assert bids.problems(bid("a", gian=1), SET)
    assert bids.problems(bids.template("a", "speed"), SET), "an unfilled template is not a bid"


def test_files_in_the_repo_are_good():
    assert bids.load_bids(SET)[1] == []


def test_commands(tmp_path, monkeypatch, capsys):
    for name in ("settings.json", "record.tsv"):
        (tmp_path / name).write_text((bids.BIDS / name).read_text())
    queue = tmp_path / "QUEUE"
    monkeypatch.setattr(bids, "BIDS", tmp_path)
    monkeypatch.setattr(bids, "QUEUE", queue)
    assert bids.main(["new", "x", "--kind", "speed"]) == 0
    assert bids.main(["new", "x", "--kind", "speed"]) == 2
    assert bids.main(["check"]) == 1
    (tmp_path / "x.json").write_text(json.dumps(bid("x", jobs=["x-train"])))
    queue.write_text(json.dumps({"jobs": [
        {"id": "x-train", "status": "pending", "resource": "kaggle-gpu"}, {"id": "m", "status": "pending", "resource": "mac-cpu"}]}))
    assert bids.main(["check"]) == 0
    queue.write_text(json.dumps({"jobs": [{"id": "y", "status": "pending", "resource": "kaggle-gpu"}]}))
    capsys.readouterr()
    assert bids.main(["check"]) == 1 and "without a bid: y" in capsys.readouterr().out
    assert bids.main(["rank"]) == 0 and bids.main(["show", "x"]) == 0 and bids.main(["show", "nope"]) == 2
    assert bids.main(["decide", "x"]) == 2
    assert bids.main(["record", "x", "network", "0.5", "-0.2"]) == 0
    assert bids.main(["record", "x", "network", "0.5", "-0.2"]) == 2
    assert bids.load_record()[-1]["observed"] == -0.2


def test_a_free_hour_has_a_small_price():
    """A long sweep that promises next to nothing loses although its machine is free."""
    p = bids.prices(SET, [])
    assert 0 < p["kaggle-cpu"] < p["mac"] / 4
    big, small = bid("sweep", 0.01, hours={"kaggle-cpu": [1000, 1000]}), bid("match", 1.0, hours={"kaggle-cpu": [100, 100]})
    text = bids.rank_text(SET, REC, [big, small], {"kaggle-gpu": 0, "colab-l4": 0, "mac": 0, "kaggle-cpu": 2000})
    lines = {ln.split("|")[1].strip(): ln for ln in text.splitlines() if ln.startswith("| ")}
    assert "worth less than its hours" in lines["sweep"] and "free: in this order" in lines["match"]


def test_jobs_that_need_a_bid(tmp_path):
    q = tmp_path / "QUEUE.json"
    jobs = [{"id": "gpu", "resource": "kaggle-gpu"}, {"id": "colab", "resource": "local-light", "uses": ["colab"]},
            {"id": "long", "resource": "mac-cpu", "wall_cap_h": 9}, {"id": "short", "resource": "mac-cpu", "wall_cap_h": 8},
            {"id": "free", "resource": "kaggle-cpu", "wall_cap_h": 40}, {"id": "covered", "resource": "kaggle-gpu", "exp_id": "2026-12-01_400_x"}]
    q.write_text(json.dumps({"jobs": [j | {"status": "pending"} for j in jobs]}))
    assert bids.unbid_jobs(SET, [bid("400")], q) == ["gpu", "colab", "long"]


def test_out_of_date(tmp_path):
    for d in ("experiments", "organic/bots"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "experiments/INDEX.tsv").write_text("exp_id\tstatus\n2026-12-01_400_x\tkeep\n2026-12-01_401_y\tqueued\n")
    (tmp_path / "organic/bots/current.json").write_text(json.dumps({"_doc": "", "mh3": {"bot": "c2"}}))
    jobs = [{"id": "a", "target_bot": "c1"}, {"id": "b", "target_bot": "c2"}, {"id": "c", "exp_id": "2026-12-01_401_y"}, {"id": "d"}]
    (tmp_path / "experiments/QUEUE.json").write_text(json.dumps({"experiments": {"401": {"bot": "c1"}}, "jobs": [j | {"status": "pending"} for j in jobs]}))
    said = bids.out_of_date([bid("400"), bid("401"), bid("400b", status="done"), bid("400c", next_step="more")], tmp_path)
    assert [x.split()[1] for x in said] == ["400", "a", "c"]


def test_speeds_from_the_logs(tmp_path):
    def run(where, device, games, hours, updates=3):
        d = tmp_path / "organic/runs" / where
        d.mkdir(parents=True)
        (d / "config.json").write_text(json.dumps({"args": {"train_device": device}}))
        (d / "log.jsonl").write_text("".join(json.dumps({"games": games * i // updates, "wall_h": hours * i / updates}) + "\n" for i in range(1, updates + 1)))
    run("339-long/g01", "mps", 300_000, 1.5)
    run("339-long/g02", "mps", 600_000, 3)
    run("339-long/g02.part.old.1", "mps", 9_000, 3)
    run("339-long/bench", "mps", 9_000, 0.1)
    run("355-new/colab/seg0", "cuda", 900_000, 2)
    run("301-old/kaggle/A", "cuda", 900_000, 2)
    logs = bids.from_logs(tmp_path)
    assert logs == {"339-long": {"machine": "mac", "games": 900_000, "hours": 3.0, "speed": 200_000},
                    "355-new": {"machine": "colab-l4", "games": 900_000, "hours": 1.33, "speed": 450_000}}
    s = json.loads(json.dumps(SET))
    s["resources"]["mac"]["games_per_hour"], s["runs"]["mh3-joint"]["chain"] = 87_000, {"339-long": None, "355-new": None}
    said = bids.refresh(s, logs)
    assert s["resources"]["mac"]["games_per_hour"] == 200_000 and s["resources"]["colab-l4"]["games_per_hour"] == 450_000
    assert s["runs"]["mh3-joint"]["games_so_far"] == s["runs"]["mh3-joint"]["games_before"] + 1_800_000 and len(said) == 3
    assert bids.refresh(s, logs) == []

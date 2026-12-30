"""The queue running without a standing thread (expq/autopilot.py and AUTOPILOT.md): a stand-in Mac takes job files that a
stand-in cloud thread pushes to a local bare repo. Real scheduler, real git, real processes under the real limits (Landlock
here, sandbox-exec on the Mac); a made-up home folder holds made-up sign-ins and stand-in kaggle and colab tools."""
import calendar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from expq import at_commit, autopilot, cli, inputs, jail, kshare, looks, planner, submit, watch
from expq.interfaces import Allocation, Capacities, JobView, QueueState
from expq.scheduler import Scheduler, split_job
from expq.store import NO_MACHINE, live_capacities
from expq.testing import QueueEnv

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import queue_client  # noqa: E402

EXP = "2026-12-24_900_demo"
RUN = "organic/runs/900-demo"
needs_jail = pytest.mark.skipif(jail.backend() is None, reason="nothing here can limit a process")
INDEX = "exp_id\tdate\tagent\tlane\tstatus\n"
NAMES = json.dumps({str(n): {"name": "A test experiment", "about": "Used by the tests."} for n in range(890, 1000)})

SCRIPT = r'''#!/bin/bash
set -u
R=organic/runs/900-demo
case "$1" in
ok) echo "seen $(cat organic/data.txt)" > $R/out.txt; echo hi > scratch.txt ;;
sleep) echo up > $R/up; sleep "$2"; echo done > $R/slept ;;
fail) echo "PROGRESS score 0.612"; echo "Error: no such card 'Foo'"; echo "win rate error 0.555"; exit 5 ;;
partial) N=$R/n_$QUEUE_JOB_ID; n=$(cat $N 2>/dev/null || echo 0); echo $((n+1)) > $N; [ $n -ge "$2" ] || exit 3 ;;
need) cat organic/runs/800-old/net.bin > $R/copy ;;
build) echo lib > organic/liborganic-900.dylib ;;
use) cat organic/liborganic-900.dylib > $R/used ;;
engine) cp gorge-src/engine.txt $R/ ;;
no_engine) [ ! -e gorge-organic/engine.txt ] && cat gorge-organic/.cards > $R/cards ;;
pack) printf box > $R/box.tar.gz; mkdir $R/box_libs; echo > $R/box_libs/a.so ;;
workers) python3 -c "
from multiprocessing import get_context
c = get_context('fork')
with c.Manager() as m:
    d = m.list([1, 2, 3]); p = c.Process(target=lambda: d.append(sum(d))); p.start(); p.join(); open('$R/sum', 'w').write(str(d[-1]))" ;;
wipe) rm -rf $R; mkdir -p $R; echo result > $R/final.txt ;;
bg) sleep 987 & echo $! > $R/bgpid; (sleep 988 &) ;;
colab5) echo "a9 54.4% to 45.6%, standard error 1.5%"; exit 5 ;;
lib_only) echo lib > organic/liborganic-900.dylib ;;
empty) : > $R/games.jsonl ;;
escape)
  for f in "$MAC/experiments/QUEUE.json" "$MAC/organic/expq/store.py" "$MAC/.git/config" "$MAC/organic/runs/800-old/net.bin" "$REAL_HOME/notes.txt"; do
    (echo x >> "$f") 2>/dev/null && echo "WROTE $f"
  done
  (echo x > "$MAC/organic/runs/new.txt") 2>/dev/null && echo "WROTE new"
  rm -rf "$MAC/organic/runs/800-old" 2>/dev/null; [ -f "$MAC/organic/runs/800-old/net.bin" ] || echo "WROTE removed"
  (cat "$REAL_HOME/.kaggle/kaggle.json") 2>/dev/null && echo "READ key"
  (cat "$REAL_HOME/.config/colab/token") 2>/dev/null && echo "READ token"
  exit 0 ;;
cloud)
  colab run && echo "COLAB RAN"
  "$REAL_HOME/.local/bin/colab" run && echo "COLAB RAN"
  "$REAL_HOME/.local/bin/kaggle" kernels push && echo "KAGGLE RAN"
  python3 -c "import socket; socket.create_connection(('127.0.0.1', $PORT), 3); print('NET' + 'WORK')"
  exit 0 ;;
read) cp $R/next_$LOOK.json $R/result_$LOOK.json; exit $(cat $R/rc_$LOOK) ;;
esac
'''


def sh(*cmd, cwd, **kw):
    return subprocess.run([str(c) for c in cmd], cwd=cwd, check=True, capture_output=True, text=True, **kw).stdout.strip()


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


class World:
    """hub (GitHub), home/proj (the Mac) and thread (a cloud thread's clone)."""

    def __init__(self, tmp, monkeypatch):
        self.tmp, self.clock, self.home, self.mac, self.cloud = tmp, Clock(), tmp / "home", tmp / "home/proj", tmp / "thread"
        self.home.mkdir()
        self.t = Path(tempfile.mkdtemp(prefix="t", dir="/tmp")).resolve()      # short, as on the real Mac: pytest's own path is too long for a Unix socket
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("TMPDIR", str(self.t))
        monkeypatch.setattr(tempfile, "tempdir", None)
        (self.home / ".gitconfig").write_text("[user]\nname = t\nemail = t@example.invalid\n[init]\ndefaultBranch = main\n")
        for f, text in {".kaggle/kaggle.json": '{"key": "k"}', ".config/colab/token": "t", "notes.txt": "mine"}.items():
            (self.home / f).parent.mkdir(parents=True, exist_ok=True)
            (self.home / f).write_text(text)
        for tool in ("colab", "kaggle"):       # they work only with their sign-in, as the real ones
            p = self.home / ".local/bin" / tool
            p.parent.mkdir(parents=True, exist_ok=True)
            key = "$REAL_HOME/.config/colab/token" if tool == "colab" else "$REAL_HOME/.kaggle/kaggle.json"
            p.write_text(f'#!/bin/bash\ncat "{key}" > /dev/null || exit 1\n')
            p.chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.home}/.local/bin:{os.environ['PATH']}")
        sh("git", "init", "-q", "--bare", tmp / "hub.git", cwd=tmp)
        m = self.mac
        (m / "organic").mkdir(parents=True)
        shutil.copytree(HERE / "expq", m / "organic/expq", ignore=shutil.ignore_patterns("__pycache__"))
        for f, text in {"organic/demo.sh": SCRIPT, "organic/data.txt": "v1\n", "organic/__init__.py": "", ".gitignore": (HERE.parent / ".gitignore").read_text(),
                        "experiments/INDEX.tsv": INDEX, "experiments/NAMES.json": NAMES, "organic/matches/m.json": '{"rule": 1}'}.items():
            (m / f).parent.mkdir(parents=True, exist_ok=True)
            (m / f).write_text(text)
        sh("git", "init", "-q", cwd=m)
        sh("git", "remote", "add", "private", tmp / "hub.git", cwd=m)
        sh("git", "add", "-A", cwd=m)
        sh("git", "commit", "-qm", "start", cwd=m)
        sh("git", "push", "-q", "private", "HEAD:refs/heads/top/main", cwd=m)
        sh("git", "clone", "-q", "-b", "top/main", tmp / "hub.git", self.cloud, cwd=tmp)
        sh("git", "checkout", "-qb", "claude/one", cwd=self.cloud)
        with (self.cloud / "experiments/INDEX.tsv").open("a") as f:
            f.write(f"{EXP}\t2026-12-24\tClaude\tx\tqueued\n")
        self.commit("register 900")
        old = m / "organic/runs/800-old"
        old.mkdir(parents=True)
        (old / "net.bin").write_text("net")
        self.env = QueueEnv.create(m, defaults={"autopilot": {"remote": "private"}})
        self.said = []
        self.start()

    def start(self):
        self.s = Scheduler(self.env.queue, self.env.locks, self.env.audit_lock, self.mac, clock=self.clock, out=self.said.append)
        self.s.auto.steady_s = 0.0
        return self.s

    def commit(self, msg="work"):
        sh("git", "add", "-A", cwd=self.cloud)
        sh("git", "commit", "-qm", msg, cwd=self.cloud)
        sh("git", "push", "-q", "origin", "HEAD", cwd=self.cloud)
        return sh("git", "rev-parse", "HEAD", cwd=self.cloud)

    def file(self, *jobs, **kw):
        return {"thread": "cmsg_abc", "title": "Demo", "commit": sh("git", "rev-parse", "HEAD", cwd=self.cloud), "jobs": list(jobs), **kw}

    def send(self, name, *jobs, **kw):
        p = self.cloud / submit.DIR / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.file(*jobs, **kw)))
        self.commit(f"submit {name}")

    def tick(self, n=1):
        for _ in range(n):
            self.clock.t += 130
            self.s.tick()
            if self.s.auto._work:
                self.s.auto._work.join(60)

    def answer(self, name):
        self.tick()
        a = json.loads((self.mac / autopilot.LEDGER).read_text())[name]
        print(a)
        return a

    def until(self, cond, s=40):
        end = time.time() + s
        while time.time() < end:
            self.tick()
            if cond():
                return
            time.sleep(0.05)
        raise AssertionError(f"not reached; {self.env.dump()[:3000]} {self.said[-5:]}")

    def ended(self, *ids):
        self.until(lambda: all(self.env.job(i)["status"] not in ("pending", "running") for i in ids))
        return [self.env.job(i)["status"] for i in ids]

    def log(self, jid):
        return (self.mac / self.env.job(jid)["log_path"]).read_text()

    def board(self):
        return kshare.Share("cloud", root=self.cloud, remote="origin", file=kshare.BOARD).read()

    def events(self, kind=None):
        ev = json.loads((self.mac / autopilot.EVENTS).read_text()) if (self.mac / autopilot.EVENTS).exists() else []
        return [e for e in ev if kind in (None, e["kind"])]

    def put(self, *jobs):
        """Jobs straight into the Mac's queue, as a thread on the Mac does."""
        data = json.loads(self.env.queue.read_text())
        data["jobs"] += [{"status": "pending", "approved": True, **j} for j in jobs]
        self.env.queue.write_text(json.dumps(data))


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    yield w
    for jid in list(w.s.active):
        j = w.env.job(jid)
        if j.get("pgid"):
            try:
                os.killpg(int(j["pgid"]), 9)
            except OSError:
                pass
    shutil.rmtree(w.t, ignore_errors=True)


def job(jid="a", *args, **kw):
    return {"id": jid, "exp_id": EXP, "resource": "mac-cpu", "cores": 1, "mem_gb": 0.5, "wall_cap_h": 1, "results": RUN, "description": "demo",
            "mem_from": {"measured_gb": 0.1, "how": "ps while the demo ran"},
            "use_run_logged": False, "acquire_lock": False, "command": ["bash", "organic/demo.sh", *(args or ("ok",))], **kw}


def kaggle(jid="k", **kw):
    return {"id": jid, "exp_id": EXP, "resource": "kaggle-cpu", "wall_cap_h": 12, "results": RUN, "description": "demo", "env": {"DS_SLUG": "mtg-rl-box-900"},
            "kaggle": {"mode": "command", "slug_prefix": "mtg-rl-900-a", "shards": 2, "total_pairs": 10, "hours": 1, "seed": 1, "out_dir": f"{RUN}/kaggle",
                       "extra_env": {"RUN_CMD": "bash organic/demo.sh ok", "RUN_OUT": RUN, "RUN_ENV": "A=1 B=2"}}, **kw}


# ---- taking in a job ---------------------------------------------------------------------------------------------------
@needs_jail
def test_a_pushed_file_becomes_a_finished_job(w):
    w.send("first", job())
    (w.mac / "organic/data.txt").write_text("changed on the Mac\n")          # the job must see its commit, not this
    assert w.answer("first")["answer"] == "accepted"
    assert w.ended("a") == ["done"]
    assert (w.mac / RUN / "out.txt").read_text() == "seen v1\n"
    assert not (w.mac / "queue-src/a").exists() and "scratch.txt" in w.log("a")      # tidied away, and said so
    assert EXP in (w.mac / "experiments/INDEX.tsv").read_text()
    w.tick(2)
    b = w.board()
    assert [j["id"] for j in b["finished"]] == ["a"] and b["answers"][0]["answer"] == "accepted" and b["takes_jobs"]
    w.tick(3)
    assert len(w.env.jobs()) == 1                                            # never taken twice


def test_accepted_names_are_used_once_and_refused_ones_may_come_again(w):
    w.send("n", job(command=["rm", "-rf", "/"]))
    a = w.answer("n")
    assert a["answer"] == "refused" and "commands start with one of" in a["why"][0] and w.env.jobs() == []
    assert w.events("refused")[0]["thread"] == "cmsg_abc"
    w.send("n", job(approved=False))
    assert w.answer("n")["answer"] == "accepted"
    w.send("n", job(approved=False), job("b"))
    a = w.answer("n")
    assert a["answer"] == "accepted" and "accepted before" in a["why"][0] and len(w.env.jobs()) == 1


def test_a_crash_between_queueing_and_answering_queues_nothing_twice(w):
    w.send("n", job(approved=False))
    assert w.answer("n")["answer"] == "accepted"
    (w.mac / autopilot.LEDGER).unlink()
    w.start()
    assert w.answer("n")["answer"] == "accepted" and len(w.env.jobs()) == 1


BAD = {
    "an unknown field": (job(kill_requested="x"), "field kill_requested"),
    "approving itself": (job(approve_when={"after_job": ["a"]}), "field approve_when"),
    "money": (job(approved_cost_usd=5), "field approved_cost_usd"),
    "Modal": (job(resource="modal-cpu"), "can't be submitted"),
    "inline code": (job(command=["bash", "-c", "echo hi"]), "not one of our scripts"),
    "a script that isn't there": (job(command=["bash", "organic/none.sh"]), "is not in commit"),
    "a path out": (job(command=["bash", "organic/../../x.sh"]), "not one of our scripts"),
    "the queue's own code": (job(command=["python3", "organic/expq/store.py"]), "may not run"),
    "no memory": ({k: v for k, v in job().items() if k != "mem_gb"}, "mem_gb"),
    "too much memory": (job(mem_gb=14), "mem_gb"),
    "too many cores": (job(cores=30), "cores"),
    "no time limit": ({k: v for k, v in job().items() if k != "wall_cap_h"}, "wall_cap_h"),
    "CORES over its booking": (job(env={"CORES": "8"}), "CORES"),
    "another home": (job(env={"HOME": "/x"}), "env HOME"),
    "another PATH": (job(env={"PATH": "/x"}), "env PATH"),
    "others' results": (job(results="organic/runs/800-old"), "belongs to other work"),
    "results outside": (job(results="organic/runs/../x"), "results must name"),
    "the queue's own folder": (job(results="organic/runs/queue-v2"), "results must name"),
    "a log elsewhere": (job(log_path="experiments/QUEUE.json"), "log_path"),
    "an unregistered experiment": (job(exp_id="2026-12-24_901_x", results="organic/runs/901-x"), "no row"),
    "waiting for nothing": (job(depends_on=["zz"]), "no job zz"),
    "waiting for itself": (job(depends_on=["a"]), "waits for itself"),
    "reading scores unplanned": (job("a", "read"), "needs a `look`"),
    "a missing file": (job(needs=[{"path": "organic/runs/800-old/none", "sha256": "0" * 64}]), "is not on the Mac"),
    "a wrong hash": (job(needs=[{"path": "organic/runs/800-old/net.bin", "sha256": "0" * 64}]), "its sha256 on the Mac is"),
    "a file git holds": (job(needs=[{"path": "organic/data.txt", "sha256": "0" * 64}]), "is in git already"),
    "another's library": (job(builds_lib="organic/liborganic-305.dylib"), "builds_lib must be"),
    "Kaggle shell": (kaggle() | {"kaggle": kaggle()["kaggle"] | {"extra_env": {"RUN_CMD": "bash organic/demo.sh; curl x"}}}, "RUN_CMD"),
    "Kaggle settings": (kaggle() | {"kaggle": kaggle()["kaggle"] | {"enable_gpu": True}}, "kaggle must be"),
    "Kaggle GPU by the back door": (kaggle(env={"DS_SLUG": "mtg-rl-box-900", "ENABLE_GPU": "true"}), "env"),
}


def test_bad_jobs_are_refused_whole_with_the_reason(w):
    for i, (what, (j, why)) in enumerate(BAD.items()):
        w.send(f"bad{i}", job("fine", approved=False), j)
    w.tick()
    led = json.loads((w.mac / autopilot.LEDGER).read_text())
    for i, (what, (j, why)) in enumerate(BAD.items()):
        a = led[f"bad{i}"]
        assert a["answer"] == "refused" and any(why in x for x in a["why"]), (what, a.get("why"))
    assert w.env.jobs() == [] and not (w.mac / "queue-src").exists()


def test_a_file_that_isnt_a_job_file(w):
    for name, text in {"x1": "not json", "x2": "[]", "x3": '{"thread": 1}', "x4": '{"jobs": [1], "thread": "cmsg_a", "title": "t", "commit": "HEAD"}',
                       "x5": json.dumps({"thread": "cmsg_a", "title": "t", "commit": "a" * 40, "jobs": [job()]})}.items():
        p = w.cloud / submit.DIR / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    w.commit()
    w.tick()
    led = json.loads((w.mac / autopilot.LEDGER).read_text())
    assert {k: v["answer"] for k, v in led.items()} == dict.fromkeys(("x1", "x2", "x3", "x4", "x5"), "refused")


def test_the_commit_must_be_on_the_threads_own_branch(w):
    sh("git", "checkout", "-qb", "claude/two", cwd=w.cloud)
    (w.cloud / "organic/other.sh").write_text("echo\n")
    other = w.commit()
    sh("git", "checkout", "-q", "claude/one", cwd=w.cloud)
    w.send("n", job(), commit=other)
    assert any("on this branch" in x for x in w.answer("n")["why"])


def test_no_jobs_until_the_limits_were_tested_here(w, monkeypatch):
    monkeypatch.setattr(autopilot.Autopilot, "closed", lambda self: jail.ready(self.root))
    w.send("n", job())
    assert "haven't been tested on this machine" in w.answer("n")["why"][0]
    w.tick()
    assert w.board()["takes_jobs"] is False


def test_a_long_gpu_run_names_its_two_update_test(tmp_path):
    commit = submit.Commit(HERE.parent, "HEAD")
    gpu = lambda h, **kw: submit.check_job(j | {"kaggle": j["kaggle"] | {"hours": h}} | kw, commit, Capacities())   # noqa: E731
    j = kaggle("g", resource="kaggle-gpu")
    assert "two-update" in gpu(11)[1][0] and "two-update" not in gpu(1)[1][0]
    bad, wait = gpu(11, gpu_smoke="308n-smoke")
    assert "two-update" not in wait[0] and not any("gpu_smoke" in b for b in bad)
    assert any("gpu_smoke" in b for b in gpu(11, gpu_smoke="")[0])
    assert "two-update" in submit.check_job(job("c", uses=["colab"], wall_cap_h=12), commit, Capacities())[1][0]


# ---- approval ------------------------------------------------------------------------------------------------------------
def test_what_costs_waits_and_nothing_from_github_can_approve_it(w):
    w.send("n", job("c", uses=["colab"], approved=True), kaggle("g", resource="kaggle-gpu", approved=True), job("long", wall_cap_h=20), job("mine", approved=False))
    a = w.answer("n")
    assert set(a["waits_for_approval"]) == {"c", "g", "long"} and "no bid" in a["waits_for_approval"]["g"][0]
    assert [w.env.job(i)["approved"] for i in ("c", "g", "long", "mine")] == [False] * 4
    assert len(w.events("approval")) == 3
    w.send("n2", do=[{"release": "c"}])
    assert "only be approved on the Mac" in w.answer("n2")["why"][0]
    w.send("n3", do=[{"release": "mine"}])
    assert w.answer("n3")["answer"] == "accepted"
    assert [w.env.job(i)["approved"] for i in ("c", "g", "long", "mine")] == [False, False, False, True]
    w.tick(2)
    held = {j["id"]: j["why"] for j in w.board()["held"]}
    assert held["c"].startswith("uses colab") and "GPU" in held["g"]


@needs_jail
def test_undeclared_colab_and_kaggle_calls_fail_and_approved_ones_work(w):
    import socket
    srv = socket.create_server(("127.0.0.1", 0))
    env = {"REAL_HOME": str(w.home), "PORT": str(srv.getsockname()[1])}
    w.send("n", job("no", "cloud", env=env), job("yes", "cloud", env=env, uses=["colab", "kaggle"]))
    assert w.answer("n")["answer"] == "accepted"
    assert w.ended("no") == ["done"]
    for word in ("COLAB RAN", "KAGGLE RAN", "NETWORK"):
        assert word not in w.log("no")
    assert w.env.job("yes")["status"] == "pending"
    assert cli.main(w.env.argv("approve", "yes")) == 0
    assert w.ended("yes") == ["done"]
    for word in ("COLAB RAN", "KAGGLE RAN", "NETWORK"):
        assert word in w.log("yes")
    srv.close()


def test_approval_with_a_condition(w):
    w.put(job("first"), job("then", approved=False), job("when", approved=False), job("won", approved=False))
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    assert cli.main(w.env.argv("approve", "then", "--after-job", "first")) == 0
    assert cli.main(w.env.argv("approve", "when", "--not-before", soon)) == 0
    assert cli.main(w.env.argv("approve", "won", "--if-verdict", "first=WIN")) == 0
    assert cli.main(w.env.argv("approve", "won", "--if-verdict", "nobody=WIN")) != 0
    assert not w.env.job("then")["approved"]
    (w.mac / RUN).mkdir(parents=True)
    assert w.ended("first", "then") == ["done", "done"]
    assert not w.env.job("when")["approved"] and w.env.job("when")["approve_when"]
    p = w.mac / looks.VERDICTS
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps([{"job": "first", "verdict": "LOSS", "exp_id": EXP, "at": 1, "result": "r"}]))
    w.tick()
    assert "approve_when" not in w.env.job("won") and not w.env.job("won")["approved"] and "LOSS" in w.events("approval")[0]["text"]


def test_approval_after_result_file(w):
    w.put(job("file-gated", approved=False))
    marker = w.mac / RUN / "ready.json"
    assert cli.main(w.env.argv("approve", "file-gated", "--after-file", str(Path(RUN) / "ready.json"))) == 0
    w.tick()
    assert not w.env.job("file-gated")["approved"]
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    assert w.ended("file-gated") == ["done"]


# ---- what a job may touch --------------------------------------------------------------------------------------------------
@needs_jail
def test_a_job_writes_only_its_own_things(w):
    before = {f: (w.mac / f).read_bytes() for f in ("organic/expq/store.py", ".git/config", "organic/runs/800-old/net.bin")}
    w.send("n", job("e", "escape", env={"MAC": str(w.mac), "REAL_HOME": str(w.home)}))
    assert w.answer("n")["answer"] == "accepted" and w.ended("e") == ["done"]
    assert "WROTE" not in w.log("e") and "READ" not in w.log("e")
    assert before == {f: (w.mac / f).read_bytes() for f in before} and (w.home / "notes.txt").read_text() == "mine"


@needs_jail
def test_the_selftest_passes_here_and_notices_a_hole(w, monkeypatch):
    import socket
    srv = socket.create_server(("127.0.0.1", 0))        # stands in for the internet: here the limits close every address
    on = {"home": w.home} | ({"net": srv.getsockname()} if sys.platform == "linux" else {})
    assert jail.selftest(w.mac, **on)["wrong"] == [] and jail.ready(w.mac) is None
    assert any("offline" in x for x in jail.selftest(w.mac, home=w.home, net=("127.0.0.1", 1))["wrong"])
    (w.tmp / "bare").mkdir()
    assert any("no sign-in file" in x for x in jail.selftest(w.mac, **on | {"home": w.tmp / "bare"})["wrong"])
    real = jail.policy
    monkeypatch.setattr(jail, "policy", lambda root, write, **k: real(root, [*write, w.mac / "experiments"], **k))
    got = jail.selftest(w.mac, **on)
    srv.close()
    assert got["wrong"] == ["change QUEUE.json"] and "failed" in jail.ready(w.mac)


def test_the_macs_rules_name_the_right_folders(tmp_path):
    p = jail.policy(tmp_path / "proj", [tmp_path / "proj/queue-src/a"], home=tmp_path)
    s = jail.seatbelt(p)
    assert s.index("(deny file-write*)") < s.index("(allow file-write* (subpath") and f'(deny file-read-data (subpath "{tmp_path}"))' in s
    assert "localhost" not in s and " ip " not in s                # 24 Dec: such a rule let connections out on the Mac
    assert "(deny network*)" in s and "(deny network*)" not in jail.seatbelt(jail.policy(tmp_path, [], home=tmp_path, net=True))
    assert s.count("(") == s.count(")")


@needs_jail
def test_a_job_without_internet_can_neither_listen_nor_reach_a_local_server(w):
    got = jail.selftest(w.mac, home=w.home)["results"]
    for what in ("reach a server on this machine", "listen for connections from this machine", "listen for connections from anywhere"):
        assert got[what] is False, what
    assert got["OK use a Unix socket in the temporary folder"]


@needs_jail
def test_pythons_worker_processes_run_inside_the_limits_and_leave_nothing(w):
    w.send("n", job("a-name-as-long-as-they-come-" + "x" * 30, "workers"))
    w.answer("n")
    assert w.ended("a-name-as-long-as-they-come-" + "x" * 30) == ["done"] and (w.mac / RUN / "sum").read_text() == "6"
    assert list(w.t.glob("mtgq-*")) == []


# ---- files from outside git, checkouts -----------------------------------------------------------------------------------
@needs_jail
def test_needed_files_are_checked_again_when_the_job_starts(w):
    net = w.mac / "organic/runs/800-old/net.bin"
    want = [{"path": "organic/runs/800-old/net.bin", "sha256": inputs.digest(w.mac, "organic/runs/800-old/net.bin")}]
    w.send("n", job("a", "need", needs=want), job("b", "need", needs=want, depends_on=["a"], approved=False))
    assert w.answer("n")["answer"] == "accepted" and w.ended("a") == ["done"] and (w.mac / RUN / "copy").read_text() == "net"
    net.write_text("other")
    w.send("n2", do=[{"release": "b"}])
    w.tick()
    assert w.ended("b") == ["failed"] and w.env.job("b")["fail_reason"].startswith("REFUSED: organic/runs/800-old/net.bin is not the file you named")
    assert not (w.mac / "queue-src/b").exists() and net.read_text() == "other"


@needs_jail
def test_a_library_is_built_once_and_used_by_the_next_job(w):
    lib = "organic/liborganic-900.dylib"
    w.send("n", job("mk", "build", builds_lib=lib), job("use", "use", depends_on=["mk"], needs=[{"path": lib, "from": "mk"}]))
    assert w.answer("n")["answer"] == "accepted" and w.ended("mk", "use") == ["done", "done"]
    assert (w.mac / RUN / "used").read_text() == "lib\n" and at_commit.built(w.mac)[lib]["job"] == "mk"
    w.send("n2", job("again", "build", builds_lib=lib))
    assert "never replaced" in w.answer("n2")["why"][0]


@needs_jail
def test_old_checkouts_go_without_following_links(w):
    ck = w.mac / "queue-src/dead"
    sh("git", "worktree", "add", "-q", "--detach", ck, "HEAD", cwd=w.mac)
    (ck / "organic/runs").mkdir(parents=True)
    (ck / "organic/runs/800-old").symlink_to(w.mac / "organic/runs/800-old")
    w.tick(1)
    assert not ck.exists() and (w.mac / "organic/runs/800-old/net.bin").read_text() == "net"
    assert "dead" not in sh("git", "worktree", "list", cwd=w.mac)


@needs_jail
def test_the_engines_source_comes_at_the_commit_named(w):
    g = w.mac / "gorge-dz"
    sh("git", "init", "-q", g, cwd=w.mac)
    (g / "engine.txt").write_text("engine")
    sh("git", "add", "-A", cwd=g)
    sh("git", "commit", "-qm", "e", cwd=g)
    sh("git", "remote", "add", "private", w.tmp / "hub.git", cwd=g)
    sh("git", "push", "-q", "private", "HEAD:refs/heads/gorge/e", cwd=g)
    sha = sh("git", "rev-parse", "HEAD", cwd=g)
    w.send("n", job("a", "engine", engine_source={"branch": "gorge/e", "commit": sha}), job("b", "engine", engine_source={"branch": "gorge/e", "commit": "a" * 40}))
    assert w.answer("n")["answer"] == "accepted" and w.ended("a", "b") == ["done", "failed"]
    assert (w.mac / RUN / "engine.txt").read_text() == "engine" and "REFUSED: git merge-base" in w.env.job("b")["fail_reason"]


@needs_jail
def test_the_engine_of_the_commit_comes_only_to_a_job_that_asks(w):
    """After the engine moved into top/main as gorge-organic/: 33,000 files that most jobs don't need."""
    here = {"engine_source": at_commit.HERE}
    w.send("early", job("early", "engine", **here))
    assert "holds no engine" in w.answer("early")["why"][0]
    (w.cloud / "gorge-organic").mkdir()
    for name, text in {"go.mod": "module e\n", "engine.txt": "joined", ".gitignore": ".cards\n"}.items():
        (w.cloud / "gorge-organic" / name).write_text(text)
    with (w.cloud / ".gitignore").open("a") as f:
        f.write("!/gorge-organic/\n")
    w.commit("the engine moves in")
    (w.mac / "gorge-organic").mkdir()
    (w.mac / "gorge-organic/.cards").write_text("cards")
    cards = [{"path": "gorge-organic/.cards", "sha256": inputs.digest(w.mac, "gorge-organic/.cards")}]
    before = (w.mac / ".git/config").read_text()
    w.send("n", job("a", "engine", **here), job("b", "no_engine", needs=cards))
    assert w.answer("n")["answer"] == "accepted" and w.ended("a", "b") == ["done", "done"], w.log("b")
    assert (w.mac / RUN / "engine.txt").read_text() == "joined"
    assert (w.mac / RUN / "cards").read_text() == "cards"
    ck = w.mac / "queue-src/look"
    at_commit.check_out(w.mac, w.env.job("b")["commit"], ck, engine=False)
    assert not (ck / "gorge-organic").exists() and (ck / "organic/data.txt").exists() and sh("git", "status", "--porcelain", cwd=ck) == ""     # left out, not deleted
    assert at_commit.remove(w.mac, ck)
    assert (w.mac / ".git/config").read_text() == before and not list((w.mac / "queue-src").glob("[ab]"))


@needs_jail
def test_the_queue_uploads_the_package_a_job_packed(w):
    (w.mac / "organic/cloud/kaggle").mkdir(parents=True)
    (w.mac / "organic/cloud/kaggle/push.sh").write_text('cat "$HOME/.kaggle/kaggle.json" >/dev/null && echo "$DS_SLUG $(cat "$TARBALL") $(ls "$2")" > "$HOME/uploaded"\n')
    (w.mac / "organic/launch_kaggle_box.sh").write_text('echo "$1" >> "$HOME/uploaded"\n')
    up = {k: v for k, v in job("up", resource="local-light", depends_on=["pk"]).items() if k != "command"}
    w.send("n", job("pk", "pack"), up | {"upload": {"slug": "mtg-rl-box-900", "box": f"{RUN}/box.tar.gz", "libs": f"{RUN}/box_libs"}}, kaggle(depends_on=["up"], approved=False))
    assert w.answer("n")["answer"] == "accepted" and w.ended("up") == ["done"]
    assert (w.home / "uploaded").read_text() == "mtg-rl-box-900 box a.so\nwait\n"
    (w.mac / RUN / "sly").symlink_to(w.home / ".kaggle")
    w.send("n2", up | {"id": "up2", "depends_on": [], "upload": {"slug": "mtg-rl-box-900", "box": f"{RUN}/sly/kaggle.json", "libs": f"{RUN}/box_libs"}})
    w.answer("n2")
    assert w.ended("up2") == ["failed"] and "REFUSED: the package is not in" in w.env.job("up2")["fail_reason"]


def test_run_sets_packs_without_uploading(tmp_path):
    root, eng = tmp_path / "r", tmp_path / "base"
    for d in ("organic/cloud/kaggle", "organic/matches", "organic/runs/280-searched-anchors", "organic/runs/209-lookahead-anatomy",
              "draft-zero/data/gorge/decks", "draft-zero/data/gorge-mh3/decks"):
        (root / d).mkdir(parents=True)
    for f in ("run_sets.sh", "formats.py", "formats.json"):
        shutil.copy(HERE / f, root / "organic")
    for f in ("organic/x.py", "organic/kaggle_tee.sh", "organic/cloud/a.sh", "organic/matches/m.json", "organic/net.orgw",
              "organic/runs/280-searched-anchors/crown_decks.tsv", "organic/runs/209-lookahead-anatomy/rule.json"):
        (root / f).write_text("x\n")
    for p in ("gorge", "gorge-mh3"):
        (root / f"draft-zero/data/{p}/pool.tsv").write_text("deck\nd1\n")
        (root / f"draft-zero/data/{p}/decks/d1.json").write_text("{}")
    (eng / "libs").mkdir(parents=True)
    (eng / "cards").mkdir()
    (eng / "libs/liborganic.so").write_text("opp_belief_pools stall_skip gonetCMode PoSeatNanos open_rule")
    sh("tar", "-czf", root / "e.tgz", "-C", tmp_path, "base", cwd=tmp_path)
    (root / "e.rev").write_text("abc")
    (root / "e.sha256").write_text(sh("shasum", "-a", "256", "e.tgz", cwd=root) + "\n")
    py = tmp_path / "py"
    py.write_text("#!/bin/sh\necho organic/net.orgw\n")
    py.chmod(0o755)
    sh("git", "init", "-q", cwd=root)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x", cwd=root)
    sh("bash", "organic/run_sets.sh", "pack", cwd=root, env=dict(os.environ, PLAN="organic/matches/m.json", ENGINE="e", PY=str(py)))
    out = root / "organic/runs/m"
    assert sorted(p.name for p in (out / "box_libs").iterdir()) == ["liborganic-torch.so", "liborganic.so"]
    assert "mtg-rl/organic/net.orgw" in sh("tar", "-tzf", out / "box.tar.gz", cwd=root)


# ---- looks -----------------------------------------------------------------------------------------------------------------
def look_job(at, dep=(), **kw):
    return job(f"read-{at}", "read", env={"LOOK": str(at)}, depends_on=list(dep), look={"at": at, "result": f"{RUN}/result_{at}.json", "plan": "organic/matches/m.json", **kw})


def outcome(w, at, verdict, rc, pairs=None):
    d = w.mac / RUN
    d.mkdir(parents=True, exist_ok=True)
    (d / f"next_{at}.json").write_text(json.dumps({"verdict": verdict, "looks": [{"planned": pairs or at, "score": 0.5432, "ci95": 0.012}]}))
    (d / f"rc_{at}").write_text(str(rc))


@needs_jail
def test_a_match_plays_on_then_ends_and_calls_off_the_rest(w):
    w.send("m", look_job(100), look_job(200, ["read-100"], if_over_disable=["ahead"]), job("ahead", depends_on=["never"]), job("last", depends_on=["read-200"]), job("never", approved=False))
    outcome(w, 100, "play on", 0)
    outcome(w, 200, "WIN", 1)
    assert w.answer("m")["answer"] == "accepted"
    w.ended("read-100", "read-200")
    st = {j["id"]: j["status"] for j in w.env.jobs()}
    assert st == {"read-100": "done", "read-200": "done", "ahead": "disabled", "last": "skipped", "never": "pending"}
    v = looks.verdicts(w.mac)
    assert [x["verdict"] for x in v] == ["play on", "WIN"] and v[1]["called_off"] == ["ahead", "last"]
    assert w.events("failed") == [] and len(w.events("result")) == 1 and "0.5432" in w.events("result")[0]["text"]
    w.send("m2", look_job(100) | {"id": "again"})
    assert "was read already" in w.answer("m2")["why"][0]


@needs_jail
@pytest.mark.parametrize("case", ["crash", "too many pairs", "no file"])
def test_a_look_without_a_sound_verdict_is_a_failure(w, case):
    outcome(w, 100, "WIN", 7 if case == "crash" else 1, pairs=150 if case == "too many pairs" else None)
    if case == "no file":
        (w.mac / RUN / "next_100.json").unlink()
    w.send("m", look_job(100), job("last", depends_on=["read-100"]))
    assert w.answer("m")["answer"] == "accepted" and w.ended("read-100") == ["failed"]
    assert w.env.job("read-100")["fail_reason"].startswith("no verdict:") and looks.verdicts(w.mac) == [] and w.events("result") == []


def test_a_rule_changed_during_the_match_gives_no_verdict(w):
    j = {"id": "r", "exp_id": EXP, "look": {"at": 100, "result": f"{RUN}/result_100.json", "plan": f"{RUN}/plan.json"}, "depends_on": ["b"]}
    outcome(w, 100, "WIN", 1)
    shutil.copy(w.mac / RUN / "next_100.json", w.mac / RUN / "result_100.json")
    (w.mac / RUN / "plan.json").write_text("draft")
    looks.freeze(w.mac, [j, {"id": "b", "status": "pending"}])
    (w.mac / RUN / "plan.json").write_text("rule")                      # may still change before the first block starts
    looks.freeze(w.mac, [j, {"id": "b", "status": "running"}])
    assert looks.judge(w.mac, j, 1, {}, 0)[1]["verdict"] == "WIN"
    (w.mac / RUN / "plan.json").write_text("easier rule")
    looks.freeze(w.mac, [j, {"id": "b", "status": "running"}])
    patch, v = looks.judge(w.mac, j, 1, {}, 0)
    assert v is None and patch["status"] == "failed" and "changed after it was fixed" in patch["fail_reason"]


def test_a_malformed_look_fails_and_doesnt_stop_the_scheduler(w):
    outcome(w, 100, "WIN", 0)
    w.put(look_job(100) | {"look": {"result": 3}})
    assert w.ended("read-100") == ["failed"] and w.env.job("read-100")["fail_reason"].startswith("no verdict")


# ---- failures ----------------------------------------------------------------------------------------------------------------
@needs_jail
def test_a_failure_is_told_with_its_reason_and_without_scores(w):
    w.send("n", job("f", "fail"), job("g", depends_on=["f"]))
    w.answer("n")
    assert w.ended("f") == ["failed"]
    w.tick(2)
    ev = w.events("failed")
    assert len(ev) == 1 and ev[0]["thread"] == "cmsg_abc" and "no such card" in ev[0]["text"] and "skipped behind it: g" in ev[0]["text"]
    text = json.dumps(w.board())
    assert "0.612" not in text and "0.555" not in text
    w.send("n2", do=[{"retry": "f"}])
    assert w.answer("n2")["notes"] == ["back to pending: f, g"]


@needs_jail
def test_a_job_that_did_no_work_failed(w):
    w.send("n", job("z", "empty", expect={"lines": f"{RUN}/games*.jsonl", "min": 1}))
    w.answer("n")
    assert w.ended("z") == ["failed"] and w.env.job("z")["fail_reason"].startswith("DID NO WORK: 0 result lines")


@needs_jail
def test_only_resumable_work_is_restarted_and_not_for_ever(w):
    w.send("n", job("p", "partial", "2", resumable=True), job("after", depends_on=["p"]), job("q", "partial", "99"))
    w.answer("n")
    assert w.ended("p", "after", "q") == ["done", "done", "failed"] and w.env.job("p")["auto_restarts"] == 2
    w.send("n2", job("r", "partial", "99", resumable=True))
    w.answer("n2")
    assert w.ended("r") == ["failed"] and w.env.job("r")["auto_restarts"] == autopilot.MAX_RESTARTS and [e["job"] for e in w.events("failed")] == ["q", "r"]


@needs_jail
def test_after_a_power_cut_resumable_work_goes_on(w):
    w.send("n", job("s", "sleep", "300", resumable=True), job("t", "sleep", "300"))
    w.answer("n")
    w.until(lambda: (w.mac / RUN / "up").exists() and all(w.env.job(i).get("pgid") for i in "st"))
    for i in "st":
        os.killpg(int(w.env.job(i)["pgid"]), 9)
    time.sleep(0.5)
    for p in list(w.s.local._procs.values()):
        if getattr(p, "popen", None):
            p.popen.wait()
    w.start()
    w.s.adopt_all()
    assert w.env.job("s")["status"] == "pending" and w.env.job("t")["status"] == "failed"
    assert [e["job"] for e in w.events("failed")] == ["t"]


def test_what_may_never_restart():
    ok = {"resumable": True, "wall_cap_h": 1}
    assert autopilot.may_restart(ok, "exit_3") and autopilot.may_restart(ok, "orphaned: x")
    for extra in ({"look": {"at": 1}}, {"uses": ["colab"]}, {"kaggle": {"mode": "x"}}, {"needs_approval": ["x"]}, {"kill_requested": "x"}, {"auto_restarts": 3}, {"resumable": False}):
        assert autopilot.may_restart(ok | extra, "exit_3") is None, extra
    for reason in ("exit_1", "stalled", "killed", "cpu_cap", "side_guard"):
        assert autopilot.may_restart(ok, reason) is None


def test_a_replaced_job_cant_be_reset(w):
    w.put(job("old", approved=False), job("new", approved=False))
    assert cli.main(w.env.argv("disable", "old", "--replaced-by", "new")) == 0
    assert cli.main(w.env.argv("reset", "old")) != 0 and w.env.job("old")["status"] == "disabled"


# ---- what the review of 24 Dec found ----
@pytest.mark.parametrize("extra,why", [({"kaggle": kaggle()["kaggle"]}, "can't have a kaggle part"), ({"stall_min": "30m"}, "stall_min must be"),
                                       ({"cpu_cap_h": True}, "cpu_cap_h must be"), ({"heartbeat_s": 0}, "heartbeat_s must be"),
                                       ({"stage": 3}, "stage must be"), ({"resource": ["mac-cpu"]}, "can't be submitted")])
def test_fields_are_checked_by_type_and_place(w, extra, why):
    bad, _ = submit.check_file(w.file(job(**extra)), lambda s: submit.Commit(w.cloud, s))
    assert any(why in x for x in bad), bad
    bad, _ = submit.check_file(w.file(kaggle(needs=[], uses=["colab"])), lambda s: submit.Commit(w.cloud, s))
    assert any("mean nothing on a Kaggle job" in x for x in bad)


def test_waits_for_only_describes(w):
    said = {"not_before": "2026-12-26T00:00:00Z", "after_job": ["x"], "text": "the queue thread to release it"}
    check = lambda value, **kw: submit.check_file(w.file(job(waits_for=value, **kw)), lambda s: submit.Commit(w.cloud, s))
    bad, wait = check(said, approved=False)
    assert not bad and not wait
    assert any('needs "approved": false' in why for why in check(said)[0])  # it would run at once
    for odd in ({}, "tomorrow", {"approved": True}, {"not_before": "26 Dec"}, {"not_before": "0001-01-01T00:00:00Z"},
                {"not_before": "2026-99-99T00:00:00Z"}, {"after_job": "x"}, {"after_job": []}, {"text": "a\nb"}):
        assert any("waits_for" in why for why in check(odd, approved=False)[0]), odd


def test_a_bad_setting_on_a_hand_made_job_starts_nothing(w):
    (w.mac / RUN).mkdir(parents=True)
    w.put(job("s", "sleep", "300", stall_min="30m", acquire_lock=True))
    # not "after two ticks": on a busy Mac the memory guard may hold any new job for a while
    assert w.ended("s") == ["failed"] and "start failed" in w.env.job("s")["fail_reason"] and "pid" not in w.env.job("s")
    assert not (w.mac / RUN / "up").exists() and all("ACTIVE" not in r for r in w.env.lock_rows())


def test_odd_files_are_answered_and_the_rest_goes_on(w, monkeypatch):
    real = submit.check_file
    monkeypatch.setattr(submit, "check_file", lambda d, *a: 1 / 0 if d.get("title") == "Boom" else real(d, *a))
    w.send("odd", job(approved=False), title="Boom")
    w.send("a.lock", job("z", approved=False))
    (w.mac / "organic/runs/800-old/gone").symlink_to("/nowhere")
    w.send("link", do=[{"hash": "organic/runs/800-old"}])
    w.send("good", job(approved=False))
    w.tick()
    led = json.loads((w.mac / autopilot.LEDGER).read_text())
    assert {k: v["answer"] for k, v in led.items()} == {"odd": "refused", "a.lock": "refused", "link": "refused", "good": "accepted"}
    assert "couldn't be checked" in led["odd"]["why"][0] and "dead link" in led["link"]["why"][0] and len(w.events("refused")) == 3


def test_a_branch_that_cant_be_read_doesnt_hold_up_the_others(w, monkeypatch):
    real = autopilot.Autopilot.look_at
    monkeypatch.setattr(autopilot.Autopilot, "look_at", lambda s, r, ref: 1 / 0 if ref.endswith("aaa") else real(s, r, ref))
    sh("git", "push", "-q", "origin", "HEAD:refs/heads/claude/aaa", cwd=w.cloud)
    w.send("good", job(approved=False))
    assert w.answer("good")["answer"] == "accepted" and any("claude/aaa" in x for x in w.said)


@needs_jail
def test_the_rule_in_git_holds_for_the_whole_match(w):
    outcome(w, 100, "play on", 0)
    outcome(w, 200, "WIN", 1)
    w.send("m", look_job(100), look_job(200, ["held"]), job("held", depends_on=["read-100"], approved=False))
    w.answer("m")
    assert w.ended("read-100") == ["done"]
    (w.cloud / "organic/matches/m.json").write_text('{"rule": "easier"}')
    w.commit("easier")
    w.send("m2", look_job(200, ["held"]) | {"id": "late"})
    assert any("changed after it was fixed" in x for x in w.answer("m2")["why"])
    w.send("m3", look_job(100) | {"id": "again", "look": look_job(100)["look"] | {"result": f"{RUN}/other.json"}})
    assert any("was read already" in x for x in w.answer("m3")["why"])
    w.send("m4", do=[{"release": "held"}])                       # the look that was sent with the first rule still counts
    w.answer("m4")
    assert w.ended("read-200") == ["done"] and [v["verdict"] for v in looks.verdicts(w.mac)] == ["play on", "WIN"]


def test_a_rule_may_change_until_the_match_starts(w):
    w.send("m", look_job(100, ["b"]), job("b", approved=False))
    assert w.answer("m")["answer"] == "accepted"
    w.send("off", do=[{"disable": "b", "reason": "new rule"}])
    w.answer("off")
    (w.cloud / "organic/matches/m.json").write_text('{"rule": 2}')
    w.commit("rule 2")
    w.send("m2", look_job(100, ["b2"]) | {"id": "r2"}, job("b2", approved=False))
    assert w.answer("m2")["answer"] == "accepted"


@pytest.mark.parametrize("body,ok", [({"verdict": "WIN", "looks": [{"planned": 50, "score": 0.6}]}, True), ({"verdict": "WIN", "looks": [{"tried": 100, "score": 0.6}]}, False),
                                     ({"verdict": "play on", "looks": [{"planned": 99}]}, False), ({"verdict": "play on", "looks": [{"pairs": 100}]}, True)])
def test_a_verdict_says_how_many_pairs_it_read(w, body, ok):
    d = w.mac / RUN
    d.mkdir(parents=True)
    (d / "result_100.json").write_text(json.dumps(body))
    j = {"id": "r", "exp_id": EXP, "look": {"at": 100, "result": f"{RUN}/result_100.json", "plan": "organic/matches/m.json"}, "depends_on": []}
    looks.freeze(w.mac, [j])
    assert (looks.judge(w.mac, j, 1 if body["verdict"] == "WIN" else 0, {}, 0)[1] is not None) == ok


def test_a_results_folder_has_one_experiment(w):
    d = w.mac / "organic/runs/900-crown"
    d.mkdir(parents=True)
    w.send("free", job("f", results="organic/runs/900-crown", approved=False))
    assert w.answer("free")["answer"] == "accepted"                    # nobody else has the number
    w.put(job("theirs", exp_id="2026-12-20_900_crown", results="organic/runs/900-theirs", approved=False))
    w.send("taken", job("t", results="organic/runs/900-theirs", approved=False))
    assert any("belongs to other work (2026-12-20_900_crown)" in x for x in w.answer("taken")["why"])
    with (w.mac / "experiments/INDEX.tsv").open("a") as f:
        f.write("2026-12-20_900_crown\t2026-12-20\tx\tx\tdone\n")
    (w.mac / "organic/runs/900-old").mkdir()
    w.send("shared", job("s", results="organic/runs/900-old", approved=False))
    assert any("belongs to other work" in x for x in w.answer("shared")["why"])


def test_restarts_together_stay_under_the_approval_limit():
    j = {"resumable": True, "wall_cap_h": 3}
    assert autopilot.may_restart(j, "wall_cap") and not autopilot.may_restart(j | {"auto_restarts": 1}, "wall_cap")
    assert not autopilot.may_restart(j | {"wall_cap_h": 8}, "orphaned: x")


def test_calling_off_jobs_stays_in_the_family_and_is_told(w):
    w.put(job("block", approved=False, exp_id="2026-12-20_800_x", thread="cmsg_owner", results="organic/runs/800-old"), job("read", depends_on=["block"], exp_id="2026-12-20_800_x", thread="cmsg_owner", results="organic/runs/800-old"),
          job("ours", approved=False, thread="cmsg_owner"))
    for kind in ("disable", "release", "retry"):
        w.send(f"x-{kind}", do=[{kind: "block"} | ({"reason": "typo"} if kind == "disable" else {})])
        assert "belongs to thread cmsg_owner" in w.answer(f"x-{kind}")["why"][0]
    w.send("same-exp", job("next", approved=False), do=[{"disable": "ours", "reason": "next replaces it"}])
    assert w.answer("same-exp")["answer"] == "accepted" and w.env.job("ours")["status"] == "disabled"
    assert w.events("called off")[0]["thread"] == "cmsg_owner"
    w.tick(2)
    assert [(j["id"], j["status"]) for j in w.board()["off"]] == [("ours", "disabled")]


def test_a_failed_gate_voids_an_approval_given_beforehand(w):
    w.put(job("first", status="done", gate_result={"passed": False}), job("paid", approved=False, uses=["colab"]))
    assert cli.main(w.env.argv("approve", "paid", "--after-job", "first")) == 0
    w.tick()
    assert not w.env.job("paid")["approved"] and "failed its gate" in w.env.job("paid")["approval_void"] and len(w.events("approval")) == 1


def test_a_memory_kill_takes_the_approval_of_what_costs(w):
    w.put(job("paid", uses=["colab"], needs_approval=["uses colab"]), job("free"))
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    for i in ("paid", "free"):
        w.s._memguard_kill(i, "memory")
    assert [w.env.job(i)["approved"] for i in ("paid", "free")] == [False, True] and w.events("approval")[0]["job"] == "paid"


@needs_jail
def test_nothing_is_left_running(w):
    w.send("n", job("a", "bg"))
    w.answer("n")
    assert w.ended("a") == ["done"] and "stopped 2 processes" in w.log("a")
    ps = subprocess.run(["ps", "-o", "stat=", "-p", (w.mac / RUN / "bgpid").read_text().strip()], capture_output=True, text=True).stdout
    assert not ps.strip().replace("Z", "")


@needs_jail
def test_results_written_after_removing_the_folder_are_saved_and_the_job_fails(w):
    w.send("n", job("a", "wipe"))
    w.answer("n")
    assert w.ended("a") == ["failed"] and "removed its results folder" in w.env.job("a")["fail_reason"]
    assert [p.read_text() for p in (w.mac / RUN).glob("rescued-a-*/final.txt")] == ["result\n"]


def test_jobs_wait_while_the_limits_are_untested(w, monkeypatch):
    w.send("n", job("a"), job("b", depends_on=["a"]))
    monkeypatch.setattr(w.s.auto, "after", lambda *a, **k: None)
    w.s.auto.configure(json.loads(w.env.queue.read_text()))
    w.s.auto.share.beat()
    w.s.auto.scan()
    monkeypatch.undo()
    monkeypatch.setattr(autopilot.Autopilot, "closed", lambda self: "the limits need testing again")
    monkeypatch.setenv("QUEUE_TEST", "1")
    for _ in range(3):
        w.clock.t += 60
        w.s.auto.cfg = {"remote": "private", "submit": False}
        plan = w.s.tick()
    assert [w.env.job(i)["status"] for i in "ab"] == ["pending", "pending"] and any("limits need testing" in n for n in plan.notes)
    assert len([e for e in w.events("stall") if "limits need testing" in e["text"]]) == 1


@needs_jail
def test_no_score_in_failure_text_or_the_daily_copy(w):
    w.put(job("o", status="failed", fail_reason="orphaned: PROGRESS a9 score 0.544", finished_utc="2026-12-24T00:00:00Z"))
    w.send("n", job("f", "colab5"))
    w.answer("n")
    w.ended("f")
    w.tick(2)
    copy = kshare.Share("cloud", root=w.cloud, remote="origin", file=autopilot.COPY).read()
    text = json.dumps([w.events(), w.board(), copy])
    assert "54.4" not in text and "0.544" not in text and [j["id"] for j in copy["jobs"]][:1] == ["o"]


@needs_jail
def test_the_jobs_env_reaches_only_its_script(w):
    w.send("n", job("a", "sleep", "0", env={"MARK": "here"}))
    w.answer("n")
    assert "env" not in w.env.job("a") and w.env.job("a")["run_env"] == {"MARK": "here"} and w.ended("a") == ["done"]
    up = {k: v for k, v in job("u", resource="local-light").items() if k != "command"} | {"env": {"PS4": "x"}, "upload": {"slug": "mtg-rl-box-900", "box": f"{RUN}/b", "libs": f"{RUN}/l"}}
    w.send("n2", up)
    assert "can't have env" in w.answer("n2")["why"][0]


@needs_jail
def test_a_build_without_results_can_be_built_again(w):
    lib = "organic/liborganic-900.dylib"
    w.send("n", job("mk", "lib_only", builds_lib=lib, expect={"lines": f"{RUN}/none*.jsonl", "min": 1}))
    w.answer("n")
    assert w.ended("mk") == ["failed"] and not (w.mac / lib).exists() and at_commit.built(w.mac) == {}


def test_the_sweep_keeps_new_checkouts_and_empties_a_big_go_cache(w, monkeypatch):
    top = w.mac / "queue-src"
    for d in ("a", "b", ".go-build"):
        (top / d).mkdir(parents=True)
    (top / ".go-build/x").write_text("x" * 100)
    monkeypatch.setattr(autopilot, "MAX_GO_CACHE", 50)
    monkeypatch.setattr(autopilot, "go_runs", lambda: False)
    monkeypatch.setattr(autopilot.Autopilot, "runs", lambda self, jid: jid == "a")        # "a" started while "b" was being cleared
    w.s.auto.sweep()
    assert sorted(p.name for p in top.iterdir()) == ["a"]


def test_the_sweep_removes_nothing_outside_the_project(w):
    w.put(job("off", status="failed"))
    (w.t / (at_commit.temp_prefix("off") + "abcd_123")).mkdir()
    w.s.auto.sweep()
    assert len(list(w.t.iterdir())) == 1


def test_a_library_in_the_clean_ups_bin_counts_as_there(w):
    from expq import sweep
    lib = "organic/liborganic-900.dylib"
    held = w.mac / sweep.OWN / "bin/20261225T000000-0"
    (held / "files/organic").mkdir(parents=True)
    (held / "files" / lib).write_text("x")
    (held / "item.json").write_text(json.dumps({"kind": "dylib", "exp_id": "", "path": lib, "paths": [lib]}))
    w.send("n", job("mk", builds_lib=lib))
    assert any("on the Mac already" in x for x in w.answer("n")["why"])


def test_a_look_nobody_waits_for_with_a_rule_in_the_results(w):
    j = look_job(100)
    j["look"]["plan"] = f"{RUN}/plan.json"
    bad, _ = submit.check_file(w.file(j), lambda s: submit.Commit(w.cloud, s))
    assert "must wait for the match's blocks" in bad[0]


def test_the_same_look_is_queued_once(w):
    w.send("two", look_job(100), look_job(100) | {"id": "twin"})
    assert any("is the same look at 100" in x for x in w.answer("two")["why"])
    w.send("one", look_job(100, ["b"]), job("b", approved=False))
    assert w.answer("one")["answer"] == "accepted"
    w.send("late", look_job(100) | {"id": "twin"})
    assert any("read-100 is the same look" in x for x in w.answer("late")["why"])


def test_no_clean_up_when_ps_gave_nothing(monkeypatch):
    monkeypatch.setattr(os, "kill", lambda *a: pytest.fail("stopped a process"))
    assert at_commit.stop_rest({}) == 0


@pytest.mark.parametrize("why", ["a submitted build", "any other job", "a light job", "a build by hand", "a timing job or game", None])
def test_the_go_cache_is_emptied_only_when_nothing_builds(w, monkeypatch, why):
    cache = w.mac / "queue-src/.go-build"
    cache.mkdir(parents=True)
    plain = {k: v for k, v in job("mk", status="running", attempt_id="x").items() if k != "submitted"}
    on = {"a submitted build": plain | {"submitted": {"name": "n"}, "builds_lib": "organic/liborganic-900.dylib"}, "any other job": plain,
          "a light job": plain | {"resource": "local-light"}}

    def size(top):                                   # the job starts while the cache is being measured
        w.put(on.get(why, plain | {"submitted": {"name": "n"}}))
        return 1e12
    monkeypatch.setattr(autopilot, "folder_bytes", size)
    monkeypatch.setattr(autopilot, "go_runs", lambda: why == "a build by hand")
    monkeypatch.setattr(autopilot.sweep, "in_the_way", lambda *a: "x" if why == "a timing job or game" else None)
    w.s.auto.empty_go_cache()
    assert cache.exists() == (why is not None) and len(list((w.mac / "queue-src").iterdir())) == cache.exists()


@pytest.mark.parametrize("what", ["go_runs", "in_the_way"])
def test_a_build_or_timing_job_that_starts_while_the_lock_is_awaited(w, monkeypatch, what):
    (w.mac / "queue-src/.go-build").mkdir(parents=True)
    asked = []
    monkeypatch.setattr(autopilot, "folder_bytes", lambda top: 1e12)
    monkeypatch.setattr(autopilot, "go_runs", lambda: False)
    monkeypatch.setattr(autopilot.sweep, "in_the_way", lambda *a: None)
    monkeypatch.setattr(autopilot if what == "go_runs" else autopilot.sweep, what, lambda *a: asked.append(1) or len(asked) > 1)
    w.s.auto.empty_go_cache()
    assert (w.mac / "queue-src/.go-build").exists() and len(asked) == 2


def test_emptying_stops_for_a_timing_job(w, monkeypatch):
    for d in "abc":
        (w.mac / "queue-src/.go-build.old-5" / d).mkdir(parents=True)
    asked = []
    monkeypatch.setattr(autopilot, "CLEAR_S", -1.0)
    monkeypatch.setattr(autopilot, "go_runs", lambda: False)
    monkeypatch.setattr(autopilot.sweep, "in_the_way", lambda *a: asked.append(1) or len(asked) > 2)
    w.s.auto.empty_go_cache()
    assert len(list((w.mac / "queue-src/.go-build.old-5").iterdir())) == 2


def test_leftovers_of_the_go_cache_that_cannot_go_or_lead_elsewhere(w, monkeypatch, tmp_path):
    monkeypatch.setattr(autopilot, "go_runs", lambda: False)
    away = tmp_path / "away"
    away.mkdir()
    (away / "x").write_text("x")
    old = w.mac / "queue-src/.go-build.old-5"
    old.mkdir(parents=True)
    (old / "f").write_text("x")
    old.with_name(".go-build.old-6").symlink_to(away)
    monkeypatch.setattr(type(old), "unlink", lambda self, *a: (_ for _ in ()).throw(PermissionError()))
    monkeypatch.setattr(autopilot.shutil, "rmtree", lambda *a, **k: None)
    w.s.auto.empty_go_cache()                          # raises nothing
    assert (away / "x").exists()


def test_a_go_cache_left_half_deleted_goes(w, monkeypatch):
    monkeypatch.setattr(autopilot, "go_runs", lambda: False)
    (w.mac / "queue-src/.go-build.old-5/ab").mkdir(parents=True)
    w.s.auto.empty_go_cache()
    assert not list((w.mac / "queue-src").iterdir())


def test_a_go_program_is_seen(monkeypatch):
    say = lambda text, rc=0: monkeypatch.setattr(autopilot.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, rc, text, ""))  # noqa: E731
    for text, there in (("/usr/local/go/bin/go\n", True), ("/x/pkg/tool/darwin_arm64/compile\n", True), ("/bin/zsh\n/opt/gopls\n/x/cargo\n", False)):
        say(text)
        assert autopilot.go_runs() == there
    monkeypatch.setattr(autopilot.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert autopilot.go_runs()


# ---- status and alerts ----------------------------------------------------------------------------------------------------
def test_the_hourly_check_tells_each_thing_once(w):
    board = kshare.Share("cloud", root=w.cloud, remote="origin", file=kshare.BOARD)
    kag = kshare.Share("cloud", root=w.cloud, remote="origin")
    assert watch.check(board, kag, w.clock()) == []
    kag.update(lambda d: d["claims"].update(x={"ts": w.clock()}))
    w.send("n", job("bad", command=["ls"]))
    w.tick(2)
    out = [x for x in watch.check(board, kag, w.clock()) if "RUNNING DRY" not in x]        # the demo Mac has no other work
    assert len(out) == 1 and out[0].startswith(f"TELL: REFUSED | - | n | thread cmsg_abc (Demo) |")
    assert watch.check(board, kag, w.clock()) == []
    assert "x" in kag.read()["claims"]                                      # the two records leave each other alone
    w.put(job("waits", depends_on=["held"]), job("held", approved=False))
    w.tick(1)
    later = w.clock() + 4 * 3600
    assert "MAC AWAY" in watch.check(board, kag, later)[0] and watch.check(board, kag, later + 3600) == []


def test_a_stall_is_told_once_after_an_hour(w):
    w.put(job("big", mem_gb=9, needs_no_vm=True))
    w.s.auto.before(json.loads(w.env.queue.read_text()))

    for _ in range(80):
        w.clock.t += 60
        w.s.auto.stalls([job("big", status="pending", approved=True)])
    assert len(w.events("stall")) == 1 and "1 jobs are ready" in w.events("stall")[0]["text"]


def test_the_board_holds_no_names_or_home_paths(w, monkeypatch):
    monkeypatch.setenv("KAGGLE_USERNAME", "someuser")
    w.put(job("x", approved=False, needs_approval=[f"see {w.home}/proj, someuser, me@example.com"]))
    w.tick(1)
    text = json.dumps(w.board())
    copy = kshare.Share("cloud", root=w.cloud, remote="origin", file=autopilot.COPY).read()
    assert [j["id"] for j in copy["jobs"]] == ["x"] and str(w.home) not in json.dumps(copy)
    assert str(w.home) not in text and "someuser" not in text and "example.com" not in text


def test_switched_off_nothing_changes(w):
    d = json.loads(w.env.queue.read_text())
    d["defaults"] = {}
    w.env.queue.write_text(json.dumps(d))
    w.send("n", job())
    w.put(job("m", "fail"))
    (w.mac / RUN).mkdir(parents=True)
    assert w.ended("m") == ["failed"] and w.env.job("m")["fail_reason"] == "exit_5"
    assert len(w.env.jobs()) == 1 and not (w.mac / autopilot.EVENTS).exists() and "queue-control" not in sh("git", "ls-remote", "private", cwd=w.mac)


def test_github_away_never_stops_the_queue(w):
    (w.tmp / "hub.git").rename(w.tmp / "gone")
    w.put(job("m"))
    (w.mac / RUN).mkdir(parents=True)
    assert w.ended("m") == ["done"]
    w.tick(3)
    assert sum("autopilot:" in x for x in w.said) == 1


# ---- the threads' side -----------------------------------------------------------------------------------------------------
@needs_jail
def test_a_thread_asks_for_a_hash_submits_and_reads_the_answer(w, capsys):
    w.tick(2)
    run = lambda *a: queue_client.main([*a], root=w.cloud)  # noqa: E731
    net = "organic/runs/800-old/net.bin"
    assert run("hash", net) == 0
    w.tick(2)
    f = w.tmp / "sub1.json"
    f.write_text(json.dumps({"thread": "cmsg_abc", "title": "Demo", "jobs": [job("a", "need", needs=[{"path": net, "sha256": "?"}])]}))
    assert run("check", str(f)) == 0 and run("submit", str(f)) == 1      # demo.sh names a library that only another of its modes builds
    assert "liborganic-900.dylib (in organic/demo.sh)" in capsys.readouterr().out
    assert run("submit", str(f), "--anyway") == 0
    w.tick(2)
    capsys.readouterr()
    assert run("answer", "sub1") == 0 and "accepted" in capsys.readouterr().out
    assert w.ended("a") == ["done"]
    w.tick(1)
    assert run("status") == 0 and "a [mac-cpu] done" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run("submit", str(f), "--anyway")


def test_a_match_file_from_match_sets_is_taken(w, tmp_path, monkeypatch):
    ms = pytest.importorskip("match_sets")
    from test_match_sets import stand_in_root
    import argparse
    import io
    from contextlib import redirect_stdout
    plan = next((f for f in sorted((HERE / "matches").glob("*.json")) if "sets" in json.loads(f.read_text())), None)     # others are score_next.py's
    if plan is None:
        pytest.skip("no plan in organic/matches")
    p = ms.load(plan)
    p["name"] = "900-sets"
    real = ms.bot                                       # the bots' networks and opening rules are only on the Mac

    def bot(path, side):
        try:
            return real(path, side)
        except FileNotFoundError:
            b = json.loads((ms.ROOT / path).read_text())
            return {"name": b["name"], "net": b["net"], "net_sha256": "", "worlds": 64, "open_rule": "", "bottom_rule": ""}
    monkeypatch.setattr(ms, "bot", bot)
    a = argparse.Namespace(exp_id=EXP, plan_rel=f"organic/matches/{plan.name}", engine="organic/runs/800-old/engine", block=500, submit=True, thread="cmsg_abc", title="Demo")
    root = stand_in_root(tmp_path, monkeypatch)
    sh("git", "init", "-q", cwd=root)
    shutil.copy(HERE.parent / sh("git", "rev-parse", "--git-path", "index", cwd=HERE.parent), root / ".git/index")   # the same list of files in git
    out = io.StringIO()
    with redirect_stdout(out):
        ms.do_jobs(a, p)
    data = json.loads(out.getvalue())
    data["commit"] = sh("git", "rev-parse", "HEAD", cwd=HERE)
    for n in data["jobs"][0]["needs"]:
        n["sha256"] = "0" * 64

    class Named(submit.Commit):                         # experiment 900 is the tests' own, so the real list of names doesn't hold it
        def text(self, path):
            return NAMES if path == submit.writeup.NAMES else super().text(path)
    bad, wait = submit.check_file(data, lambda sha: Named(HERE.parent, sha), Capacities())
    assert bad == [] and wait == {}
    assert [j["stage"] for j in data["jobs"][:2]] == ["pack", "upload"] and all("look" in j for j in data["jobs"] if "LOOK" in j.get("env", {}))


def test_an_owed_write_up_is_told_once_and_its_draft_reaches_the_threads(w):
    w.tick()
    with (w.mac / "experiments/INDEX.tsv").open("a") as f:
        f.write(f"{EXP}\t2026-12-24\tClaude\tx\tkeep\n")
    (w.mac / "experiments/drafts").mkdir()
    (w.mac / "experiments/drafts" / f"{EXP}.md").write_text(f"draft, run in {w.home}/proj\n")
    w.s.auto.owed()
    w.s.auto.owed()
    told = [e["text"] for e in w.events("finished")]
    assert len(told) == 1 and "900: marked keep with no report" in told[0]
    drafts = kshare.Share("cloud", root=w.cloud, remote="origin", file=autopilot.NOTES).read()
    assert drafts[EXP] == "draft, run in ~/proj\n"


def test_a_queued_job_carries_its_experiments_name(w):
    j = w.s.auto.finish(job(), "first", "claude/one", {"thread": "cmsg_abc", "title": "Demo"}, submit.Commit(w.cloud, sh("git", "rev-parse", "HEAD", cwd=w.cloud)), None)
    assert (j["exp_name"], j["exp_about"]) == ("A test experiment", "Used by the tests.")


# ---- needing the Mac less: the Colab lane on the board, a retry when no machine is free, giving way, a limit with an end ----
def test_the_board_shows_a_colab_jobs_machine_progress_and_units(w):
    w.put(job("col", uses=["colab"], status="running", started_utc="2026-12-25T02:47:09Z"), job("plain", status="running", started_utc="2026-12-25T02:47:09Z"))
    lane = w.mac / autopilot.COLAB_STATUS
    rows = lambda: {r["id"]: r for r in w.s.auto.board()["running"]}
    assert rows()["col"]["colab"] == {"machine": "none reported yet"} and "colab" not in rows()["plain"]
    said = {"session": {"state": "running", "gpu": "L4"}, "compute_units": {"used": 3.25, "cap": 42.0}, "updated_utc": "2026-12-25T04:12:31Z",
            "jobs": [{"id": "col", "progress_text": "700,000 of 8,000,000 games, 650,000 an hour"}]}
    lane.parent.mkdir(parents=True, exist_ok=True)
    lane.write_text(json.dumps(said))
    assert rows()["col"]["colab"] == {"machine": "yes", "gpu": "L4", "progress": "700,000 of 8,000,000 games, 650,000 an hour",
                                      "units_used": 3.25, "units_cap": 42.0, "as_of": "2026-12-25T04:10Z"}
    for stale in (said | {"updated_utc": "2026-12-25T01:00:00Z"}, said | {"jobs": [{"id": "another"}]}):
        lane.write_text(json.dumps(stale))
        assert rows()["col"]["colab"] == {"machine": "none reported yet"}
    lane.write_text("[1]")
    assert rows()["col"]["colab"] == {"machine": "status file not readable"}


def test_no_machine_is_retried_only_as_often_as_the_approval_said():
    paid = {"uses": ["colab"], "approved": True, "needs_approval": ["uses colab"], "wall_cap_h": 30, "retry_no_machine": 2}
    assert autopilot.may_restart(paid, "exit_75") and autopilot.may_restart(paid | {"no_machine_tries": 1}, "exit_75")
    for extra in ({"no_machine_tries": 2}, {"retry_no_machine": None}, {"approved": False}, {"kill_requested": "x"}):
        assert autopilot.may_restart(paid | extra, "exit_75") is None, extra
    for reason in ("exit_1", "exit_2", "exit_3", "wall_cap", "orphaned: x"):
        assert autopilot.may_restart(paid, reason) is None, reason
    assert f"NO_MACHINE = {NO_MACHINE} " in (HERE / "cloud/colab_334.py").read_text()


def test_only_an_approval_on_the_mac_can_allow_the_retry(w):
    w.put(job("col", uses=["colab"], approved=False), job("plain", approved=False))
    assert cli.main(w.env.argv("approve", "plain", "--retry-no-machine", "1")) != 0 and not w.env.job("plain")["approved"]
    assert cli.main(w.env.argv("approve", "col", "--retry-no-machine", "99")) != 0 and not w.env.job("col")["approved"]
    assert cli.main(w.env.argv("edit", "col", "retry_no_machine=3")) != 0 and "retry_no_machine" not in w.env.job("col")
    assert "retry_no_machine" not in submit.PASSED | submit.NEW                 # so a job file that has it is refused whole
    assert cli.main(w.env.argv("approve", "col", "--retry-no-machine", "2")) == 0
    assert w.env.job("col")["approved"] and w.env.job("col")["retry_no_machine"] == 2
    assert cli.main(w.env.argv("approve", "col")) == 0 and "retry_no_machine" not in w.env.job("col")      # a new approval says it all anew
    assert cli.main(w.env.argv("approve", "col", "--retry-no-machine", "5", "--after-job", "nope")) != 0
    assert "retry_no_machine" not in w.env.job("col")                             # a refused approval leaves nothing behind


@needs_jail
def test_a_job_that_found_no_machine_starts_again_and_then_stops(w):
    (w.mac / "organic/nomachine.sh").write_text("exit 75\n")
    w.put(job("col", uses=["colab"], approved=False, command=["bash", "organic/nomachine.sh"]))
    assert cli.main(w.env.argv("approve", "col", "--retry-no-machine", "2")) == 0
    assert w.ended("col") == ["failed"]
    assert w.env.job("col")["no_machine_tries"] == 2 and len(w.events("retry")) == 2 and w.env.job("col")["fail_reason"] == "exit_75"


def test_the_allowance_goes_when_its_approval_does(w):
    w.put(job("a", status="failed"), job("col", uses=["colab"], approved=False), job("two", uses=["colab"], approved=False))
    assert cli.main(w.env.argv("approve", "col", "--retry-no-machine", "3", "--after-job", "a")) == 0
    assert w.env.job("col")["retry_no_machine"] == 3
    w.tick()                                                                      # the job it waited for failed: lapsed
    assert "retry_no_machine" not in w.env.job("col") and w.env.job("col")["approval_void"]
    assert cli.main(w.env.argv("--approve", "col")) == 0 and "retry_no_machine" not in w.env.job("col")
    assert cli.main(w.env.argv("approve", "two", "--retry-no-machine", "2")) == 0
    assert cli.main(w.env.argv("edit", "two", "approved=false")) == 0 and "retry_no_machine" not in w.env.job("two")


def test_a_job_that_cant_start_gives_way_after_its_minutes(w):
    now = 1_800_000_000.0
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    def starts(extra):
        specs = [dict(job("run"), status="running"), dict(job("big", exclusive=True, wall_cap_h=0.4), status="pending", approved=True, **extra),
                 dict(job("small", wall_cap_h=1), status="pending", approved=True)]
        state = QueueState(jobs=tuple(JobView(j["id"], i, *split_job(j)) for i, j in enumerate(specs)), capacities=Capacities(),
                           running=(Allocation("run", "mac-cpu", cores=1, mem_gb=0.5, started_at=now, cap_end_at=now + 600),), foreign=())
        p = planner.plan(state, now)
        return [s.job_id for s in p.starts], [r.job_id for r in p.reservations]
    assert starts({}) == ([], ["big"])                                    # it holds its place, and the job behind it waits
    assert starts({"give_way_min": 4, "ready_since": stamp(now - 60)}) == ([], ["big"])
    assert starts({"give_way_min": 4, "ready_since": stamp(now - 300)})[0] == ["small"]
    w.put(job("first", approved=False), job("g", give_way_min=4, depends_on=["first"]))
    ready = lambda: (w.s.note_ready(w.env.jobs(), w.clock()), w.env.job("g").get("ready_since"))[1]
    assert ready() is None
    data = json.loads(w.env.queue.read_text())
    data["jobs"][0]["status"] = "done"
    w.env.queue.write_text(json.dumps(data))
    since = ready()
    w.clock.t += 500
    assert since and ready() == since and w.env.job("g")["approved"]      # counted from the first time, and the approval stays
    assert cli.main(w.env.argv("edit", "g", "approved=false")) == 0 and ready() is None


def test_a_temporary_limit_ends_and_the_permanent_value_comes_back(w):
    data = json.loads(w.env.queue.read_text())
    data["defaults"]["capacities"] = {"mac_mem_gb": 14, "light_slots": 4}
    w.env.queue.write_text(json.dumps(data))
    stored = lambda: json.loads(w.env.queue.read_text())["defaults"]
    assert cli.main(w.env.argv("limit", "mac_mem_gb", "8", "--until", "2026-12-26T00:00:00Z")) == 0
    end = calendar.timegm((2026, 12, 26, 0, 0, 0))
    for t, want in ((end - 1, 8), (end, 14)):
        w.clock.t = t
        w.s.apply_capacity_overrides({"defaults": stored()})
        assert (w.s.caps.mac_mem_gb, w.s.caps.light_slots) == (want, 4)
    hand = stored()
    hand["capacities"]["mac_mem_gb"] = 12                                         # set by hand after it ended
    assert live_capacities(hand, end)["mac_mem_gb"] == 12
    hand["capacities_until"]["mac_mem_gb"]["until"] = "soon"                      # can't be read: the limit stays on
    assert live_capacities(hand, end)["mac_mem_gb"] == 8
    assert cli.main(w.env.argv("limit", "mac_mem_gb", "10")) == 0 and stored()["capacities"]["mac_mem_gb"] == 10
    assert "capacities_until" not in stored()
    assert cli.main(w.env.argv("limit", "mac_mem_gb", "default")) == 0 and "mac_mem_gb" not in stored()["capacities"]


@pytest.mark.parametrize("key,value,until", [("mac_cores", '"8"', ""), ("mac_cores", "NaN", ""), ("mac_cores", "-1", ""), ("light_slots", "1.5", ""),
                                             ("light_slots", "true", ""), ("modal_enabled", "1", ""), ("nonsense", "1", ""),
                                             ("kaggle_cpu_sessions", "4", "tomorrow")])
def test_a_limit_that_would_break_the_scheduler_is_refused(w, key, value, until):
    before = w.env.queue.read_text()
    assert cli.main(w.env.argv("limit", key, value, *(("--until", until) if until else ()))) != 0
    assert w.env.queue.read_text() == before


def test_the_real_334_controller_ends_75_when_no_machine_is_free(tmp_path):
    """colab_334.py itself, with the colab tool and the engine package stubbed: the exit code and the unit ledger."""
    code = tmp_path / "drive.py"
    code.write_text(f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(HERE / "cloud")!r})
import colab_334 as x
m, c, td = x.m, x.c, Path({str(tmp_path)!r})
x.BASE, c.STATUS = td, td / "status.json"
(td / "colab_units.json").write_text(json.dumps({{"used_before": 20.0, "used": 20.0, "cap": 42, "sessions": []}}))
x.problems, m.create_works, c.awake, x.remote_script = lambda: [], lambda: None, lambda: None, lambda p: None
x.bundle = lambda t: (t.write_text(""), "sha")[1]
x._usage = lambda: (105.0, 0.0, 0)
def cli(*a, **k): raise RuntimeError("no such session")
c.cli, m.Session._new = cli, lambda s, code, t: (1, m.NONE if code == m.LOOK else "503")
x.ALLOC_H, m.RETRY_S, m.CHECK_S, m.LATE_S, c.CLOSE_WAIT_S = 2 / 3600, 1, .2, 1, .1
sys.argv = ["colab_334.py"]
sys.exit(x.main())
""")
    for _ in range(2):
        r = subprocess.run([sys.executable, str(code)], capture_output=True, text=True, timeout=120)
        assert r.returncode == NO_MACHINE, r.stdout + r.stderr
        assert json.loads((tmp_path / "colab_units.json").read_text())["used"] == 20.0


# ---- approval by experiment, and bots that go out of use (budget.py) ---------------------------------------------------------
def test_an_experiment_s_budget_approves_its_jobs_and_stops_at_its_end(w):
    w.put(job("wall", approved=False) | {"exp_id": "2026-12-24_901_other", "results": "organic/runs/901-other"})
    later = {"depends_on": ["wall"]}

    def kag(i, **kw):
        k = kaggle(i, **later, **kw)
        return k | {"kaggle": k["kaggle"] | {"slug_prefix": f"mtg-rl-900-{i}"}}
    assert cli.main(w.env.argv("budget", "900", "--kaggle-gpu", "2", "--kaggle-cpu", "3", "--by", "approver", "--yes")) == 0
    (w.cloud / "experiments/bids").mkdir()
    (w.cloud / "experiments/bids/900.json").write_text("{}")
    w.commit("a bid")
    w.send("n", kag("gpu", resource="kaggle-gpu"), kag("cpu1"), kag("cpu2"), job("mac", **later), job("mine", approved=False, **later))
    assert w.answer("n")["answer"] == "accepted"
    w.tick(2)
    assert w.env.job("gpu")["approved"] and w.env.job("gpu")["needs_approval"] == ["uses Kaggle GPU hours"]            # two sessions of an hour each: just enough
    assert w.env.job("cpu1")["approved"] and w.env.job("mac")["approved"] and not w.env.job("mine")["approved"]
    held = {j["id"]: j["why"] for j in w.board()["held"]}
    assert "over its experiment's budget: 3 h of kaggle-cpu, 2 used or promised, and this job may take 2" in held["cpu2"]
    assert any("900:" in x for x in w.board()["budgets"])
    assert cli.main(w.env.argv("budget", "900", "--kaggle-cpu", "4", "--by", "approver", "--yes")) == 0
    w.tick()
    assert w.env.job("cpu2")["approved"]


def test_a_new_bot_holds_the_jobs_about_the_old_one_and_says_so_once(w):
    bots = w.mac / "organic/bots/current.json"
    bots.parent.mkdir()
    bots.write_text(json.dumps({"mh3": {"bot": "c1"}}))
    w.tick()                                    # the queue notes which bots are in use before any job names one
    w.put(job("wall", approved=False), job("old", depends_on=["wall"], target_bot="c1"), job("any", depends_on=["wall"]))
    w.tick(2)
    assert w.env.job("old")["approved"] and not w.events("held")
    bots.write_text(json.dumps({"mh3": {"bot": "c2"}}))
    w.tick(3)
    assert not w.env.job("old")["approved"] and w.env.job("any")["approved"]
    (e,) = w.events("held")
    assert "1 waiting jobs of 1 experiments (900) are about c1" in e["text"] and "(now: c2)" in e["text"]
    assert cli.main(w.env.argv("approve", "old")) == 0
    w.tick(2)
    assert w.env.job("old")["approved"] and len(w.events("held")) == 1


def test_a_job_file_can_not_release_past_the_budget_or_a_hold_by_hand(w):
    assert cli.main(w.env.argv("budget", "900", "--mac", "1.5", "--by", "approver", "--yes")) == 0
    w.put(job("wall", approved=False) | {"exp_id": "2026-12-24_901_other", "results": "organic/runs/901-other"})
    w.send("n", *(job(i, approved=False, depends_on=["wall"]) for i in "abc"))
    assert w.answer("n")["answer"] == "accepted"
    assert cli.main(w.env.argv("edit", "c", "approved=false")) == 0
    w.send("go", do=[{"release": "a"}, {"release": "b"}])
    assert w.answer("go")["answer"] == "accepted"
    w.send("hand", do=[{"release": "c"}])
    assert w.answer("hand")["answer"] == "refused"
    w.tick(2)
    assert [bool(w.env.job(i)["approved"]) for i in "abc"] == [True, False, False]
    assert "budget" in w.env.job("b")["needs_approval"][0]

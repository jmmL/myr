"""pytest setup for organic/: queue tests run in test mode (QUEUE_TEST=1), where the queue store and CLI refuse any
path inside the live checkout's experiments/ folder (exp 171 §3)."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def _queue_test_mode(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("QUEUE_TEST", "1")
    # legacy-runner detection reads this (empty) process table instead of the real one, so the real runners on the
    # machine never change a test's outcome; tests that exercise detection write their own
    ps = tmp_path_factory.mktemp("ps") / "ps.txt"
    ps.write_text("")
    monkeypatch.setenv("QUEUE_TEST_PS", str(ps))
    yield


@pytest.fixture(autouse=True)
def _torch_on_one_thread():
    """On several threads and a busy machine, PyTorch splits its sums differently from run to run: the last digits
    change, so tests that want two runs equal bit for bit fail now and then, and the waiting makes training tests 10 to
    20 times slower. A test that wants more threads sets them itself. This only reaches a torch that is already
    loaded: a test file whose code loads it late and trains with it should import torch at the top (test_fit_200)."""
    torch = sys.modules.get("torch")
    if torch is not None:
        torch.set_num_threads(1)
    yield


os.environ.setdefault("QUEUE_TEST", "1")  # also for anything imported at collection time

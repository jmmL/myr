"""torch216.py: 2.16 only when it installs and computes; otherwise the image's torch, untouched."""
import os
import sys

import pytest

import torch216


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    monkeypatch.setattr(torch216, "wanted", lambda: True)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.setenv("PYTHONPATH", "before")
    monkeypatch.setattr("importlib.metadata.version", lambda name: "2.14.1")
    return tmp_path / "t"


def answers(monkeypatch, *said):
    calls, said = [], list(said)
    monkeypatch.setattr(torch216, "ran", lambda cmd, seconds, env=None: calls.append(cmd) or said.pop(0))
    return calls


def test_used_when_it_installs_and_computes(cloud, monkeypatch):
    calls = answers(monkeypatch, "", "")
    assert torch216.use(cloud)
    assert sys.path[0] == str(cloud) and os.environ["PYTHONPATH"] == f"{cloud}{os.pathsep}before"
    assert torch216.use(cloud) and len(calls) == 2      # a second process doesn't install again


@pytest.mark.parametrize("said", [["no network"], ["", "CUDA driver too old"]])
def test_falls_back(cloud, monkeypatch, capsys, said):
    calls = answers(monkeypatch, *said)
    assert not torch216.use(cloud) and not torch216.use(cloud)
    assert len(calls) == len(said)                      # remembered: a restart doesn't pay for it twice
    assert str(cloud) not in sys.path and os.environ["PYTHONPATH"] == "before"
    assert f"staying on the image's torch 2.14.1: {said[-1]}" in capsys.readouterr().err


def test_nothing_outside_colab_and_kaggle(monkeypatch):
    monkeypatch.setattr(os.path, "isdir", lambda p: False)
    assert not torch216.wanted()


def test_killed_install_is_not_started_again(cloud, monkeypatch):
    def cut_off(cmd, seconds, env=None):
        raise KeyboardInterrupt
    monkeypatch.setattr(torch216, "ran", cut_off)
    with pytest.raises(KeyboardInterrupt):
        torch216.use(cloud)
    calls = answers(monkeypatch)
    assert not torch216.use(cloud) and not calls


def test_off_goes_back_to_the_image(cloud, monkeypatch):
    answers(monkeypatch, "", "")
    monkeypatch.setenv("TORCH216", "1")
    assert torch216.use(cloud)
    torch216.off(cloud)
    assert os.environ["TORCH216"] == "0" and os.environ["PYTHONPATH"] == "before" and str(cloud) not in sys.path

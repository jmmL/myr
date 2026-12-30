"""Exp 174: unseen_target is the opponent's deck minus what the decider has seen, as a distribution."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_a4 import unseen_target  # noqa: E402


def test_unseen_target():
    D = np.array([[0, 2, 1, 0], [0, 0, 3, 1]], np.float32)  # col 0 = empty
    deck = np.array([0, 1])
    seen = np.array([[2, 0, 0], [3, 3, 2]])  # pool card + 1 (0 empty)
    t = unseen_target(D, deck, seen)
    assert np.allclose(t[0], [0, 1.0, 0, 0]), t[0]   # 2 copies of card 1 left, card 2 seen
    assert np.allclose(t[1], [0, 0, 1.0, 0]), t[1]   # card 3 seen twice (1 copy: clipped to 0); card 2: 3 copies, 1 seen
    assert np.allclose(t.sum(1), 1)


if __name__ == "__main__":
    test_unseen_target(); print("ok")

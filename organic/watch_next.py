"""The supervisor of a long run that uses exp 355's package: the continuation of 355 (exp 308) and the wider network (exp 312).

  python organic/watch_next.py --out DIR --init START.pt [watch_355.py's options] [--fdn-share 0.5] [--lr 1.5e-4] [--pick 0.33]

watch_355.py with three settings that were fixed there; without them it runs exactly what 355 runs. Lives beside watch_355.py, in the launch
checkout of 355 (on top/main only once 355's trainer part is merged). kaggle_next.py packs it.
  --fdn-share  Foundations' share of the games (355: 0.3)
  --lr         the step size. A network twice as wide moves its play further at the same one (exp 312's report)
  --pick       learn from about this share of the moves (exp 339, --pick-rows with cap 20). 0: all of them. Only if a T4 was timed to gain from it
"""
from __future__ import annotations

import watch_334 as b
import watch_355 as w


class Run(w.Run):
    def __init__(self, a):
        b.CONFIG["lr"] = a.lr
        super().__init__(a)
        self.decks = (*self.decks[:2], str(a.fdn_share))

    def command(self, *x):
        cmd = super().command(*x)
        return cmd + (["--pick-rows", str(self.a.pick), "--pick-cap", "20"] if self.a.pick else [])


def options(ap):
    w.options(ap)
    ap.add_argument("--fdn-share", type=float, default=0.3)
    ap.add_argument("--lr", type=float, default=b.CONFIG["lr"])
    ap.add_argument("--pick", type=float, default=0.0)


if __name__ == "__main__":
    b.main(Run, options)

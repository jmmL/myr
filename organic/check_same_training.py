#!/usr/bin/env python3
"""train_a4.py with its games played in step with the learner, so that two runs with the same flags end with the same weights, bit for bit.
For switches that must not change a number: run it with and without the switch and compare the last line, the hash of the weights and of
the optimizer's state. (In a normal run the collector threads race the learner, so an update's games differ from run to run.)

  OMP_NUM_THREADS=1 python organic/check_same_training.py --run DIR ...train_a4.py's flags... --train-device cpu"""
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402
import torch  # noqa: E402


def start(self):
    if self.answerer is not None or self.rounds < 2:
        raise SystemExit("needs --rounds above 1, without --card-answers")
    self._harvest(self.env.search_reset())


def finished(self):
    """The trainer asks this until enough games have ended; every question plays the next rounds."""
    swaps, self.swaps = self.swaps, []
    for m, p in swaps:
        self.env.set_go_net(m, p)
    if len(self.results) < self.cap:
        self._store_rounds(*self.env.search_rounds(self.rounds))
    return len(self.results)


def digest(x, h):
    if isinstance(x, torch.Tensor):
        h.update(str((x.dtype, tuple(x.shape))).encode() + x.detach().cpu().contiguous().numpy().tobytes())
    elif isinstance(x, dict):
        for k in sorted(x, key=str):
            h.update(str(k).encode())
            digest(x[k], h)
    elif isinstance(x, (list, tuple)):
        for v in x:
            digest(v, h)
    else:
        h.update(repr(x).encode())


def report(run):
    log = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    ck = torch.load(run / "final.pt", map_location="cpu", weights_only=False)
    out = []
    for part in (ck["state"], ck["extra"]["opt"]):
        h = hashlib.sha256()
        digest(part, h)
        out.append(h.hexdigest()[:16])
    print(json.dumps({"updates": len(log), "rows": [r["rows"] for r in log], "kl": [r["kl"] for r in log], "weights": out[0], "optimizer": out[1]}), flush=True)


if __name__ == "__main__":
    C, leave = train_a4.Collector, os._exit
    C.start, C.finished, C.join = start, finished, lambda self, timeout=None: None

    def last(code):   # the trainer leaves by os._exit
        if code == 0:
            report(Path(sys.argv[sys.argv.index("--run") + 1]))
        leave(code)
    os._exit = last
    train_a4.main()

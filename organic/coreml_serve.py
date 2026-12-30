"""Exp 159: the Core ML side of the Neural Engine bridge. Run in organic/.venv-coreml.

Serves play-out rows to every match process on the Mac over one Unix socket (Go side: gorge-organic
organic/coreml.go, Config.CoreMLSock), pooling the rows of all requests into Neural Engine calls of up to 128
positions at the 32- and 64-token shapes (exp 145's exports, fp16).

  organic/.venv-coreml/bin/python organic/coreml_serve.py --sock /tmp/cml159.sock \
      --model a6=organic/runs/159-coreml-bridge/a6 --model a5=organic/runs/159-coreml-bridge/a5

A model directory holds <name>_t32_b128.mlpackage and <name>_t64_b128.mlpackage (organic/coreml_cop.py export
--name NAME --dest DIR). Prints one JSON line of throughput every --report seconds.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import socket
import struct
import time
from pathlib import Path

import numpy as np

MAGIC = 0x314C4D43
O, TNF, TNI, GNF, GNI, ONI, ONF = 32, 64, 8, 24, 8, 6, 4
B = 128


class Req:
    __slots__ = ("sock", "id", "n", "vals", "logits", "left")

    def __init__(self, sock, rid, n, sections):
        self.sock, self.id, self.n = sock, rid, n
        self.vals = np.zeros(n, np.float32)
        self.logits = np.zeros((n, O), np.float32)
        self.left = sections


def req_size(n32, n64):
    return sum(n * 4 * (T * (TNF + TNI) + 1 + GNF + GNI + O * (ONI + ONF) + 1) for n, T in ((n32, 32), (n64, 64)))


def parse_section(buf, off, n, T):
    """Arrays of one bucket section (n rows at T tokens) starting at off; returns (dict, new off)."""
    def take(shape, dtype):
        nonlocal off
        cnt = int(np.prod(shape))
        a = np.frombuffer(buf, dtype, cnt, off).reshape(shape)
        off += cnt * 4
        return a
    d = {"tok_f": take((n, T, TNF), np.float32), "tok_i": take((n, T, TNI), np.int32), "ntok": take((n,), np.int32),
         "glo_f": take((n, GNF), np.float32), "glo_i": take((n, GNI), np.int32), "opt_i": take((n, O, ONI), np.int32),
         "opt_f": take((n, O, ONF), np.float32), "nopt": take((n,), np.int32)}
    return d, off


class Server:
    def __init__(self, models: dict, units: str, wait_ms: float, report: float):
        import coremltools as ct
        cu = {"cpu": ct.ComputeUnit.CPU_ONLY, "gpu": ct.ComputeUnit.CPU_AND_GPU, "ane": ct.ComputeUnit.CPU_AND_NE}[units]
        self.ml = {}
        for name, d in models.items():
            for T in (32, 64):
                p = Path(d) / f"{name}_t{T}_b{B}.mlpackage"
                self.ml[(name, T)] = ct.models.MLModel(str(p), compute_units=cu)
        self.pend: dict = {}  # (name, T) -> [[section dict, first unanswered row, req, req row offset], ...]
        self.queued = 0
        self.wait = wait_ms / 1000.0
        self.report = report
        self.units = units
        # counters
        self.rows = self.calls = self.reqs = self.padded = 0
        self.busy_s = 0.0
        self.xbuf: dict = {}
        for (name, T), ml in self.ml.items():  # compile and warm on real rows (DIR/warm.npz, held-out positions)
            w = np.load(Path(models[name]) / "warm.npz")
            x = self.pack((name, T), [])
            for k in x:
                x[k][:] = w[f"t{T}_{k}"]
            ml.predict(x)
        print(json.dumps({"ready": True, "models": sorted(models), "units": units}), flush=True)

    def pack(self, key, parts):
        """parts: list of (d, lo, hi): rows lo:hi of section dict d, written into key's persistent input buffers.
        The buffers live as long as the server: Core ML keeps pointers into a prediction's inputs and reads them
        later, so inputs freed after predict() crash the process once it idles (exp 159 smoke)."""
        T = key[1]
        x = self.xbuf.get(key)
        if x is None:
            x = self.xbuf[key] = {"tok_f": np.zeros((B, T, TNF), np.float32), "tok_i": np.zeros((B, T, TNI), np.int32),
                                  "tmask": np.zeros((B, T), np.float32), "glo_f": np.zeros((B, GNF), np.float32),
                                  "glo_i": np.zeros((B, GNI), np.int32), "opt_i": np.zeros((B, O, ONI), np.int32),
                                  "opt_f": np.zeros((B, O, ONF), np.float32), "omask": np.zeros((B, O), np.float32)}
        r = 0
        ar_t, ar_o = np.arange(T)[None], np.arange(O)[None]
        for d, lo, hi in parts:
            k = hi - lo
            for f in ("tok_f", "tok_i", "glo_f", "glo_i", "opt_i", "opt_f"):
                x[f][r:r + k] = d[f][lo:hi]
            x["tmask"][r:r + k] = ar_t < d["ntok"][lo:hi, None]
            x["omask"][r:r + k] = ar_o < d["nopt"][lo:hi, None]
            r += k
        for f in x:  # padding rows copy the first real row (never zero rows)
            x[f][r:] = x[f][0]
        return x

    def parse(self, sock, buf: bytearray):
        """Take every complete request off the front of buf; returns the bytes consumed."""
        off = 0
        while len(buf) - off >= 9:
            magic, rid, ln = struct.unpack_from("<IIB", buf, off)
            if magic != MAGIC:
                raise ValueError("bad magic")
            if len(buf) - off < 9 + ln + 8:
                break
            name = bytes(buf[off + 9:off + 9 + ln]).decode()
            n32, n64 = struct.unpack_from("<II", buf, off + 9 + ln)
            body = off + 17 + ln
            size = req_size(n32, n64)
            if len(buf) - body < size:
                break
            off = body + size
            if (name, 32) not in self.ml:
                msg = f"unknown model {name!r}".encode()
                sock.sendall(struct.pack("<III", rid, 0xFFFFFFFF, len(msg)) + msg)
                continue
            data = bytes(buf[body:off])
            req = Req(sock, rid, n32 + n64, int(n32 > 0) + int(n64 > 0))
            if req.n == 0:
                sock.sendall(struct.pack("<II", rid, 0))
                continue
            p, base = 0, 0
            for n, T in ((n32, 32), (n64, 64)):
                if n == 0:
                    continue
                d, p = parse_section(data, p, n, T)
                self.pend.setdefault((name, T), []).append([d, 0, req, base])
                self.queued += n
                base += n
        return off

    def run_batch(self, key):
        """One Neural Engine call of up to B rows from the front of pend[key]."""
        q = self.pend[key]
        parts, room, owners = [], B, []
        while q and room > 0:
            d, lo, req, base = q[0]
            n = len(d["ntok"])
            k = min(room, n - lo)
            parts.append((d, lo, lo + k))
            owners.append((req, base + lo, k, lo + k == n))
            room -= k
            if lo + k == n:
                q.pop(0)
            else:
                q[0][1] = lo + k
        if not q:
            del self.pend[key]
        x = self.pack(key, parts)
        t0 = time.time()
        o = self.ml[key].predict(x)
        self.busy_s += time.time() - t0
        lg, val = o["logits"], o["value"]
        r = 0
        for req, at, k, last in owners:
            req.vals[at:at + k] = val[r:r + k]
            req.logits[at:at + k] = lg[r:r + k]
            r += k
            if last:
                req.left -= 1
                if req.left == 0:
                    self.reqs += 1
                    try:
                        req.sock.sendall(struct.pack("<II", req.id, req.n) + req.vals.tobytes() + req.logits.tobytes())
                    except OSError:
                        pass
        self.queued -= r
        self.rows += r
        self.padded += B - r
        self.calls += 1

    def serve(self, ls):
        """Single-threaded event loop (Core ML segfaults this Python build once a second Python thread exists)."""
        import selectors
        sel = selectors.DefaultSelector()
        sel.register(ls, selectors.EVENT_READ)
        bufs: dict = {}
        oldest = None
        r0 = resource.getrusage(resource.RUSAGE_SELF)
        c0, t0, rows0, calls0, busy0, pad0 = r0.ru_utime + r0.ru_stime, time.time(), 0, 0, 0.0, 0
        while True:
            timeout = 0 if self.queued >= B else (self.wait if self.queued else 1.0)
            for k, _ in sel.select(timeout):
                if k.fileobj is ls:
                    s, _ = ls.accept()
                    sel.register(s, selectors.EVENT_READ)
                    bufs[s] = bytearray()
                    continue
                s = k.fileobj
                try:
                    chunk = s.recv(1 << 22)
                except OSError:
                    chunk = b""
                if not chunk:
                    sel.unregister(s)
                    s.close()
                    bufs.pop(s, None)
                    continue
                b = bufs[s]
                b += chunk
                before = self.queued
                used = self.parse(s, b)
                del b[:used]
                if self.queued and not before:
                    oldest = time.time()
            # run full batches at once; a part batch once rows have waited --wait-ms
            for key in list(self.pend):
                while key in self.pend and sum(len(it[0]["ntok"]) - it[1] for it in self.pend[key]) >= B:
                    self.run_batch(key)
            if self.queued and oldest is not None and time.time() - oldest >= self.wait:
                for key in list(self.pend):
                    while key in self.pend:
                        self.run_batch(key)
                oldest = time.time() if self.queued else None
            now = time.time()
            if now - t0 >= self.report:
                r = resource.getrusage(resource.RUSAGE_SELF)
                c, dt = r.ru_utime + r.ru_stime, now - t0
                print(json.dumps({"t": round(now, 1), "rows_per_s": round((self.rows - rows0) / dt, 1),
                                  "calls_per_s": round((self.calls - calls0) / dt, 1),
                                  "fill": round((self.rows - rows0) / max((self.rows - rows0) + (self.padded - pad0), 1), 3),
                                  "unit_busy": round((self.busy_s - busy0) / dt, 3),
                                  "cpu_s_per_s": round((c - c0) / dt, 3), "maxrss_mb": round(r.ru_maxrss / 2**20, 1),
                                  "clients": len(bufs), "requests": self.reqs}), flush=True)
                c0, t0, rows0, calls0, busy0, pad0 = c, now, self.rows, self.calls, self.busy_s, self.padded


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True)
    ap.add_argument("--model", action="append", required=True, help="NAME=DIR (DIR/NAME_t32_b128.mlpackage, t64)")
    ap.add_argument("--units", choices=["ane", "gpu", "cpu"], default="ane")
    ap.add_argument("--wait-ms", type=float, default=2.0, help="pool rows for up to this long when fewer than 128 wait")
    ap.add_argument("--report", type=float, default=30)
    a = ap.parse_args()
    models = dict(m.split("=", 1) for m in a.model)
    srv = Server(models, a.units, a.wait_ms, a.report)
    if os.path.exists(a.sock):
        os.unlink(a.sock)
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(a.sock)
    ls.listen(64)
    try:
        srv.serve(ls)
    finally:
        os.unlink(a.sock)


if __name__ == "__main__":
    main()

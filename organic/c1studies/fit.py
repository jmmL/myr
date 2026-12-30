"""231: fit identical frozen-feature scorers with three different losses."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from .common import SETS, sha

SEED = 32004
QUOTAS = {"train": 1024, "dev": 128, "test": 256}
ARMS = ("unpaired", "sibling", "shuffled")


def read_pairs(path, smoke=False):
    """Strictly audit exported rows; the smoke stops at the first test row."""
    rows = {k: [] for k in QUOTAS}
    drafts, interactions, games = {}, {}, set()
    counts = Counter()
    width = None
    last = 0
    with Path(path).open() as source:
        for line in source:
            item = json.loads(line)
            split, s = item["split"], item["set"]
            if split not in QUOTAS or s not in SETS:
                raise ValueError("unknown split or set")
            if list(QUOTAS).index(split) < last:
                raise ValueError("export splits are out of order")
            if smoke and split == "test":
                break
            last = list(QUOTAS).index(split)
            x, g = np.asarray(item["features"], float), np.asarray(item["gaps"], float)
            if x.ndim != 3 or x.shape[:2] != (2, 2) or not x.shape[2] or not np.isfinite(x).all():
                raise ValueError("invalid redacted features")
            if width is not None and x.shape[2] != width:
                raise ValueError("feature layout changed")
            width = x.shape[2]
            if g.shape != (2,) or not np.isfinite(g).all() or (abs(g) > 1).any() or (g == 0).any():
                raise ValueError("invalid verified gaps")
            if bool(g[0] * g[1] < 0) != item["reversal"]:
                raise ValueError("incorrect reversal label")
            pair = item["drafts"]
            if len(pair) != 2 or len(set(pair)) != 2 or not all(pair):
                raise ValueError("invalid draft pair")
            for draft in pair:
                if (s, draft) in drafts:
                    raise ValueError("draft crossed splits or was reused")
                drafts[s, draft] = split
            interaction = item["interaction"]
            if not interaction or interactions.setdefault(interaction, split) != split:
                raise ValueError("interaction crossed splits")
            bucket = int(hashlib.sha256(interaction.encode()).hexdigest(), 16) % 10
            if split != ("test" if bucket < 2 else "dev" if bucket == 2 else "train"):
                raise ValueError("interaction outside the frozen split rule")
            # The exporter uses each source draft pair once across seat-swapped games.
            game = (s, tuple(sorted(pair)))
            if game in games:
                raise ValueError("source draft pair repeated")
            games.add(game)
            plans = item["plans"]
            if len(plans) != 2 or plans[0] == plans[1] or len(item["fork"]) != 2:
                raise ValueError("invalid plan/fork identity")
            counts[s, split, item["reversal"], bool(g[0] > 0)] += 1
            rows[split].append(item)
    if not smoke:
        for s in SETS:
            for split, n in QUOTAS.items():
                for reversal in (False, True):
                    for orientation in (False, True):
                        if counts[s, split, reversal, orientation] != n // 4:
                            raise ValueError(f"missing or extra quota: {s} {split}")
    return rows


def shuffle_indices(rows, seed=SEED):
    """Second-board permutation within set, split and kind with no fixed points."""
    groups = defaultdict(list)
    for j, item in enumerate(rows):
        # Current sibling exporter only admits blocking roots.
        groups[item["set"], item["split"], item.get("action_kind", "blockers")].append(j)
    rng = np.random.default_rng(seed)
    out = np.arange(len(rows))
    for group in groups.values():
        if len(group) < 2:
            raise ValueError("cannot derange one second board")
        order = rng.permutation(group)
        out[order] = np.roll(order, 1)
    return out


def batches(rows, smoke=False, seed=SEED):
    rng = np.random.default_rng(seed)
    sets = [np.array([i for i, row in enumerate(rows) if row["set"] == s]) for s in SETS]
    if len(sets[0]) != len(sets[1]) or min(map(len, sets)) < 64:
        raise ValueError("need balanced training data for two 64-pair updates")
    if not smoke and len(sets[0]) != QUOTAS["train"]:
        raise ValueError("incomplete training horizon")
    for _ in range(2):
        orders = [rng.permutation(x) for x in sets]
        for j in range(0, len(orders[0]), 32):
            ii = np.concatenate([x[j:j+32] for x in orders])
            if len(ii) != 64:
                raise ValueError("incomplete minibatch")
            yield ii


def arrays(rows):
    return np.array([r["features"] for r in rows]), np.array([r["gaps"] for r in rows])


def initial(width):
    rng = np.random.default_rng(SEED)
    return [rng.normal(size=(width, 32))/np.sqrt(width), np.zeros(32),
            rng.normal(size=32)/np.sqrt(32), np.zeros(1)]


def forward(weights, x):
    w, b, v, c = weights
    h = np.tanh(x @ w + b)
    q = .5 + .5*np.tanh((h @ v + c)/2)
    return h, q


def gaps(weights, x):
    _, q = forward(weights, x)
    return q[..., 0] - q[..., 1]


def grad(weights, x, target, pairing):
    """Per-board supervised gap loss plus optional paired-difference loss."""
    h, q = forward(weights, x)
    g = q[..., 0] - q[..., 1]
    error = g - target
    loss = float(np.mean(error**2))
    d = 2*error/error.size
    paired_loss = 0.
    if pairing is not None:
        extra = error[:, 0] - error[pairing, 1]
        paired_loss = float(.25*np.mean(extra**2))
        d[:, 0] += .5*extra/len(extra)
        np.add.at(d[:, 1], pairing, -.5*extra/len(extra))
    dq = np.stack((d, -d), axis=-1)*q*(1-q)
    hidden = dq[..., None]*weights[2]*(1-h*h)
    a = x.reshape(-1, x.shape[-1])
    b = hidden.reshape(-1, hidden.shape[-1])
    grads = [np.einsum("ni,nj->ij", a, b), b.sum(0), np.einsum("ni,n->i", h.reshape(-1,h.shape[-1]), dq.reshape(-1)), np.array([dq.sum()])]
    return grads, loss, paired_loss


def train(rows, smoke=False):
    x, target = arrays(rows)
    # Shared normalisation from training examples only, frozen across all arms.
    mu, scale = x.mean((0,1,2)), x.std((0,1,2))
    scale = np.maximum(scale, 1e-6)
    x = (x-mu)/scale
    if smoke:
        from itertools import islice
        batch_list = list(islice(batches(rows, True), 2))
    else:
        batch_list = list(batches(rows))
    perm = shuffle_indices(rows)
    result, logs = {}, {}
    for arm in ARMS:
        weights = initial(x.shape[-1])
        m, v = [np.zeros_like(w) for w in weights], [np.zeros_like(w) for w in weights]
        logs[arm] = []
        start = time.monotonic()
        for step, ii in enumerate(batch_list, 1):
            # Shared base loss and board exposure. The shuffled loss uses the
            # globally permuted second board only for its auxiliary term.
            if arm == "shuffled":
                bx = np.concatenate([x[ii], x[perm[ii]]], axis=0)
                bt = np.concatenate([target[ii], target[perm[ii]]], axis=0)
                g0 = grad(weights, x[ii], target[ii], None)
                # Use a virtual batch with exact original first and shuffled
                # second boards; subtract its base term to isolate the auxiliary.
                virt = np.stack([bx[:len(ii),0], bx[len(ii):,1]], 1)
                vt = np.stack([bt[:len(ii),0], bt[len(ii):,1]], 1)
                ga, _, auxiliary = grad(weights, virt, vt, np.arange(len(ii)))
                gb, _, _ = grad(weights, virt, vt, None)
                grads = [a+b-c for a,b,c in zip(g0[0],ga,gb)]
                base = g0[1]
            else:
                grads, base, auxiliary = grad(weights, x[ii], target[ii], np.arange(len(ii)) if arm=="sibling" else None)
            if not all(np.isfinite(g).all() for g in grads):
                raise ValueError("diverging fit")
            norm = float(np.sqrt(sum(np.sum(g*g) for g in grads)))
            for i, g in enumerate(grads):
                m[i] = .9*m[i]+.1*g
                v[i] = .999*v[i]+.001*g*g
                weights[i] -= .001*(m[i]/(1-.9**step))/(np.sqrt(v[i]/(1-.999**step))+1e-8)
            if smoke:
                logs[arm].append(dict(update=step, pairs=len(ii), boards=2*len(ii), set_pairs=32,
                    mean_abs_gap=float(abs(target[ii]).mean()), base_loss=base, auxiliary_loss=auxiliary,
                    grad_norm=norm, lr=.001))
        result[arm] = weights
        logs[arm].append(dict(updates=len(batch_list), wall_seconds=time.monotonic()-start))
    return result, mu, scale, perm, logs


def evaluate(models, rows, mu, scale):
    x, target = arrays(rows)
    correct = {arm: (gaps(w,(x-mu)/scale)*target > 0).all(1).astype(float) for arm,w in models.items()}
    cells = {(s,r):np.array([i for i,item in enumerate(rows) if item["set"]==s and item["reversal"]==r]) for s in SETS for r in (False,True)}
    if min(map(len,cells.values())) < 2:
        raise ValueError("empty test cell")
    accuracies = {arm:{f"{s}:{'reversal' if r else 'unchanged'}":float(vals[ii].mean()) for (s,r),ii in cells.items()} for arm,vals in correct.items()}
    comparisons = {}
    for ctrl in ("unpaired","shuffled"):
        delta = correct["sibling"] - correct[ctrl]
        rng = np.random.default_rng(SEED)
        boot = np.zeros(10000)
        means = {}
        # The exporter permits one pair and disjoint draft pairs, so resampling
        # these independent groups preserves both boards and candidate labels.
        for cell, ii in cells.items():
            means[cell] = float(delta[ii].mean())
            boot += rng.choice(delta[ii], size=(10000,len(ii))).mean(1)/4
        lo,hi = np.quantile(boot,[.025,.975])
        comparisons[ctrl] = dict(mean=float(np.mean(list(means.values()))), low=float(lo), high=float(hi),
            reversal={s:means[s,True] for s in SETS}, unchanged=float(np.mean([means[s,False] for s in SETS])))
    u, v = comparisons["unpaired"], comparisons["shuffled"]
    passed = u["mean"] >= .03 and min(u["low"],v["low"]) > 0 and min(u["reversal"].values()) > 0 and u["unchanged"] >= -.02
    return dict(accuracy=accuracies, comparisons=comparisons, passed=bool(passed))


def fit(path: Path, out: Path, smoke: bool):
    rows = read_pairs(path, smoke)
    models,mu,scale,perm,logs = train(rows["train"],smoke)
    out.mkdir(parents=True,exist_ok=True)
    report = dict(smoke=smoke, logs=logs, passed=False, features=len(mu), seed=SEED,
        counts={k:len(v) for k,v in rows.items()}, missing_baselines=["plain", "board-target 327"])
    np.save(out/"permutation.npy",perm)
    for arm, weights in models.items():
        np.savez(out/f"{arm}.npz", mu=mu, scale=scale, **{f"w{i}":w for i,w in enumerate(weights)})
    if not smoke:
        report.update(evaluate(models,rows["test"],mu,scale),source_sha256=sha(path))
    (out/"summary.json").write_text(json.dumps(report,indent=2))
    return report

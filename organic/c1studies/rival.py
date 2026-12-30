"""233. One legal intervention per game, with independent selection and confirmation."""
import json
import os
import struct
import sys
from pathlib import Path

import numpy as np

from .common import ROOT, SETS, config, decks, interval, sha
from .play import paired

RULES = ("attack", "wait", "block")
SEED = 32006


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2))


def orgw(path):
    blob = Path(path).read_bytes()
    size = struct.unpack_from("<I", blob, 6)[0]
    header = json.loads(blob[10:10 + size])
    data = np.frombuffer(blob, dtype="<f4", offset=10 + size)
    values = {k: data[off:off + int(np.prod(shape))].reshape(shape)
              for k, (off, shape) in header["tensors"].items()}
    return header, values


def validate_plant(parent, weak):
    """Verify exactly one changed embedding row, independent of file-header serialization."""
    ph, p = orgw(parent)
    wh, w = orgw(weak)
    if ph["cfg"] != wh["cfg"] or p.keys() != w.keys():
        raise ValueError("planted network layout differs from its parent")
    changed = [k for k in p if not np.array_equal(p[k], w[k])]
    if changed != ["act.weight"]:
        raise ValueError(f"expected only act.weight to differ, found {changed}")
    rows = np.flatnonzero((p["act.weight"] != w["act.weight"]).any(axis=1))
    if rows.tolist() != [5] or not np.isfinite(w["act.weight"][5]).all():
        raise ValueError("planted network must change only the block embedding (row 5)")


def frozen_assets(out, src, folder):
    """Load original assets if provided; refuse an unrelated rival or silently regenerated weights."""
    parent, weak = Path(folder) / "avg.orgw", Path(folder) / "noblk.orgw"
    if not (parent.is_file() and weak.is_file()):
        raise ValueError(f"original 348 assets missing in {folder}: need avg.orgw and noblk.orgw")
    validate_plant(parent, weak)
    h, own = orgw(src)
    ph, original = orgw(parent)
    if h["cfg"] != ph["cfg"] or own.keys() != original.keys() or any(
        not np.array_equal(own[k], original[k]) for k in own
    ):
        raise ValueError("348's original raw rival differs from the configured c1 network")
    write_json(out / "plant.json", dict(regenerated=False, base=sha(parent), network=sha(weak),
                                         source=str(weak)))
    return weak.resolve(), parent.resolve()


def plant(out, src):
    """Regenerate the single-row 348 intervention on the disjoint development pool."""
    import torch
    sys.path.insert(0, str(ROOT / "organic"))
    from env import Env
    from model import Model, to_tensors
    from value_213 import OrgwNet, write_orgw

    class CalibrationNet(OrgwNet):
        _value = Model._value

        def __init__(self, header, tensors):
            super().__init__(header, tensors)
            self.inputs3 = False
            self.glo_nf0 = self.glo_lin.in_features

    path = out / "regenerated.orgw"
    manifest = out / "plant.json"
    if path.exists() and manifest.exists():
        prior = json.loads(manifest.read_text())
        if prior.get("regenerated") and prior["base"] == sha(src) and prior["network"] == sha(path):
            validate_plant(src, path)
            return path
        raise ValueError("inconsistent planted-network checkpoint")
    torch.manual_seed(SEED)
    torch.set_num_threads(int(os.environ.get("CORES", 1)))
    net = CalibrationNet.load(src).eval().requires_grad_(False)
    rows = []
    for s in SETS:
        ds = decks(s, "dev")
        rng = np.random.default_rng([SEED, int(s == "mh3"), 7])
        ds = [ds[j] for j in rng.choice(len(ds), min(len(ds), 256), replace=False)]
        env = Env(ds, batch=64, seed=SEED, mulligans=2, workers=int(os.environ.get("CORES", 1)),
                  extra=dict(all_options=True, opp_all_options=True, keep_hand=[True, True]))
        try:
            ob = env.reset()
            set_rows = []
            for _ in range(250):
                idx = np.flatnonzero(ob["active"])
                if not len(idx):
                    break
                b = idx[(ob["glo_i"][idx, 0] == 3) & (ob["nopt"][idx] >= 2)
                        & (ob["opt_i"][idx, :, 0] == 5).any(axis=1)]
                if len(b):
                    set_rows.append({k: v.clone() for k, v in to_tensors(ob, b, "cpu").items()})
                actions = np.zeros(64, np.int32)
                with torch.no_grad():
                    actions[idx] = torch.distributions.Categorical(logits=net(to_tensors(ob, idx, "cpu"))[0]).sample().numpy()
                ob = env.step(actions)
                if len(set_rows) >= 24:
                    break
            if len(set_rows) < 10:
                raise ValueError(f"too few {s} blocking decisions in development")
            rows.append(set_rows)
        finally:
            env.close()
    w = net.act.weight.requires_grad_(True)
    opt = torch.optim.Adam([w], lr=.15)

    def rate(backward=False):
        means = []
        for set_rows in rows:
            count = sum(len(r["nopt"]) for r in set_rows)
            total = 0.
            for r in set_rows:
                probs = net(r)[0].float().softmax(-1)
                p = (probs * (r["opt_i"][..., 0][:, :probs.shape[1]] == 5)).sum() / count
                total += float(p.detach())
                if backward:
                    (p / len(rows)).backward()
            means.append(total)
        return means

    before = rate()
    for _ in range(60):
        opt.zero_grad()
        if max(rate(backward=True)) < .03:
            break
        w.grad[:5].zero_()
        w.grad[6:].zero_()
        opt.step()
    after = rate()
    if min(before) <= .1 or max(after) >= .03:
        raise ValueError(f"failed to induce rare blocking on both sets: {before} to {after}")
    write_orgw(net, path, src)
    validate_plant(src, path)
    write_json(manifest, dict(regenerated=True, base=sha(src), network=sha(path),
                              before=dict(zip(SETS, before)), after=dict(zip(SETS, after))))
    return path


def trigger_rows(rows, arm):
    signatures, count = [], 0
    for row in rows:
        seen = []
        for x in row["events"]:
            if not x.get("rival"):
                continue
            if x["deal"] in {v[0] for v in seen}:
                raise ValueError("more than one rival intervention in a game")
            if (x["chosen"] == x["default"]) != (arm == "usual"):
                raise ValueError("intervention choice differs from arm specification")
            seen.append((x["deal"], x["step"], x["default"]))
            count += 1
        signatures.append(sorted(seen))
    return signatures, count


def groups(rows):
    return [(r["index"], r["group"]) for r in rows]


def compare(out, rule, n, seed, split, target=None, second=False, raw=False, reuse=None):
    scores, usual_rows, diagnostics = {}, {}, {}
    for s in SETS:
        arms, triggers, counts, conditional = {}, {}, {}, {}
        expected = None
        for arm in ("usual", "random", "change"):
            rows = reuse[s] if arm == "usual" and reuse else paired(
                out / s / arm, s, split, n, seed, "rival", second, rule, arm, target, raw)
            if len(rows) != n:
                raise ValueError("missing paired games")
            if expected is None:
                expected = groups(rows)
            elif groups(rows) != expected:
                raise ValueError("unmatched draft groups")
            if arm == "usual":
                usual_rows[s] = rows
            arms[arm] = np.array([r["score"] for r in rows])
            triggers[arm], counts[arm] = trigger_rows(rows, arm)
        if triggers["random"] != triggers["change"] or (not reuse and triggers["usual"] != triggers["change"]):
            raise ValueError("unmatched intervention opportunity")
        active = np.array([bool(x) for x in triggers["change"]])
        for arm in arms:
            conditional[arm] = float(arms[arm][active].mean()) if active.any() else None
        diagnostics[s] = dict(games=2*n, triggered=counts["change"], trigger_rate=counts["change"]/(2*n),
                              pair_score_conditional_on_any_intervention=conditional)
        scores[s] = arms
    delta = {k: {s: scores[s]["change"] - scores[s][k] for s in SETS} for k in ("usual", "random")}
    result = {k: interval(v, seed+1) for k, v in delta.items()}
    write_json(out / "summary.json", dict(comparisons=result, diagnostics=diagnostics))
    return delta, result, usual_rows


def passes(first, other):
    a, b = first, other
    return bool(a["usual"]["mean"] >= .01 and min(a["usual"]["low"], a["random"]["low"],
        a["usual"]["mh3"], a["usual"]["fdn"], b["usual"]["low"]) > 0)


def run(out, smoke):
    import time
    started=time.monotonic()
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    src = config("fdn")["go_net"][1]
    assets = os.environ.get("C1_348_ASSETS")
    if assets:
        target, parent = frozen_assets(out, src, assets)
    else:
        if os.environ.get("C1_REGENERATE_348") != "1":
            raise ValueError("supply C1_348_ASSETS or explicitly allow a regenerated control with C1_REGENERATE_348=1")
        target, parent = plant(out, src), src
    n = 16 if smoke else 256
    positive_split = "dev" if smoke else "screen"
    positive_seed = SEED + (1 if smoke else 0)
    weak, _, _ = compare(out / "weak", "attack", n, positive_seed, positive_split, target, raw=True)
    healthy, _, _ = compare(out / "healthy", "attack", n, positive_seed, positive_split, parent, raw=True)
    gain = interval(weak["usual"], SEED)
    specific = interval({s: weak["usual"][s] - healthy["usual"][s] for s in SETS}, SEED)
    result = dict(positive=gain, specific=specific, passed=False, smoke=smoke)
    if smoke:
        raw_time=time.monotonic()-started
        compare(out/"timing","attack",16,23301,"test")
        # Six raw variants, seven discovery variants, twelve confirmation variants.
        result["projected_seconds"]=16*raw_time+16*19/3*(time.monotonic()-started-raw_time)
    if smoke or min(gain["low"], specific["low"]) <= 0:
        write_json(out / "result.json", result)
        return result
    scores, baseline = {}, None
    for rule in RULES:
        _, a, baseline = compare(out / rule, rule, 256, 32106, "train", reuse=baseline)
        scores[rule] = min(x["mean"] for x in a.values())
    rule = max(scores, key=scores.get)
    write_json(out / "selection.json", dict(rule=rule, scores=scores))
    result.update(rule=rule)
    all_deltas = {r: {k: {s: [] for s in SETS} for k in ("usual", "random")} for r in ("first", "other")}
    # 512 pairs per set total, 256 from each of the two held-out populations.
    for pop in ("old", "new"):
        da, a, _ = compare(out / pop / "self", rule, 256, 32206, pop)
        db, b, _ = compare(out / pop / "other", rule, 256, 32206, pop, second=True)
        for rival, ds in (("first", da), ("other", db)):
            for k in ds:
                for s in SETS:
                    all_deltas[rival][k][s].extend(ds[k][s])
        result[pop] = dict(first=a, other=b)
    result["combined"] = {r: {k: interval(v, SEED+2) for k, v in ds.items()} for r, ds in all_deltas.items()}
    result["passed"] = passes(**result["combined"])
    write_json(out / "result.json", result)
    return result

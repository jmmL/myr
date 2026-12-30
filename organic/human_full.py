"""Train one complete pass over every eligible FDN/MH3 human replay game.

Partition replay tables on a stable draft hash, encode partition-by-partition
in bounded CPU workers, and fit the ordinary dirac model in parallel on CUDA.
A one-percent draft holdout is excluded from learning. Resume checkpoints store
optimizer, counters and the exact next shard; neither games nor rows are sampled
from the training split. Run only via the experiment queue.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing as mp
import os
from pathlib import Path
import random
import shutil
import time

import numpy as np

from human_data import EXTRA_SIZES, SIZES, acquire
from human_pretrain import (Cards, Encoder, KEY, KINDS, SETS, Shards, batches, sealed_drafts,
                            draft_hash, game_key, replay_rows)

TABLES = ("replay_games", "replay_hands", "replay_turns")
GAME_FIELDS = list(KEY) + ["on_play", "won", "opening_hand", "num_mulligans", "opp_num_mulligans"]
TURN_FIELDS = list(KEY) + ["side", "turn", "cards_drawn", "cards_drawn_or_tutored", "cards_tutored", "creatures_attacked", "creatures_blocked",
                          "creatures_blocking", "creatures_cast", "non_creatures_cast", "user_instants_sorceries_cast", "lands_played", "user_abilities",
                          "eot_oppo_cards_in_hand", "eot_oppo_creatures_in_play", "eot_oppo_lands_in_play", "eot_oppo_life", "eot_oppo_non_creatures_in_play",
                          "eot_user_cards_in_hand", "eot_user_creatures_in_play", "eot_user_lands_in_play", "eot_user_life", "eot_user_non_creatures_in_play"]


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def source(data, expansion, event, table):
    directory = data / expansion if event == "PremierDraft" else data / expansion / event
    return directory / (table + ".parquet")


def events(expansion):
    return ("PremierDraft", *EXTRA_SIZES[expansion])


def partition(data, parts, buckets, threads):
    """DuckDB writes on-disk hash partitions whose maximum game count is bounded."""
    import duckdb
    import pyarrow.parquet as pq

    def quoted(path):
        return "'" + str(path).replace("'", "''") + "'"
    parts.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET threads={threads}")
    con.execute("SET memory_limit='2GB'")
    counts = {}
    for expansion in SETS:
        counts[expansion] = {}
        for event in events(expansion):
            counts[expansion][event] = pq.ParquetFile(source(data, expansion, event, "replay_games")).metadata.num_rows
            for table in TABLES:
                folder = parts / expansion / event / table
                file = source(data, expansion, event, table)
                marker = folder / "complete.json"
                if marker.exists() and json.loads(marker.read_text()) == {"buckets": buckets, "bytes": file.stat().st_size}:
                    continue
                if folder.exists():
                    shutil.rmtree(folder)
                folder.parent.mkdir(parents=True, exist_ok=True)
                cols = GAME_FIELDS if table == "replay_games" else list(KEY) + ["candidate", "hand"] if table == "replay_hands" else TURN_FIELDS
                available = set(pq.ParquetFile(file).schema_arrow.names)
                required = set(KEY) | ({"won", "on_play", "opening_hand", "num_mulligans", "opp_num_mulligans"} if table == "replay_games"
                                       else {"candidate", "hand"} if table == "replay_hands" else {"side", "turn"})
                if missing := required - available:
                    raise RuntimeError(f"{expansion}/{event}/{table}: missing {sorted(missing)}")
                projection = ",".join(f'"{c}"' if c in available else f'NULL AS "{c}"' for c in cols)
                con.execute(f"COPY (SELECT {projection}, md5_number_lower(draft_id) % {buckets} AS bucket FROM read_parquet({quoted(file)})) "
                            f"TO {quoted(folder)} (FORMAT PARQUET, PARTITION_BY (bucket), COMPRESSION ZSTD)")
                atomic_json(marker, {"buckets": buckets, "bytes": file.stat().st_size})
                print(f"partitioned {expansion} {event} {table}", flush=True)
    con.close()
    return counts


def rows(parts, expansion, event, table, bucket):
    for file in sorted((parts / expansion / event / table / f"bucket={bucket}").glob("*.parquet")):
        yield from batches(file)


def encode_bucket(parts, data, destination, bucket, names, held_only=False):
    """Keep only the current event and draft partition in memory."""
    destination = destination / (f"held-{bucket:03d}" if held_only else f"bucket-{bucket:03d}")
    marker = destination / "complete.json"
    if marker.exists():
        return str(destination), json.loads(marker.read_text())
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    cards = Cards(data / "cards.parquet", names)
    sealed = sealed_drafts()
    summary = {}
    for expansion in SETS:
        splits = ("held",) if held_only else ("train", "held")
        writers = {s: Shards(destination, f"{expansion}_{s}", size=8192) for s in splits}
        encoders = {s: Encoder(cards) for s in splits}
        counts = {s: Counter() for s in splits}
        for event in events(expansion):
            meta = {}
            split_for_key = {}
            for row in rows(parts, expansion, event, "replay_games", bucket):
                if row["draft_id"] is None or row["draft_id"] in sealed:
                    continue
                split = "held" if draft_hash(row["draft_id"]) % 100 == 0 else "train"
                if split not in splits:
                    continue
                if any(row[k] is None for k in (*KEY, "on_play", "won", "num_mulligans", "opp_num_mulligans")):
                    counts[split]["excluded_invalid_metadata"] += 1
                    continue
                key = game_key(row)
                if key in meta:
                    counts[split]["excluded_duplicate"] += 1
                    continue
                meta[key] = row
                split_for_key[key] = split
            hands, turns = defaultdict(list), defaultdict(list)
            for row in rows(parts, expansion, event, "replay_hands", bucket):
                key = game_key(row)
                if key in meta and row["candidate"] is not None:
                    hands[key].append(row)
            for row in rows(parts, expansion, event, "replay_turns", bucket):
                key = game_key(row)
                if key in meta and row["side"] in ("user", "oppo") and row["turn"] is not None:
                    turns[key].append(row)
            for key in sorted(meta):
                split = split_for_key[key]
                enc = encoders[split]
                ts = turns.pop(key, [])
                counts[split]["games"] += 1
                if ts:
                    counts[split]["replayed"] += 1
                else:
                    enc.counts["missing_game"] += 1
                try:
                    for row in replay_rows(meta[key], ts, hands.pop(key, []), enc):
                        writers[split].add(row)
                except (ValueError, TypeError, OverflowError) as exc:
                    # A malformed public event cannot become an invented label;
                    # preserve earlier usable rows and count the excluded tail.
                    enc.counts["malformed_game_tail"] += 1
                    if enc.counts["malformed_game_tail"] <= 3:
                        print(f"{expansion}/{event}: skipped malformed replay tail ({type(exc).__name__})", flush=True)
        for s in splits:
            writers[s].flush()
            summary[f"{expansion}_{s}"] = {"games": counts[s]["games"], "replayed": counts[s]["replayed"], "rows": writers[s].n,
                                           "counts": dict(encoders[s].counts + counts[s])}
    atomic_json(marker, summary)
    return str(destination), summary


def merge_prepared(per_bucket):
    result = {}
    for summary in per_bucket.values():
        for key, stats in summary.items():
            dst = result.setdefault(key, {"games": 0, "replayed": 0, "rows": 0, "counts": {}})
            for field in ("games", "replayed", "rows"):
                dst[field] += stats[field]
            dst["counts"] = dict(Counter(dst["counts"]) + Counter(stats["counts"]))
    return result


def minibatches(path, size, seed, shuffle=True):
    """Length sorting avoids padding every large CUDA batch to the longest game."""
    with np.load(path) as z:
        arrays = {name: z[name] for name in z.files}
    rng = np.random.default_rng(seed)
    if shuffle:
        ix = rng.permutation(len(arrays["ntok"]))
        ix = ix[np.argsort(arrays["ntok"][ix], kind="stable")]
    else:
        ix = np.argsort(arrays["ntok"], kind="stable")
    groups = [ix[i:i + size] for i in range(0, len(ix), size)]
    if shuffle:
        rng.shuffle(groups)
    for group in groups:
        yield {key: value[group] for key, value in arrays.items()}


def train(args, sizes):
    import torch
    import torch.nn.functional as F
    from export_go import export
    from model import Model, ModelConfig, save
    from learner_opts import patch_sdpa

    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    device = torch.device(args.device)
    gpu = device.type == "cuda"
    if gpu:
        torch.set_float32_matmul_precision("high")
        patch_sdpa()
    metadata = torch.load(args.cards_meta, map_location="cpu", weights_only=False)
    spec = metadata["spec"]
    # This model does not enable card_x. Do not replicate its unused 78-MB
    # filter tables to the second GPU at every DataParallel forward.
    tables = {key: value for key, value in metadata["tables"].items() if key in ("card_f", "ab_i", "ab_f", "ins_i", "ins_f")}
    cfg = ModelConfig(d=48, layers=2, heads=4, ff=96, d_ins=24, inputs=spec["dims"]["inputs"], plctr=bool(spec["config"].get("plctr")), card_x=False)
    model = Model(spec, tables, cfg).to(device)
    with torch.no_grad():
        for layer in (model.tok_lin, model.glo_lin, model.opt_lin, model.zone, model.stack_kind, model.decision, model.choice, model.step, model.act, model.mode, model.tgt_slot):
            layer.weight.zero_()
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, fused=gpu)
    network = torch.nn.DataParallel(model) if gpu and args.data_parallel and torch.cuda.device_count() > 1 else model
    args.out.mkdir(parents=True, exist_ok=True)
    checkpoint = args.out / "resume.pt"
    order = list(range(args.buckets))
    random.Random(args.seed).shuffle(order)
    if args.limit_buckets:
        order = order[:args.limit_buckets]
    progress = {"position": 0, "shard": 0, "step": 0, "rows": 0, "prepared": {}, "train": {}, "seed": args.seed, "buckets": args.buckets, "order": order,
                "source_games": sizes, "batch": args.batch, "amp": args.amp, "complete": False}
    saved = None
    if checkpoint.exists():
        saved = torch.load(checkpoint, map_location=device, weights_only=False)
        old = saved["progress"]
        for key in ("seed", "buckets", "order", "batch", "source_games"):
            if old[key] != progress[key]:
                raise RuntimeError(f"Resume config differs: {key}")
        model.load_state_dict(saved["state"])
        optimizer.load_state_dict(saved["optimizer"])
        progress = old
    amp = gpu and args.amp and progress.get("amp", True)
    amp_dtype = torch.bfloat16 if gpu and torch.cuda.is_bf16_supported() else torch.float16
    scaler = torch.amp.GradScaler("cuda", enabled=amp and amp_dtype == torch.float16)
    if saved and scaler.is_enabled() and saved.get("scaler"):
        scaler.load_state_dict(saved["scaler"])
    print(json.dumps({"device_count": torch.cuda.device_count() if gpu else 0,
                      "data_parallel": network is not model, "amp": str(amp_dtype) if amp else "disabled", "batch": args.batch}), flush=True)
    started = time.monotonic()
    deadline = started + args.hours * 3600
    last_save = started
    initial_rows = progress["rows"]
    last_log = started

    def persist():
        nonlocal last_save
        tmp = checkpoint.with_suffix(".partial")
        torch.save({"state": model.state_dict(), "optimizer": optimizer.state_dict(), "scaler": scaler.state_dict(), "progress": progress}, tmp)
        tmp.replace(checkpoint)
        atomic_json(args.out / "progress.json", progress)
        last_save = time.monotonic()

    def stats_on_device():
        return torch.zeros(2 + 4 * len(KINDS), dtype=torch.float32, device=device)

    def observe(x, metrics, training):
        nonlocal amp, scaler
        tmax, omax = int(max(x["ntok"])), int(max(x["nopt"]))
        ob = {}
        for key in ("tok_f", "tok_i", "glo_f", "glo_i", "opt_f", "opt_i", "ntok", "nopt"):
            v = x[key]
            if key.startswith("tok_"):
                v = v[:, :tmax]
            elif key.startswith("opt_"):
                v = v[:, :omax]
            dtype = torch.float32 if key.endswith("_f") else torch.long
            ob[key] = torch.as_tensor(np.ascontiguousarray(v), dtype=dtype, device=device)
        z = torch.as_tensor(x["z"], dtype=torch.float32, device=device)
        w = torch.as_tensor(x["weight"], dtype=torch.float32, device=device)
        target = torch.as_tensor(np.ascontiguousarray(x["target"][:, :omax]), dtype=torch.float32, device=device)
        kind = torch.as_tensor(x["kind"], dtype=torch.long, device=device)
        for retry in range(8):
            with torch.set_grad_enabled(training), torch.autocast(device_type=device.type, dtype=amp_dtype, enabled=amp):
                logits, value = (network if training else model)(ob)
                logits, value = logits.float(), value.float()
                logp = F.log_softmax(logits, dim=-1).masked_fill(target == 0, 0.)
                ce = -(target * logp).sum(-1)
                policy = (ce * w).sum() / w.sum().clamp_min(1.)
                vloss = F.mse_loss(value, z)
                loss = policy + 0.5 * vloss
                if not training:
                    break
                optimizer.zero_grad(set_to_none=True)
                if scaler.is_enabled():
                    scale = scaler.get_scale()
                    scaler.scale(loss).backward()
                    scaler.unscale_(optimizer)
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
                    scaler.step(optimizer)
                    scaler.update()
                    if scaler.get_scale() < scale:
                        # An FP16 overflow is a skipped optimizer step. Retry
                        # the exact examples rather than counting them as seen.
                        if retry >= 5:
                            amp = False
                            progress["amp"] = False
                            scaler = torch.amp.GradScaler('cuda', enabled=False)
                        continue
                else:
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
                    optimizer.step()
                progress["step"] += 1
                progress["rows"] += len(z)
                break
        else:
            raise FloatingPointError("Batch could not be trained without overflow")
        with torch.no_grad():
            metrics[0] += (value - z).square().sum()
            metrics[1] += z.sum()
            selected = (w > 0).float()
            hits = (target.gather(1, logits.argmax(1, keepdim=True)).squeeze(1) > 0).float()
            uniform = (target > 0).sum(1) / ob["nopt"]
            for i, vec in enumerate((selected, selected * hits, selected * ce, selected * uniform)):
                metrics[2 + i * len(KINDS):2 + (i + 1) * len(KINDS)].scatter_add_(0, kind, vec)
        return len(z)

    def collect_metrics(metrics, n):
        values = metrics.detach().cpu().tolist()
        result = {"rows": n, "value_squared_error": values[0], "outcome_sum": values[1]}
        for k, name in enumerate(KINDS):
            for i, suffix in enumerate(("n", "hits", "ce", "uniform_hits")):
                v = values[2 + i * len(KINDS) + k]
                result[name + "_" + suffix] = int(v) if i < 2 else v
        return result

    def add_train_metrics(metrics, n):
        stats = Counter(progress["train"])
        stats.update(collect_metrics(metrics, n))  # preserve signed outcome sums and zero counts
        progress["train"] = dict(stats)

    def publish(final=False):
        atomic_json(args.out / "progress.json", progress)
        atomic_json(args.out.parent / "shards/prepare.json", merge_prepared(progress["prepared"]))
        if final:
            model.eval()
            meta = {"human_pretrain": True, "expansions": list(SETS), "pool": "fdnblbmh3", "steps": progress["step"], "seed": args.seed,
                    "full_corpus": not bool(args.limit_buckets), "training_rows": progress["rows"]}
            tmp = args.out / "final.pt.partial"
            save(model, tmp, meta)
            tmp.replace(args.out / "final.pt")
            export(model, args.out / "final.orgw")
            atomic_json(args.out / "complete.json", {"full_corpus": not bool(args.limit_buckets), "rows": progress["rows"], "source_games": sizes})

    if progress.get("complete"):
        publish(True)
        return 0
    persist()
    # Spawn CPU-only workers before handing the first real training shard to CUDA.
    ctx = mp.get_context("spawn")
    workers = args.workers
    pool = ProcessPoolExecutor(max_workers=workers, mp_context=ctx)
    futures = {}

    def submit(pos):
        if pos < len(order) and pos not in futures:
            futures[pos] = pool.submit(encode_bucket, args.parts, args.data, args.work, order[pos], spec["names"])

    try:
        for pos in range(progress["position"], min(len(order), progress["position"] + workers + 1)):
            submit(pos)
        model.train()
        for pos in range(progress["position"], len(order)):
            if time.monotonic() >= deadline or progress.get("stop_requested"):
                return 2
            folder, summary = futures.pop(pos).result()
            folder = Path(folder)
            submit(pos + workers + 1)
            progress["prepared"][str(order[pos])] = summary
            paths = sorted(folder.glob("*_train_*.npz"))
            random.Random(args.seed + order[pos]).shuffle(paths)
            metrics = stats_on_device()
            n = 0
            for index in range(progress["shard"], len(paths)):
                for x in minibatches(paths[index], args.batch, args.seed + order[pos] * 100000 + index):
                    try:
                        n += observe(x, metrics, True)
                    except RuntimeError as exc:
                        if not amp or progress["step"]:
                            raise
                        # Validate autocast on the first real batch. A backend
                        # dtype rejection before the first update may use TF32.
                        print(f"BF16 first-batch fallback: {exc}", flush=True)
                        optimizer.zero_grad(set_to_none=True)
                        amp = False
                        progress["amp"] = False
                        scaler = torch.amp.GradScaler('cuda', enabled=False)
                        n += observe(x, metrics, True)
                progress["shard"] = index + 1
                if time.monotonic() - last_log > 30:
                    progress["rows_per_s"] = (progress["rows"] - initial_rows) / max(1., time.monotonic() - started)
                    print(json.dumps({"position": pos, "buckets": len(order), "step": progress["step"], "rows": progress["rows"], "rows_per_s": progress["rows_per_s"]}), flush=True)
                    last_log = time.monotonic()
                if time.monotonic() - last_save >= 45 or time.monotonic() >= deadline or (args.out / "STOP").exists():
                    add_train_metrics(metrics, n)
                    metrics, n = stats_on_device(), 0
                    persist()
                    if time.monotonic() >= deadline or (args.out / "STOP").exists():
                        publish()
                        return 2
            add_train_metrics(metrics, n)
            progress["position"], progress["shard"] = pos + 1, 0
            persist()
            publish()
            for path in paths:
                path.unlink()
            print(json.dumps({"bucket_complete": order[pos], "position": pos + 1, "buckets": len(order), "rows": progress["rows"], "prepared": summary}), flush=True)
        # Held-out shards remain on the Colab disk. After a session change, only
        # the held-out records of finished buckets have to be regenerated.
        prepared = merge_prepared(progress["prepared"])
        expected_rows = sum(r["rows"] for name, r in prepared.items() if name.endswith("_train"))
        if progress["rows"] != expected_rows:
            raise RuntimeError(f"Training coverage mismatch: consumed {progress['rows']} / {expected_rows} rows")
        for s in SETS:
            accounted = sum(prepared[f"{s}_{split}"]["games"] + prepared[f"{s}_{split}"]["counts"].get("excluded_invalid_metadata", 0)
                            + prepared[f"{s}_{split}"]["counts"].get("excluded_duplicate", 0) for split in ("train", "held"))
            if not args.limit_buckets and accounted != sum(sizes[s].values()):
                raise RuntimeError(f"{s} game coverage mismatch: accounted {accounted} / {sum(sizes[s].values())}")
        held = {s: Counter() for s in SETS}
        model.eval()
        model.set_cache()
        for bucket in order:
            folder = args.work / f"bucket-{bucket:03d}"
            if not (folder / "complete.json").exists():
                folder, _ = pool.submit(encode_bucket, args.parts, args.data, args.work, bucket, spec["names"], True).result()
                folder = Path(folder)
            for s in SETS:
                metrics = stats_on_device()
                n = 0
                for path in sorted(folder.glob(s + "_held_*.npz")):
                    for x in minibatches(path, args.batch, args.seed, False):
                        n += observe(x, metrics, False)
                held[s].update(collect_metrics(metrics, n))
            if time.monotonic() >= deadline or (args.out / "STOP").exists():
                persist()
                publish()
                return 2
        model.clear_cache()
        progress["complete"] = True
        result = {"epoch": 1, "train": progress["train"], "held": {s: dict(v) for s, v in held.items()}, "step": progress["step"], "wall_s": time.monotonic() - started}
        atomic_json(args.out / "epoch.json", result)
        (args.out / "log.jsonl").write_text(json.dumps(result) + "\n")
        persist()
        publish(True)
        return 0
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--parts", required=True, type=Path)
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--cards-meta", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--buckets", type=int, default=64)
    p.add_argument("--batch", type=int, default=1024)
    p.add_argument("--hours", type=float, default=3.)
    p.add_argument("--seed", type=int, default=28301)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--device", default="cuda")
    p.add_argument("--amp", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--data-parallel", action="store_true", help="train a single shared model across both T4 GPUs")
    p.add_argument("--limit-buckets", type=int, default=0, help="test only")
    p.add_argument("--skip-download", action="store_true", help="test from an existing complete corpus")
    args = p.parse_args()
    if not args.skip_download:
        acquire(args.data, full=True)
    sizes = partition(args.data, args.parts, args.buckets, max(1, args.workers))
    print(json.dumps({"source_games": sizes}), flush=True)
    raise SystemExit(train(args, sizes))


if __name__ == "__main__":
    main()

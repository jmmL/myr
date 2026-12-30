#!/usr/bin/env python3
"""Backfill Scryfall native art_crop (<key>.art.jpg) for cached play/art entries.

Prefers standard main-set printings (for basic lands, FDN then MH3) with the
lowest collector number so crossover/promo art never sneaks in.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ART_DIR = Path(__file__).resolve().parent / "art"
UA = "gorge-arena-art-crop/1.0"
SPACING = 0.11
BASIC_LANDS = {"plains", "island", "swamp", "mountain", "forest"}


def get_json(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        if e.code == 429:
            retry = float(e.headers.get("Retry-After", "2") or 2)
            time.sleep(max(retry, 1.0))
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        raise


def fetch_preferred_printing(name: str) -> dict | None:
    """Return the preferred standard printing (FDN/MH3 for basic lands)."""
    lower = name.strip().lower()
    queries = []
    if lower in BASIC_LANDS:
        queries.append(f'!"{name}" set:fdn -is:fullart -is:promo')
        queries.append(f'!"{name}" set:mh3 -is:fullart -is:promo')
    queries.append(f'!"{name}" (set:fdn or set:mh3) -is:promo -is:borderless -is:showcase')
    queries.append(f'!"{name}" (st:core or st:expansion) -is:promo -is:fullart -is:borderless -is:showcase -is:ub')
    for q in queries:
        qs = urllib.parse.urlencode({"q": q, "unique": "prints", "order": "set", "dir": "asc"})
        res = get_json(f"https://api.scryfall.com/cards/search?{qs}")
        data = (res or {}).get("data") or []
        if data:
            def cn_key(c: dict) -> tuple[int, str]:
                s = str(c.get("collector_number") or "9999")
                num = "".join(ch for ch in s if ch.isdigit())
                return (int(num) if num else 9999, s)
            data.sort(key=cn_key)
            return data[0]
        time.sleep(SPACING)
    q = urllib.parse.urlencode({"exact": name})
    return get_json(f"https://api.scryfall.com/cards/named?{q}")


def pick_uri(card: dict, name: str, field: str) -> str | None:
    top = (card.get("image_uris") or {}).get(field)
    if top:
        return top
    faces = card.get("card_faces") or []
    target = name.strip().lower()
    for f in faces:
        if (f.get("name") or "").strip().lower() == target:
            u = (f.get("image_uris") or {}).get(field)
            if u:
                return u
    if faces:
        return (faces[0].get("image_uris") or {}).get(field)
    return None


def download(url: str, dst: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read()
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dst)


def main() -> int:
    refresh_names = {a.strip().lower() for a in sys.argv[1:] if not a.startswith("-")}
    files = sorted(ART_DIR.glob("*.json"))
    todo: list[tuple[Path, Path, str]] = []
    for jf in files:
        art_file = jf.with_name(jf.stem + ".art.jpg")
        img_file = jf.with_name(jf.stem + ".jpg")
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        name = (meta.get("name") or "").strip()
        if not name:
            continue
        if refresh_names:
            if name.lower() in refresh_names:
                todo.append((img_file, art_file, name))
        elif not art_file.exists():
            todo.append((img_file, art_file, name))

    print(f"Processing {len(todo)} cards in {ART_DIR}...", flush=True)
    ok = miss = fail = 0
    for i, (img_dst, art_dst, name) in enumerate(todo, 1):
        try:
            card = fetch_preferred_printing(name)
            if not card:
                miss += 1
                continue
            art_url = pick_uri(card, name, "art_crop")
            norm_url = pick_uri(card, name, "normal")
            if art_url:
                download(art_url, art_dst)
            if norm_url and (refresh_names or not img_dst.exists()):
                download(norm_url, img_dst)
            if art_url or norm_url:
                ok += 1
                print(f"  [{i}/{len(todo)}] {name} -> {card.get('set','').upper()} #{card.get('collector_number','')}", flush=True)
            else:
                miss += 1
        except Exception as e:
            fail += 1
            print(f"  WARN {name}: {e}", file=sys.stderr, flush=True)
        time.sleep(SPACING)

    print(f"Done: ok={ok} miss={miss} fail={fail}", flush=True)
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

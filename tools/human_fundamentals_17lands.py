#!/usr/bin/env python3
"""Direct 17Lands human fundamentals benchmark, split by player skill tier.

Reads pinned TrevorJS/17lands-corpus Premier Draft Parquet files (CC BY 4.0)
acquired via `organic/human_data.py` and computes competitive Magic habits
directly from human game/hand/turn records — bypassing the noisy menu
reconstruction of exp 283 (`hum-283`).

Usage:
    pixi run python tools/human_fundamentals_17lands.py \
        --data /tmp/17lands-fundamentals --sets FDN,MH3 --sample-mod 5 --json /tmp/17lands_out.json

Tiers (each game may belong to both Mythic and a win-rate bucket):
    Top     : user_game_win_rate_bucket >= 0.62 AND user_n_games_bucket >= 50
    Mythic  : rank = 'mythic' (faces other Mythic players, so WR is near ~55%)
    Middle  : user_game_win_rate_bucket BETWEEN 0.54 AND 0.60
    Bottom  : user_game_win_rate_bucket <= 0.52
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import time

import duckdb

TIERS = ("Top", "Mythic", "Middle", "Bottom")
GAME_KEY = ("draft_id", "build_index", "match_number", "game_number")


def q(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def parse_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    return [int(x) for x in raw.split("|") if x]


def parse_num(raw: str | None) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        v = float(raw)
        return v if v == v else None
    except ValueError:
        return None


def load_cards(cards_path: Path, con: duckdb.DuckDBPyConnection) -> dict[int, dict]:
    rows = con.execute(
        f"""
        SELECT arena_id, name, type_line, keywords, is_land, is_creature,
               mana_value, power, toughness
        FROM read_parquet({q(cards_path)})
        WHERE arena_id IS NOT NULL
        """
    ).fetchall()
    out: dict[int, dict] = {}
    for aid, name, tline, kws, is_land, is_cre, mv, pwr, tou in rows:
        tline = tline or ""
        kw_set = set(kws or ())
        p = parse_num(pwr)
        t = parse_num(tou)
        out[int(aid)] = {
            "name": name or "",
            "is_land": bool(is_land),
            "is_cre": bool(is_cre),
            "is_inst": ("Instant" in tline) and not bool(is_cre),
            "is_sorc": ("Sorcery" in tline) and not bool(is_cre),
            "flash": "Flash" in kw_set,
            "flying": "Flying" in kw_set,
            "reach": "Reach" in kw_set,
            "menace": "Menace" in kw_set,
            "fs": ("First strike" in kw_set) or ("Double strike" in kw_set),
            "dt": "Deathtouch" in kw_set,
            "indestr": "Indestructible" in kw_set,
            "defender": "Defender" in kw_set,
            "cant_block": ("can't block" in tline.lower()),
            "mv": float(mv) if mv is not None else 0.0,
            "pwr": p if p is not None else 0.0,
            "tou": t if t is not None else 0.0,
            "simple_pt": (p is not None and t is not None),
        }
    return out


def tier_flags_expr() -> str:
    return """
        CASE WHEN g.user_game_win_rate_bucket >= 0.62 AND g.user_n_games_bucket >= 50 THEN 1 ELSE 0 END AS is_top,
        CASE WHEN g.rank = 'mythic' THEN 1 ELSE 0 END AS is_mythic,
        CASE WHEN g.user_game_win_rate_bucket BETWEEN 0.54 AND 0.60 THEN 1 ELSE 0 END AS is_mid,
        CASE WHEN g.user_game_win_rate_bucket <= 0.52 THEN 1 ELSE 0 END AS is_bot
    """


def iter_tiers(is_top: int, is_mythic: int, is_mid: int, is_bot: int):
    if is_top:
        yield "Top"
    if is_mythic:
        yield "Mythic"
    if is_mid:
        yield "Middle"
    if is_bot:
        yield "Bottom"


def add_stat(stats: dict, metric: str, tier: str, hit: int, n: int = 1):
    d = stats[metric][tier]
    d[0] += hit
    d[1] += n


def analyze_set(
    data_dir: Path,
    exp: str,
    cards: dict[int, dict],
    sample_mod: int,
    threads: int,
) -> dict:
    t0 = time.time()
    g_path = data_dir / exp / "replay_games.parquet"
    h_path = data_dir / exp / "replay_hands.parquet"
    t_path = data_dir / exp / "replay_turns.parquet"

    con = duckdb.connect()
    con.execute(f"SET threads={threads}")
    con.execute("SET memory_limit='2GB'")

    # Register compact lookup tables inside DuckDB for fast SQL aggregations
    known_ids = list(cards.keys())
    land_ids = [aid for aid, c in cards.items() if c["is_land"]]
    inst_ids = [aid for aid, c in cards.items() if c["is_inst"]]
    con.execute("CREATE TEMP TABLE known_ids (aid BIGINT PRIMARY KEY)")
    con.executemany("INSERT INTO known_ids VALUES (?)", [(x,) for x in known_ids])
    con.execute("CREATE TEMP TABLE land_ids (aid BIGINT PRIMARY KEY)")
    con.executemany("INSERT INTO land_ids VALUES (?)", [(x,) for x in land_ids])
    con.execute("CREATE TEMP TABLE inst_ids (aid BIGINT PRIMARY KEY)")
    con.executemany("INSERT INTO inst_ids VALUES (?)", [(x,) for x in inst_ids])

    stats: dict[str, dict[str, list[int]]] = defaultdict(lambda: {t: [0, 0] for t in TIERS})

    # --- 0. Game counts & win rates (100% of games) ---
    game_meta = {}
    for row in con.execute(
        f"""
        SELECT
            SUM(is_top), SUM(CASE WHEN is_top=1 AND won THEN 1 ELSE 0 END),
            SUM(is_mythic), SUM(CASE WHEN is_mythic=1 AND won THEN 1 ELSE 0 END),
            SUM(is_mid), SUM(CASE WHEN is_mid=1 AND won THEN 1 ELSE 0 END),
            SUM(is_bot), SUM(CASE WHEN is_bot=1 AND won THEN 1 ELSE 0 END),
            COUNT(*)
        FROM (SELECT g.won, {tier_flags_expr()} FROM read_parquet({q(g_path)}) g)
        """
    ).fetchall():
        game_meta = {
            "total_games": row[8],
            "Top": {"games": row[0], "wr": round(100 * row[1] / max(1, row[0]), 2)},
            "Mythic": {"games": row[2], "wr": round(100 * row[3] / max(1, row[2]), 2)},
            "Middle": {"games": row[4], "wr": round(100 * row[5] / max(1, row[4]), 2)},
            "Bottom": {"games": row[6], "wr": round(100 * row[7] / max(1, row[6]), 2)},
        }

    # --- 1. Mulligans (100% of replay_hands with ALL Arena card IDs present in cards.parquet) ---
    # Excludes ~17-18% of hands that contain older cosmetic basic lands absent from cards.parquet.
    mull_rows = con.execute(
        f"""
        WITH h AS (
            SELECT h.draft_id, h.build_index, h.match_number, h.game_number, h.candidate,
                   g.num_mulligans,
                   {tier_flags_expr()},
                   (
                       SELECT COUNT(*) FROM unnest(string_split(h.hand, '|')) u(s)
                       WHERE s != '' AND TRY_CAST(s AS BIGINT) IN (SELECT aid FROM land_ids)
                   ) AS nlands
            FROM read_parquet({q(h_path)}) h
            JOIN read_parquet({q(g_path)}) g
              USING (draft_id, build_index, match_number, game_number)
            WHERE h.candidate IN (1, 2) AND h.hand IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM unnest(string_split(h.hand, '|')) u(s)
                  WHERE s != '' AND TRY_CAST(s AS BIGINT) NOT IN (SELECT aid FROM known_ids)
              )
        )
        SELECT candidate,
               CASE WHEN nlands <= 1 THEN '0-1'
                    WHEN nlands <= 4 THEN '2-4'
                    ELSE '5-7' END AS lb,
               SUM(is_top), SUM(CASE WHEN is_top=1 AND num_mulligans >= candidate THEN 1 ELSE 0 END),
               SUM(is_mythic), SUM(CASE WHEN is_mythic=1 AND num_mulligans >= candidate THEN 1 ELSE 0 END),
               SUM(is_mid), SUM(CASE WHEN is_mid=1 AND num_mulligans >= candidate THEN 1 ELSE 0 END),
               SUM(is_bot), SUM(CASE WHEN is_bot=1 AND num_mulligans >= candidate THEN 1 ELSE 0 END)
        FROM h
        GROUP BY 1, 2
        """
    ).fetchall()
    for cand, lb, nt, ht, nm, hm, nmd, hmd, nb, hb in mull_rows:
        prefix = "mull_7to6" if cand == 1 else "mull_6to5"
        mname = f"{prefix}: {lb} lands"
        allname = f"{prefix}: overall"
        for tier, h_val, n_val in (("Top", ht, nt), ("Mythic", hm, nm), ("Middle", hmd, nmd), ("Bottom", hb, nb)):
            add_stat(stats, mname, tier, int(h_val or 0), int(n_val or 0))
            add_stat(stats, allname, tier, int(h_val or 0), int(n_val or 0))

    # Also log exact 1-land and 5-land 7->6 buckets separately
    mull_exact = con.execute(
        f"""
        WITH h AS (
            SELECT h.candidate, g.num_mulligans, {tier_flags_expr()},
                   (
                       SELECT COUNT(*) FROM unnest(string_split(h.hand, '|')) u(s)
                       WHERE s != '' AND TRY_CAST(s AS BIGINT) IN (SELECT aid FROM land_ids)
                   ) AS nlands
            FROM read_parquet({q(h_path)}) h
            JOIN read_parquet({q(g_path)}) g
              USING (draft_id, build_index, match_number, game_number)
            WHERE h.candidate = 1 AND h.hand IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM unnest(string_split(h.hand, '|')) u(s)
                  WHERE s != '' AND TRY_CAST(s AS BIGINT) NOT IN (SELECT aid FROM known_ids)
              )
        )
        SELECT nlands,
               SUM(is_top), SUM(CASE WHEN is_top=1 AND num_mulligans >= 1 THEN 1 ELSE 0 END),
               SUM(is_mythic), SUM(CASE WHEN is_mythic=1 AND num_mulligans >= 1 THEN 1 ELSE 0 END),
               SUM(is_mid), SUM(CASE WHEN is_mid=1 AND num_mulligans >= 1 THEN 1 ELSE 0 END),
               SUM(is_bot), SUM(CASE WHEN is_bot=1 AND num_mulligans >= 1 THEN 1 ELSE 0 END)
        FROM h
        WHERE nlands IN (0, 1, 2, 3, 4, 5, 6, 7)
        GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    for nl, nt, ht, nm, hm, nmd, hmd, nb, hb in mull_exact:
        mname = f"mull_7to6_exact: {nl} lands"
        for tier, h_val, n_val in (("Top", ht, nt), ("Mythic", hm, nm), ("Middle", hmd, nmd), ("Bottom", hb, nb)):
            add_stat(stats, mname, tier, int(h_val or 0), int(n_val or 0))

    print(f"[{exp}] mulligans done in {time.time() - t0:.1f}s", flush=True)

    # --- 2. Instant timing (100% of replay_turns) ---
    inst_rows = con.execute(
        f"""
        WITH x AS (
            SELECT t.side,
                   TRY_CAST(unnest(string_split(t.user_instants_sorceries_cast, '|')) AS BIGINT) AS aid,
                   {tier_flags_expr()}
            FROM read_parquet({q(t_path)}) t
            JOIN read_parquet({q(g_path)}) g
              USING (draft_id, build_index, match_number, game_number)
            WHERE t.user_instants_sorceries_cast IS NOT NULL
        )
        SELECT
            SUM(is_top), SUM(CASE WHEN is_top=1 AND side='oppo' THEN 1 ELSE 0 END),
            SUM(is_mythic), SUM(CASE WHEN is_mythic=1 AND side='oppo' THEN 1 ELSE 0 END),
            SUM(is_mid), SUM(CASE WHEN is_mid=1 AND side='oppo' THEN 1 ELSE 0 END),
            SUM(is_bot), SUM(CASE WHEN is_bot=1 AND side='oppo' THEN 1 ELSE 0 END)
        FROM x
        JOIN inst_ids i ON i.aid = x.aid
        """
    ).fetchall()
    for nt, ht, nm, hm, nmd, hmd, nb, hb in inst_rows:
        for tier, h_val, n_val in (("Top", ht, nt), ("Mythic", hm, nm), ("Middle", hmd, nmd), ("Bottom", hb, nb)):
            add_stat(stats, "timing: instant cast on opp turn", tier, int(h_val or 0), int(n_val or 0))

    print(f"[{exp}] instant timing done in {time.time() - t0:.1f}s", flush=True)

    # --- 3. Turn-transition metrics over deterministic draft sample (exact LAG in game order) ---
    # Keep 100% of Top/Mythic? No: uniform deterministic sample across drafts (hash % sample_mod == 0)
    # so every tier is sampled identically with zero bias.
    where_sample = f"(md5_number_lower(g.draft_id) % {sample_mod}) = 0" if sample_mod > 1 else "TRUE"
    cur = con.execute(
        f"""
        WITH gs AS (
            SELECT g.draft_id, g.build_index, g.match_number, g.game_number, g.on_play,
                   g.opening_hand,
                   {tier_flags_expr()}
            FROM read_parquet({q(g_path)}) g
            WHERE {where_sample}
              AND (
                  (g.user_game_win_rate_bucket >= 0.62 AND g.user_n_games_bucket >= 50)
                  OR g.rank = 'mythic'
                  OR g.user_game_win_rate_bucket BETWEEN 0.54 AND 0.60
                  OR g.user_game_win_rate_bucket <= 0.52
              )
        ),
        ord AS (
            SELECT t.draft_id, t.build_index, t.match_number, t.game_number,
                   t.turn, t.side, gs.on_play,
                   gs.is_top, gs.is_mythic, gs.is_mid, gs.is_bot,
                   t.lands_played, t.creatures_cast, t.non_creatures_cast,
                   t.user_instants_sorceries_cast,
                   t.creatures_attacked, t.creatures_blocking, t.creatures_blocked,
                   t.eot_user_cards_in_hand AS uh,
                   t.eot_user_creatures_in_play AS uc,
                   t.eot_user_lands_in_play AS ul,
                   t.eot_user_life AS ulife,
                   t.eot_oppo_creatures_in_play AS oc,
                   t.eot_oppo_lands_in_play AS ol,
                   t.eot_oppo_life AS olife,
                   t.user_mana_spent,
                   t.oppo_mana_spent,
                   LAG(t.eot_user_cards_in_hand) OVER w AS p_uh,
                   LAG(t.eot_user_creatures_in_play) OVER w AS p_uc,
                   LAG(t.eot_user_lands_in_play) OVER w AS p_ul,
                   LAG(t.eot_user_life) OVER w AS p_ulife,
                   LAG(t.eot_oppo_creatures_in_play) OVER w AS p_oc,
                   LAG(t.eot_oppo_lands_in_play) OVER w AS p_ol,
                   LAG(t.eot_oppo_life) OVER w AS p_olife
            FROM read_parquet({q(t_path)}) t
            JOIN gs USING (draft_id, build_index, match_number, game_number)
            WINDOW w AS (
                PARTITION BY t.draft_id, t.build_index, t.match_number, t.game_number
                ORDER BY t.turn,
                         CASE WHEN gs.on_play
                              THEN (CASE WHEN t.side='user' THEN 0 ELSE 1 END)
                              ELSE (CASE WHEN t.side='oppo' THEN 0 ELSE 1 END)
                         END
            )
        )
        SELECT turn, side, is_top, is_mythic, is_mid, is_bot,
               lands_played, creatures_cast, non_creatures_cast, user_instants_sorceries_cast,
               creatures_attacked, creatures_blocking,
               uh, uc, p_uh, p_uc, p_ul, p_ulife, p_oc, p_ol, p_olife
        FROM ord
        WHERE p_ulife IS NOT NULL AND p_olife IS NOT NULL
        """
    )

    n_rows = 0
    while True:
        chunk = cur.fetchmany(50000)
        if not chunk:
            break
        n_rows += len(chunk)
        for (
            turn, side, is_top, is_mythic, is_mid, is_bot,
            lands_played, creatures_cast, non_creatures_cast, user_is_cast,
            cre_atk, cre_blk,
            uh_s, uc_s, p_uh_s, p_uc_s, p_ul_s, p_ulife, p_oc_s, p_ol_s, p_olife,
        ) in chunk:
            tiers = tuple(iter_tiers(is_top, is_mythic, is_mid, is_bot))
            if not tiers:
                continue

            # 3a. Flash creature timing (detected cleanly via hand -> battlefield diff)
            if uc_s and p_uh_s:
                new_cre = Counter(parse_ids(uc_s)) - Counter(parse_ids(p_uc_s))
                if new_cre:
                    left_hand = Counter(parse_ids(p_uh_s)) - Counter(parse_ids(uh_s))
                    for aid, cnt in new_cre.items():
                        c = cards.get(aid)
                        if c and c["flash"] and c["is_cre"] and left_hand.get(aid, 0) > 0:
                            hit = 1 if side == "oppo" else 0
                            for tier in tiers:
                                add_stat(stats, "timing: flash creature cast on opp turn", tier, hit, 1)

            if side == "user":
                p_ul = parse_ids(p_ul_s)
                p_uh = parse_ids(p_uh_s)
                p_uc = parse_ids(p_uc_s)
                p_oc = parse_ids(p_oc_s)
                # Skip turns whose prior EOT hand or lands contain unmapped cosmetic basic lands
                if not all(a in cards for a in p_ul) or not all(a in cards for a in p_uh):
                    continue
                n_lands = len(p_ul)
                lp = parse_ids(lands_played)

                # 3b. Land drop T1-3 (start of turn <=3 lands, land in hand from prior EOT)
                uh_lands = sum(1 for a in p_uh if cards[a]["is_land"])
                uh_nonlands = len(p_uh) - uh_lands
                if turn <= 3 and n_lands <= 3 and uh_lands >= 1:
                    hit = 1 if lp else 0
                    for tier in tiers:
                        add_stat(stats, "curve: play land T1-3 (<=3 lands, land in hand)", tier, hit)

                # 3c. Spare-land bluffing (5+ lands in play, ONLY lands in prior EOT hand, no spells cast)
                cc = parse_ids(creatures_cast)
                nc = parse_ids(non_creatures_cast)
                uis = parse_ids(user_is_cast)
                did_cast = bool(cc or nc or uis)
                if n_lands >= 5 and uh_lands >= 1 and uh_nonlands == 0 and not did_cast:
                    hit = 0 if lp else 1  # held the spare land
                    for tier in tiers:
                        add_stat(stats, "bluff: hold spare land (5+ lands, lands-only hand)", tier, hit)

                # 3d. Curving out T2-4: cast >=1 spell when holding an affordable nonland card (MV <= n_lands + land_played)
                eff_mana = n_lands + (1 if lp else 0)
                if 2 <= turn <= 4:
                    uh_cre_mvs = [cards[a]["mv"] for a in p_uh if a in cards and cards[a]["is_cre"] and not cards[a]["flash"] and 0 < cards[a]["mv"] <= eff_mana]
                    has_aff = any(
                        (a in cards and not cards[a]["is_land"] and 0 < cards[a]["mv"] <= eff_mana)
                        for a in p_uh
                    )
                    if has_aff:
                        hit = 1 if did_cast else 0
                        for tier in tiers:
                            add_stat(stats, "curve: cast >=1 spell T2-4 (affordable card in hand)", tier, hit)
                    # 3e. Double-spell vs single biggest creature (T3-5, >=2 non-flash creatures in hand whose sum MV <= eff_mana)
                    if 3 <= turn <= 5 and len(uh_cre_mvs) >= 2 and did_cast:
                        sm = sorted(uh_cre_mvs)
                        if sm[0] + sm[1] <= eff_mana and sm[0] < max(uh_cre_mvs):
                            n_spells_cast = len(cc) + len(nc) + len(uis)
                            hit = 1 if n_spells_cast >= 2 else 0
                            for tier in tiers:
                                add_stat(stats, "curve: double-spell T3-5 (when 2+ creatures fit)", tier, hit)

                # 3f. Beatdown / All-out / Crack-back attacks (start-of-turn creatures)
                if p_uc:
                    atk_ids = parse_ids(cre_atk)
                    did_atk = 1 if atk_ids else 0
                    my_pwr = sum(cards[a]["pwr"] for a in p_uc if a in cards)
                    opp_pwr = sum(cards[a]["pwr"] for a in p_oc if a in cards)
                    my_atk_able = [a for a in p_uc if a in cards and cards[a]["pwr"] > 0 and not cards[a]["defender"]]
                    # Ahead vs Behind
                    if p_ulife >= p_olife + 4 and my_pwr > opp_pwr and my_atk_able:
                        for tier in tiers:
                            add_stat(stats, "beatdown: attack when clearly ahead", tier, did_atk)
                    elif p_ulife <= p_olife - 4 and my_pwr < opp_pwr and my_atk_able:
                        for tier in tiers:
                            add_stat(stats, "beatdown: attack when behind on board & life", tier, did_atk)
                    # Crowded-board all-out attack (3+ user creatures, 2+ opp creatures)
                    if len(my_atk_able) >= 3 and len(p_oc) >= 2:
                        all_out = 1 if len(atk_ids) >= len(my_atk_able) else 0
                        for tier in tiers:
                            add_stat(stats, "combat: all-out attack (crowded 3+ vs 2+)", tier, all_out)
                    # Lethal crack-back risk (opp board power >= my life, my board power < opp life, 2+ attackers)
                    if len(my_atk_able) >= 2 and p_oc and opp_pwr >= p_ulife and my_pwr < p_olife:
                        for tier in tiers:
                            add_stat(stats, "crackback: attack when opp shows lethal swing", tier, did_atk)
                            add_stat(stats, "crackback: all-out when opp shows lethal swing", tier, 1 if len(atk_ids) >= len(my_atk_able) else 0)

            else:
                # side == 'oppo': evaluate defending / blocking fundamentals
                atk_ids = parse_ids(cre_atk)
                if not atk_ids:
                    continue
                p_uc = parse_ids(p_uc_s)
                if not p_uc:
                    continue
                blk_ids = parse_ids(cre_blk)
                did_blk = 1 if blk_ids else 0
                atk_cards = [cards[a] for a in atk_ids if a in cards and cards[a]["simple_pt"]]
                blk_cards = [cards[a] for a in p_uc if a in cards and cards[a]["simple_pt"] and not cards[a]["cant_block"]]
                if not atk_cards or not blk_cards:
                    continue
                inc_pwr = sum(c["pwr"] for c in atk_cards)

                # Overall block rate when facing lethal/low vs safe life
                if p_ulife <= 5 or inc_pwr >= p_ulife:
                    for tier in tiers:
                        add_stat(stats, "1-is-not-0: block any when lethal/low (<=5)", tier, did_blk)
                elif p_ulife >= 14 and inc_pwr <= p_ulife - 6:
                    for tier in tiers:
                        add_stat(stats, "1-is-not-0: block any when safe (life>=14)", tier, did_blk)

                # Check simple printed P/T block possibilities (skip combat keywords fs/dt/indestr/flying-reach ambiguity)
                if any(c["fs"] or c["dt"] or c["indestr"] for c in atk_cards) or any(c["fs"] or c["dt"] or c["indestr"] for c in blk_cards):
                    continue
                has_eat = False
                has_trade = False
                has_chump = False
                for ac in atk_cards:
                    for bc in blk_cards:
                        # Evasion check: flying can only be blocked by flying/reach; skip menace ambiguity
                        if ac["flying"] and not (bc["flying"] or bc["reach"]):
                            continue
                        if ac["menace"]:
                            continue
                        bk = bc["pwr"] >= ac["tou"]
                        ak = ac["pwr"] >= bc["tou"]
                        if bk and not ak:
                            has_eat = True
                        elif bk and ak:
                            has_trade = True
                        elif ak and not bk:
                            has_chump = True

                if has_eat and not has_trade:
                    for tier in tiers:
                        add_stat(stats, "combat: take clean eat block (approx)", tier, did_blk)
                elif has_trade and not has_eat:
                    if p_ulife <= 10:
                        for tier in tiers:
                            add_stat(stats, "beatdown: take 1-for-1 trade when low (<=10)", tier, did_blk)
                    elif p_ulife >= 15:
                        for tier in tiers:
                            add_stat(stats, "beatdown: take 1-for-1 trade when healthy (>=15)", tier, did_blk)
                elif has_chump and not has_eat and not has_trade:
                    if p_ulife <= 5 or inc_pwr >= p_ulife:
                        for tier in tiers:
                            add_stat(stats, "1-is-not-0: chump-only block when lethal/low", tier, did_blk)
                    elif p_ulife >= 14 and inc_pwr <= p_ulife - 6:
                        for tier in tiers:
                            add_stat(stats, "1-is-not-0: chump-only block when safe (>=14)", tier, did_blk)

    con.close()
    dt = time.time() - t0
    print(f"[{exp}] processed {n_rows:,} sampled turn rows in {dt:.1f}s total", flush=True)

    summary = {"set": exp, "sample_mod": sample_mod, "turn_rows_scanned": n_rows, "games": game_meta, "metrics": {}}
    for m in sorted(stats):
        summary["metrics"][m] = {
            t: {"hit": stats[m][t][0], "n": stats[m][t][1], "pct": round(100 * stats[m][t][0] / stats[m][t][1], 2) if stats[m][t][1] else None}
            for t in TIERS
        }
    return summary


def print_markdown(res: dict):
    print(f"\n### {res['set']} Premier Draft (sample_mod={res['sample_mod']}, turn_rows={res['turn_rows_scanned']:,})")
    g = res["games"]
    print(
        f"Games (100%): total={g['total_games']:,} | "
        + " | ".join(f"{t}: {g[t]['games']:,} ({g[t]['wr']:.2f}% WR)" for t in TIERS)
    )
    print()
    print("| Metric | Top (≥62%, ≥50g) | Mythic | Middle (54–60%) | Bottom (≤52%) | Top − Bot | Top N |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for m, d in res["metrics"].items():
        vals = [f"{d[t]['pct']:.1f}%" if d[t]["pct"] is not None else "—" for t in TIERS]
        diff = f"{d['Top']['pct'] - d['Bottom']['pct']:+.1f} pp" if (d["Top"]["pct"] is not None and d["Bottom"]["pct"] is not None) else "—"
        print(f"| {m} | {vals[0]} | {vals[1]} | {vals[2]} | {vals[3]} | {diff} | {d['Top']['n']:,} |")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, required=True, help="Directory containing cards.parquet and FDN/MH3 subdirs")
    ap.add_argument("--sets", default="FDN,MH3", help="Comma-separated expansions")
    ap.add_argument("--sample-mod", type=int, default=5, help="Deterministic draft sample divisor for turn-transition metrics (1=100%%)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--json", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args()

    con = duckdb.connect()
    cards = load_cards(args.data / "cards.parquet", con)
    con.close()
    print(f"Loaded {len(cards):,} Arena card printings from cards.parquet", flush=True)

    out = {}
    for exp in [s.strip().upper() for s in args.sets.split(",") if s.strip()]:
        res = analyze_set(args.data, exp, cards, args.sample_mod, args.threads)
        out[exp] = res
        print_markdown(res)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2))
        print(f"\nWrote {args.json}", flush=True)


if __name__ == "__main__":
    main()

# Competitive Magic Fundamentals & Empirical Tracking

This document records the core competitive Magic fundamentals (focused on Best-of-One Limited, where our bot plays) and tracks how our bot lineage (`a3 → a5 → a7 → a9/a10 → K2 → c1 → c2`) scores on them. The tables stop at `c1`: `c2` (crowned 30 Dec 2026, exp 355) is not measured yet. Update them after future crownings (`c3`, ...) to spot emergent gains, silent regressions, and persistent blind spots.

> **Plain-language note on methodology:** Unless stated otherwise, the tables below measure the **raw networks** (no search, no bolted-on opening rules). `c1` as deployed adds 56/64-world 2-turn search, fitted opening rules (`open_rule` + `bottom_rule`), and `keep_hand` land tapping.
>
> **Important caveat on `hum-283`:** The human reference column uses [`organic/runs/283-human-play/pretrained/final.pt`](../organic/runs/283-human-play/pretrained/final.pt), a small model trained to imitate 17Lands replays on partial reconstructed menus. It lost −7.1 percentage points on Foundations blocks against `a8` ([exp 294](../experiments/2026-12-22_294_human-vs-a8.md)) and scored 28.6% raw in [exp 346](../experiments/2026-12-25_346_all-out-attacks.md). Treat `hum-283` as a rough snapshot of *average Arena player habits*, **not** expert or pro-level Magic.

---

## 1. The 11 Core Competitive Magic Fundamentals

1. **Life is a resource ("1 is not 0").** Take early damage to save creatures and cards; avoid unnecessary chump blocks at high life, while fighting fiercely for every point once life gets low or lethal is threatened.
2. **Role assignment ("Who's the Beatdown?").** Recognize whether you are the aggressor (race, push damage, avoid even trades that slow your clock) or the defender/control side (trade off threats, protect life, hold back blockers to survive lethal return attacks, win late).
3. **Curving out & tempo (mana efficiency).** Hit early land drops, spend your mana on turns 1–4, deploy strong threats on curve, and recognize when casting *two* cheaper spells beats one bigger spell.
4. **Card advantage & clean exchanges.** Avoid losing two cards for one, take free "clean eats" in combat (blocking where your creature kills and survives), avoid suicide attacks into bigger blockers, and value cards in hand over marginal early life.
5. **Main Phase 2 sequencing.** Cast non-haste, non-combat-relevant creatures *after* combat so you hide information and keep mana open to threaten combat tricks before blockers are declared.
6. **Instant-speed & flash discipline.** Wait to cast instants and flash creatures until the opponent's combat step or end step so you act with maximum information and keep your options open.
7. **Information discipline & bluffing.** Hold spare lands in hand once you have plenty of mana (e.g., 5+ lands) to represent spells or tricks instead of revealing an empty hand.
8. **Threat assessment & removal priority.** Spend removal on evasive or snowballing threats (flyers, menace, engines) rather than ordinary ground creatures that can be blocked.
9. **Opening-hand & mulligan discipline.** Redraw unplayable openings (0–1 lands, 6–7 lands, missing colors or early plays) and put back the right card after a London mulligan.
10. **Mana planning & color sequencing.** Play tapped lands on turns you have nothing to cast, and tap lands to keep the right colors available for the spells left in hand.
11. **Playing around hidden tricks & playing to your outs.** Respect open mana and cards in hand when ahead (avoid walking into blowouts); take higher-variance lines (like risky races) when behind and playing safely loses anyway.

---

## 2. Empirical Evidence Across Our Bot Lineage (`a3 → c1`)

### Probe Setup
- **Engine & switches:** `organic/liborganic-337.dylib` (`ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1`, `all_options=True`, `keep_hand=True`, `stall_skip=True`).
- **Common positions (no board-distribution bias):** `c1` (`organic/bots/339/avg334.pt`, matching `c1`'s `avg5.orgw` SHA-256 `28be109a…`) played held-out self-play games, and every earlier checkpoint answered the **exact same** saved positions:
  - Main probe: 128 Foundations games (21,487 decisions, seed `7771`) and 96 MH3 games (14,839 decisions, seed `7772`).
  - Focused timing/targeting/crack-back probe: 128 Foundations games (seed `7773`), isolating pure menus (e.g., only non-haste creature vs. Pass).
  - Open-mana & double-spell follow-up: 160 Foundations games (seed `7775`).
- Numbers are mean **policy probabilities** assigned to the named action (not sample frequencies), except the value-head regression tables.

### A. Foundations Policy Habits (Same `c1` Positions Across Lineage)

| Fundamental / Decision | N | `a3` | `a5` | `a7` | `a9` (`a10`) | `K2` | **`c1`** | `hum-283` | Trend / Reading |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1 is not 0:** chump block when lethal/low (life ≤ 5) | 34 | 93.3% | 90.3% | 89.8% | 90.6% | 91.3% | **90.1%** | 52.4% | Consistently strong |
| **1 is not 0:** chump block when safe (life ≥ 14) | 119 | 48.3% | 27.1% | 24.5% | 23.0% | 25.7% | **20.7%** | 19.9% | Clear improvement (−27.6 pp since `a3`) |
| **Beatdown:** attack when clearly ahead | 232 | 93.3% | 88.7% | 88.9% | 89.4% | 88.3% | **88.3%** | 68.2% | Strong |
| **Beatdown:** attack when behind on board & life | 47 | 41.0% | 25.5% | 24.5% | 28.4% | 31.8% | **32.5%** | 36.2% | Clear ~56 pp role shift |
| **Beatdown:** 1-for-1 trade block when behind/low | 220 | 64.0% | 60.5% | 55.0% | 54.3% | 55.0% | **57.4%** | 25.8% | Trades +15.7 pp more than when ahead |
| **Beatdown:** 1-for-1 trade block when healthy/ahead | 28 | 40.3% | 32.3% | 34.1% | 38.1% | 44.4% | **41.7%** | 18.8% | Small sample; sensible gap vs behind |
| **Crack-back:** attack when facing lethal swing-back | 65 | 60.5% | **34.5%** | **31.8%** | 45.1% | 42.3% | **48.0%** | 38.6% | Regressed vs `a5`/`a7` |
| **Crack-back:** hold *last* blocker vs lethal swing | 12 | 69.2% | **76.7%** | **74.5%** | 60.8% | 66.0% | **53.8%** | 80.0% | Small N; regressed vs `a5`/`a7` |
| **Curving out:** play land Main 1 (≤ 3 lands) | 1,021 | 98.4% | 99.7% | 99.7% | 98.9% | 99.7% | **99.0%** | 100.0% | Mastered |
| **Curving out:** cast sorcery-speed T2–4 Main 1 (no atkr) | 170 | 92.7% | 94.3% | 95.1% | 95.3% | 93.9% | **94.2%** | 87.6% | Mastered |
| **Curving out:** pick highest-MV creature (among casts) | 25 | 86.9% | 90.4% | 97.2% | 92.5% | 96.3% | **98.0%** | 71.0% | Small N; see double-spell split below |
| **Combat math:** attack into open board | 734 | 93.0% | 90.4% | 90.1% | 90.2% | 90.1% | **91.2%** | 61.5% | Mastered |
| **Combat math:** avoid suicide attack (eaten cleanly) | 78 | 74.8% | 91.3% | 92.7% | 89.3% | 90.0% | **88.8%** | 71.9% | Big jump after `a3` |
| **Combat math:** take clean eat block | 67 | 52.1% | 56.7% | 59.2% | 66.9% | 57.6% | **69.2%** | 25.0% | Real gain; see open-mana split below |
| **Threat priority:** target evasive (fly/menace) creature | 54 | 70.6% | 77.8% | 80.0% | 77.2% | 75.2% | **81.9%** | 50.7% | Improved (+11.3 pp) |
| **Threat priority:** target highest-MV opp creature | 114 | 71.9% | 70.4% | 66.1% | 65.7% | 65.6% | **62.3%** | 43.7% | Less naive MV targeting |
| **Threat priority:** target highest-power opp creature | 115 | 77.0% | 75.8% | 70.6% | 70.0% | 70.6% | **68.6%** | 44.1% | Less naive power targeting |
| **Bluffing:** hold spare land (5+ lands, lands-only hand) | 464 | 8.8% | 2.0% | 3.1% | **53.3%** | 10.4% | **55.7%** | 0.0% | Emergent jump in `a9` & `c1` |
| **Main 2 seq:** wait for Main 2 (any menu, atkr ready) | 1,216 | 2.5% | 2.0% | 3.1% | 4.1% | 3.1% | **5.3%** | 12.8% | Weak (small upward drift) |
| **Main 2 seq:** cast non-haste cre Main 1 (pure vs Pass) | 317 | 95.5% | 96.2% | 96.2% | 96.2% | 95.1% | **93.3%** | 83.5% | Weak (barely improved) |
| **Main 2 seq:** cast non-haste cre Main 2 (pure vs Pass) | 36 | 75.7% | 76.5% | 72.4% | 71.5% | 69.6% | **70.1%** | 75.9% | Roughly flat |
| **Flash timing:** cast flash cre in own Main 1 (pure) | 44 | 90.5% | 83.5% | 77.9% | 75.5% | 84.2% | **78.1%** | **10.8%** | Major gap vs human habit |
| **Instant timing:** cast instant/flash opp combat/EOT | 734 | 7.0% | 9.6% | 5.4% | 6.8% | 7.0% | **7.0%** | 32.5% | Major gap vs human habit |
| **Instant timing:** hold instant/flash own Main 1 (pass) | 1,214 | 17.9% | 16.6% | 19.0% | 19.6% | 16.1% | **20.0%** | 27.2% | Modest |
| **Instant timing:** cast instant own Main 1 (pure) | 210 | 40.7% | 44.3% | 39.8% | 39.0% | 46.6% | **39.5%** | 36.0% | Fires often in Main 1 |
| **Instant timing:** cast instant own Main 2 (pure) | 129 | 5.9% | 4.9% | 3.9% | 4.3% | 5.4% | **1.6%** | 37.9% | Very low |
| **Instant timing:** cast instant opp End Step (pure) | 132 | 3.4% | **18.3%** | 7.6% | 9.4% | 8.8% | **7.0%** | **38.1%** | Major gap (`a5` was higher) |
| **Mulligan (raw):** redraw 0–1 land hand | 34 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | **0.0%** | **71.4%** | Absent in raw policy (handled by `open_rule`) |
| **Mulligan (raw):** redraw 2–4 land hand | 193 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | **0.0%** | 12.3% | Absent in raw policy |
| **Mulligan (raw):** redraw 5–7 land hand | 29 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | **0.0%** | 25.4% | Absent in raw policy |

### B. Nuance Checks: Open-Mana Clean Eats & Double-Spell Curve Choices (FDN, Seed `7775`)

| Split | N | `a3` | `a7` | `a9` | **`c1`** | `hum-283` |
|---|---:|---:|---:|---:|---:|---:|
| Clean-eat block: opp tapped out **or** empty hand | 26 | 57.1% | 61.1% | 67.8% | **65.9%** | 31.2% |
| Clean-eat block: opp 1 open mana or 1 card | 22 | 58.3% | 65.0% | 69.7% | **75.0%** | 21.9% |
| Clean-eat block: opp ≥ 2 open mana **and** ≥ 2 cards | 33 | 71.0% | 71.2% | 74.2% | **65.0%** | 28.3% |
| Curve choice: pick max-MV creature (1 spell only) | 63 | 83.1% | 82.1% | 82.0% | **84.5%** | 63.1% |
| Curve choice: pick max-MV creature (can double-spell) | 9 | 83.0% | 76.5% | 94.5% | **93.0%** | 65.1% |

**Reading these two splits:**
- **Clean-eat blocks:** `hum-283` declines free clean eats ~69% of the time even when the opponent is tapped out or empty-handed, so `c1`'s climb from 52% (`a3`) to 69% (`c1`) is mostly *real combat math*, not over-blocking into tricks. However, `c1` is essentially **flat** between tapped out (**65.9%**) and ≥ 2 open mana + ≥ 2 cards (**65.0%**), so it is **not** strongly adapting to the risk of combat tricks.
- **Highest-MV creature:** On single-spell turns (`N=63`), `c1` picks the biggest creature 84.5% of the time (steady since `a3`). On the small double-spell slice (`N=9`), `c1` still picked the single largest creature **93.0%** vs `a7`'s 76.5%—so a tendency to prefer the single biggest play can miss two-spell tempo turns (worth tracking with larger `N`).

### C. MH3 Policy Habits (`K2` → `c1`, 96 Games, Seed `7772`)

| Fundamental / Decision | N | `K2` | **`c1`** | `hum-283` |
|---|---:|---:|---:|---:|
| **1 is not 0:** chump block when lethal/low (life ≤ 5) | 35 | 95.5% | **98.7%** | 47.9% |
| **1 is not 0:** chump block when safe (life ≥ 14) | 111 | 32.0% | **31.4%** | 22.8% |
| **Beatdown:** attack when clearly ahead | 126 | 90.8% | **90.0%** | 59.1% |
| **Beatdown:** attack when behind on board & life | 24 | 22.2% | **24.2%** | 34.5% |
| **Beatdown:** 1-for-1 trade block when behind/low | 97 | 51.0% | **50.2%** | 18.1% |
| **Crack-back:** attack when facing lethal swing-back | 39 | 31.4% | **36.6%** | 39.3% |
| **Curving out:** play land Main 1 (≤ 3 lands) | 777 | 98.6% | **98.4%** | 98.3% |
| **Curving out:** cast sorcery-speed T2–4 Main 1 (no atkr) | 132 | 95.1% | **94.2%** | 81.2% |
| **Curving out:** pick highest-MV creature (among casts) | 30 | 80.2% | **85.1%** | 67.8% |
| **Combat math:** attack into open board | 384 | 91.6% | **90.5%** | 66.2% |
| **Combat math:** avoid suicide attack (eaten cleanly) | 46 | 86.6% | **87.0%** | 67.5% |
| **Combat math:** take clean eat block | 35 | 73.7% | **73.0%** | 26.0% |
| **Bluffing:** hold spare land (5+ lands, lands-only hand) | 144 | 10.5% | **39.1%** | 0.0% |
| **Main 2 seq:** wait for Main 2 (any menu, atkr ready) | 750 | 2.0% | **3.0%** | 6.3% |
| **Instant timing:** cast instant/flash opp combat/EOT | 318 | 10.0% | **5.9%** | 26.8% |
| **Instant timing:** hold instant/flash own Main 1 (pass) | 663 | 11.2% | **14.4%** | 18.6% |
| **Mulligan (raw):** redraw 0–1 land hand | 33 | 0.0% | **0.0%** | 54.2% |
| **Mulligan (raw):** redraw 2–4 land hand | 143 | 0.0% | **0.0%** | 11.6% |
| **Mulligan (raw):** redraw 5–7 land hand | 16 | 0.0% | **0.0%** | 27.3% |

### D. Value-Head Sensitivity (OLS, Main 1 turn ≥ 2)

Slopes are estimated **win-rate percentage points per +1 unit**, controlling jointly for life (piecewise ≤ 10 vs > 10), opponent life, power difference, creature-count difference, and hand-size difference.

**Foundations (`N = 5,009` positions):**

| Model | +1 life (≤ 10) | +1 life (> 10) | Low / High ratio | +1 power diff | +1 creature diff | +1 card in hand |
|---|---:|---:|---:|---:|---:|---:|
| `a3` | +0.81 pp | +0.53 pp | 1.52× | +1.51 pp | +0.31 pp | +0.63 pp |
| `a5` | +0.79 pp | +0.67 pp | 1.19× | +1.45 pp | +0.41 pp | +0.64 pp |
| `a7` | +0.83 pp | +0.69 pp | 1.19× | +1.43 pp | +0.56 pp | +0.85 pp |
| `a9` (`a10`) | +0.89 pp | +0.58 pp | 1.53× | +1.51 pp | +0.49 pp | +0.88 pp |
| `K2` | +0.88 pp | +0.70 pp | 1.26× | +1.44 pp | +0.47 pp | +0.86 pp |
| **`c1`** | **+0.97 pp** | **+0.59 pp** | **1.64×** | **+1.54 pp** | **+0.37 pp** | **+0.80 pp** |
| `hum-283` | +1.03 pp | +0.46 pp | 2.26× | +0.74 pp | +0.68 pp | +0.15 pp |

**MH3 (`N = 3,570` positions):**

| Model | +1 life (≤ 10) | +1 life (> 10) | Low / High ratio | +1 power diff | +1 creature diff | +1 card in hand |
|---|---:|---:|---:|---:|---:|---:|
| `K2` | +1.62 pp | +0.50 pp | 3.24× | +0.71 pp | +1.17 pp | −0.03 pp |
| **`c1`** | **+1.54 pp** | **+0.44 pp** | **3.51×** | **+0.76 pp** | **+1.32 pp** | **+0.25 pp** |
| `hum-283` | +1.29 pp | −0.05 pp | ∞ | −0.11 pp | +3.08 pp | +0.83 pp |

---

## 3. Direct 17Lands Human Benchmarks by Skill Tier (Top vs. Middle vs. Bottom)

Measured directly from the pinned `TrevorJS/17lands-corpus` Premier Draft Parquet tables (CC BY 4.0, revision `766a56bbdb5ebe1ed4c0d3441df694c81ec9f774`) using [`tools/human_fundamentals_17lands.py`](../tools/human_fundamentals_17lands.py) — bypassing the noisy menu reconstruction of `hum-283`.

- **Tiers:** **Top** = `user_game_win_rate_bucket ≥ 0.62` and `≥ 50` games (FDN: 78,936 games, 65.0% WR; MH3: 101,951 games, 65.3% WR); **Mythic** = `rank = 'mythic'` (FDN: 55,113 games, 54.7% WR; MH3: 55,253 games, 55.6% WR — faces other Mythic opponents); **Middle** = 54–60% WR; **Bottom** = ≤ 52% WR.
- **Coverage:** 100% of games for **mulligans** (filtered to hands where every Arena card ID appears in `cards.parquet`: 645,154/791,159 FDN [81.5%] and 638,908/767,772 MH3 [83.2%], excluding older cosmetic basic lands) and **instant timing**. Turn-transition metrics use a deterministic 20% draft sample (`--sample-mod 5`: 2.68M FDN / 2.33M MH3 turn rows).
- **Exact vs. approximate caveat:**
  - *Direct apples-to-apples:* **mulligans** (`7→6`, `6→5`), **spare-land holding**, **opponent-turn instant share**, and **opponent-turn flash-creature share** (detected via hand → battlefield diffs in exact `on_play`-ordered turns).
  - *Turn-summary approximations:* **blocks, clean eats, trades, chumps, all-out attacks, and crack-backs** do **not** observe tappedness, Main 1 vs. Main 2, combat tricks, or exact summoning sickness — so e.g. `clean eat` reads ~33–36% across all tiers because some creatures listed on board were tapped from attacking on the previous turn.

```bash
uv run --no-project --with duckdb python tools/human_fundamentals_17lands.py \
    --data /tmp/17lands-fundamentals --sets FDN,MH3 --sample-mod 5 --json /tmp/17lands_out.json
```

### A. Foundations Premier Draft (791,159 total games)

| Metric | Top (≥62%, ≥50g) | Mythic | Middle (54–60%) | Bottom (≤52%) | Top − Bot | Top N |
|---|---:|---:|---:|---:|---:|---:|
| `mull_7to6`: overall | 9.6% | 10.3% | 11.3% | 13.3% | −3.7 pp | 65,078 |
| `mull_7to6`: 0 lands | 100.0% | 100.0% | 100.0% | 100.0% | +0.0 pp | 2 |
| `mull_7to6`: 1 land | 84.2% | 88.0% | 88.9% | 88.7% | −4.5 pp | 381 |
| `mull_7to6`: 2 lands | 15.9% | 16.6% | 18.7% | 20.9% | −5.0 pp | 16,281 |
| `mull_7to6`: 3 lands | 6.6% | 7.1% | 7.8% | 9.3% | −2.7 pp | 36,284 |
| `mull_7to6`: 4 lands | 7.1% | 8.0% | 9.0% | 11.3% | −4.1 pp | 11,915 |
| `mull_7to6`: 5 lands | 29.3% | 28.6% | 30.1% | 34.9% | −5.6 pp | 215 |
| `mull_6to5`: 0–1 lands | 65.7% | 59.3% | 62.4% | 68.8% | −3.1 pp | 35 |
| `mull_6to5`: 2–4 lands | 2.9% | 3.5% | 3.8% | 4.9% | −2.0 pp | 6,123 |
| `mull_6to5`: overall | 3.3% | 3.9% | 4.1% | 5.3% | −2.0 pp | 6,176 |
| **Flash timing:** flash creature cast on opp turn | **93.3%** | 92.3% | 91.7% | 88.9% | **+4.4 pp** | 4,711 |
| **Instant timing:** instant cast on opp turn | **51.8%** | 51.3% | 50.9% | 49.0% | **+2.9 pp** | 153,801 |
| **Bluffing:** hold spare land (5+ lands, lands-only) | **55.9%** | 55.6% | 55.1% | 53.1% | **+2.8 pp** | 3,440 |
| **Curving out:** play land T1–3 (≤3 lands, in hand) | 100.0% | 99.9% | 100.0% | 99.9% | +0.0 pp | 30,177 |
| **Curving out:** cast ≥1 spell T2–4 (affordable) | 75.1% | 75.8% | 76.1% | 76.5% | −1.4 pp | 35,204 |
| **Curving out:** double-spell T3–5 (2+ cres fit) | 43.8% | 48.6% | 45.7% | 44.3% | −0.4 pp | 616 |
| **1 is not 0:** block any when lethal/low (≤5) | 72.0% | 71.2% | 71.9% | 69.9% | +2.2 pp | 3,138 |
| **1 is not 0:** block any when safe (life ≥14) | 26.6% | 25.7% | 26.2% | 26.2% | +0.4 pp | 32,813 |
| **1 is not 0:** chump-only when lethal/low | 77.1% | 79.7% | 77.7% | 76.6% | +0.5 pp | 441 |
| **1 is not 0:** chump-only when safe (≥14) | 22.8% | 21.9% | 23.3% | 24.5% | −1.7 pp | 5,114 |
| **Beatdown:** attack when clearly ahead | 75.2% | 74.1% | 74.5% | 74.9% | +0.3 pp | 11,832 |
| **Beatdown:** attack when behind on board & life | 44.2% | 42.2% | 41.0% | 38.6% | **+5.6 pp** | 11,482 |
| **Beatdown:** 1-for-1 trade when low (≤10) | 68.4% | 65.8% | 68.5% | 68.0% | +0.4 pp | 1,821 |
| **Beatdown:** 1-for-1 trade when healthy (≥15) | 34.0% | 32.2% | 32.5% | 31.8% | +2.3 pp | 8,847 |
| **Combat (approx):** all-out attack (3+ vs 2+) | 21.5% | 20.0% | 20.3% | 19.0% | +2.5 pp | 18,127 |
| **Combat (approx):** take clean eat block | 33.2% | 32.2% | 33.6% | 33.6% | −0.4 pp | 6,532 |
| **Crack-back (approx):** attack vs lethal swing | 50.4% | 46.7% | 45.3% | 42.0% | **+8.3 pp** | 4,409 |
| **Crack-back (approx):** all-out vs lethal swing | 15.0% | 14.5% | 14.5% | 13.6% | +1.4 pp | 4,409 |

### B. MH3 Premier Draft (767,772 total games)

| Metric | Top (≥62%, ≥50g) | Mythic | Middle (54–60%) | Bottom (≤52%) | Top − Bot | Top N |
|---|---:|---:|---:|---:|---:|---:|
| `mull_7to6`: overall | 9.9% | 10.7% | 11.0% | 12.6% | −2.7 pp | 84,116 |
| `mull_7to6`: 0 lands | 100.0% | — | 100.0% | 100.0% | +0.0 pp | 1 |
| `mull_7to6`: 1 land | 94.2% | 92.1% | 92.7% | 94.5% | −0.3 pp | 346 |
| `mull_7to6`: 2 lands | 19.5% | 21.0% | 21.4% | 23.8% | −4.3 pp | 15,934 |
| `mull_7to6`: 3 lands | 7.5% | 8.1% | 8.3% | 9.6% | −2.1 pp | 43,472 |
| `mull_7to6`: 4 lands | 6.4% | 7.0% | 7.4% | 8.9% | −2.4 pp | 22,374 |
| `mull_7to6`: 5 lands *(MDFCs lower rate)* | 11.5% | 11.3% | 12.9% | 15.1% | −3.6 pp | 1,962 |
| `mull_6to5`: 0–1 lands | 70.2% | 80.7% | 72.6% | 81.3% | −11.1 pp | 47 |
| `mull_6to5`: 2–4 lands | 3.3% | 3.8% | 3.6% | 4.3% | −1.0 pp | 8,120 |
| `mull_6to5`: overall | 3.7% | 4.3% | 3.9% | 4.7% | −1.0 pp | 8,341 |
| **Flash timing:** flash creature cast on opp turn | **89.4%** | 90.9% | 89.9% | 85.3% | **+4.2 pp** | 1,645 |
| **Instant timing:** instant cast on opp turn | **43.3%** | 43.3% | 43.4% | 42.4% | +0.9 pp | 122,943 |
| **Bluffing:** hold spare land (5+ lands, lands-only) | **57.9%** | 54.6% | 54.8% | 51.9% | **+5.9 pp** | 1,799 |
| **Curving out:** play land T1–3 (≤3 lands, in hand) | 99.9% | 99.8% | 99.9% | 99.9% | +0.1 pp | 34,763 |
| **Curving out:** cast ≥1 spell T2–4 (affordable) | 83.1% | 83.1% | 82.7% | 81.6% | +1.4 pp | 38,380 |
| **Curving out:** double-spell T3–5 (2+ cres fit) | **31.2%** | 30.2% | 29.4% | 27.8% | **+3.4 pp** | 1,032 |
| **1 is not 0:** block any when lethal/low (≤5) | 73.8% | 72.6% | 73.8% | 72.2% | +1.6 pp | 3,091 |
| **1 is not 0:** block any when safe (life ≥14) | 24.0% | 23.2% | 23.7% | 24.3% | −0.3 pp | 29,183 |
| **1 is not 0:** chump-only when lethal/low | 82.4% | 83.0% | 82.0% | 81.0% | +1.5 pp | 586 |
| **1 is not 0:** chump-only when safe (≥14) | 24.1% | 24.0% | 24.9% | 26.2% | −2.1 pp | 4,998 |
| **Beatdown:** attack when clearly ahead | 70.1% | 69.9% | 69.3% | 70.1% | −0.0 pp | 8,887 |
| **Beatdown:** attack when behind on board & life | 34.8% | 33.5% | 32.3% | 31.1% | **+3.7 pp** | 7,633 |
| **Beatdown:** 1-for-1 trade when low (≤10) | 66.2% | 67.5% | 65.1% | 64.5% | +1.8 pp | 1,114 |
| **Beatdown:** 1-for-1 trade when healthy (≥15) | 25.5% | 25.2% | 24.4% | 25.5% | +0.0 pp | 5,680 |
| **Combat (approx):** all-out attack (3+ vs 2+) | 19.4% | 17.3% | 16.9% | 15.3% | **+4.1 pp** | 11,705 |
| **Combat (approx):** take clean eat block | 36.0% | 35.6% | 37.3% | 37.8% | −1.8 pp | 7,969 |
| **Crack-back (approx):** attack vs lethal swing | 38.5% | 36.4% | 36.5% | 33.1% | **+5.4 pp** | 3,050 |
| **Crack-back (approx):** all-out vs lethal swing | 12.1% | 10.9% | 11.4% | 10.6% | +1.5 pp | 3,050 |

### C. What the Direct Top-Human Numbers Reveal

1. **`hum-283` badly distorted real top-human play on spare-land bluffing.** `hum-283` scored **0.0%** on holding spare lands, whereas real Top 17Lands players hold them **55.9%** (FDN) and **57.9%** (MH3) of the time — **+2.8 / +5.9 pp more** than Bottom players! Remarkable validation: `c1` independently converged to **55.7%** on FDN purely from self-play.
2. **Flash timing is the single biggest verified gap between `c1` and top humans.** Real Top 17Lands players cast flash creatures on the opponent's turn **93.3%** (FDN) / **89.4%** (MH3) of the time (+4.4 / +4.2 pp over Bottom). By contrast, `c1` raw slams flash creatures in its own Main 1 **78.1%** of the time (pure-menu probe).
3. **Instant timing favors waiting in FDN too.** Top players cast **51.8%** of instants on the opponent's turn (+2.9 pp over Bottom; MH3 **43.3%**), vs. `a9` searched **31%** in [exp 343](../experiments/2026-12-25_343_instant-timing.md).
4. **Top players mulligan *less* than Bottom players at every land count** (9.6% vs. 13.3% overall FDN; 9.9% vs. 12.6% MH3), likely reflecting stronger drafting/curve awareness and knowing when sketchy hands are keepable. Deployed `c1`'s side-car redraws more often (**19% FDN / 22% MH3**) partly because Arena Bo1 includes a hand smoother while our engine does not.
5. **Top players double-spell more in MH3** (31.2% vs. 27.8%, **+3.4 pp**; Mythic FDN **48.6%**).
6. **Top players are *more* willing to attack in tight/behind/all-out spots** (+5.6 pp attacking while behind FDN, +2.5/+4.1 pp all-out crowded boards, +8.3/+5.4 pp attacking when opp shows lethal swing — though some "lethal" crack-back counts reflect tapped defenders unseen by turn summaries).
7. **Top players show sharper "1 is not 0" restraint** — chump-blocking **1.7–2.1 pp less** when safe (≥14 life) and blocking **1.6–2.2 pp more** when lethal/low (≤5 life).

---

## 4. Earlier Repo Evidence Summary

| Exp | Key finding related to fundamentals |
|---|---|
| [124](../experiments/2026-12-13_124_cast-after-combat.md) | Blanket forcing skipped second-main creatures scored −0.075 pp (−0.268 to +0.118) over 8,000 deals (sometimes holding e.g. Bigfin Bouncer is right). |
| [130](../experiments/2026-12-13_130_basilisk-behavior.md) | External Basilisk 3 benchmark redrew 72.3% of 0-land hands vs `a5`'s 0.0031%, highlighting raw mulligan collapse early. |
| [200](../experiments/2026-12-16_200_mulligan-improvement.md) & [313](../experiments/2026-12-24_313_mh3-opening-rules.md) | Self-taught side-car opening rules (`set-model` keep/redraw + `afterstate-value` bottoming) fixed deployed mulligans without outside knowledge: +0.8 pp searched on FDN (`200`), +1.49 pp raw on MH3 (`313`), and +1.7 pp raw for `c1` on both sets (`345`). |
| [294](../experiments/2026-12-22_294_human-vs-a8.md) | Human-pretrained model (`283`) agreed far more with human blocks (+45.8 pp FDN, +60.4 pp MH3) yet lost −2.48 pp overall FDN (−7.09 pp on blocks) against `a8`. |
| [323](../experiments/2026-12-24_323_where-games-are-lost.md) | Rare large combat mistakes (about 2/3 of measured combat loss sat in 5 of 47 games) mostly happened after turn 12; network prior penalty hid them. |
| [324](../experiments/2026-12-24_324_whole-combat.md) | Whole-combat search with multiplied `log p` priors, beam-only candidates, shared 10k eval cap, and raw-network rollouts scored 49.48% ± 0.75% (stopped at 1,000 pairs/set). |
| [328](../experiments/2026-12-24_328_harness-review.md) | `keep_hand` automatic land tapping adds +0.25 pp FDN / +0.36 pp MH3 raw; also found `--explore-mull` logs the network's own odds for randomly drawn mulligans (importance-weighting bug). |
| [341](../experiments/2026-12-25_341_what-334-learned.md) | Late-game spare-land holding emerged between 1.5M and 2.75M games and is worth +0.48 ± 0.32 pp raw; linear probe for "opponent holds an instant" moved only +0.0085 AUC on FDN. |
| [343](../experiments/2026-12-25_343_instant-timing.md) | Running on Kaggle: measures whether casting own-turn instants costs `a10`/`K2` games (hold vs. cast now). |
| [345](../experiments/2026-12-25_345_c1-crown-match.md) | `c1` beat `a10` (0.5160) and `K2` (0.5450), avg 0.5305; its fitted opening rules add +1.72 pp FDN and +1.71 pp MH3 raw. |
| [346](../experiments/2026-12-25_346_all-out-attacks.md) | All-out attacking on crowded boards fell from 97% (beginner self-play) to 36% (`K2`) to 26% (`c1`, 15–16% when non-lethal). |

---

## 5. Open Questions & Experiment Map

**What `c1` clearly has:** "1 is not 0" life-resource convexity, curving out and early land drops, clean combat math, emergent late-game spare-land bluffing, threat priority for flyers/menace, and gross beatdown-vs-defender role shifts.

**Persistent gaps:** Main-Phase-2 sequencing, flash creature timing, end-step instant timing, flat open-mana respect on blocks, raw-policy crack-back regression relative to `a5`/`a7`, possible over-preference for single biggest creature over double-spelling (needs larger `N`), and zero native mulligans in the main policy head.

| Topic | Existing exp(s) | New idea exp(s) |
|---|---|---|
| Whole-combat search (prior scaling, crowded trigger, proportional budget, local growth) | [324](../experiments/2026-12-24_324_whole-combat.md) | [362](../experiments/2026-12-27_362_whole-combat-prior-and-budget.md) |
| Structured combat-math candidate injection | [284](../experiments/2026-12-21_284_value-guided-combat-plans.md) | — |
| 2-ply tactical reply search (combat tricks, double-blocks, open mana) | — | [354](../experiments/2026-12-27_354_two-ply-combat-and-forks.md) |
| Training on high-leverage forks & lower-noise move grading | [342](../experiments/2026-12-25_342_decisions-that-matter.md), [350](../experiments/2026-12-26_350_score-every-move.md) | — |
| Paired single-fact reversal training (open mana, crack-back, life) | — | [364](../experiments/2026-12-27_364_paired-fact-reversals.md) |
| Targeted deviation rivals to break self-play echo chambers | [348](../experiments/2026-12-25_348_hunter-start.md) | [356](../experiments/2026-12-27_356_targeted-deviation-rivals.md) |
| Collapsed-habit diagnostics & forced exploration (flash, Main 2, crack-back) | [343](../experiments/2026-12-25_343_instant-timing.md) | [363](../experiments/2026-12-27_363_collapsed-habit-exploration.md) |
| Native end-to-end mulligan & bottoming inside the main network | [200](../experiments/2026-12-16_200_mulligan-improvement.md), [313](../experiments/2026-12-24_313_mh3-opening-rules.md), [328](../experiments/2026-12-24_328_harness-review.md) | [358](../experiments/2026-12-27_358_native-mulligan-policy.md) |
| Arena-style Bo1 opening-hand smoother curriculum | — | [359](../experiments/2026-12-27_359_bo1-hand-smoother-training.md) |
| Coordinated 2-step combat-trick plans (fix Main-1 face-up tricks) | [343](../experiments/2026-12-25_343_instant-timing.md) | [360](../experiments/2026-12-27_360_combat-trick-rollout-plans.md) |
| Training-only belief head for castable hidden instants/tricks | [174](../experiments/2026-12-14_174_belief-head.md), [341](../experiments/2026-12-25_341_what-334-learned.md) | [361](../experiments/2026-12-27_361_hidden-instant-belief-head.md) |
| Keep scaling joint self-play + weight averaging | [339](../experiments/2026-12-25_339_mac-long-run.md), [341](../experiments/2026-12-25_341_what-334-learned.md) | — |

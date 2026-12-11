---
id: 2026-12-04_026_managym-spellbench-engine
date: 2026-12-04
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "managym-pilot/spellbench/ (untracked, new) driving manabot @ 9b7f9d3 (managym 0.3.1); Spellbench @ 51fb9825"
seed: "harness 1, 7, 11; arena 26"
budget_wall_h: 0.40
budget_cpu_h: 0.45
games: 2016
records: 0
artifacts: managym-pilot/spellbench/; runs/managym-spellbench/arena-026; runs/managym-spellbench/arena-026-xmage; runs/managym-spellbench/arena-smoke-1
---

# managym as a Spellbench v2 engine

Infra experiment, built under Opus's `track-a-search-free` `exclusive-9w` CPU lock at `nice -n 19`. The user
confirmed (2026-12-04) that a CPU lock does not block infrastructure work.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** managym (manabot @ 9b7f9d3) can be wrapped as a Spellbench v2 environment-role engine. The wrapper
  adds an `x_managym_v1` native-observation extension, so that manabot policies and our `.dzgw` checkpoints (through
  Gorge's neutral adapter) can play on one engine.
- **Expected:** Spellbench's engine conformance runner passes on DraftZero FDN decks. Builtin bots and our checkpoint
  complete games with zero halts. No strength claim.
- **Single variable:** none. This is new infrastructure.

## 2. Setup & Reproducibility
- **Code:** `managym-pilot/spellbench/`:
  - `managym_engine.py`: the engine, about 1,000 lines. It runs in manabot's venv.
  - `harness.py`: random in-process games, with every decision held to `LiveValidator`.
  - `run_conformance.py`: runs `spellbench.conformance.check_engine`.
  - `arena_smoke.py`: bot matches through Spellbench's own arena `runner.play_one`, with an `--engine xmage`
    control.
  - `probe_actions.py`: catalogue of native action spaces.
- **Design.** The adapter is a translation layer over managym's `Env`. It keeps the starting seat as managym player 0.
  - Projection: it projects `observation_for_player(viewer)` into the spec 6 observation. It uses its own per-viewer
    object-id tracker (spec 5.3: HMAC ids, a fresh id on every zone change, never reused).
  - Priority and single choices map one to one from native actions. Kinds offered: `pass`, `play_land`, `cast_spell`,
    `activate_mana_ability`, `activate_ability`, `choose_target`, `finish_target_selection`, `select_object`,
    `finish_selection`, `choose_number` (X) and `choose_option`.
  - Combat: attack and block declarations are buffered as one spec group with one substep per creature. Every offered
    option is checked completable through `env.preview` (spec 7.1, no dead ends). The group is committed atomically
    with `env.submit(DeclareAttackersChoice | DeclareBlockersChoice)`.
  - Arrangements: scry, surveil, order-library and pile splits are posed as the fixed 2n−1 arrangement group
    (`arrange_card` then `order_pick`) and committed with the matching managym `*Choice`.
  - Extension: `x_managym_v1` carries managym's own `observation.toJSON()` and `native_actions` when the host enables
    it. That lets a manabot policy play from its native features.
- **Exact commands** (from `manabot/` unless stated):
  ```bash
  nice -n 19 uv run python ../managym-pilot/spellbench/harness.py --games 300 --decks 64 --seed 1 --hidden --ext
  nice -n 19 uv run python ../managym-pilot/spellbench/harness.py --games 300 --decks 128 --seed 7
  nice -n 19 uv run python ../managym-pilot/spellbench/harness.py --games 1000 --decks 256 --seed 11
  nice -n 19 uv run python ../managym-pilot/spellbench/run_conformance.py --decks 8
  # from the workspace root
  nice -n 19 draft-zero/.venv/bin/python managym-pilot/spellbench/arena_smoke.py --out runs/managym-spellbench/arena-026 \
      --pairs 16 --seed 26 --checkpoint runs/gym/baseline-3h/gens/g011/model.dzgw
  nice -n 19 draft-zero/.venv/bin/python managym-pilot/spellbench/arena_smoke.py --out runs/managym-spellbench/arena-026-xmage \
      --engine xmage --pairs 8 --seed 26 --checkpoint runs/gym/baseline-3h/gens/g011/model.dzgw --matchups ckpt:uniform heuristic:uniform
  ```
- **Hidden-information check:**
  - Spec observation: **PASS** by construction and by the live validator. The opponent's hand and library are never
    projected. Hidden cards appear only as look-ids under `known` when managym shows them, for example searches and
    reveals. With `opponent_decklist: hidden`, managym gets `decklists="closed"`.
  - `x_managym_v1` extension: **NOT AUDITED.** It forwards manabot's per-player observation verbatim. It must be audited
    before a manabot policy is entered in any shared panel.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | ~0.40 | Final validation runs only. Earlier debug iterations were a few minutes each. Machine shared with Opus's run. |
| CPU time (h) | ~0.45 | Harness about 0.3. Arena on managym 0.054. XMage control 0.266. |
| Games | 2,016 | Harness: 300 + 300 + 1,000 + 300 (the last a pre-fix run). Arena: 128 on managym, 32 on XMage, 8 smoke. |
| Decisions | ~243k harness steps, 10,191 arena decisions (managym), 18,851 (XMage) | |
| Throughput | 137–500 validated steps/s | One process with Python validation at nice 19 under load. Not an engine benchmark. |
| Halts / violations | 0 / 0 | In every run after the fixes in §5. |

Decisions per arena game: managym about 80, XMage about 590 (`skip_trivial` and auto mana payment on managym).

## 4. Game-Play Evaluation Results *(smoke only, no strength claim)*

**Conformance:** all 21 `check_engine` checks pass on 8 admitted DraftZero FDN decks.

**Random-play validation:** 1,600 post-fix games with zero halts and zero validator violations:
- 300 games with hidden lists and the extension, seed 1.
- 300 games with visible lists, seed 7.
- 1,000 games with visible lists, seed 11 (505 / 494 / 1 draw).

Arena, sampled policy throughout, with closed lists and no mulligans. Score is the left bot's, paired over seat-swapped
off-mirror pairs drawn from the first 64 admitted DraftZero decks:

| Left | Right | Engine | Seed | Pairs | Paired score ± 95% CI | `[loss, split, sweep]` |
|---|---|---|---|---:|---|---|
| heuristic | uniform | managym | 26 | 16 | 0.562 ± 0.176 | [3, 8, 5] |
| heuristic | first | managym | 26 | 16 | 1.000 ± 0.000 | [0, 0, 16] |
| g011 (neutral adapter) | heuristic | managym | 26 | 16 | 0.281 ± 0.178 | [9, 5, 2] |
| g011 (neutral adapter) | uniform | managym | 26 | 16 | 0.344 ± 0.194 | [8, 5, 3] |
| g011 (neutral adapter) | uniform | XMage control | 26 | 8 | 0.375 ± 0.245 | [3, 4, 1] |
| heuristic | uniform | XMage control | 26 | 8 | 0.562 ± 0.222 | [1, 5, 2] |

All 160 arena games were natural, with zero invalid games and zero validator violations. The checkpoint scored 2,057
decisions on managym, with 12 translation fallbacks (0.6%). The deck pairs are not paired across engines, because the
matchup order differs.

## 5. Diagnostics & Findings
- **Bugs found and fixed while validating:**
  - Combat substeps that managym skips as forced broke V3. Fix: buffer the whole group and commit it atomically.
  - Permanents addressed by card entity. Fix: alias the record.
  - Must-attack creatures (Flamewake Phoenix) were wrongly treated as declining in the completion check.
  - A stack spell was aliased into the hand and graveyard zones (`KeyError 'stack'`).
  - Characteristic-defining `*/*` creatures (Tarmogoyf, Enigma Drake) had no power or toughness off the battlefield.
    They now read 0, an approximation.
  - Pile splits were unsupported. They are now an arrangement into `pile_0` and `pile_1`.
  - Two conformance error codes: an unknown request type gets `malformed_request`, and so does a missing `protocol`.
  - The harness now seeds `game_secret` from `--seed`, so games are reproducible.
- **Not reproduced:** a stack entry with an empty `card_name` appeared twice in one pre-determinism run (seed 7). It
  did not recur in 1,300 later games. The adapter now halts with the full native object if it does, so the next
  occurrence is diagnosable.
- **Known approximations** (documented and not fixed):
  - managym's `skip_trivial` stays on, so forced single-option decisions are not posed.
  - Mana is auto-paid (`engine_autopay`), but manabot trains with manual payment.
  - Mulligans are `none` only.
  - Modal, PayOrNot and pile choices fall back to generic `choose_option`. Every `choose_target` uses slot 0.
  - Surveil keeps the original top order.
  - `lands_played_this_turn` is approximated from turn history.
  - Extension `native_actions` is null during combat and arrangement substeps.
- **The g011 result is the adapter's, not the bridge's.** g011, playing through Gorge's neutral adapter, scores below
  0.5 against **uniform random** on both managym (0.344 ± 0.194) and XMage (0.375 ± 0.245). The heuristic smoke bot
  scores the same 0.56 against uniform on both engines. So the managym engine does not distort play relative to XMage.
  It also suggests the neutral-adapter path is a weak deployment of our checkpoints. A sampled AZ policy that trails
  uniform random is implausible for the network itself. No native g011-vs-random number exists to confirm this:
  `exploit/eval.py` has no random opponent. pilot-017's XMage scores (exp 018) against the DraftZero GNN may
  therefore measure that adapter as much as the checkpoint.

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. The engine works:
  - 21/21 conformance checks pass.
  - 1,600 random validated games and 160 arena games ran with zero halts or violations.
  - Our checkpoint and the builtin bots play on it through Spellbench's own runner.
  It is ready as a common board for a manabot bot and our checkpoints, subject to the extension audit.
- **Next:**
  1. Measure the neutral-adapter handicap, for example g011 through the adapter versus g011 native against the same
     opponent on gorge. It probably explains the weak 018 panel.
  2. Audit `x_managym_v1` for hidden information, then write a manabot Spellbench bot that reads it.
  3. Spot-check managym FDN rules against gorge on the same seeds.
  4. Turn off `skip_trivial` and switch to manual mana, if a manabot bot needs its training-time decision stream.

# Meta review: experiments 001–037 (2026-12-03 to 2026-12-05)

Author: Claude, 2026-12-05. Sources: `INDEX.tsv`, the reports, and 027's run artifacts. Not an experiment, so it has
no INDEX row.

## 1. The ledger

| | Count |
|---|---:|
| Rows in INDEX | 37 |
| keep | 2 (002 baseline; 030 land-drop bug fix) |
| discard | 10 |
| inconclusive | 2 |
| diagnostic | 16 |
| aborted / crash | 2 / 1 |
| planned, never run | 3 (010, 022, 023) |
| "running" but finished | 1 (027) |
| Logged compute | about 37 wall-h and at least 130 CPU-h (some rows give no CPU figure) |

- **No trained network has beaten the incumbent g011, from 002 on day 1, in its deployment mode (100-sim search).**
  Every lane tried:
  - gym arms 1–3;
  - sp1, sp2, sp2b, 017/019/027 in the exploit lane;
  - checkpoint soups;
  - the manabot lane, on its own engine.
- **Both `keep`s, and the largest effect sizes, came from finding bugs, not from tuning:**
  - 030: the Spellbench agent asked gym nets to score land drops they never trained on. Fixing it moved g011 vs
    uniform from 0.43 to 0.90.
  - 009: a belief table was rebuilt every game. Removing it cut CPU per game by 2.3–3.6x, with identical games.
  - 035: rows per update ≈ 6.2k + 64 × transitions, so the "equal data" arms were not equal.

## 2. 027 finished but was never reported

Opus's `track-a-search-free` lock (027, last updated 2026-12-04 16:20) is still `ACTIVE`. Both 027 arms stopped at
18:40 that evening on their plateau rule, and both search evals completed. I computed the results below from
`exploit/runs/nc-g2s2`, `nc-g2s3` and `nc-017-search`, using 027's own pre-registered rule.

- **A, raw replication.** Window i0100–i0150, mean of `sample-vs-bot` and `sample-vs-g011p`, against 017's controls
  (0.541 / 0.542):
  - g2s2: about 0.581 (+0.039).
  - g2s3: about 0.577 (+0.035).
  - Both are above the 0.014 threshold, so **replicated**: three seeds of +0.035–0.039.
- **B, carry-over to search.** 1,000 pairs, seed 20000, the same deals for both arms:
  - g2 vs g011s: 0.3665. c1 vs g011s: 0.370.
  - D = **−0.0035 ± 0.018** (paired by deal).
  - By the rule this is `inconclusive`, since the upper bound of +0.015 is above +0.01. The +0.02 prediction is
    refuted. The raw gain does not show up under search.
- **Per 027's decision table, the next step is `sp3`, with search evals in its rule.**
- This is the second observed case of a raw-policy gain that failed to carry over to search:
  - sp1's raw policy beats g011's raw policy (0.58) but loses under search (0.34). Different checkpoints and
    opponents, so this is the weaker case.
  - 027 is the clean transfer test.
  - *Corrected 2026-12-05 per Astra's assessment (PROJECT_ASSESSMENT_2026-12-05.md):* the earlier text counted 021
    (soups) as a third failure. 021 missed its raw threshold and never ran its conditional search test, so it is
    not evidence either way.

## 3. Lessons

### 3.1 Knob-turning at this scale saturates
- Fourteen single-knob or few-knob changes moved nothing measurable:
  - schedule, seed, payment mode, epochs and streams (manabot);
  - width, soups, EMA and damping (exploit);
  - value blend, windows and PCR (gym).
  - Only big-batch PPO (017/027) moved the raw policy.
- Every system plateaus in its first 30–60 min:
  - manabot at about u40 (0.20 vs heuristic);
  - sp1 at about i0260;
  - the 017 arms at about i0100.
- So the 1.5 h budget measures the **early-plateau regime**. A knob that only matters past the plateau (capacity,
  data diversity, opponent pool) cannot show up in it.

### 3.2 The proxy is not the target
- Raw-policy gains do not transfer to 100-sim search (§2).
- Sampled and greedy diverge:
  - g011 greedy +0.09;
  - manabot t256 greedy 0.000;
  - manabot i120 greedy +0.015.
- Cross-engine scores carried an adapter bug for 2 days (018, 026 and 028 all understate our nets).
- Cross-engine casts are still always the tactical fallback's choice, so Spellbench / XMage / DraftZero numbers
  measure the net's land and priority play, not its casting.

### 3.3 Eval resolution decided which effects were visible
- At 100 pairs the CI is ±0.05 (managym vs heuristic). The real effects here are 0.01–0.04, so single 100-pair
  checkpoints could not resolve any manabot knob.
- The exploit lane averaged several checkpoints over a window with 300 pairs each (CI about ±0.01). That is the only
  design that detected a positive effect (017).
- Paired head-to-head against the parent was always tighter than two separate scores against an anchor (manabot
  ±0.045–0.06 h2h vs ±0.05 per anchor score, and the anchor scores' difference has a CI of about √2 × ±0.05).
- Seed variance is small: 032 gave ±0.015, and 019/027 gave σ_seed about 0.007–0.014. That is below the eval noise.
  For screening, eval pairs are worth more than extra seeds.

### 3.4 Predictions were systematically optimistic

| Exp | Predicted | Observed |
|---|---|---|
| 029 | ≥ 0.55 vs heuristic | 0.20 |
| 035 | ≥ 0.27 vs heuristic, ≥ 0.58 h2h | 0.11, 0.34 (wrong sign) |
| 027 B | D = +0.02 | −0.004 |
| 018 | sp1 leads the field by about 5 pts | DraftZero 4–0 against sp1 (adapter bug) |
| 021 | soups beat their endpoint | −0.018 / 0.000 |
| 028 | neutral adapter handicapped | refuted in direction |
| 017 | N about +0.01 | +0.035 (the one under-prediction) |

Only one in seven came out better than predicted. Our priors for "this knob will help" are poor, and should be
discounted when choosing what to run.

### 3.5 Process failures cost more than the science
- **Stale lock:** 027 finished 2026-12-04 18:40, but its lock and INDEX row still say `ACTIVE` / `running` 14 h
  later. It blocked the DraftZero `--dirac-lands` re-run and `sp3`.
- **Orphaned plans:** 010, 022 and 023 were pre-registered and never run.
- **Confounded arms:** 009 changed 4 things at once, and 011 noted "NOT an Ataraxos test". Both runs were spent
  without answering their question.
- **Design arithmetic caught after the fact:**
  - 035's data mismatch;
  - `--until learner_transitions` silently ignored;
  - 032's amendment mid-run because two arms halved throughput.

## 4. Cheap changes (hours, no new compute)

1. **Finish hooks.** Every launcher writes the end state into the report stub and the INDEX row: final status.json,
   eval scores and the stop reason. 027 would not have been lost.
2. **Lock heartbeat/TTL.** A lock whose `updated_utc` is more than 2 h old, with no process alive in its
   `scope_paths`, may be reclaimed after a note in LOCKS.tsv. This needs the user's OK, since it changes the
   protocol in AGENTS.md.
3. **Default eval = paired h2h vs parent + window average.**
   - Score the mean over the last 3–5 checkpoints, at 300 pairs each, plus a head-to-head against the parent or
     control on common deals.
   - Drop single 100-pair anchor scores as a primary metric.
4. **Screen in the deployment mode.**
   - If the deliverable is a search net, every rule includes a search check.
   - If it is raw play, say so. Pick one per lane up front.
5. **Pre-launch arithmetic smoke.** Run 2 updates per arm, print the matched quantity (rows, records, lr/tau), and
   only then launch.
6. **Calibration column.** Add `predicted` and `observed` fields to INDEX. Track the hit rate, and discount
   proposals from lanes whose hit rate is poor.
7. **One seed for screening.** Replicate only winners: σ_seed is below the eval CI. Spend the saved CPU on eval
   pairs.
8. **Fix the remaining adapter gap.** Let the net choose casts in the Spellbench agent, as `--dirac-lands` did for
   lands. Then re-run 018's DraftZero comparison. Every external number we have is still partly the fallback's.
9. **One shared ladder.** 034 showed one engine can seat everything. Rate every new checkpoint automatically
   against fixed anchors:
   - uniform;
   - tact;
   - mheur, the strongest cheap anchor;
   - g011 greedy;
   - g011s.

   Use a Bradley–Terry fit, so lanes stop reporting against different opponents.

## 5. Radical changes (days, or a budget exception)

1. **Imitate the best bot, then RL.**
   - mheur (managym's native heuristic) beats everything we have seated against it: tact 0.695 and g011-greedy
     0.64 (034). manabot's nets reach only 0.20 against it in eval_fdn (manabot's `HeuristicPlayer` wraps the same native selector).
   - Behaviour-clone it into the w64l2 or dirac net as a warm start, then self-play from there. AlphaStar started
     this way, from supervised learning on human replays.
   - Check mheur's inputs for hidden information first. If it peeks, use it only as a training-time teacher with a
     redacted-input student.
2. **Run one long run instead of ten short ones.**
   - Pick the best recipe: 017's big-batch PPO, or manabot at 128 streams.
   - Run it 8–12 h overnight, with checkpoints rated on the ladder.
   - This tests whether the plateau is budget truncation or a ceiling, which 1.5 h runs cannot answer. It needs the
     user's budget exception.
3. **Exploiter diagnostic for capacity.**
   - Train w64l2 directly against mheur (fixed opponent, not self-play).
   - If it cannot pass 0.5 in an hour, the bottleneck is representation or capacity, not self-play dynamics. Then
     stop tuning and change the model (entity attention width or depth, card embeddings).
4. **Decide the product: search or no search.**
   - Raw-policy gains vanish under search (§2), and search costs 10–35x CPU per game.
   - Either commit to search-free and optimise raw play against the ladder, or commit to search and train the policy
     for search: Gumbel targets, or a policy-improvement loss on search visit counts.
   - Running both on shared knobs wastes the screens.
5. **Collapse to one training engine.**
   - Three engines and two adapters produced the costliest bug (030) and every cross-lane caveat.
   - managym already has FDN, a native heuristic, a native-seat bridge and MLX speed. dirac has the fast search.
   - Port one lane onto the other's engine, and keep XMage/Spellbench only as a final external check.
6. **League training.** Self-play plateaus could be self-play converging on its own style. Add a pool:
   - past checkpoints;
   - mheur;
   - tact;
   - g011.

   Sample opponents by win rate (PFSP); 010's queue already lists sp4-pfsp-pool.
7. **Rent a GPU for a day (paid; user's call).** Replicate manabot's own w64 trophy run, which claims 60% vs its
   heuristic at u100 with 48k transitions per update, at its real scale. That settles whether our 0.20 plateau is
   the M4's scale or an over-claim, before more manabot screens.
8. **An automated eval daemon.**
   - A background service watches `runs/` and `~/.etude/track/` for new checkpoints, rates them on the ladder within
     the CPU lock rules, and writes the results into INDEX.
   - Experiments shrink to config diffs, and reporting stops depending on an agent remembering.

## 6. If only three things happen
1. Write up 027 and release its lock. The data is in; the conclusion is "raw gain replicated, not under search".
2. Build the shared ladder with mheur as the anchor, and screen every result paired and window-averaged.
3. Try imitation-of-mheur warm start, then one long run, as the first test of a large effect instead of another
   knob.

## 7. Decisions since this review
- **2026-12-05, user:** `gym/` on dirac is the only training lane (§5.5, collapse to one engine).
  - managym/manabot is a frozen benchmark: `mheur`, `eval_fdn`, `tools/evald`.
  - `exploit/` is paused.
  - Rung order: [ARCHITECTURE_PLAN_2026-12-05.md](ARCHITECTURE_PLAN_2026-12-05.md).
- **The first long run (§5.2)** is 042: g011's recipe continued from g011, up to 6 h, with a plateau stop at 3 h.
- **Results of the long run and the follow-ups (2026-12-05):**
  - **042 `discard`.** 13 more generations of g011's recipe: g023 vs g011 0.5065 ± 0.0141. The recipe plateaued at
    g011.
  - **041 `discard`.** The managym net hit a ceiling too (0.230 vs 0.225 for the control).
  - **039 `keep`.** The land-drop adapter bug had hidden g011's strength: g011 greedy vs DraftZero GNN 0.538, against
    0.000 with the bug.
  - Both training lineages now point at model capacity or targets, not budget. Next rungs: R1 (belief sampler), then
    R4 (trunk capacity).


# DraftZero GNN end-of-run evaluator

Run this external Foundations evaluation on a finished, frozen `.dzgw` checkpoint from either training lane. The opponent is Daniel Brooks's public FDN GNN at Hugging Face revision `a8351e8b43572fe262a2ae93c5dac745ea3a2e7b`, with Spellbench's port of DraftZero's one-world PIMC search. The local board uses XMage.

## Evaluate a checkpoint

Pre-register the evaluation in [the experiment registry](../../experiments/INDEX.tsv) and check [the CPU locks](../../experiments/LOCKS.tsv). Once the CPU is available, run from the workspace root:

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run \
  /absolute/path/to/model.dzgw \
  --experiment YOUR_REGISTERED_ID \
  --out runs/draftzero-gnn/YOUR_REGISTERED_ID \
  --mode greedy --pairs 12 --seed 46004
```

Use `--mode sample` for temperature-1 checkpoint sampling. The default GNN search budget is 100 simulations per decision. `--smoke` runs one pair at two simulations to exercise the infrastructure. Keep the checkpoint mode, GNN simulation budget, pair count and seed fixed when comparing checkpoints across runs. The evaluator plays one game at a time.

The output contains the configuration and identities, the live-validated game ledger, both seats' inference receipts, and `summary.json` with the complete-pair score, pair-bootstrap 95% interval, loss-to-win pentanomial, and CPU and wall time. The command exits unsuccessfully on an invalid game or a missing inference receipt. A one-pair smoke has no confidence interval and is for setup verification.

Use [round_robin.py](round_robin.py) to compare multiple frozen checkpoints on the same local panel. Pass a separate `--checkpoint LABEL=FILE` for each checkpoint. All local entrants use sampled policy, and the roster includes DraftZero. The default pilot uses two pairs per matchup and eight GNN simulations. The runner records partial results after each matchup pair and uses conservative pair-level 95% bounds.

## What the result measures

- The deck schedule uses the confirm split of 17lands Foundations decks. The checkpoint plays both seats of each off-mirror pair. Consecutive pairs reverse the decks at the starting seats. The seed fixes the schedule and the independent shuffles for each game.
- Each agent receives its seat's observation and its own list. DraftZero searches a sampled world using a fixed prior of 256 public training-split decks. If the observed cards rule out that prior, the bridge falls back to the same public set-wide name domain used in every pairing. XMage mulligans are disabled for this panel.
- The checkpoint plays through Gorge's neutral observation adapter with a local policy-only candidate scorer. Tactical fallbacks handle decision forms outside the scorer, including payment plans and unscored multi-picks. This is a comparison of the deployed checkpoint policy and DraftZero with search. The native Dirac search player needs its own adapter to enter this panel.
- **Land drops (exp 2026-12-05_030).**
  - Under auto-pay the tactical fallback makes every cast decision unless `--policy-casts` is set (below).
  - Without `--dirac-lands`, the policy is also asked to score the fallback's land drops against pass. Gym nets were
    never trained on that choice: dirac plays the bot's land unasked, because `LandSearch` is off in every recipe.
    They mostly pass, which cripples the checkpoint. g011 scores 0.43 vs Spellbench uniform on managym without the
    flag and 0.90 with it.
  - `--dirac-lands` (agent flag `-dirac-lands`) plays the land as dirac does. Results with and without it are not
    comparable. Every panel run before 2026-12-05, including exp 018, ran without it. The bot's Spellbench name and
    version do not change with the flag; the `challenger_dirac_lands` field in the results records it.
  - **Default ON since exp 2026-12-05_039.**
    - g011 greedy vs the DraftZero GNN at 8 sims, 53 paired deals: 0.538 ± 0.074 with the flag, 0.000 without.
    - Pass `--no-dirac-lands` only to reproduce pre-039 panels.
- **Casts (exp 2026-12-05_038).** `--policy-casts` (agent flag `-policy-casts`) lets the policy choose casts. Each
  payable cast offered as a payment action becomes a candidate, scored as its plain cast option appended after the
  decision's options, as dirac's PriorTopK prior (azmcts `priorsWith` payCasts form) scores it. The answer is the
  action with its first plan, as the AutoPay fallback pays. `{X}` announcements and multi-picks stay with the
  fallback. The audit log counts `cast_offers` and `policy_casts`; `challenger_policy_casts` records the flag.
  Results with and without it are not comparable.
- **`-tactical-only`** answers every decision with the tactical fallback (the `tact` control and ladder anchor).
- Both seats use the same generous limits. Actual compute differs. The results are specific to this panel, and the resulting score is independent of the protected Dirac gates and published Spellbench Elo.

## Local runtime

`runs/draftzero-gnn/setup/` holds the prepared runtime on this Mac. [setup.sh](setup.sh) uses the existing DraftZero virtual environment, the public Hugging Face release, a pinned Spellbench checkout and public XMage CI build, and Temurin 23. GitHub Actions artifact downloads require an authenticated GitHub CLI session. Keep the prepared runtime so other agents can use the same engine after the CI artifact expires.

The local runtime uses the release's safetensors loader on CPU and the Spellbench graph/search bridge. Each Java process owns an embedded H2 database. Use the same local runtime for every checkpoint in a comparison. The public Spellbench board uses its own build and Docker runtime.

- [Hugging Face release](https://huggingface.co/danbrooks/draftzero-fdn-gnn)
- [Spellbench's Foundations GNN panel](https://jackmaiorino.github.io/spellbench/b/fdn-draftzero-v1/index.html)

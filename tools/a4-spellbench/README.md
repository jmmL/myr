# a4 on Spellbench

The agent plays Foundations (FDN) from Spellbench v2's normal observations
and candidate IDs. It loads the frozen a4 Go export. It accepts a game with a
host-assigned starting seat and uses the acting seat's own deck list.

## Build and run

From the project root:

```sh
mkdir -p runs/a4-spellbench
go -C gorge-organic build -o "$PWD/runs/a4-spellbench/agent" ./organic/cmd/a4-spellbench

root="$PWD"
weights="$root/organic/runs/074-a4/A/final.orgw"
decks="$root/draft-zero/data/gorge"
deck="$decks/decks/FDN_top_02581_UR.json"
agent="$root/runs/a4-spellbench/agent"
```

Raw sampled policy:

```sh
"$agent" -weights "$weights" -deck "$deck" -cards "$root/gorge-organic/.cards"
```

Policy with play-out search:

```sh
"$agent" -weights "$weights" -deck "$deck" -cards "$root/gorge-organic/.cards" \
  -playouts 144 -belief-pool "$decks/pool.tsv" -belief-decks 28366
```

Use those command arguments in the Spellbench subprocess bot entry. Registered
names are `a4-raw` and `a4-playout`. Read the exact version from `hello_ok`.
The `-deck` file initializes the model's Foundations environment. The model
plays the actual deck supplied in each `game_start`. Add `-audit /absolute/path.jsonl`
to keep per-game counts for forced moves, raw picks, searches, attempted
play-outs and the reasons for using the raw policy.

## Search coverage

The play-out agent uses the existing a4 search at reconstructible empty-stack
priority windows during upkeep, draw, either main phase, beginning of combat,
and the end step. It compares
the reconstructed public board and matches every offered candidate to a
distinct legal Dirac action before simulating. Complex or ambiguous positions
use the same raw policy as the raw entry. This includes combat declarations,
stack responses, and board effects the neutral observation cannot reproduce.
A coverage receipt belongs with any game score. The 144 setting uses the
browser bot's per-candidate budget, with two turns or 40 decisions per
play-out, up to 16 candidates, and temperature 0.02. Benchmark timing on the
machine and clock used for that board.

The adapter ignores opponent deck lists, native engine extensions, and
identity or order in hidden zones. It uses the acting player's list to
construct the unseen portion of their own deck, shuffles it in each
simulation, and samples the opponent's unknown cards from the training pool.
Even on the visible-list reference panel, a4 plays with that same closed
prior. The wire encoder translates semantic choices into the model's input
vocabulary. For decisions split differently by XMage, some features are
approximations.

## Local integration smoke

Use the Spellbench checkout and Python dependencies from [the XMage setup](../draftzero-eval/README.md).
Supply a local XMage runner that writes the engine protocol to stdio. The
older evaluator's `evaluate.py _engine --work DIRECTORY` is one option after setup.

```sh
PYTHONPATH="$root/runs/draftzero-gnn/setup/python-deps:$root/runs/draftzero-gnn/setup/spellbench/python" \
  "$root/draft-zero/.venv/bin/python" "$root/tools/a4-spellbench/smoke.py" \
  --agent "$agent" --engine-command '["/absolute/path/to/run-xmage"]' \
  --out "$root/runs/a4-spellbench/smoke"
```

This runs a single seat-swapped pair under the host's live validator at four
play-outs per candidate. It requires both games to finish naturally and both
seats to produce inference receipts. It records configuration and ledgers
locally. The smoke is a protocol and coverage check.

## Full Foundations reference panel

Experiment [088](../../experiments/2026-12-11_088_a4-fdn-reference-panel.md) uses the published 16 decks, 64 seat-swapped pairs per matchup and three reference opponents. Both a4 configurations use the same sampled policy. The search configuration adds 144 play-outs per candidate at eligible priority decisions.

The local runtime lives in `runs/a4-spellbench/reference/`. `published-config.json` and `published-manifest.json` are the published panel files. `spellbench` is the published host source, `reviewed-engine-src` is the pinned XMage engine wrapper source, `engine` is its local build and `combined-src` is the source used for both reference bots. The local `jdk` is JDK 23.0.1. `model-inputs` contains the hash-pinned Java inputs and `gnn-weights` the pinned DraftZero release files. `python-deps` supplies Spellbench's host dependencies, macOS Torch 2.8.0 and safetensors 0.6.2. `reference_build.sh` compiles the combined build, prepares the separate embedded H2 database and records runtime hashes in `local-runtime.json`.

```sh
bash tools/a4-spellbench/reference_build.sh
nice -n 19 draft-zero/.venv/bin/python tools/a4-spellbench/reference_panel.py probe --workers 1
caffeinate -i draft-zero/.venv/bin/python tools/a4-spellbench/reference_panel.py queue --workers 2
```

The probe and full run use separate ledgers and seeds. Preflight compares the resolved decks, engine identity, observation features and information rules with the published manifest. The queue waits for the repo CPU reservation before starting the full run. Re-running the same command resumes at the games missing from the ledger. The result is a local comparison with native macOS JVMs and DraftZero CPU inference.

The full run writes `panel/games.jsonl` and `panel/summary.json`. While games are running, a snapshot can be created without interrupting play.

```sh
draft-zero/.venv/bin/python tools/a4-spellbench/reference_panel.py summary
```

# How to spend $5 to make the best bot stronger

- **Date:** 2026-12-08, 12:15 UTC. **Asked by the user** for Friday evening (2026-12-11).
- **Author:** Claude.
- **Best bot today:** a3 + play-out search, 144 play-outs per candidate (CROWNED_BOT.md, exp 060).
- **Status:** recommendation only. Nothing is rented or spent; paid cloud needs the user's OK (AGENTS.md §3). Updated 2026-12-08 13:00 UTC: Option P (prerequisites) and bigger design changes added at the user's request. Updated 15:55 UTC with 070, 072 and 073 results.

## Answer
Rent one **RTX 4090 GPU box for about 14 hours** (RunPod community cloud, about $0.34/h, so about $4.80). Use it to
produce the expensive part of the next model, **a4**: about a million of a3's own decisions, each re-checked by
play-out search. Then train a4 on that data (experiments 067 and 068, which are registered but never run because
the Mac had no spare time for them).

Spend $0.25 of the $5 first on a 45-minute speed test. Rent the rest only if the box makes searched decisions at
least 3× as fast as this Mac.

## Why a GPU box and not more CPUs
- **What the bot spends its time on:** each searched decision costs about 1.1 CPU-seconds. About 80% of that is a3's
  network (878 ms) and 20% the game engine (212 ms) (exp 065).
- **This Mac is unusually good at the network part.** It runs it on Apple's matrix hardware. Measured today, same
  network, same machine: **0.18 ms per position with Apple's library, 1.71 ms in plain Go**, which is what a Linux
  server would run today. That is 9.7× slower.
- **So a rented CPU box is poor value.** A 64-core spot server costs about $0.65/h, so $5 buys about 7.5 hours. With
  the network 10× slower, it would make about as many searched decisions per hour as this Mac: **about one extra
  Mac-day at best**, and only after porting a fast matrix library to Linux.
- **A GPU suits the network part.** The Python path already sends the network 128 positions at a time, and that is
  the shape GPUs are fast at. The game engine runs on the box's own CPU cores, many games at once.
  - Estimate (not measured): 25–50 searched decisions a second, against roughly 5–8 on this Mac.
  - 14 hours of that is about **2–5 Mac-days of search work for $5**.

## Why this work (a4), and not something else
- **Training a3 longer, the same way, is done.** 055 flattened after about 130 of its 211 training rounds. More
  compute for the same recipe buys nothing.
- **Search keeps beating a3 played alone,** and teaching a model what its search found is the standard way to turn
  that edge into a better model (AlphaZero does this).
  - The catch, measured in 070's timing: the search changes a3's move on only about 1–12% of decisions (most often
    land plays). The lesson is real but thin, so it needs a lot of searched games. That volume is exactly what the
    Mac can't spare.
- **The same games feed two experiments at no extra cost:**
  - 067: teach the policy the search's choices.
  - 068: teach the value head the search's own estimate, not only who won. That idea helped the g line; removing it
    lost 0.405.
- **What I expect (a guess, to be checked against the result):** a4 + search vs the crowned bot at 1 s per move
  scores 0.53–0.56 over 300 pairs. A comfortable win (0.55 or more) is maybe a one-in-three chance. The last big
  jump (060's 0.545) came from a new idea, not from compute, and $5 is a small amount of compute.

## Free first (this week, on the Mac, no money)
1. **070 (done, aborted by the user at 50 pairs):** giving the crowned bot the rest of its 1 s budget (340 play-outs
   per candidate instead of 144) scored 0.51 ± 0.034. No clear gain; 144 stays.
2. **Prerequisites for the GPU run:** Option P below (about a day of building).
3. **For a bigger leap than one more training round:** see "Bigger leaps in design" below. Its first two cheap
   tests (a bigger judge, 072; the Neural Engine, 073) are done, and neither gave a reason to build further.

## Option P: build the prerequisites (no money, about a day, light CPU)
These steps make the GPU run possible. Most of them (2–4) are needed for 067 and 068 anyway, wherever those run.
They are build work under `nice -n 19`, so they don't need a CPU lock (AGENTS.md §2) and don't disturb 070.

| # | Build | Done when |
|---|---|---|
| 1 | **Box setup script** (`organic/cloud/setup.sh`): installs Go and CUDA PyTorch, builds the engine library as a Linux `.so` on the box itself (it uses cgo, so building there is simpler than cross-compiling here), copies a3's weights and the deck pool | Script runs clean in a fresh Linux shell. Tested locally as far as possible (paths, steps); the build itself is first proven on the box in the speed test |
| 2 | **GPU option** for the Python path: `--device cuda` reaches every place the model runs (search rows and a3's own moves); nothing assumes `mps` | Same moves on Mac CPU and MPS for a fixed deal (the CUDA check happens in the speed test) |
| 3 | **Search-data writer:** for each searched decision, save a3's view (the redacted one, never the opponent's hidden cards), the candidates, a3's odds, each candidate's average play-out score and count, the move played; add the game result when the game ends | A 2-game smoke on the Mac writes shards that load back and pass the hidden-information check |
| 4 | **Self-play driver** with search on about 25% of moves and a3 raw on the rest (067's design), many games per process, one process per CPU core | Smoke: prints searched decisions per second, rows written, GPU and CPU use |
| 5 | **Speed test, Mac side:** the same driver on this Mac gives the number the box must beat 3× | Measured once 070 has finished, so the Mac is quiet; earlier numbers are only rough |

After P, the speed test is a single command on the rented box. A $0.25 spend gives a measured go/no-go instead of my
estimate.

## Bigger leaps in design
The $5 plan improves a3 by one step without changing its design. These would change it. Ranked by expected gain for
the effort, with the evidence for each.

### 1. Split the network: small fast model for imagined play, big model for judging positions (recommended)
- **Today:** one 273,000-parameter model (about 64 wide, 2 layers) does both jobs inside the search:
  - it plays both sides of every imagined game, about 13 moves each;
  - at the end, its value head (its win-chance estimate) scores the position.
  - 84% of imagined games end at the 2-turn limit, so the value head decides most of the scores the search acts on
    (060).
- **The idea (AlphaGo's original design):** keep a3 small for the 13 imagined moves. Add a separate value-only model,
  10–30× bigger, that is called once per imagined game, at the end.
- **Why it's cheap to run:**
  - A value model 10× a3's cost makes each imagined game about 1.6× as expensive (13 + 10 units instead of 14).
    **Measured in 073:** a 12×-compute judge costs only 2.5× a3 per position on Go/Accelerate, so it adds about
    11% per imagined game.
  - The crowned bot uses only about 0.35 s of its 1 s budget, so the spare 0.65 s covers that without cutting the
    number of imagined games.
  - The real trade-off is with 070: the spare time can buy more imagined games (070) or better-scored ones (this).
- **Why it may be the bottleneck:** the roadmap already lists "the value is the bottleneck" as a candidate (C4).
  - The search can only be as good as its scoring, and a 64-wide model judging every MtG position is very small.
  - 044 showed a bigger network does learn more. It lost only because it slowed every search step. Here it runs once
    per imagined game.
- **Cheap test first (no games scored):**
  - Train a value-only model offline on a3 self-play games (the Mac plays about 27,000 games an hour without
    search).
  - Compare its prediction error by turn with a3's value head on held-out games.
  - Only if it is clearly better, plug it into play-out search and play it against the crowned bot at 1 s.
- **Cost:** about 2 days of building, 1 night of data, training on the Mac's GPU. The $5 GPU box could run the
  training instead, and is a good fit for it.
- **Rules check:** the value model reads the same view as a3: no opponent hand, library or decklist. It is trained
  only on game results, so it stays within the "learn from its own games" rule.
- **Result of the cheap test (072, 2026-12-08): parked.** On 3,000 held-out games, after ~79,000 training games:
  - the bigger judge predicted results *worse* than a3's own value head (Brier 0.154 vs 0.145);
  - it was no better than an a3-sized judge trained on the same games (0.153);
  - fine-tuning a3's value head on those games changed nothing (0.144).
  So the value head is not short of size or of more of the same games, at the scale the Mac can produce in an
  evening. Changing what the value learns from (the search's own estimates, 068) is the more promising route.

### 2. Search inside the training loop, every round (the AlphaZero design)
- The $5 plan is one round of this: search improves a3's moves, and a4 learns them.
- Done every round, the model and its search improve each other. This is the design behind AlphaZero.
- It is the biggest proven leap. Its cost is search work every round, which is what the GPU box is for.
- Start with one round (the $5 plan). Go on only if a4 beats a3 at 1 s.

### 3. Run the network on the Mac's Neural Engine (deployment speed)
- Exporting a3 to Core ML would make network calls nearly free on the Mac. That leaves the game engine (about 212 ms
  per decision, which 071 attacks) as the only real cost.
- It gives room for both more imagined games and a bigger value model, inside the 1 s budget.
- Worth it only if 070 shows that more imagined games help. Otherwise the speed has nothing to buy.
- **Measured (073, 2026-12-08):**
  - Per position, the Neural Engine is about 5× one CPU core for a3 (about 68 µs against 320 µs).
  - But the bot already runs Go on 8 cores, about 40 µs of wall time per position. The Neural Engine alone would be
    slower; as an extra worker beside the CPU cores, it would add about +50%.
  - Parked until 070 and 071 say whether imagined-game speed matters.

### 4. Search that reasons about what each player knows (the poker approach)
- **Ideas:** ReBeL, Student of Games. This is the principled answer to hidden cards: it plays tricks and bluffs, and
  plays around removal, correctly. It is the biggest leap on paper.
- **Not now:**
  - No MtG-scale version exists; it would take months.
  - 057 measured that letting the old search see the opponent's real hand gained nothing (0.505). Hidden cards
    aren't where today's search loses games.
- **Cheap check first** (search review item 5): the same see-the-hand test for a3 + play-out search at 1 s. Revisit
  only if knowing the hand turns out to be worth a lot there.

### Not recommended
- **One bigger model for everything:** 044 found +0.02–0.03 for 17× the cost, because it slows every imagined move.
  Option 1 gets the capacity where it is cheap.
- **A learned model of the game rules (MuZero-style):** we have the exact engine, so there's nothing to learn there.
- **Human game data or card ratings:** ruled out (the bot learns only from its own games).

## Staged spend (each stage needs the user's OK)
| Stage | Cost | Go on if |
|---|---|---|
| Speed test: 45 min on a 4090 box with ≥16 CPU cores, searched decisions per second vs this Mac | ~$0.25 | ≥3× the Mac |
| Data run: a3 + play-out search self-play, about 14 h | ~$4.50 | — |
| Train a4 on the Mac (067 and 068 arms), then compare with the crowned bot at 1 s per move, 300 pairs | $0 | — |

If the speed test fails, keep the money. Plan B is a 64-core CPU spot box for one evening of evaluation games: that
makes the Mac's decisions faster, but it doesn't make the bot stronger.

## Prices (third-party listings, checked today, unverified)
- RTX 4090: RunPod community about $0.34/h; Vast.ai $0.20–0.52/h
  ([runpod.io](https://www.runpod.io/gpu-instance/rtx-4090),
  [getdeploying](https://getdeploying.com/reference/cloud-gpu/nvidia-rtx4090),
  [vast.ai](https://vast.ai/article/how-much-does-it-cost-to-rent-a-gpu-in-the-cloud-live-pricing-guide)).
- 64-core ARM CPU (AWS c7g/c8g.16xlarge) spot: about $0.64–0.66/h
  ([holori](https://calculator.holori.com/aws/ec2/c8g.16xlarge), [doit](https://www.doit.com/compute/spot/us-east-1/c7g.2xlarge)).

## Evidence measured today
- `CGO_ENABLED={1,0} go test ./organic -bench GoNet` in `gorge-organic/` with a3's weights (`ORGW=.../a3.orgw`):
  176,295 ns vs 1,705,347 ns per position. Run at nice 19 beside 070's evals, so the times are loaded, but both
  runs saw the same load.

---
id: 2026-12-10_082_gemma-think-vs-a4
date: 2026-12-10
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "mtg-rl play/llm_seat.py (new); gorge-organic organic-local + optional `seed` on POST /api/games (server/host/httpapi/rest.go, server/gorged/game.go)"
seed: 2026
budget_wall_h: 7.24
budget_cpu_h: -
games: 6
records: -
artifacts: play/data-aline/llm_082.jsonl (every Gemma prompt, answer and pick; per-game and per-pair summaries)
---

# Gemma 4 12B with a thinking budget vs the crowned bot (a4 + play-out search)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** a general local LLM given the seat's redacted view, card rules text and the labelled legal moves
  plays far below a4 + play-out search. User asked (2026-12-10) to see which wins, in swapped pairs.
- **Expected delta:** Gemma's paired score about 0.05-0.25 (Claude's prior before any game; INDEX `predicted`).
- **Deployment mode:** a4-po as crowned (144 play-outs per candidate, about 1 s per move); Gemma: thinking off
  (`reasoning_effort: none`), temperature 0.3, a short reason then `CHOICE: <n>`.
- **Single variable:** none (a benchmark of an outside player, not a change to a4).

## 2. Setup & Reproducibility
- Arena: `./play/play-aline.sh -sbv2` (SpellBench v2 seat routes let a script play the human seat), mulligans 2.
- Pairs: two decks drawn from the arena list (`play/decks-aline`); game 1 Gemma has deck A, game 2 deck B; game 2's
  seed is the first after game 1's whose seeded toss puts the swapped seat on the play, so the same DECK is on the
  play in both games. Matchup and play/draw are mirrored; shuffles are not (they are keyed by seat).
- Exact command:
  ```bash
  experiments/run_logged.sh 2026-12-10_082_gemma-think-vs-a4 main -- python3 -u play/llm_seat.py --pairs 5 --seed 2026 --thinking low --think-budget 400 -v --out play/data-aline/llm_082.jsonl
  ```
- Hidden information: the seat sees only its own redacted view (the arena's per-seat view; opponent hand null).

- Differs from 081 only in thinking: `reasoning_effort: low`, budget 400 tokens per decision (thinking + answer);
  cut off before `CHOICE`, a second call (thinking off) is given the notes and decides. LM Studio offers no
  per-request thinking cap, so the budget is enforced as max_tokens plus this follow-up.

## 3. Results (stopped after 3 of 5 pairs, user 2026-12-10)
- **Paired score (Gemma 4 12B, thinking budget 400) vs a4-po: 0.33 ± 0.33 (95% CI, 3 pairs) [Gemma sweeps 0,
  splits 2, a4 sweeps 1]**; 2 game wins in 6.
- Same pairs without thinking (081): 0.17 (split, a4 sweep, a4 sweep). Pair by pair:

  | Pair | Decks (deck on the play first) | 081 no thinking | 082 thinking |
  |---|---|---|---|
  | 1 | RG* / WB lifegain | 0.5 (WB won both) | 0.5 (WB won both) |
  | 2 | WU 078* / WU 036 | 0 | 0 |
  | 3 | UB* / WG | 0 | 0.5 |

  The whole difference is one game: pair 3 game 2, Gemma on WG on the draw vs a4 on UB, which Gemma won 7 to -2
  with thinking and lost -6 to 20 without. One game in six is well inside the noise (paired difference +0.17 over
  3 pairs).
- Games ran longer with thinking: Gemma's losses ended on turns 12-27 (081: 12-22), a4's winning life 10-21
  (081: 14-21).
- Thinking: 314 of 327 decisions (96%) hit the 400-token budget, so nearly every choice was made by the follow-up
  call from cut-off notes. 283 of 327 thinking traces (87%) open by restating the board (turn, life, lands, hands),
  which the prompt already lists; the budget mostly went there.
- Behaviour vs 081 (first 3 pairs): attacked 68 of 75 attack decisions (081: 39 of 49), blocked 11 of 23 (081:
  11 of 29), passed 59 of 184 priority decisions (081: 55 of 146). 0 unparseable answers.
- Cost: 77 s per Gemma decision (081: 21 s), 7.24 wall-h for 6 games (081: 1.59 h for the same 6). The machine also
  ran exp 078's eval arms for part of it.

## 4. Verdict: diagnostic
Thinking at a 400-token budget did not measurably change Gemma's strength: 0.33 vs 0.17 on the same 3 pairs, a
one-game difference, with a4 + play-out search still ahead in both. At ~3.7x the time per decision, this budget is
mostly spent restating the board. A real test of thinking would need a larger budget (so it gets past the
restatement) or a prompt that asks for the comparison of moves directly, and many more pairs than this machine can
play at ~1 h per game.

## Auto run log
- 2026-12-10 12:08 UTC: arm main started (pid 44361): python3 -u play/llm_seat.py --pairs 5 --seed 2026 --thinking low --think-budget 400 -v --out play/data-aline/llm_082.jsonl
- 2026-12-10 19:23 UTC: stopped after pair 3 at the user's request (2026-12-10). The stop (pkill on the run's output path) also ended run_logged.sh, so no exit line was logged here; 7.24 wall-h for the 6 games. The last game summary and the pair 3 record were still in the file buffer and are restored in llm_082.jsonl from the console log (marked restored_from).

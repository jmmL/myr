# Is training small models slowly on this Mac fruitless? Should we move to better hardware?

- **Date:** 2026-12-05, 17:40 UTC.
- **Author:** Claude.
- **Asked by the user** for 20:00 today.
- **Evidence:** 042, 044, 045, 046.
- **Updated 18:20 UTC** with the 046 replication.

## Answer
- **Not fruitless, but the current loop has hit its ceiling.** More hours of the same small net and recipe buy
  nothing. 042 trained 32,500 more games from g011: g023 v g011 scored 0.5065 ± 0.014.
- **The two levers that do buy strength both cost more compute per game:**
  - **Search:** 4× sims → +0.048 (045: g011 at 400 v 100 sims, 0.548 ± 0.021). 2× sims → nothing measurable.
  - **Capacity:** a 4× wider, 3-layer net beats g011's size at equal search, but by less than 044 first showed.
    044's 200 deals gave 0.5525 ± 0.033; 046's 400 fresh deals gave 0.516 ± 0.023; pooled over 600, 0.528 ± 0.019
    (SPRT ACCEPT). Best estimate +0.02 to +0.03. On this Mac's CPU path it costs 16.7× per decision, so at equal
    thinking time it loses (0.4575 ± 0.032, REJECT).
  - **Per unit of compute, search is the better lever:** +0.048 for 4× against about +0.025 for about 17×.
- **So compute is now the bottleneck for the next gains, and search is where to spend it first.** A bigger net learns
  a little more, but on this CPU path its cost outweighs the gain. It has to be the right kind of compute.

## What kind of hardware
- **Not GPUs yet.** The game engine runs on CPU (about 95% of self-play CPU with g011's net). A GPU helps only once the
  search batches network calls across games and sends them to the GPU. That code doesn't exist yet. Renting a GPU now
  would leave it idle.
- **Many CPU cores help today, unchanged.** Self-play is embarrassingly parallel. The M4 here plays about 10k
  games/h at 100 sims with g011's net.

  | Next experiment | Cost vs g011's run | Local (M4) | 48-core box (est. 4–6×, not benchmarked) |
  |---|---|---|---|
  | Self-play at 400 sims, from g011 | 4× per game | about 12 h per 30k games | about 2–3 h |
  | Self-play loop with the L net (R4 proper) | about 17× per game | about 50 h per 30k games | about 8–12 h |

- **Prices** (third-party listings, checked today, unverified):
  - Hetzner AX162, 48-core EPYC 9454P, about €199/month plus a setup fee
    ([hetzner.com](https://www.hetzner.com/dedicated-rootserver/ax162)).
  - Hetzner CCX63 cloud, 48 dedicated vCPU, about $1.56/h ([sparecores](https://sparecores.com/server/hcloud/ccx63)).
  - AWS c7a.48xlarge, 192 vCPU, about $9.85/h on demand ([holori](https://calculator.holori.com/aws/ec2/c7a.48xlarge)).

## Recommendation
1. **Search first.** It is the cheaper lever. 400-sim self-play from g011 is the next training experiment, wherever
   it runs.
2. **Small paid step (needs the user's OK):** rent an hourly many-core box for one evening (≈ $2–20), benchmark games
   per hour against the M4, then run 400-sim self-play from g011 under the normal protocol.
   - Commit to a monthly server only if that benchmark and run pay off.
3. **Capacity later:** making L cheap to search with (batched leaf evaluations, the M4's GPU, or a faster CPU kernel)
   is worth doing only if its gain grows in a self-play loop. Its offline gain (+0.02 to +0.03) can't pay for 17× cost.
4. **GPU rental:** only after batched inference exists for a GPU to use.

## Caveats
- The capacity gain is one training seed. 046 confirmed its sign on fresh deals but halved its size.
- 044 distilled once, offline, from g011-strength data. A self-play loop with L may gain more (better data) or less.
- 85–87% of paired deals split (each deck wins whichever seat holds it), so every score here is compressed towards
  0.5. Screens need hundreds of pairs, and that eval cost is another reason more cores help.

## Update, 2026-12-06 05:20 UTC (047, 048)
- The user's deployment budget is about 1 s per move (AGENTS.md §2.5): g011 at about 5,000 sims, or L at about 260.
- 048: g011's search keeps paying up to that budget, with shrinking steps. 400 v 100 +4.8; 1,600 v 400 +2.6
  (0.526 ± 0.017); 5,000 v 1,600 about +1.8 (0.518 ± 0.020, unresolved). In total about +9 points from 100 sims to 1 s.
- So at 1 s, deep search beats the bigger net: L's +2–3 points can't cover g011's 260 → 5,000-sim gain.
- More cores still matter most, for two reasons: self-play at 400–1,600 sims (4–16× CPU per game), and evaluation
  at the 1 s budget (048 took 5.4 h for 1,000 pairs).

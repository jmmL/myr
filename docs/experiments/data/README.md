# Data

Scores are per deal pair: 1 won both games, 0.5 split, 0 lost both. Experiment numbers match `../log.tsv`.

| File | What it holds |
|---|---|
| `anchor_ladder.tsv` | No-search matches of each champion against earlier ones |
| `matches_to_23_dec.csv` | Raw matches used to fit strength against games played |
| `strength_curve_4m.csv` | Per-save scores during the first 4 million game run (206), as far as it had got on 23 December |
| `run_4m_matches.tsv`, `run_4m_pairs/` | Every match of run 206 and its per-pair scores, with deck identifiers (colours are the suffix) |
| `run_4m_training_log.csv.gz` | One row per training update of run 206 |
| `crown_c2/` | Per-pair scores of the c2 v c1 match with search. Two Foundations pairs never finished and are absent |

#!/bin/bash
# One-off: import exp 034's managym arena games (seed 34) into the ladder. Agent dzgw-agent-diag7 (exp 030), whose
# -dirac-lands and -tactical-only seats behave as tools/draftzero-eval/agent.go's; mpol = autopay@0 i60 (direct.log).
cd "$(dirname "$0")/../.."
B=runs/managym-spellbench/bridge-034
L="python3 tools/ladder/ladder.py ingest --seed 34"
$L $B/A-tact-v-mheur --map gorge-dzgw-sample-tact=tact --map first=mheur
$L $B/B-ckptl-v-mheur --map gorge-dzgw-sample-ckptl=g011l --map first=mheur
$L $B/B2-ckptl-greedy-v-mheur --map gorge-dzgw-greedy-ckptl=g011lg --map first=mheur
$L $B/C-mheur-v-uniform --map uniform=uniform --map first=mheur
$L $B/D1-ckptlg-v-mpol --map gorge-dzgw-greedy-ckptl=g011lg --map first=mpol-ap0-i60
$L $B/D2-ckptlg-v-mpolg --map gorge-dzgw-greedy-ckptl=g011lg --map first=mpol-ap0-i60g
$L $B/D3-tact-v-mpol --map gorge-dzgw-sample-tact=tact --map first=mpol-ap0-i60

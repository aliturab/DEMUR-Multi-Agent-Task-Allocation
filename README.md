# DEMUR: Sequential Capability Auditing and Recovery for Decentralized Multi-Agent Task Allocation

This repository holds the core of the paper's software and a sample of its run data. Section, table and figure numbers refer
to the paper; numbers prefixed with S refer to the supplementary material.

## Contents

| Folder | Contents |
|---|---|
| `code/backend/app/environment/` | The coordinator's DEMUR modules: audits, evidence accumulation, conviction, the bar and the return path (`settlement.py`), the thresholds of the comparator rules (`calibration.py`), and the mechanism parameters (`config.py`) |
| `code/blockchain/contracts/` | The allocation-layer smart contracts and their interfaces |
| `inputs/` | The 100 ALFRED-derived task items, the 10-tag capability taxonomy, the item schema, and the task tags assigned for the LLM-guided runs |
| `runs/` | Nine sample runs, described below, and `MANIFEST.csv` with one row per run |

## Sample runs

The sample holds seed 42 of each rule under both reading conditions for the simulated runs, and seed 42 of each rule
under primary stress for the LLM-guided runs. It is about a quarter of the runs behind the paper's main comparisons.

| Run | Set | Rule | Reading condition | Rounds |
|---|---|---|---|---|
| `simulated/A010-s42` | simulated | single-reading rule | assumed readings (σ = 0.10) | 200 |
| `simulated/G-norec-s42` | simulated | evidence rule with removal | assumed readings (σ = 0.10) | 200 |
| `simulated/G-rec-s42` | simulated | DEMUR | assumed readings (σ = 0.10) | 200 |
| `simulated/A-s42` | simulated | single-reading rule | primary stress (σ = 0.20, τ = 0.05) | 300 |
| `simulated/C-s42` | simulated | evidence rule with removal | primary stress (σ = 0.20, τ = 0.05) | 300 |
| `simulated/B-s42-rerun` | simulated | DEMUR | primary stress (σ = 0.20, τ = 0.05) | 300 |
| `llm/H020-A-s42` | LLM-guided | single-reading rule | primary stress (σ = 0.20, τ = 0.05) | 300 |
| `llm/H020-C-s42` | LLM-guided | evidence rule with removal | primary stress (σ = 0.20, τ = 0.05) | 300 |
| `llm/H020-B-s42` | LLM-guided | DEMUR | primary stress (σ = 0.20, τ = 0.05) | 300 |

Run names follow internal labels whose letters differ between sets of runs; the `rule` column gives the rule's name
in the paper. `B-s42-rerun` is the repeated execution reported in the paper (Section S2).

## Files in each run folder

| File | Contents |
|---|---|
| `summary.json` | The run's full configuration (`config_snapshot`), per-round records (`rounds`), aggregates, per-agent snapshots, audit and enforcement records (audits, gaps, evidence, convictions, bars, returns, states), and chain performance including gas per transaction |
| `rounds.csv` | One line per round |
| `RUN_ID.txt` | The run's identifier |

## Simulation and chain

Each run executed the allocation-layer contracts on a local Ganache chain, with one process and account per agent and
an off-chain coordinator (Section VI-B). Agents' capabilities, task outcomes and audit readings are simulated
(Section VI-C); the per-agent records in `summary.json` give the true values.

## Not included

The complete code and all runs behind the paper's results are available from the corresponding author on reasonable
request. API keys, account private keys and local configuration files are not shared.

## Contact

The corresponding author (see the paper).

# Budgeted Evidence Acquisition and Revalidation for AI Agent Authorization

Simulation code and data for the paper of the same title.

The simulation studies how a guardrail can authorize an AI agent action before execution when evidence is incomplete, checks have a cost and resources change. It selects checks by worst-case uncertainty reduction per unit cost under a fixed budget and reuses only evidence that remains valid after a change.

This is a finite, deterministic simulation with synthetic data. It is not a production security system.

## Main results

| Measure | Result |
|---|---|
| Recorded runs | 208,050 in nine suites |
| Mean checking cost against cheapest-first (20 checks, heterogeneous costs, full budget) | 64.01% lower |
| Rechecking cost after localized changes against adaptive verification without reuse | 76.57% lower |
| Unsafe ALLOW decisions in 23,550 proposed and unified runs | 0 |

A lower cost than relevance-matched or incremental EC² was not established.

## Files

| File | Purpose |
|---|---|
| `guardrail.py` | Authorization, check selection and revalidation |
| `generator.py` | Synthetic policies, checks, costs and dependencies |
| `baselines.py` | Baseline methods and exact search |
| `experiments.py` | Runs the nine suites |
| `analysis.py` | Statistics and plots |
| `tests/test_guardrail.py` | 27 tests |
| `results/final/` | Results used in the paper |

## Installation

Python 3.10 or later is required. The recorded runs used Python 3.13.5.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Tests

```bash
python -m pytest -q
```

## Reproduce the experiments

```bash
python experiments.py --profile full --instances 100 --seed 20261215 --out results/reproduced
python analysis.py --out results/reproduced
```

The full run can take a long time. The recorded results are already in `results/final/`.

## Results used in the paper

| Part of the paper | Files in `results/final/` |
|---|---|
| Table 2 | `density_primary_pooled.csv` |
| Fig. 2(a) | `density_savings.csv` |
| Table 3 | `revalidation_pooled.csv` |
| Fig. 2(b) | `revalidation_summary.csv` |
| Rechecking cost after localized changes | `reacquisition_pooled.csv` |
| Fig. 2(c) | `exact_summary.csv`, `exact_paired.csv` |
| Fig. 2(d) | `budget_frontier.csv` |
| Metadata, prerequisites and predicate count | `metadata_savings.csv`, `dag_summary.csv`, `complexity_summary.csv` |
| Correctness and robustness | `raw.csv`, `robustness_summary.csv` |
| Computation time | `scalability_summary.csv` |

Fig. 2 in the paper is drawn from these CSV files in a different layout from the plots in this folder. The confidence intervals for the held-out budget results were computed separately from `raw.csv` with 4,000 bootstrap resamples over the 80 held-out seeds.

## Method names

| Name in the paper | Name in the files |
|---|---|
| Proposed / Unified | `proposed` / `unified` |
| SAPL-inspired | `cost-strata-relevance` |
| Incremental SAPL-inspired | `incremental-cost-strata` |
| EC² + relevance | `EC2-relevance` |
| Incremental EC² | `incremental-EC2` |
| Misspecified EC² | `EC2-wrong-prior` |
| Correct-prior EC² | `EC2-correct-prior` |
| Fixed order, fresh | `full-fixed` |
| Exhaustive (Table 2 / Table 3) | `exhaustive` / `full-exhaustive` |
| Exact-E / Exact-MM | `exact-expected` / `exact-minimax` |

## Reproducibility

- Seed: 20261215
- Settings: `results/final/config.json`
- Reproduction check: all non-timing fields matched for the first eight suites (205,650 runs). The predicate complexity suite adds 2,400 runs.
- Computation times depend on the hardware.

## Limitations

The simulation uses synthetic execution traces, trusted check contracts, complete dependencies and simulated commitment. The results hold for the tested settings and do not show general security in real systems. The SAPL-inspired baseline is an abstraction and not the SAPL engine.

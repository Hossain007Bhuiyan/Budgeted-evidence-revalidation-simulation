# Budget-constrained adaptive guardrail — corrected experimental simulator

Specification: `ASPAI_2027_Mathematical_Revision.docx`, Sections 4–6, Algorithm 1, Equations (1)–(5), Propositions 1–5. This is a standalone finite, deterministic synthetic authorization study, not a production security gateway. The existing manuscript and RAG project are unchanged.

## Reproduce the supplied results

Python 3.10+ (executed using Python 3.13.5). The exact package versions of the experiment environment are in `results/final/config.json`. Extract this folder and open a terminal at its root.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe experiments.py --profile full --instances 100 --seed 20261215 --out results/reproduced
.venv\Scripts\python.exe analysis.py --out results/reproduced
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python experiments.py --profile full --instances 100 --seed 20261215 --out results/reproduced
python analysis.py --out results/reproduced
```

The `pilot` profile (default 12 seeds if selected) can be used for a quick check, or select a single suite with `--suite density`, `metadata`, `budget`, `dag`, `revalidation`, `exact`, `scalability`, `robustness` or `complexity`. Use `--help` for options. The analysis script works on individual suite outputs. Non-timing results are deterministic for the same implementation/configuration. Do not overwrite `results/final` unless intentionally regenerating it.

## Corrections and manuscript mapping

| Existing file | Changes and purpose |
|---|---|
| `guardrail.py` | Frozen structured action (principal/tool/arguments/targets); pin the request at entry and reject substitutions on retry. Separate authentication and capability checks. Bind approval to policy content as well as versions. Validate cached observations against transitive observation contracts, policy content, expiry, permitted checks and prerequisite closure. Keep the manuscript's bit-set trace restriction, cross-region gain and exact gain/cost ranking. |
| `generator.py` | Independent public policy generation and private observation oracle; paired class-conditional hidden states, explicit local/external observation categories, acyclic multi-level prerequisites, nested conservative metadata padding, simulated version changes and action-aware commit log. |
| `baselines.py` | Uniform and weighted EC², matched-relevance variants, prior-free unfiltered ablation, cost-stratified local-first variants, exact expected-cost and exact minimax DP. |
| `experiments.py` | Nine controlled suites, independently sampled policy seeds, bounded retries, multi-snapshot comparisons, correct/misspecified priors, held-out budget comparison and assertions against independent ground truth. |
| `analysis.py` | Seed-clustered paired bootstrap intervals, class-stratified results, achieved density, cost/coverage frontier, exact and minimax gaps, incremental comparisons and high-resolution PNG/SVG figures. |
| `tests/test_guardrail.py` | 27 tests including immutable action substitution regression, stale approval, observation contract mutation, transitive invalidation, partial failure, timeout, cyclic prerequisite, bounded retries and exact-search enumeration checks. |

The proposed heuristic still implements equations (1), (3), (4) without altering the gain function. Equation (2) is an optimization objective, not a claim of global optimality: the budget is enforced pathwise, cost and conclusiveness are evaluated together and exact search is restricted to decision-complete, successful-observation, full-budget small instances. Equation (5) is a theoretical bound, not a measured asymptotic guarantee. The bitset implementation is more efficient than explicit per-trace loops for many operations. The actual hidden state is never supplied as a selector argument. The simulated environment checks action, snapshot, permissions, approval and evidence validity at commitment but does not independently enforce the policy truth; the evaluator checks it after the decision, so a bad guardrail decision cannot be hidden by the oracle.

## Experimental protocol

The workload uses complete Boolean candidate assignments. Observations reveal one or two facts. Mandatory policy predicates are signed thresholds over nonempty fact subsets (including conjunctions and disjunctions); the policy is their conjunction. The public generator rejects constant aggregate policies before sampling the hidden state. It does not optimize for an assumed savings value. For the structural-density, metadata, budget, DAG, scalability and policy-complexity suites, one permitted and one prohibited assignment are sampled per public policy. This balanced class-conditional design is intentional and is not a claim about natural class prevalence. Policies, observations, costs and dependency metadata are identical across methods in a matched instance. Full-budget references use independently evaluated true policy predicates on decision-complete instances; exhaustive verification is also executed as a comparison in the primary suites. Failures and permission revocations can make the observation set incomplete; those are handled separately using a fresh exhaustive verdict or an explicit expected fail-closed outcome. Raw rows log the last evaluated policy verdict as a diagnostic, not a substitute for the final authorization decision.

Structural density is the proportion of check-to-constraint edges in the bipartite graph. Edges are justified by overlapping fact scopes, conservatively overapproximating semantic dependence. Predicate supports vary to approach the target. Actual density, class, true policy prevalence and costs are logged. To isolate the relevance filter, a separate metadata suite adds nested conservative extra edges to the same policies and observation functions. Added edges intentionally overapproximate dependence; they do not change the true policy. Prerequisite DAGs have edges to lower-index observations, so all permitted observations are reachable in the failure-free complete model. A separate suite toggles DAGs while holding policy, costs and hidden state fixed. Resource-to-evidence version dependencies include transitive prerequisites. Model and graph mutations invalidate changed contracts conservatively; unchanged evidence can be reused only if every validity/admissibility condition holds. Accuracy of the resource versions and the oracle remains a trusted assumption.

### Configurations (seed 20261215)

| Suite | Configuration |
|---|---|
| Density and cost | 10/20/50 checks, 6 facts, 4 predicates, 5 target densities (0.10, 0.25, 0.50, 0.75, 1.00), unit/heterogeneous costs (1–10 units), 100 policy seeds and 2 class-conditional states per cell. Primary contrast: 20 checks, heterogeneous costs. |
| Metadata | Fixed underlying 25% target structural density; add 0/25/50/75/100% of missing edges; 100 policy seeds and two states per level. |
| Budget | 20 checks, 25%/75% target density, both cost modes, budget 0/10/25/50/75/100% of all-check cost. First 20 policy seeds calibrate a budget fraction for each target 90/95/100% decisiveness; remaining 80 seeds evaluate it. Choose minimum calibration cost among feasible tested fractions; no held-out retuning. |
| DAG | 20 checks, 25%/75% target density, prerequisites off/on, same policy/check/hidden state, 100 seeds and two states. |
| Revalidation | 20 checks, heterogeneous costs, 25/50/75% target density, 100 seeds per local/broad change cell, initially permitted state, 3 successive updates. Nine methods use their own initial evidence, not a privileged shared cache. Half the policies have DAG prerequisites. Each request has a sufficient budget; report initial + all 3 update costs. |
| Exact/prior | 8 checks, 4 facts (16 candidate traces), 25/75% target density, 100 policy seeds per cell, half with DAG prerequisites. Enumerate every possible hidden trace; correct full-support weights are uniform or proportional to 3^k where k is the number of true facts. Wrong EC² weights are proportional to 3^(4-k). Compare expected and maximum expenditure to independently calculated exact optima, with matching priors/objectives. |
| Scalability | 50 checks, 4/6/8/10/12 facts (16–4096 traces), 25 seeds per size and both classes, DAG enabled. Runtime excludes model-generation cost and is machine-dependent. |
| Robustness | 19 scenarios, 100 seeds per scenario, three evidence-based methods; approvals, missing and failed observations, partial/correlated failure, stale approval, contradictory evidence, action substitution, expiry, revoked capability/authentication, repeated changes, policy/contract/graph changes and observation revocation. All expected outcomes asserted. |
| Policy complexity | 2/4/8 predicates, 20 checks, 6 facts, target density 50%, 100 seeds per count and two classes. Realized density, predicate arity and policy prevalence also recorded; not a pure isolation of semantic complexity. |

The earlier exploratory pilot used 12 seeds and the largest observed paired cost-difference standard deviation in the primary heterogeneous-cost density comparisons with cheapest-first and EC²-relevance was 14.53 units. A planning target of approximately 3 acquisition units for a normal-approximation 95% interval half-width gives about (1.96×14.53/3)^2 = 91 seeds, rounded up to 100. The revised design is different from the pilot (balanced classes and added baselines), so this is a precision-planning heuristic, not a formal power analysis or preregistration. New seeds were used for this run. Report the achieved bootstrap intervals, not the planning precision as a guaranteed property.

## Statistical interpretation

`raw.csv` stores one recorded algorithm evaluation per row. Extra initial-cache setup and exhaustive reference calls in revalidation/robustness are not counted as separate raw rows; initial cost is logged and included in cumulative totals. Multiple algorithms, class-conditional states, budget fractions, resource updates and densities reuse policy seeds. They are not independent samples. The analysis averages the paired outcomes by seed (within cells, or across the declared equally weighted cells for pooled summaries). Bootstrap 4,000 seed resamples with a fixed random seed (20261216), report percentile 95% intervals. The savings percentages are **100 × (mean baseline cost − mean proposed cost) / mean baseline cost**, not averages of individual percentages; an undefined zero denominator is not converted to zero. Negative savings are retained. Intervals are descriptive, not adjusted for multiple comparisons. All cost values are synthetic acquisition units; scheduler/elapsed time is separately recorded in ns. Without a defensible conversion factor, do not claim net monetary or end-to-end latency savings. Full-budget agreement and zero observed unsafe authorization are empirical checks on this finite trusted abstraction, not general security guarantees.

## Relation to the 21 references in the mathematical revision

The numeric references below refer to the existing manuscript bibliography. The simulator uses the manuscript's proposed finite trace model, not an implementation of every cited system. Direct algorithmic baseline claims are restricted to matched deterministic EC² and exact search; SAPL-inspired comparisons are expressly abstractions.

| References | Role in simulation |
|---|---|
| [1] Progent, [2] AgentSpec, [3] CaMeL, [4] FIDES, [5] FAVA, [6] Cordon | Authorization mediation, security policy and commit motivation; no direct reproduction of their privilege languages, IFC, SMT engines or transaction runtimes. No comparative speed/security claim against these systems. |
| [7] Active sensing, [8] DRD, [9] SBFE, [10] Adaptive submodularity | Established decision-oriented acquisition and greedy optimization foundations. No claimed transfer of approximation guarantees, no direct DRD/HEC or SBFE solver benchmark. |
| [11] Golovin, Krause and Ray, EC² (2010), https://arxiv.org/abs/1010.3091 | Deterministic outcome partitions and positive prior masses; expected cross-class weighted edge reduction per acquisition cost. For each candidate q, gain = current edge mass minus probability-weighted residual edge mass. Includes uniform, weighted, misspecified-prior and matched-relevance variants. |
| [12] Runtime verification uncertainty, [13] RTLola, [14] Rational Multi-Monitors, [15] BAVAR | Inconclusive verdicts and bounded observations; no direct continuous/distributed/learning-system implementation. |
| [16] Adapton, [17] Build Systems à la Carte, [18] Extended ABAC, [19] Zanzibar | Incremental reuse, incomplete information and consistency foundations. The simulated DAG, finite trace evaluation and atomic commit do not reproduce their full systems. |
| [20–21] SAPL, https://sapl.io/docs/latest/2_11_EvaluationSemantics/ | Local-first cost-stratified short circuit and incremental variant, with local/external observation types defined independently of random numerical cost. Compile-time constants would be pre-evaluated in the public model; none are charged as observations. This is a global ordered selection abstraction, not a SAPL policy engine or faithful streaming benchmark. |

## Output files

`results/final/` contains the actual expanded run, including:

- `raw.csv`, `config.json`, `test_report.txt` and `summary.csv`: reproducibility settings, all raw data and decision/cost metrics.
- `density_primary.csv`, `density_primary_pooled.csv`, `density_costs_by_class.csv`, `density_savings.csv`: primary results and all cells, with paired bootstrap intervals. `density_savings.png/.svg` is the requested savings-versus-achieved-density figure.
- `metadata_savings.csv/.png/.svg`: conservative relevance-metadata sensitivity at fixed policy.
- `budget_frontier.csv`, `matched_conclusiveness.csv`, `budget_cost.png/.svg`, `budget_conclusiveness.png/.svg`: expenditure/coverage trade-off and calibration/hold-out targets.
- `revalidation_summary.csv`, `revalidation_paired.csv`, `revalidation_pooled.csv`, `reacquisition_pooled.csv`, `revalidation_overall.csv`, `revalidation.png/.svg`: initial and subsequent costs, paired comparisons and cumulative trajectory.
- `exact_optimality.csv`, `exact_summary.csv`, `exact_paired.csv`, `exact_cost.png/.svg`: expected and minimax comparisons and prior robustness.
- `dag_summary.csv`, `complexity_summary.csv`, `scalability_summary.csv`, `scalability.png/.svg`, `robustness_summary.csv`: remaining sensitivity and regression checks.
- `Paper_Results.docx`: copy-ready draft for the results section, with selected tables and the required figure. Review against the conference page limit and supervisor feedback before submission.

## Scope and remaining limitations

This version fixes the specific action-binding defect from the audit and substantially extends the controlled experiments. It does not establish the absence of other defects, prove the propositions mechanically, provide a real production atomic-commit interface or test LLM-generated evidence. The resource oracle, observation permission checks and dependency metadata are simulated and trusted. The generator is synthetic and uses finite Boolean assignments, not arbitrary realistic effect contracts. Some policies have non-minimal structural dependencies. Uniform and skewed prior experiments test only selected distribution families. Exact optimization is for small full-budget cases, not the general constrained objective (2). The SAPL baseline is not the full implementation; FAVA and the other named systems are background, not head-to-head baselines. The reported findings are conditional on this workload design and should not be described as universal superiority. Supervisory review, independent replication and real-system evaluation remain appropriate next steps.

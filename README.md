# Scooter Rebalancing & Routing

Solution for the **smart rebalancing and routing of shared scooters** benchmark.
The repository contains the benchmark suite, the solver, and the produced
solutions for all 1000 cases.

## Problem

A city is a weighted directed road graph. 150–200 scooters are spread over
parking stations; 2–5 vans with capacity 10 start empty. Every station has a
current stock and a target stock. The solver must:

- move scooters so that every station reaches its target;
- never exceed van capacity;
- minimise total distance (primary) and makespan (secondary);
- produce a visit order for every van and explicit paths that respect road
  closures.

The task description is in [`brief.text`](./brief.text); the agreed evaluation
rules are in
[`uniform_rules_for_everyone.txt`](./uniform_rules_for_everyone.txt).

## Repository layout

```
brief.text                      task statement
uniform_rules_for_everyone.txt  agreed evaluation rules
requirements.txt                no third-party runtime dependencies
benchmarks_v2/
  benchmark.py                  graph, evaluator, greedy baseline, CLI
  generate.py                   reproducible case generator
  genetic_solver.py             hybrid genetic search (pure Python)
  path_planner.py               time-dependent explicit path planner
  make_baseline.py              explicit-path greedy baseline builder
  test_benchmark.py             evaluator/generator tests
  test_path_planner.py          explicit path planner tests
  test_genetic_solver.py        genetic solver feasibility tests
  cases/                        1000 benchmark inputs
  reference/                    9 reference solutions
  results/baseline.csv          official auto-path greedy / no-op baselines
  results/baseline_explicit.csv explicit-path greedy baseline
  results/ours/                 main explicit-path solutions, metrics, report
  results/stops_only/           auxiliary auto-path table
  scooter_solver.py             the solver + parallel batch runner
  tune_solver.py                Bayesian hyperparameter search
```

## Install

No installation is required: the solver uses only the Python standard library.

```bash
python3 --version   # 3.10+
```

## Run the solver (main table, explicit `edge_ids`)

```bash
cd benchmarks_v2
python3 scooter_solver.py \
  --cases cases \
  --output results/ours \
  --time-limit 4 \
  --restarts 8 \
  --workers 10 \
  --paths explicit \
  --route-sheets
```

- `--paths explicit` — main-table mode: every leg gets an explicit `edge_ids`
  list, including `[]` when the stop is already at the van's current node.
- `--paths auto` — auxiliary stops-only mode: the evaluator chooses paths.
- `--time-limit` — budget of one genetic-search restart, in seconds.
- `--restarts` — independent restarts per chunking (default 8); the best plan is kept.
- `--workers` — number of parallel worker processes.
- `--route-sheets` — also store the evaluator replay (paths, loads, stops).

Outputs:

| File | Content |
|---|---|
| `results/ours/<case_id>.json` | solution in the official `{"routes": [...]}` format |
| `results/ours/metrics.csv` | per-case distance, makespan, coverage, method, path mode |
| `results/ours/summary.json` | aggregate metrics by difficulty |
| `results/ours/report.md` | human-readable report |
| `results/ours/route_sheets/<case_id>.json` | evaluated route sheets |

## Tune the genetic search

```bash
cd benchmarks_v2
python3 tune_solver.py --trials 10 --case-budget 8 --cases-per-group 1 --workers 10
```

The tuner searches 81 possible combinations of population size, iterations
without improvement, crossover probability, and restart count. It measures
the default and three spread-out configurations first. Then a Gaussian process
uses the measured results to pick each next configuration by expected
improvement, rather than evaluating the entire space. All settings share
the same nominal search budget per case and chunking. The tuning and
holdout samples are disjoint and stratified by difficulty and time of day
(12 cases each at the default sample size, excluding the control cases).
Each plan is scored using the official evaluator with explicit `edge_ids`:
completeness first, then mean distance, then mean makespan. The tuning winner
replaces the recommended defaults only if it is complete and also improves on
them on the holdout.

The report `results/tuning_bayesian.json` includes the order of tested settings,
per-case scores and a command that
writes a separate batch to `results/tuned/`. Tuning does not change the default
settings or overwrite benchmark plans. For settings at the main run's budget,
repeat tuning with `--case-budget 32`.

## Build the explicit greedy baseline

The published `results/baseline.csv` uses the evaluator's automatic paths, so it
belongs to the auxiliary table. For a fair main-table comparison, build the
greedy plan with the same explicit-path mode:

```bash
cd benchmarks_v2
python3 make_baseline.py \
  --cases cases \
  --output results/baseline_explicit.csv
```

## Evaluate one case

```bash
cd benchmarks_v2
python3 benchmark.py evaluate \
  cases/edge_closure_detour.json \
  results/ours/edge_closure_detour.json
```

## Tests

```bash
cd benchmarks_v2
python3 -m unittest discover -s . -p 'test_*.py' -v
```

## Approach

The problem is modelled as a **single-commodity pickup-and-delivery CVRP**:

- each station contributes a fixed net demand `available - target`;
- surplus is fully picked up, deficit is fully dropped;
- balances larger than the van capacity are split into the minimum number of
  near-equal chunks (`12 → 6+6`, `23 → 8+8+7`); if no plan is found, the
  search retries with chunks of at most 5 to unblock otherwise infeasible orderings;
- each van is an open route that starts at its own node and ends with load 0;
- a **trip** is a zero-sum group of chunks whose running load stays in
  `[0, 10]`; a route is a sequence of trips, so every individual is feasible by
  construction.

The solver is a **hybrid genetic search written from scratch in pure Python**
(no routing library):

- population initialised by randomised trip construction and cheapest-insertion;
- route crossover combines whole van routes from two parents and repairs the
  uncovered chunks;
- mutation adds ruin-and-recreate (removing and rebuilding selected trips) and
  trip relocation;
- education is a local search with intra-route 2-opt/or-opt/swap, inter-route
  trip relocation, trip swap and pickup/drop re-pairing;
- tournament selection with diversity-aware replacement keeps the population
  varied;
- several independent restarts per case; the best plan wins.

The search estimates distance and makespan using static fastest-path costs.
For the final comparison the official evaluator measures the actual routes:
distance is the primary objective and makespan breaks ties.

For the main table, `path_planner.py` turns each stop sequence into explicit
paths. It uses a **time-dependent Dijkstra**: an edge may be entered only
strictly before its scheduled closure minute. This matters because an edge later
in a path can close before the van reaches it. The planner returns the exact
edge sequence, and the official evaluator verifies connectivity, entry times and
closure safety for every leg.

The auxiliary stops-only table (`results/stops_only/`) is the same solver run
with `--paths auto`. It measures stop plans together with the evaluator's router
and is not mixed with the main table.

Greedy is used if the genetic search finds no complete plan or if the complete
greedy plan is better under the same evaluation mode. The main table never
falls back to automatic paths.

## Evaluation rules

- Main table: explicit `edge_ids` on every leg. Solver and greedy baseline are
  evaluated in the same mode.
- `greedy` is a baseline heuristic. It builds complete feasible plans on the
  published set, but it does not guarantee minimum distance or an optimal visit
  order. The comparison shows improvement over the baseline, not optimality.
- Completeness is checked before metrics: all plans must reach the targets,
  serve every stop, respect capacity and finish empty.
- Distance is primary; makespan is secondary. The rules define no single
  combined score.
- A static explicit-path run proves that the submitted paths never enter a
  closed road. It does **not** prove that the algorithm received a closure event
  during execution and replanned. The benchmark has no interface for injecting
  an event into a team's algorithm mid-run, so static results and a dynamic
  replanning demo are reported separately.

## Results (1000 cases, explicit `edge_ids`)

| Metric | greedy (explicit) | solver (explicit) | improvement |
|---|---:|---:|---:|
| distance_km | 101.16 | **26.95** | **73.4% less** |
| makespan_minutes | 65.63 | **42.46** | **35.3% less** |
| complete | 1000/1000 | **1000/1000** | — |

By difficulty:

| Difficulty | Cases | Distance gain | Makespan gain |
|---|---:|---:|---:|
| easy | 331 | 50.6% | 25.1% |
| medium | 330 | 68.6% | 41.3% |
| hard | 330 | 76.9% | 34.3% |
| edge | 9 | 0.0% | 0.0% |

All 1,000 saved plans passed independent replay with the official evaluator.
All 25,231 stops carry `edge_ids`, including 1,004 empty legs. The genetic
solver supplied 999 plans; greedy was selected once for a lower makespan at
equal distance. Distance is never worse than the explicit greedy baseline.
On 105 cases makespan is higher, but the distance is lower and the deadline
is still met.

The `edge_closure_detour` reference case reproduces **4.9 km / 8 min** with
explicit paths. Full details are in
[`benchmarks_v2/results/ours/report.md`](./benchmarks_v2/results/ours/report.md);
the auxiliary auto-path table is in
[`benchmarks_v2/results/stops_only/report.md`](./benchmarks_v2/results/stops_only/report.md).

## License

MIT — see [`LICENSE`](./LICENSE).

# Scooter Rebalancing & Routing

A pure-Python solver for the **shared-scooter rebalancing and routing** benchmark.
It uses hybrid genetic search to assign and order van stops, then finds explicit
road paths that respect scheduled closures. The `benchmarks_v2/` suite contains
1,000 scenarios; route plans and reports are generated locally.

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
rules are in [`uniform_rules_for_everyone.txt`](./uniform_rules_for_everyone.txt).
See the [benchmark guide](./benchmarks_v2/README.md) for the input and output
formats.

## Repository layout

```
brief.text                      task statement
uniform_rules_for_everyone.txt  agreed evaluation rules
requirements.txt                no third-party runtime dependencies
benchmarks_v2/
  benchmark.py                  graph, evaluator, greedy baseline, CLI
  bayesian_search.py            Gaussian-process search over solver parameters
  generate.py                   reproducible case generator
  genetic_solver.py             hybrid genetic search (pure Python)
  path_planner.py               time-dependent explicit path planner
  make_baseline.py              explicit-path greedy baseline builder
  test_benchmark.py             evaluator/generator tests
  test_path_planner.py          explicit path planner tests
  test_genetic_solver.py        genetic solver feasibility tests
  test_tune_solver.py           tuning and holdout tests
  cases/                        1000 benchmark inputs
  reference/                    9 reference solutions
  results/                      generated locally; not checked in
  scooter_solver.py             the solver + parallel batch runner
  tune_solver.py                Bayesian hyperparameter search
```

## Install

Python 3.10 or later is required. There are no third-party dependencies.

```bash
python3 --version   # 3.10+
```

## Run the solver (main table, explicit `edge_ids`)

```bash
cd benchmarks_v2
python3 make_baseline.py --cases cases --output results/baseline_explicit.csv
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
  Use a separate output directory, such as `--output results/stops_only`.
- `--time-limit` — budget of one genetic-search restart, in seconds.
- `--restarts` — independent starts for each chunk size (default 8); the best
  plan is kept. If none succeeds, the solver retries using smaller chunks.
- `--limit` — optional smoke check on the first *N* cases. Use a separate
  directory, such as `--limit 4 --output results/smoke`, to keep the full run intact.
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

The generated report `results/tuning_bayesian.json` includes the order of tested
settings, per-case scores, and a command that writes a separate batch to
`results/tuned/`. Tuning does not change the default settings or overwrite
benchmark plans. To tune at the main run's nominal search budget, use
`--case-budget 32`.

## Run the auxiliary stops-only benchmark

Generate the automatic-path baseline first. Keep both the solutions and
comparison separate from the explicit-path run.

```bash
cd benchmarks_v2
python3 benchmark.py run --cases cases --output results/baseline.csv
python3 scooter_solver.py --cases cases --paths auto --output results/stops_only \
  --workers 10 --route-sheets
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

1. **Build initial plans.** Floyd–Warshall computes static fastest-path costs.
   The solver builds balanced trips and inserts each where it adds the least
   distance.
2. **Evolve and improve.** Tournament selection chooses parents. The search
   copies a parent or combines parts of two plans and reinserts missing chunks.
   It mutates the resulting plan, then uses local search to reverse, move, or
   swap stops and transfer balanced groups between vans. It checks feasibility
   and uses similarity-aware replacement to keep the population varied.
3. **Keep the best stop plan.** Each restart builds a new population. The
   defaults are up to 16 individuals, eight restarts of four seconds each
   (nominal budget), and an early stop after 300 attempts without improvement.

The search estimates distance and makespan using the static costs.
For the final comparison the official evaluator measures the actual routes:
distance is the primary objective and makespan breaks ties.

For the main table, `path_planner.py` turns each stop sequence into explicit
paths. It uses a **time-dependent Dijkstra**: an edge may be entered only
strictly before its scheduled closure minute. This matters because an edge later
in a path can close before the van reaches it. The planner returns the exact
edge sequence, and the official evaluator verifies connectivity, entry times and
closure safety for every leg.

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

The `edge_closure_detour` case reproduces **4.9 km / 8 min** with explicit
paths. The results above are from a recorded run; reproduce the evaluation
with the main-table commands. Exact scores may vary with the search time
available on your machine.

## Earlier implementation

The earlier simulated-annealing solver on `main` uses a different benchmark
protocol. Its [original README](https://github.com/keamka/ItoAI-hackathon/blob/7acf89ab9ccbfa6d11bae7bbd6714133ef71c5a8/README.md)
describes that implementation. Do not mix its results with the
`benchmarks_v2` tables.

## License

MIT — see [`LICENSE`](./LICENSE).

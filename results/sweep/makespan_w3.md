# Benchmark v2 results

1000 cases, seeds [1], time scale 1.0, makespan weight 3.0, 0 errors.

Every solution is replayed by the official evaluator with our own road paths (`edge_ids`); closures are revealed to our planner only at their minute. **Metric 1** = makespan (finish of the last van), **metric 2** = total km; means over cases, lower is better. `complete` = all targets met and all vans empty. vs baseline: per case, both metrics <= baseline (dominates), equal, one better and one worse (trade-off), both >= (dominated).

- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `baseline_greedy` - greedy from benchmarks/benchmark.py (the evaluator re-routes it around closures)

| level | method | cases | complete | metric 1: makespan, min | metric 2: total km | vehicle min | unmet | vs baseline: dominates / equal / trade-off / dominated | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| easy | sa_ls | 331 | 331 | 12.2 | 9.1 | 21.6 | 0.00 | 0 / 0 / 0 / 0 | 0.37 |
| medium | sa_ls | 330 | 330 | 24.5 | 27.8 | 65.5 | 0.00 | 0 / 0 / 0 / 0 | 1.30 |
| hard | sa_ls | 330 | 330 | 42.4 | 74.4 | 175.3 | 0.00 | 0 / 0 / 0 / 0 | 3.59 |
| edge | sa_ls | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 0 / 0 / 0 | 0.27 |
| all | sa_ls | 1000 | 1000 | 26.1 | 36.8 | 86.7 | 0.00 | 0 / 0 / 0 / 0 | 1.74 |

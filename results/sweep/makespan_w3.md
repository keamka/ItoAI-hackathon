# Benchmark results

1000 cases, seeds [1], time scale 1.0, makespan weight 3.0, 0 errors.

Final metrics of the brief: **metric 1** = makespan (time of the longest van), **metric 2** = total distance of all vans; both are means over cases, lower is better. `resolved` = cases where all imbalances are resolved (unmet = global-supply lower bound, nothing left to collect). `score` = benchmark score 100*unmet + 50*uncollected + km.

- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `baseline_greedy` - greedy from benchmarks/benchmark.py

| level | method | cases | resolved | metric 1: makespan, min | metric 2: total km | unmet | uncollected | target cov. | score | better / equal / worse vs baseline | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| easy | sa_ls | 331 | 331 | 42.8 | 23.2 | 0.00 | 0.00 | 1.000 | 23.2 | 0 / 0 / 0 | 0.30 |
| medium | sa_ls | 330 | 248 | 116.5 | 102.2 | 0.56 | 4.15 | 0.996 | 365.9 | 0 / 0 / 0 | 1.05 |
| hard | sa_ls | 330 | 147 | 174.9 | 275.0 | 37.91 | 42.68 | 0.922 | 6200.0 | 0 / 0 / 0 | 2.25 |
| edge | sa_ls | 9 | 6 | 5.6 | 2.0 | 1.11 | 0.00 | 0.600 | 113.1 | 0 / 0 / 0 | 0.17 |
| all | sa_ls | 1000 | 732 | 110.4 | 132.2 | 12.71 | 15.45 | 0.969 | 2175.4 | 0 / 0 / 0 | 1.19 |

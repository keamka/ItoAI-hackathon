# Benchmark results

1000 cases, seeds [1], time scale 1.0, makespan weight 0.01, 0 errors.

Final metrics of the brief: **metric 1** = makespan (time of the longest van), **metric 2** = total distance of all vans; both are means over cases, lower is better. `resolved` = cases where all imbalances are resolved (unmet = global-supply lower bound, nothing left to collect). `score` = benchmark score 100*unmet + 50*uncollected + km.

- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `baseline_greedy` - greedy from benchmarks/benchmark.py

| level | method | cases | resolved | metric 1: makespan, min | metric 2: total km | unmet | uncollected | target cov. | score | better / equal / worse vs baseline | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| easy | sa_ls | 331 | 331 | 67.4 | 20.9 | 0.00 | 0.00 | 1.000 | 20.9 | 0 / 0 / 0 | 0.30 |
| medium | sa_ls | 330 | 248 | 139.9 | 95.0 | 0.62 | 4.14 | 0.996 | 363.8 | 0 / 0 / 0 | 1.06 |
| hard | sa_ls | 330 | 145 | 177.0 | 271.5 | 37.76 | 42.72 | 0.923 | 6183.5 | 0 / 0 / 0 | 2.23 |
| edge | sa_ls | 9 | 6 | 5.6 | 2.0 | 1.11 | 0.00 | 0.600 | 113.1 | 0 / 0 / 0 | 0.17 |
| all | sa_ls | 1000 | 730 | 126.9 | 127.9 | 12.68 | 15.46 | 0.969 | 2168.5 | 0 / 0 / 0 | 1.18 |

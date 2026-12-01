# Benchmark results

250 cases, seeds [1], time scale 3.0, makespan weight 0.3, 0 errors.

Final metrics of the brief: **metric 1** = makespan (time of the longest van), **metric 2** = total distance of all vans; both are means over cases, lower is better. `resolved` = cases where all imbalances are resolved (unmet = global-supply lower bound, nothing left to collect). `score` = benchmark score 100*unmet + 50*uncollected + km.

- `sa` - Simulated annealing (greedy start)
- `tabu` - Tabu search (greedy start)
- `ls` - Local search only: descent + perturbation restarts (ablation)
- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `baseline_greedy` - greedy from benchmarks/benchmark.py

| level | method | cases | resolved | metric 1: makespan, min | metric 2: total km | unmet | uncollected | target cov. | score | better / equal / worse vs baseline | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| easy | baseline_greedy | 83 | 83 | 94.9 | 38.6 | 0.00 | 0.00 | 1.000 | 38.6 | 0 / 83 / 0 | 0.00 |
| easy | sa | 83 | 83 | 41.2 | 21.6 | 0.00 | 0.00 | 1.000 | 21.6 | 83 / 0 / 0 | 0.91 |
| easy | tabu | 83 | 83 | 41.3 | 21.6 | 0.00 | 0.00 | 1.000 | 21.6 | 83 / 0 / 0 | 0.91 |
| easy | ls | 83 | 83 | 51.6 | 21.8 | 0.00 | 0.00 | 1.000 | 21.8 | 83 / 0 / 0 | 0.91 |
| easy | sa_ls | 83 | 83 | 41.7 | 22.0 | 0.00 | 0.00 | 1.000 | 22.0 | 83 / 0 / 0 | 0.82 |
| medium | baseline_greedy | 82 | 1 | 145.9 | 158.3 | 10.87 | 7.65 | 0.925 | 1627.2 | 0 / 82 / 0 | 0.02 |
| medium | sa | 82 | 62 | 112.7 | 94.3 | 0.63 | 4.50 | 0.996 | 382.7 | 82 / 0 / 0 | 3.05 |
| medium | tabu | 82 | 62 | 113.6 | 90.6 | 0.49 | 4.70 | 0.997 | 374.2 | 82 / 0 / 0 | 3.05 |
| medium | ls | 82 | 61 | 132.0 | 91.8 | 0.51 | 4.56 | 0.996 | 371.0 | 82 / 0 / 0 | 3.06 |
| medium | sa_ls | 82 | 62 | 120.4 | 92.5 | 0.54 | 4.82 | 0.996 | 387.0 | 82 / 0 / 0 | 2.87 |
| hard | baseline_greedy | 83 | 0 | 178.3 | 349.7 | 103.25 | 46.59 | 0.759 | 13004.5 | 0 / 83 / 0 | 0.24 |
| hard | sa | 83 | 46 | 176.0 | 273.1 | 38.02 | 45.58 | 0.922 | 6354.5 | 83 / 0 / 0 | 6.26 |
| hard | tabu | 83 | 49 | 174.8 | 264.9 | 37.66 | 45.04 | 0.923 | 6283.0 | 83 / 0 / 0 | 6.22 |
| hard | ls | 83 | 29 | 175.3 | 252.8 | 38.36 | 43.51 | 0.921 | 6264.3 | 83 / 0 / 0 | 6.22 |
| hard | sa_ls | 83 | 54 | 176.2 | 263.6 | 37.35 | 44.71 | 0.924 | 6234.1 | 83 / 0 / 0 | 6.24 |
| edge | baseline_greedy | 2 | 1 | 6.0 | 2.0 | 1.00 | 0.00 | 0.500 | 102.0 | 0 / 2 / 0 | 0.00 |
| edge | sa | 2 | 1 | 6.0 | 2.0 | 1.00 | 0.00 | 0.500 | 102.0 | 0 / 2 / 0 | 0.90 |
| edge | tabu | 2 | 1 | 6.0 | 2.0 | 1.00 | 0.00 | 0.500 | 102.0 | 0 / 2 / 0 | 0.90 |
| edge | ls | 2 | 1 | 6.0 | 2.0 | 1.00 | 0.00 | 0.500 | 102.0 | 0 / 2 / 0 | 0.90 |
| edge | sa_ls | 2 | 1 | 6.0 | 2.0 | 1.00 | 0.00 | 0.500 | 102.0 | 0 / 2 / 0 | 0.63 |
| all | baseline_greedy | 250 | 85 | 138.6 | 180.9 | 37.85 | 17.98 | 0.891 | 4864.9 | 0 / 250 / 0 | 0.09 |
| all | sa | 250 | 192 | 109.1 | 128.8 | 12.84 | 16.61 | 0.969 | 2243.2 | 248 / 2 / 0 | 3.39 |
| all | tabu | 250 | 195 | 109.1 | 124.9 | 12.67 | 16.49 | 0.969 | 2216.7 | 248 / 2 / 0 | 3.38 |
| all | ls | 250 | 174 | 118.7 | 121.3 | 12.91 | 15.94 | 0.969 | 2209.5 | 248 / 2 / 0 | 3.38 |
| all | sa_ls | 250 | 200 | 111.9 | 125.2 | 12.58 | 16.42 | 0.969 | 2204.8 | 248 / 2 / 0 | 3.29 |

# Benchmark results

100 cases, seeds [1, 2, 3], time scale 1.0, makespan weight 0.3, 0 errors.

Final metrics of the brief: **metric 1** = makespan (time of the longest van), **metric 2** = total distance of all vans; both are means over cases, lower is better. `resolved` = cases where all imbalances are resolved (unmet = global-supply lower bound, nothing left to collect). `score` = benchmark score 100*unmet + 50*uncollected + km.

- `hc` - Stochastic hill climbing (greedy start)
- `sa` - Simulated annealing (greedy start)
- `tabu` - Tabu search (greedy start)
- `ls` - Local search only: descent + perturbation restarts (ablation)
- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `ga` - Genetic algorithm, PMX + tournament
- `aco` - Ant colony optimization
- `pso` - Particle swarm optimization, random keys
- `baseline_greedy` - greedy from benchmarks/benchmark.py

| level | method | cases | resolved | metric 1: makespan, min | metric 2: total km | unmet | uncollected | target cov. | score | better / equal / worse vs baseline | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| easy | hc | 102 | 102 | 43.1 | 22.6 | 0.00 | 0.00 | 1.000 | 22.6 | 0 / 0 / 0 | 0.31 |
| easy | sa | 102 | 102 | 44.2 | 23.1 | 0.00 | 0.00 | 1.000 | 23.1 | 0 / 0 / 0 | 0.31 |
| easy | tabu | 102 | 102 | 44.4 | 22.8 | 0.00 | 0.00 | 1.000 | 22.8 | 0 / 0 / 0 | 0.31 |
| easy | ls | 102 | 102 | 59.9 | 22.8 | 0.00 | 0.00 | 1.000 | 22.8 | 0 / 0 / 0 | 0.31 |
| easy | sa_ls | 102 | 102 | 45.8 | 23.2 | 0.00 | 0.00 | 1.000 | 23.2 | 0 / 0 / 0 | 0.31 |
| easy | ga | 102 | 102 | 47.7 | 23.7 | 0.00 | 0.00 | 1.000 | 23.7 | 0 / 0 / 0 | 0.32 |
| easy | aco | 102 | 102 | 72.8 | 22.8 | 0.00 | 0.00 | 1.000 | 22.8 | 0 / 0 / 0 | 0.31 |
| easy | pso | 102 | 102 | 56.2 | 24.0 | 0.00 | 0.00 | 1.000 | 24.0 | 0 / 0 / 0 | 0.31 |
| medium | hc | 99 | 74 | 121.6 | 93.2 | 0.56 | 4.99 | 0.996 | 398.3 | 0 / 0 / 0 | 1.05 |
| medium | sa | 99 | 75 | 122.0 | 97.5 | 0.59 | 5.09 | 0.996 | 410.6 | 0 / 0 / 0 | 1.05 |
| medium | tabu | 99 | 75 | 124.2 | 92.6 | 0.61 | 4.85 | 0.996 | 395.6 | 0 / 0 / 0 | 1.05 |
| medium | ls | 99 | 63 | 135.0 | 92.0 | 0.65 | 4.96 | 0.996 | 404.6 | 0 / 0 / 0 | 1.05 |
| medium | sa_ls | 99 | 75 | 128.4 | 93.3 | 0.49 | 5.07 | 0.997 | 396.4 | 0 / 0 / 0 | 1.05 |
| medium | ga | 99 | 74 | 135.7 | 99.0 | 0.78 | 5.90 | 0.995 | 471.7 | 0 / 0 / 0 | 1.05 |
| medium | aco | 99 | 75 | 146.2 | 97.2 | 0.66 | 7.58 | 0.995 | 541.6 | 0 / 0 / 0 | 1.05 |
| medium | pso | 99 | 51 | 144.9 | 101.1 | 1.20 | 7.33 | 0.992 | 588.0 | 0 / 0 / 0 | 1.05 |
| hard | hc | 99 | 51 | 175.7 | 269.8 | 41.43 | 46.08 | 0.915 | 6717.3 | 0 / 0 / 0 | 2.23 |
| hard | sa | 99 | 49 | 176.5 | 279.4 | 41.48 | 46.11 | 0.915 | 6733.5 | 0 / 0 / 0 | 2.25 |
| hard | tabu | 99 | 56 | 175.6 | 269.3 | 40.97 | 45.88 | 0.916 | 6660.2 | 0 / 0 / 0 | 2.24 |
| hard | ls | 99 | 33 | 176.2 | 252.6 | 42.12 | 44.63 | 0.913 | 6696.0 | 0 / 0 / 0 | 2.26 |
| hard | sa_ls | 99 | 43 | 176.4 | 267.9 | 41.51 | 45.08 | 0.915 | 6672.4 | 0 / 0 / 0 | 2.25 |
| hard | ga | 99 | 30 | 177.6 | 290.8 | 43.04 | 48.69 | 0.911 | 7029.2 | 0 / 0 / 0 | 2.26 |
| hard | aco | 99 | 30 | 179.1 | 299.0 | 44.11 | 49.76 | 0.908 | 7198.0 | 0 / 0 / 0 | 2.28 |
| hard | pso | 99 | 22 | 178.1 | 276.3 | 45.24 | 49.56 | 0.905 | 7278.3 | 0 / 0 / 0 | 2.26 |
| all | hc | 300 | 227 | 112.7 | 127.5 | 13.86 | 16.85 | 0.971 | 2355.8 | 0 / 0 / 0 | 1.19 |
| all | sa | 300 | 226 | 113.5 | 132.2 | 13.88 | 16.90 | 0.971 | 2365.4 | 0 / 0 / 0 | 1.20 |
| all | tabu | 300 | 233 | 114.0 | 127.2 | 13.72 | 16.74 | 0.971 | 2336.2 | 0 / 0 / 0 | 1.19 |
| all | ls | 300 | 198 | 123.1 | 121.5 | 14.11 | 16.36 | 0.970 | 2351.0 | 0 / 0 / 0 | 1.20 |
| all | sa_ls | 300 | 220 | 116.1 | 127.1 | 13.86 | 16.55 | 0.971 | 2340.6 | 0 / 0 / 0 | 1.19 |
| all | ga | 300 | 206 | 119.6 | 136.7 | 14.46 | 18.01 | 0.969 | 2483.4 | 0 / 0 / 0 | 1.20 |
| all | aco | 300 | 207 | 132.1 | 138.5 | 14.77 | 18.92 | 0.968 | 2561.8 | 0 / 0 / 0 | 1.20 |
| all | pso | 300 | 175 | 125.7 | 132.7 | 15.33 | 18.77 | 0.966 | 2604.0 | 0 / 0 / 0 | 1.20 |

# Benchmark v2 results

1000 cases, seeds [1], time scale 1.0, makespan weight 1.0, 0 errors.

Every solution is replayed by the official evaluator with our own road paths (`edge_ids`); closures are revealed to our planner only at their minute. **Metric 1** = makespan (finish of the last van), **metric 2** = total km; means over cases, lower is better. `complete` = all targets met and all vans empty. vs baseline: per case, both metrics <= baseline (dominates), equal, one better and one worse (trade-off), both >= (dominated).

- `greedy` - Greedy construction: next stop with max value per minute/km (rule portfolio)
- `hc` - Stochastic hill climbing (greedy start)
- `sa` - Simulated annealing (greedy start)
- `tabu` - Tabu search (greedy start)
- `ls` - Local search only: descent + perturbation restarts (ablation)
- `sa_ls` - Simulated annealing + local search (descent at start, on new best, polish)
- `ga` - Genetic algorithm, PMX + tournament
- `aco` - Ant colony optimization
- `pso` - Particle swarm optimization, random keys
- `baseline_greedy` - greedy from benchmarks/benchmark.py (the evaluator re-routes it around closures)

| level | method | cases | complete | metric 1: makespan, min | metric 2: total km | vehicle min | unmet | vs baseline: dominates / equal / trade-off / dominated | runtime, s |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| easy | baseline_greedy | 331 | 331 | 25.0 | 18.4 | 43.5 | 0.00 | 0 / 331 / 0 / 0 | 0.00 |
| easy | greedy | 331 | 331 | 15.7 | 11.1 | 26.4 | 0.00 | 316 / 0 / 12 / 3 | 0.01 |
| easy | hc | 331 | 331 | 12.3 | 9.0 | 21.5 | 0.00 | 331 / 0 / 0 / 0 | 0.39 |
| easy | sa | 331 | 331 | 12.1 | 8.9 | 21.2 | 0.00 | 330 / 0 / 1 / 0 | 0.39 |
| easy | tabu | 331 | 331 | 12.4 | 9.0 | 21.5 | 0.00 | 330 / 0 / 1 / 0 | 0.39 |
| easy | ls | 331 | 331 | 12.5 | 9.1 | 21.6 | 0.00 | 329 / 0 / 2 / 0 | 0.39 |
| easy | sa_ls | 331 | 331 | 12.4 | 9.0 | 21.5 | 0.00 | 331 / 0 / 0 / 0 | 0.37 |
| easy | ga | 331 | 331 | 12.7 | 9.3 | 22.1 | 0.00 | 329 / 0 / 0 / 2 | 0.39 |
| easy | aco | 331 | 331 | 13.8 | 9.7 | 23.0 | 0.00 | 323 / 0 / 8 / 0 | 0.39 |
| easy | pso | 331 | 331 | 13.3 | 9.5 | 22.5 | 0.00 | 323 / 0 / 6 / 2 | 0.39 |
| medium | baseline_greedy | 330 | 330 | 61.8 | 71.8 | 167.4 | 0.00 | 0 / 330 / 0 / 0 | 0.02 |
| medium | greedy | 330 | 330 | 30.3 | 33.1 | 77.9 | 0.00 | 330 / 0 / 0 / 0 | 0.07 |
| medium | hc | 330 | 330 | 25.0 | 27.2 | 64.3 | 0.00 | 330 / 0 / 0 / 0 | 1.30 |
| medium | sa | 330 | 330 | 24.5 | 27.2 | 64.1 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| medium | tabu | 330 | 330 | 25.3 | 27.6 | 65.2 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| medium | ls | 330 | 330 | 27.2 | 28.3 | 66.9 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| medium | sa_ls | 330 | 330 | 24.8 | 27.0 | 63.8 | 0.00 | 330 / 0 / 0 / 0 | 1.30 |
| medium | ga | 330 | 330 | 27.3 | 29.6 | 69.7 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| medium | aco | 330 | 330 | 26.7 | 28.6 | 67.4 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| medium | pso | 330 | 330 | 30.4 | 32.5 | 76.4 | 0.00 | 330 / 0 / 0 / 0 | 1.31 |
| hard | baseline_greedy | 330 | 330 | 112.1 | 216.5 | 500.8 | 0.00 | 0 / 330 / 0 / 0 | 0.25 |
| hard | greedy | 330 | 330 | 49.5 | 86.7 | 203.8 | 0.00 | 330 / 0 / 0 / 0 | 0.73 |
| hard | hc | 330 | 330 | 43.8 | 72.4 | 171.0 | 0.00 | 330 / 0 / 0 / 0 | 3.58 |
| hard | sa | 330 | 330 | 44.2 | 72.1 | 170.8 | 0.00 | 330 / 0 / 0 / 0 | 3.61 |
| hard | tabu | 330 | 330 | 44.1 | 73.8 | 174.3 | 0.00 | 330 / 0 / 0 / 0 | 3.60 |
| hard | ls | 330 | 330 | 46.5 | 75.7 | 178.7 | 0.00 | 330 / 0 / 0 / 0 | 3.60 |
| hard | sa_ls | 330 | 330 | 43.9 | 72.6 | 171.3 | 0.00 | 330 / 0 / 0 / 0 | 3.61 |
| hard | ga | 330 | 330 | 47.6 | 80.1 | 188.9 | 0.00 | 330 / 0 / 0 / 0 | 3.61 |
| hard | aco | 330 | 330 | 47.2 | 81.9 | 192.4 | 0.00 | 330 / 0 / 0 / 0 | 3.62 |
| hard | pso | 330 | 330 | 51.1 | 86.2 | 202.6 | 0.00 | 330 / 0 / 0 / 0 | 3.63 |
| edge | baseline_greedy | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.00 |
| edge | greedy | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.00 |
| edge | hc | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.30 |
| edge | sa | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.30 |
| edge | tabu | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.30 |
| edge | ls | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.31 |
| edge | sa_ls | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.28 |
| edge | ga | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.31 |
| edge | aco | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.30 |
| edge | pso | 9 | 9 | 5.3 | 3.0 | 6.4 | 0.00 | 0 / 9 / 0 / 0 | 0.31 |
| all | baseline_greedy | 1000 | 1000 | 65.7 | 101.2 | 235.0 | 0.00 | 0 / 1000 / 0 / 0 | 0.09 |
| all | greedy | 1000 | 1000 | 31.6 | 43.2 | 101.8 | 0.00 | 976 / 9 / 12 / 3 | 0.27 |
| all | hc | 1000 | 1000 | 26.8 | 35.9 | 84.8 | 0.00 | 991 / 9 / 0 / 0 | 1.74 |
| all | sa | 1000 | 1000 | 26.7 | 35.8 | 84.6 | 0.00 | 990 / 9 / 1 / 0 | 1.75 |
| all | tabu | 1000 | 1000 | 27.0 | 36.5 | 86.2 | 0.00 | 990 / 9 / 1 / 0 | 1.75 |
| all | ls | 1000 | 1000 | 28.5 | 37.3 | 88.2 | 0.00 | 989 / 9 / 2 / 0 | 1.75 |
| all | sa_ls | 1000 | 1000 | 26.8 | 35.9 | 84.8 | 0.00 | 991 / 9 / 0 / 0 | 1.75 |
| all | ga | 1000 | 1000 | 29.0 | 39.3 | 92.7 | 0.00 | 989 / 9 / 0 / 2 | 1.75 |
| all | aco | 1000 | 1000 | 29.0 | 39.7 | 93.4 | 0.00 | 983 / 9 / 8 / 0 | 1.76 |
| all | pso | 1000 | 1000 | 31.3 | 42.3 | 99.6 | 0.00 | 983 / 9 / 6 / 2 | 1.76 |

"""Algorithm registry and a single ``solve`` entry point."""

import random
import time

from .construct import greedy_solve
from .decoder import decode
from .hybrid import local_search_only, sa_local_search
from .local_search import hill_climbing, simulated_annealing, tabu_search
from .model import DEFAULT_MAKESPAN_WEIGHT
from .population import ant_colony, genetic_algorithm, particle_swarm


def _greedy(prob, perm, rng, time_limit, **_):
    return perm, {}


ALGORITHMS = {
    "greedy": _greedy,
    "hc": hill_climbing,
    "sa": simulated_annealing,
    "tabu": tabu_search,
    "ls": local_search_only,
    "sa_ls": sa_local_search,
    "ga": genetic_algorithm,
    "aco": ant_colony,
    "pso": particle_swarm,
}

DESCRIPTIONS = {
    "greedy": "Greedy construction: next stop with max value per minute/km (rule portfolio)",
    "hc": "Stochastic hill climbing (greedy start)",
    "sa": "Simulated annealing (greedy start)",
    "tabu": "Tabu search (greedy start)",
    "ls": "Local search only: descent + perturbation restarts (ablation)",
    "sa_ls": "Simulated annealing + local search (descent at start, on new best, polish)",
    "ga": "Genetic algorithm, PMX + tournament",
    "aco": "Ant colony optimization",
    "pso": "Particle swarm optimization, random keys",
}


def default_time_limit(prob):
    """Search budget per case, seconds (scaled by --time-scale)."""
    if prob.S <= 8:
        return 0.3
    if prob.S <= 24:
        return 1.0
    return 2.0


def solve_problem(prob, algo="sa_ls", seed=0, time_limit=None, time_scale=1.0, start=None):
    """Run ``algo`` on a Problem. Returns (Decoded with routes, perm, info)."""
    rng = random.Random(seed)
    t0 = time.perf_counter()
    if time_limit is None:
        time_limit = default_time_limit(prob)
    time_limit *= time_scale
    perm = start if start is not None else greedy_solve(prob)
    if prob.n_vans and prob.work_tokens and algo != "greedy" and time_limit > 0:
        perm, info = ALGORITHMS[algo](prob, perm, rng, time_limit)
    else:
        info = {}
    res = decode(prob, perm, build=True)
    info.update(algorithm=algo, seed=seed, time_limit_s=time_limit,
                runtime_s=time.perf_counter() - t0, objective=res.objective,
                makespan_min=res.makespan, km=res.km, unmet=res.unmet)
    return res, perm, info


def solve(case, algo="sa_ls", seed=0, time_limit=None, time_scale=1.0,
          makespan_weight=DEFAULT_MAKESPAN_WEIGHT, replan_share=0.25):
    """Plan and execute a benchmark v2 case in real time (closures are
    revealed when they happen, then the rest is re-planned).
    Returns (solution with edge_ids, info)."""
    from .execute import RealTimeRun
    run = RealTimeRun(case, algo, seed, time_limit, time_scale, makespan_weight, replan_share)
    return run.run(), run.info

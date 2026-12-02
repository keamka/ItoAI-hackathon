"""Tune genetic-search settings with Bayesian optimisation and holdout checks."""

import argparse
import multiprocessing as mp
import os
import random
import shlex
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from itertools import product
from math import isfinite
from pathlib import Path

from bayesian_search import next_candidate
from benchmark import read_json, write_json
from genetic_solver import DEFAULT_PARAMETERS, DEFAULT_RESTARTS, MIN_TIME_LIMIT, SearchParameters
from scooter_solver import solve_with_fallback


SPACE = ((8, 16, 24), (120, 300, 480), (0.25, 0.5, 0.75), (4, 8, 12))
WARMUP = 4


def search_space():
    settings = {}
    coordinates = {}
    for population, stale, copy, restarts in product(*SPACE):
        parameters = SearchParameters(population, stale, copy)
        name = f"p{population}-s{stale}-c{copy:g}-r{restarts}"
        if (parameters, restarts) == (DEFAULT_PARAMETERS, DEFAULT_RESTARTS):
            name = "default"
        settings[name] = (parameters, restarts)
        coordinates[name] = tuple(
            (value - axis[0]) / (axis[-1] - axis[0])
            for value, axis in zip((population, stale, copy, restarts), SPACE)
        )
    return settings, coordinates


def sample_cases(case_dir, per_group, seed):
    """Draw disjoint samples by difficulty and period, excluding control cases."""
    groups = defaultdict(list)
    for path in sorted(case_dir.glob("*.json")):
        case = read_json(path)
        if case["difficulty"] != "edge":
            groups[case["difficulty"], case["period"]].append(path)
    if not groups:
        raise ValueError(f"No non-control cases in {case_dir}")
    rng = random.Random(seed)
    tuning, holdout = [], []
    for group, paths in sorted(groups.items()):
        if len(paths) < 2 * per_group:
            raise ValueError(f"{group} has fewer than {2 * per_group} cases")
        drawn = rng.sample(paths, 2 * per_group)
        tuning.extend(drawn[:per_group])
        holdout.extend(drawn[per_group:])
    return tuning, holdout


def evaluate_trial(task):
    name, path, budget, parameters, restarts = task
    started = time.perf_counter()
    case = read_json(path)
    try:
        _, result, method = solve_with_fallback(
            case, budget / restarts, restarts=restarts, paths="explicit",
            parameters=parameters,
        )
    except RuntimeError as exc:
        return name, {"case_id": case["id"], "complete": False, "error": str(exc)}
    return name, {
        "case_id": case["id"],
        "complete": result["complete"],
        "distance_km": result["distance_km"],
        "makespan_minutes": result["makespan_minutes"],
        "method": method,
        "runtime_seconds": time.perf_counter() - started,
    }


def summarise_trial(rows):
    complete = [row for row in rows if row["complete"]]
    return {
        "complete": len(complete),
        "cases": len(rows),
        "avg_distance_km": statistics.mean(r["distance_km"] for r in complete) if complete else None,
        "avg_makespan_minutes": statistics.mean(r["makespan_minutes"] for r in complete) if complete else None,
        "methods": dict(Counter(r["method"] for r in complete)),
        "results": sorted(rows, key=lambda row: row["case_id"]),
    }


def rank(summary):
    distance = summary["avg_distance_km"]
    makespan = summary["avg_makespan_minutes"]
    return (
        -summary["complete"],
        round(distance, 9) if distance is not None else float("inf"),
        round(makespan, 9) if makespan is not None else float("inf"),
    )


def recommend(winner, tuning, holdout):
    def complete_in_both(name):
        return all(table[name]["complete"] == table[name]["cases"] for table in (tuning, holdout))

    if complete_in_both(winner) and rank(holdout[winner]) < rank(holdout["default"]):
        return winner
    return "default" if complete_in_both("default") else None


def surrogate_scores(tuning):
    """Train on distance for complete trials, without favoring failed plans."""
    distances = [
        row["avg_distance_km"] for row in tuning.values()
        if row["complete"] == row["cases"]
    ]
    worst = max(distances, default=0.0)
    penalty = max(1.0, worst - min(distances, default=worst))
    return {
        name: (
            row["avg_distance_km"] if row["complete"] == row["cases"]
            else worst + penalty * (row["cases"] - row["complete"])
        )
        for name, row in tuning.items()
    }


def run_trials(pool, settings, paths, budget):
    tasks = [
        (name, path, budget, *config)
        for path in paths for name, config in settings.items()
    ]
    rows = defaultdict(list)
    for name, row in pool.imap_unordered(evaluate_trial, tasks, chunksize=1):
        rows[name].append(row)
    return {name: summarise_trial(rows[name]) for name in settings}


def batch_command(config, case_dir, budget, workers):
    parameters, restarts = config
    return shlex.join([
        "python3", "scooter_solver.py", "--cases", str(case_dir),
        "--output", "results/tuned", "--paths", "explicit", "--route-sheets",
        "--time-limit", str(budget / restarts), "--restarts", str(restarts),
        "--workers", str(workers), "--population-size", str(parameters.population_size),
        "--max-stale", str(parameters.max_stale),
        "--copy-parent-prob", str(parameters.copy_parent_prob),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument("--output", type=Path, default=Path("results/tuning_bayesian.json"))
    parser.add_argument("--trials", type=int, default=10,
                        help="total configurations including the default and warm-up")
    parser.add_argument("--case-budget", type=float, default=8.0,
                        help="nominal search seconds per case and chunking (shared by restarts)")
    parser.add_argument("--cases-per-group", type=int, default=1,
                        help="cases per difficulty/period group in each of tuning and holdout")
    parser.add_argument("--seed", type=int, default=42, help="sample selection seed")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 1) - 1))
    args = parser.parse_args()
    if args.cases_per_group < 1 or args.workers < 1:
        parser.error("--cases-per-group and --workers must be positive")
    settings, coordinates = search_space()
    if not WARMUP < args.trials <= len(settings):
        parser.error(f"--trials must be between {WARMUP + 1} and {len(settings)}")
    min_budget = MIN_TIME_LIMIT * max(restarts for _, restarts in settings.values())
    if not isfinite(args.case_budget) or args.case_budget < min_budget:
        parser.error(f"--case-budget must be finite and at least {min_budget:g} seconds")
    try:
        tuning_paths, holdout_paths = sample_cases(args.cases, args.cases_per_group, args.seed)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"Bayesian tuning: {args.trials} of {len(settings)} settings on "
          f"{len(tuning_paths)} cases with {args.workers} workers.", flush=True)
    tuning = {}
    with mp.get_context("spawn").Pool(args.workers) as pool:
        for i in range(args.trials):
            name = ("default" if i == 0 else
                    next_candidate(coordinates, surrogate_scores(tuning), warmup=WARMUP))
            print(f"  {i + 1}/{args.trials}: {name}", flush=True)
            tuning.update(run_trials(pool, {name: settings[name]}, tuning_paths, args.case_budget))
        winner = min(tuning, key=lambda name: rank(tuning[name]))
        print(f"Tuning winner: {winner}. Checking holdout ({len(holdout_paths)} cases).",
              flush=True)
        finalists = {name: settings[name] for name in ("default", winner)}
        holdout = run_trials(pool, finalists, holdout_paths, args.case_budget)

    recommended = recommend(winner, tuning, holdout)
    command = (batch_command(settings[recommended], args.cases, args.case_budget, args.workers)
               if recommended is not None else None)
    write_json(args.output, {
        "strategy": "gaussian_process_expected_improvement",
        "warmup_trials": WARMUP,
        "search_space": dict(zip(("population_size", "max_stale", "copy_parent_prob", "restarts"), SPACE)),
        "trial_order": list(tuning),
        "path_mode": "explicit",
        "sample_seed": args.seed,
        "case_budget_seconds_per_chunking": args.case_budget,
        "workers": args.workers,
        "trials": {name: {**asdict(settings[name][0]), "restarts": settings[name][1]}
                   for name in tuning},
        "tuning": tuning,
        "tuning_winner": winner,
        "holdout": holdout,
        "recommended": recommended,
        "batch_command": command,
    })
    print(f"Recommended: {recommended}. Results: {args.output}")
    if command:
        print(command)
    return 0 if recommended is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())

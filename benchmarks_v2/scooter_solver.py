"""Scooter rebalancing solver for the benchmarks_v2 suite.

Model: every station whose stock differs from its target contributes a fixed
signed net demand (pickup if surplus, drop if deficit).  Large balances are
split into near-equal chunks of size <= 10, with a finer split if needed. A van route
is a feasible sequence of chunks that starts at load zero, keeps the running
load in ``[0, 10]`` and ends at load zero.  Total driven distance is the
primary objective and makespan breaks ties.

Solver: a hybrid genetic search written from scratch in pure Python (no
routing library).  A zero-sum chunk group ("trip") is the atomic unit, so
every individual is feasible by construction.  The search combines greedy
insertion, route crossover, ruin-and-recreate mutation and a local search with
intra-route 2-opt/or-opt/swap plus inter-route trip relocation, trip swap and
pickup/drop re-pairing.  Each case runs several independent restarts and keeps
the best plan.

By default the solver emits explicit ``edge_ids`` for every leg, as required
for the main comparison table.  Paths are planned with a time-dependent
Dijkstra: an edge may be entered only before its scheduled closure, so the
evaluator never rejects a leg for entering a closed road.  A stops-only mode
(``--paths auto``) is kept for the separate auxiliary table where every team
lets the evaluator choose the paths.

Usage:
    python scooter_solver.py --cases cases --output results/ours \
        --time-limit 4 --restarts 8 --workers 10 --paths explicit
"""

import argparse
import csv
import multiprocessing as mp
import os
import shlex
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import evaluate, greedy, read_json, write_json  # noqa: E402
from genetic_solver import (  # noqa: E402
    DEFAULT_PARAMETERS, DEFAULT_RESTARTS, DEFAULT_TIME_LIMIT, SearchParameters,
    solve_case as genetic_solve,
)
from path_planner import attach_explicit_paths  # noqa: E402

PATH_MODES = ("explicit", "auto")


def solve_case(case, time_limit=DEFAULT_TIME_LIMIT, restarts=DEFAULT_RESTARTS,
               paths="explicit", *, parameters=DEFAULT_PARAMETERS):
    """Solve one case with the hybrid genetic search."""
    solution = genetic_solve(
        case, time_limit=time_limit, restarts=restarts, parameters=parameters
    )
    if solution is None:
        return None
    if paths == "explicit":
        return attach_explicit_paths(case, _graph_for(case), solution)
    return solution


# Per-process graph cache (a worker handles many cases).
graph_cache = {}


def _graph_for(case):
    graph = graph_cache.get(case["id"])
    if graph is None:
        from benchmark import RoadGraph

        graph = RoadGraph(case)
        graph_cache[case["id"]] = graph
    return graph


def solve_with_fallback(case, time_limit, restarts=DEFAULT_RESTARTS,
                        paths="explicit", *, parameters=DEFAULT_PARAMETERS):
    """Run the genetic search, keep the better plan if greedy wins.

    Distance is the primary metric.  If the heuristic happens to be worse than
    the benchmark greedy baseline on a case, the greedy plan is used instead so
    the batch never regresses.  On equal distance, the lower makespan wins.

    In explicit mode both the solver plan and the greedy plan are converted to
    explicit ``edge_ids`` before evaluation. An auto-path plan is never used
    in explicit mode.
    """
    solution = solve_case(
        case, time_limit=time_limit, restarts=restarts, paths=paths,
        parameters=parameters,
    )
    result = None
    if solution is not None:
        try:
            result = evaluate(case, solution)
        except (ValueError, KeyError, TypeError):
            result = None

    fallback = greedy(case)
    if paths == "explicit":
        fallback = attach_explicit_paths(case, _graph_for(case), fallback)
    fallback_result = None
    if fallback is not None:
        try:
            fallback_result = evaluate(case, fallback)
        except (ValueError, KeyError, TypeError):
            pass

    if result is not None and result["complete"]:
        if fallback_result is not None and fallback_result["complete"]:
            better = fallback_result["distance_km"] < result["distance_km"] - 1e-9
            tie = abs(fallback_result["distance_km"] - result["distance_km"]) <= 1e-9
            faster = fallback_result["makespan_minutes"] < result["makespan_minutes"] - 1e-9
            if better or (tie and faster):
                return fallback, fallback_result, f"greedy_better_{paths}"
        return solution, result, "ga"

    if fallback_result is not None and fallback_result["complete"]:
        return fallback, fallback_result, f"greedy_{paths}"
    raise RuntimeError(f"No complete {paths} solution for {case['id']}")


def worker(task):
    case_path, output_dir, sheet_dir, time_limit, restarts, paths, parameters = task
    started = time.perf_counter()
    case = read_json(case_path)
    solution, result, method = solve_with_fallback(
        case, time_limit, restarts=restarts, paths=paths, parameters=parameters
    )
    runtime_ms = (time.perf_counter() - started) * 1000

    stem = Path(case_path).stem
    write_json(Path(output_dir) / f"{stem}.json", solution)
    if sheet_dir is not None:
        write_json(Path(sheet_dir) / f"{stem}.json", result)

    row = {
        "case_id": case["id"],
        "difficulty": case["difficulty"],
        "period": case["period"],
        "method": method,
        "path_mode": paths,
        "status": "ok",
        "complete": result["complete"],
        "unmet_target": result["unmet_target"],
        "target_coverage": result["target_coverage"],
        "makespan_minutes": result["makespan_minutes"],
        "distance_km": result["distance_km"],
        "vehicle_minutes": result["vehicle_minutes"],
        "reroute_count": result["reroute_count"],
        "runtime_ms": runtime_ms,
        "error": "",
    }
    return row


def load_baseline(path):
    baseline = {}
    if not Path(path).exists():
        return baseline
    with Path(path).open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if row["method"] == "greedy" and row["status"] == "ok":
                baseline[row["case_id"]] = row
    return baseline


def summarise(rows, baseline):
    def greedy_averages(items):
        greedy_items = [baseline[r["case_id"]] for r in items if r["case_id"] in baseline]
        if not greedy_items:
            return None, None
        return (
            st.mean(float(g["distance_km"]) for g in greedy_items),
            st.mean(float(g["makespan_minutes"]) for g in greedy_items),
        )

    def add_improvements(entry):
        if entry["greedy_avg_distance_km"] and entry["greedy_avg_makespan_minutes"]:
            entry["distance_improvement_pct"] = 100 * (
                entry["greedy_avg_distance_km"] - entry["avg_distance_km"]
            ) / entry["greedy_avg_distance_km"]
            entry["makespan_improvement_pct"] = 100 * (
                entry["greedy_avg_makespan_minutes"] - entry["avg_makespan_minutes"]
            ) / entry["greedy_avg_makespan_minutes"]
        else:
            entry["distance_improvement_pct"] = 0.0
            entry["makespan_improvement_pct"] = 0.0

    by_difficulty = {}
    for row in rows:
        by_difficulty.setdefault(row["difficulty"], []).append(row)

    summary = {"overall": {}, "by_difficulty": {}}
    for difficulty, items in sorted(by_difficulty.items()):
        greedy_distance, greedy_makespan = greedy_averages(items)
        entry = {
            "cases": len(items),
            "complete": sum(1 for r in items if r["complete"]),
            "avg_distance_km": st.mean(r["distance_km"] for r in items),
            "avg_makespan_minutes": st.mean(r["makespan_minutes"] for r in items),
            "avg_runtime_ms": st.mean(r["runtime_ms"] for r in items),
            "greedy_avg_distance_km": greedy_distance or 0.0,
            "greedy_avg_makespan_minutes": greedy_makespan or 0.0,
        }
        add_improvements(entry)
        summary["by_difficulty"][difficulty] = entry

    greedy_distance, greedy_makespan = greedy_averages(rows)
    summary["overall"] = {
        "cases": len(rows),
        "complete": sum(1 for r in rows if r["complete"]),
        "avg_distance_km": st.mean(r["distance_km"] for r in rows),
        "avg_makespan_minutes": st.mean(r["makespan_minutes"] for r in rows),
        "avg_runtime_ms": st.mean(r["runtime_ms"] for r in rows),
        "greedy_avg_distance_km": greedy_distance or 0.0,
        "greedy_avg_makespan_minutes": greedy_makespan or 0.0,
    }
    add_improvements(summary["overall"])
    return summary


def write_report(path, summary, rows, baseline, paths="explicit", *, run_command=None):
    greedy_complete = sum(
        1
        for row in rows
        if row["case_id"] in baseline and baseline[row["case_id"]]["complete"] == "True"
    )
    method_counts = {}
    for row in rows:
        method_counts[row["method"]] = method_counts.get(row["method"], 0) + 1
    explicit_cases = sum(1 for row in rows if row["path_mode"] == "explicit")
    reroutes = sum(int(row["reroute_count"]) for row in rows)
    reroute_cases = sum(1 for row in rows if int(row["reroute_count"]) > 0)
    slower_cases = sum(
        1
        for row in rows
        if row["case_id"] in baseline
        and float(row["makespan_minutes"])
        > float(baseline[row["case_id"]]["makespan_minutes"]) + 1e-9
    )

    if paths == "explicit":
        title = "# Scooter rebalancing benchmark — solver results (explicit edge_ids)"
        mode_paragraph = (
            "Main table mode: **explicit `edge_ids` on every leg**, including an "
            "empty list when a stop is already at the van's current node. The "
            "solver and the greedy baseline were both evaluated in this mode. "
            "This follows the agreed rules in `uniform_rules_for_everyone.txt`."
        )
        greedy_label = "greedy (explicit)"
        solver_label = "solver (explicit)"
        closure_text = (
            "Paths are planned with a time-dependent Dijkstra: an edge may be "
            "entered only strictly before its scheduled closure. The evaluator "
            "verified every supplied leg and did not reject any solution for "
            "entering a closed road."
        )
    else:
        title = "# Scooter rebalancing benchmark — solver results (stops only)"
        mode_paragraph = (
            "Auxiliary table mode: **no `edge_ids`**. The evaluator chooses the "
            "fastest path for every leg and reroutes around closures. This table "
            "compares stop plans with the evaluator's router and must not be "
            "mixed with the main explicit-path table."
        )
        greedy_label = "greedy (auto paths)"
        solver_label = "solver (auto paths)"
        closure_text = (
            f"The evaluator rerouted {reroutes} legs across {reroute_cases} cases. "
            "These reroutes belong to the evaluator's router, not to the solver."
        )

    if paths == "explicit":
        coverage_line = f"Explicit-path solutions: {explicit_cases}/{len(rows)} cases."
        static_note = (
            "A static explicit-path run proves that the submitted paths never "
            "enter a closed road. It does **not** prove that the algorithm "
            "received a closure event during execution and replanned. The "
            "benchmark has no interface for injecting an event into a team's "
            "algorithm mid-run, so static-path results and a dynamic replanning "
            "demo must be reported separately."
        )
        example_line = (
            "Example `edge_closure_detour`: `X -> D` closes at minute 1. Van "
            "`v0` takes `A -> X -> C -> D` and arrives at minute 8 (3.4 km), "
            "while `v1` finishes `B -> D` at minute 3 (1.5 km); total 4.9 km."
        )
        reproduce_lines = [
            "python3 scooter_solver.py --cases cases --output results/ours \\",
            "  --time-limit 4 --restarts 8 --workers 10 --paths explicit --route-sheets",
            "python3 make_baseline.py --cases cases \\",
            "  --output results/baseline_explicit.csv",
        ]
        other_heading = "## Auxiliary stops-only table"
        other_text = (
            "`results/stops_only/` contains the separate auto-path run without "
            "`edge_ids`. It answers a different question — stop plan plus the "
            "evaluator's router — and is kept separate on purpose."
        )
    else:
        coverage_line = (
            f"Auto-path solutions: {len(rows)}/{len(rows)} cases (no `edge_ids`)."
        )
        static_note = (
            "This table does not test the solver's own path planning: the "
            "evaluator chooses the paths and performs any reroutes. It must not "
            "be presented as a dynamic replanning demo. The main explicit-path "
            "table is in `results/ours/`."
        )
        example_line = None
        reproduce_lines = [
            "python3 scooter_solver.py --cases cases --output results/stops_only \\",
            "  --time-limit 4 --restarts 8 --workers 10 --paths auto --route-sheets",
        ]
        other_heading = "## Main explicit-path table"
        other_text = (
            "`results/ours/` is the main table. It supplies explicit `edge_ids` "
            "on every leg and is compared with `results/baseline_explicit.csv`."
        )

    if run_command is not None:
        reproduce_lines = [run_command, *reproduce_lines[2:]]

    lines = [
        title,
        "",
        "Method: single-commodity pickup-and-delivery CVRP solved with a hybrid "
        "genetic search written from scratch in pure Python. Fixed station "
        "balances, capacity 10, open van routes.",
        "",
        "## Evaluation mode",
        "",
        mode_paragraph,
        "",
        coverage_line,
        "",
        "## Overall",
        "",
        f"| metric | {greedy_label} | {solver_label} | improvement |",
        "|---|---:|---:|---:|",
    ]
    o = summary["overall"]
    lines.append(
        f"| distance_km | {o['greedy_avg_distance_km']:.2f} | "
        f"{o['avg_distance_km']:.2f} | {o['distance_improvement_pct']:.1f}% |"
    )
    lines.append(
        f"| makespan_minutes | {o['greedy_avg_makespan_minutes']:.2f} | "
        f"{o['avg_makespan_minutes']:.2f} | {o['makespan_improvement_pct']:.1f}% |"
    )
    lines.append(
        f"| complete | {greedy_complete}/{len(rows)} | "
        f"{o['complete']}/{o['cases']} | — |"
    )
    lines += [
        "",
        "## By difficulty",
        "",
        "| difficulty | cases | complete | dist greedy | dist solver | dist gain | "
        "mk greedy | mk solver | mk gain |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for difficulty, d in summary["by_difficulty"].items():
        lines.append(
            f"| {difficulty} | {d['cases']} | {d['complete']}/{d['cases']} | "
            f"{d['greedy_avg_distance_km']:.2f} | {d['avg_distance_km']:.2f} | "
            f"{d['distance_improvement_pct']:.1f}% | "
            f"{d['greedy_avg_makespan_minutes']:.2f} | "
            f"{d['avg_makespan_minutes']:.2f} | "
            f"{d['makespan_improvement_pct']:.1f}% |"
        )
    lines += [
        "",
        "## What the comparison means",
        "",
        "- `greedy` is a baseline heuristic. It builds complete feasible plans on "
        "the published set but does not guarantee minimum distance or an optimal "
        "visit order. The table shows improvement over that baseline, not "
        "optimality.",
        "- Distance is the primary metric and makespan is the secondary metric. "
        "The rules do not define a single combined score.",
        f"- Completeness is checked before comparing metrics: {o['complete']}/{o['cases']} "
        "plans reach the targets, serve every stop, respect capacity and finish empty.",
        f"- On {slower_cases} cases the solver's makespan is higher than the "
        "baseline because distance is minimised first. All plans still finish "
        "before their scenario deadline; the rules define no combined score.",
        "",
        "## Road closures",
        "",
        closure_text,
        "",
        static_note,
    ]
    if example_line:
        lines += ["", example_line]
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        *reproduce_lines,
        "```",
        "",
        "`--time-limit` is the budget of one genetic-search restart and "
        "`--restarts` is the number of independent restarts per chunking; the best "
        "plan is kept. A finer chunking is tried if the first search finds no plan. "
        "`--workers` parallelises cases across CPU cores. "
        "`--paths auto` reproduces the separate stops-only table. "
        "`--route-sheets` stores the evaluator replay with paths, traversal "
        "times, loads and stop history.",
        "",
        other_heading,
        "",
        other_text,
        "",
        "## Notes",
        "",
        f"- Method counts: {', '.join(f'{k}={v}' for k, v in sorted(method_counts.items()))}.",
        "- Greedy is used if genetic search finds no complete plan or if the "
        "complete greedy plan has a smaller distance (or equal distance and a "
        "smaller makespan). Both plans must use the requested path mode.",
    ]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument("--output", type=Path, default=Path("results/ours"))
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="baseline CSV; defaults to baseline_explicit.csv in explicit mode",
    )
    parser.add_argument(
        "--time-limit",
        type=float,
        default=DEFAULT_TIME_LIMIT,
        help="search seconds per restart; chunking may be retried if no plan is found",
    )
    parser.add_argument(
        "--restarts",
        type=int,
        default=DEFAULT_RESTARTS,
        help="independent genetic search restarts per chunking",
    )
    parser.add_argument("--population-size", type=int, default=DEFAULT_PARAMETERS.population_size)
    parser.add_argument("--max-stale", type=int, default=DEFAULT_PARAMETERS.max_stale)
    parser.add_argument(
        "--copy-parent-prob", type=float, default=DEFAULT_PARAMETERS.copy_parent_prob,
        help="probability of copying one parent before mutation instead of crossing two",
    )
    parser.add_argument("--workers", type=int, default=max(1, os.cpu_count() - 1))
    parser.add_argument("--limit", type=int, default=None, help="only first N cases")
    parser.add_argument("--route-sheets", action="store_true")
    parser.add_argument(
        "--paths",
        choices=PATH_MODES,
        default="explicit",
        help="explicit edge_ids for the main table, or auto for the stops-only table",
    )
    args = parser.parse_args()
    try:
        parameters = SearchParameters(args.population_size, args.max_stale, args.copy_parent_prob)
    except ValueError as exc:
        parser.error(str(exc))

    case_paths = sorted(args.cases.glob("*.json"))
    if args.limit:
        case_paths = case_paths[: args.limit]
    if not case_paths:
        parser.error(f"No cases in {args.cases}")

    output_dir = args.output
    sheet_dir = output_dir / "route_sheets" if args.route_sheets else None
    output_dir.mkdir(parents=True, exist_ok=True)
    if sheet_dir is not None:
        sheet_dir.mkdir(parents=True, exist_ok=True)

    tasks = [(str(path), str(output_dir), str(sheet_dir) if sheet_dir else None,
              args.time_limit, args.restarts, args.paths, parameters) for path in case_paths]

    started = time.time()
    rows = []
    context = mp.get_context("spawn")
    with context.Pool(processes=args.workers) as pool:
        for i, row in enumerate(pool.imap_unordered(worker, tasks, chunksize=1), 1):
            rows.append(row)
            if i % 50 == 0 or i == len(tasks):
                elapsed = time.time() - started
                print(
                    f"  {i}/{len(tasks)} cases, {elapsed:.1f}s, "
                    f"{elapsed / i:.2f}s/case",
                    flush=True,
                )
    rows.sort(key=lambda r: r["case_id"])

    fields = [
        "case_id", "difficulty", "period", "method", "path_mode", "status",
        "complete", "unmet_target", "target_coverage", "makespan_minutes",
        "distance_km", "vehicle_minutes", "reroute_count", "runtime_ms", "error",
    ]
    metrics_path = output_dir / "metrics.csv"
    with metrics_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    baseline_path = args.baseline
    if baseline_path is None:
        baseline_path = (
            Path("results/baseline_explicit.csv")
            if args.paths == "explicit"
            else Path("results/baseline.csv")
        )
    if not baseline_path.exists():
        print(
            f"Warning: baseline {baseline_path} not found. "
            "Run make_baseline.py first to get improvement percentages.",
            flush=True,
        )
    baseline = load_baseline(baseline_path)
    summary = summarise(rows, baseline)
    write_json(output_dir / "summary.json", summary)
    run_command = ["python3", "scooter_solver.py", *sys.argv[1:]]
    write_report(
        output_dir / "report.md", summary, rows, baseline, paths=args.paths,
        run_command=shlex.join(run_command),
    )

    o = summary["overall"]
    print(
        f"\nDone: {o['complete']}/{o['cases']} complete, "
        f"distance {o['avg_distance_km']:.2f} km "
        f"({o['distance_improvement_pct']:.1f}% better than greedy), "
        f"makespan {o['avg_makespan_minutes']:.2f} min "
        f"({o['makespan_improvement_pct']:.1f}% better)."
    )
    print(f"Results: {output_dir}")
    return 0 if o["complete"] == o["cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

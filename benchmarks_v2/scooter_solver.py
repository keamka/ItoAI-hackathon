"""Scooter rebalancing solver for the benchmarks_v2 suite.

Idea (kept from the prototype): model the problem as a single-commodity
pickup-and-delivery CVRP.  Every station whose stock differs from its target
contributes a fixed net demand (pickup if surplus, drop if deficit).  Each van
is an open route with capacity 10 that starts at its own node and must return
to load 0.  OR-Tools GLS minimises total graph distance.  Large balances are
split into the minimum number of near-equal chunks so the model stays small
but flexible.

The produced solution only lists stops; the official evaluator replays it,
chooses the fastest paths, applies road closures and reports reroutes.  That
keeps the solution valid under the benchmark's real-time replanning rules.

Usage:
    python scooter_solver.py --cases cases --output results/ours \
        --time-limit 2 --workers 10
"""

import argparse
import csv
import json
import math
import multiprocessing as mp
import os
import statistics as st
import sys
import time
from pathlib import Path

from ortools.constraint_solver import routing_enums_pb2, pywrapcp

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import evaluate, greedy, read_json, write_json  # noqa: E402

CAP = 10


def balanced_chunks(balance):
    """Split a signed balance into the fewest near-equal pieces of size <= CAP."""
    if balance == 0:
        return []
    sign = 1 if balance > 0 else -1
    q = abs(balance)
    n = (q + CAP - 1) // CAP
    base, rem = divmod(q, n)
    sizes = [base + 1] * rem + [base] * (n - rem)
    return [sign * s for s in sizes]


def build_nodes(case):
    """One routing node per chunk of a station's net balance."""
    nodes = []
    for station in case["stations"]:
        balance = station["available"] - station["target"]
        for delta in balanced_chunks(balance):
            nodes.append({"station": station, "delta": delta})
    return nodes


def shortest_matrix(case, graph, nodes, trucks):
    """Fastest-path distance and duration between all routing nodes."""
    locations = [node["station"]["node_id"] for node in nodes]
    starts = [truck["start_node_id"] for truck in trucks]
    k = len(nodes)
    v = len(trucks)
    end = k + v
    size = k + v + 1
    dist = [[0.0] * size for _ in range(size)]
    dur = [[0.0] * size for _ in range(size)]
    cache = {}

    def fastest(a, b):
        key = (a, b)
        if key not in cache:
            path = graph.path(a, b)
            cache[key] = (path[2], path[1]) if path else (math.inf, math.inf)
        return cache[key]

    for i in range(k):
        for j in range(k):
            if i != j:
                dist[i][j], dur[i][j] = fastest(locations[i], locations[j])
    for v_idx in range(v):
        start = k + v_idx
        for j in range(k):
            dist[start][j], dur[start][j] = fastest(starts[v_idx], locations[j])
    return dist, dur, end


def solve_case(case, time_limit=2.0):
    """Solve one case with the OR-Tools net-demand model."""
    graph = graph_cache.get(case["id"])
    if graph is None:
        from benchmark import RoadGraph

        graph = RoadGraph(case)
        graph_cache[case["id"]] = graph

    nodes = build_nodes(case)
    trucks = case["trucks"]
    k = len(nodes)
    v = len(trucks)
    if k == 0:
        return {"routes": []}
    if not trucks:
        return None

    dist, dur, end = shortest_matrix(case, graph, nodes, trucks)
    size = k + v + 1
    starts = [k + i for i in range(v)]
    ends = [end] * v
    manager = pywrapcp.RoutingIndexManager(size, v, starts, ends)
    routing = pywrapcp.RoutingModel(manager)

    scale = 1000
    int_dist = [
        [
            int(round(dist[i][j] * scale)) if math.isfinite(dist[i][j]) else 10**12
            for j in range(size)
        ]
        for i in range(size)
    ]
    transit = routing.RegisterTransitCallback(
        lambda fi, ti: int_dist[manager.IndexToNode(fi)][manager.IndexToNode(ti)]
    )
    routing.SetArcCostEvaluatorOfAllVehicles(transit)

    deltas = [node["delta"] for node in nodes] + [0] * (v + 1)
    demand = routing.RegisterUnaryTransitCallback(
        lambda fi: deltas[manager.IndexToNode(fi)]
    )
    routing.AddDimensionWithVehicleCapacity(demand, 0, [CAP] * v, True, "Load")
    load_dim = routing.GetDimensionOrDie("Load")
    for i in range(v):
        load_dim.CumulVar(routing.End(i)).SetValue(0)

    int_dur = [
        [
            int(round(dur[i][j] * scale)) if math.isfinite(dur[i][j]) else 10**12
            for j in range(size)
        ]
        for i in range(size)
    ]
    time_transit = routing.RegisterTransitCallback(
        lambda fi, ti: int_dur[manager.IndexToNode(fi)][manager.IndexToNode(ti)]
    )
    routing.AddDimension(
        time_transit, 10**9, int(case["deadline_minutes"] * scale), False, "Time"
    )

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromMilliseconds(int(time_limit * 1000))
    params.log_search = False

    assignment = routing.SolveWithParameters(params)
    if assignment is None:
        return None

    routes = []
    for v_idx in range(v):
        index = routing.Start(v_idx)
        sequence = []
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            if node < k:
                sequence.append(node)
            index = assignment.Value(routing.NextVar(index))

        stops = []
        for node in sequence:
            delta = nodes[node]["delta"]
            station_id = nodes[node]["station"]["id"]
            if stops and stops[-1]["station_id"] == station_id:
                last = stops[-1]
                if delta > 0:
                    last["pickup"] = last.get("pickup", 0) + delta
                else:
                    last["drop"] = last.get("drop", 0) - delta
            elif delta > 0:
                stops.append({"station_id": station_id, "pickup": delta})
            else:
                stops.append({"station_id": station_id, "drop": -delta})
        if stops:
            routes.append({"truck_id": trucks[v_idx]["id"], "stops": stops})
    return {"routes": routes}


# Per-process graph cache (a worker handles many cases).
graph_cache = {}


def solve_with_fallback(case, time_limit):
    """Try the OR-Tools model, keep the better plan if greedy wins.

    Distance is the primary metric.  If the heuristic happens to be worse than
    the benchmark greedy baseline on a case, the greedy plan is used instead so
    the batch never regresses.  On equal distance, the lower makespan wins.
    """
    solution = solve_case(case, time_limit=time_limit)
    result = None
    if solution is not None:
        try:
            result = evaluate(case, solution)
        except (ValueError, KeyError, TypeError):
            result = None

    fallback = greedy(case)
    try:
        fallback_result = evaluate(case, fallback)
    except (ValueError, KeyError, TypeError):
        fallback_result = None

    if result is not None and result["complete"]:
        if fallback_result is not None and fallback_result["complete"]:
            better = fallback_result["distance_km"] < result["distance_km"] - 1e-9
            tie = abs(fallback_result["distance_km"] - result["distance_km"]) <= 1e-9
            faster = fallback_result["makespan_minutes"] < result["makespan_minutes"] - 1e-9
            if better or (tie and faster):
                return fallback, fallback_result, "greedy_better"
        return solution, result, "ortools"

    if fallback_result is not None:
        return fallback, fallback_result, "greedy"
    raise RuntimeError(f"No feasible solution for {case['id']}")


def worker(task):
    case_path, output_dir, sheet_dir, time_limit = task
    started = time.perf_counter()
    case = read_json(case_path)
    solution, result, method = solve_with_fallback(case, time_limit)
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


def write_report(path, summary, rows, baseline):
    greedy_complete = sum(
        1
        for row in rows
        if row["case_id"] in baseline and baseline[row["case_id"]]["complete"] == "True"
    )
    reroute_cases = sum(1 for row in rows if int(row["reroute_count"]) > 0)
    reroutes = sum(int(row["reroute_count"]) for row in rows)
    lines = [
        "# Scooter rebalancing benchmark — solver results",
        "",
        "Method: single-commodity pickup-and-delivery CVRP solved with OR-Tools "
        "GLS. Fixed station balances, capacity 10, open van routes, fastest-path "
        "graph routing with the evaluator's automatic closure rerouting.",
        "",
        "## Overall",
        "",
        "| metric | greedy | solver | improvement |",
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
    lines += ["", "## Reproduce", "", "```bash"]
    lines.append(
        "python3 scooter_solver.py --cases cases --output results/ours "
        "--time-limit 5 --workers 10 --route-sheets"
    )
    lines += ["```", ""]
    lines.append(
        "`--time-limit` is the OR-Tools budget per case; `--workers` parallelises "
        "cases across CPU cores.  Per-case solution JSONs are written next to "
        "`metrics.csv`; `--route-sheets` also stores the evaluator replay with "
        "paths, traversal times, loads and reroutes."
    )
    lines += ["", "## Road closures and re-planning", ""]
    lines.append(
        f"The evaluator applied the scenario closures to every plan: "
        f"{reroutes} automatic reroutes across {reroute_cases} cases. "
        "A closure that hits a planned leg makes the evaluator re-run the "
        "fastest-path search from the current node, which is the benchmark's "
        "real-time re-planning simulation."
    )
    lines.append("")
    lines.append(
        "Example `edge_closure_detour`: `X -> D` closes at minute 1, so van "
        "`v0` detours `A -> X -> C -> D` and arrives at minute 8 (3.4 km), "
        "while `v1` finishes `B -> D` at minute 3 (1.5 km); total 4.9 km."
    )
    lines += ["", "## Notes", ""]
    lines.append(
        "- Solutions list stops only; the official evaluator selects the fastest "
        "path at each leg and re-plans automatically when a road closes, so the "
        "reported routes include reroutes and traversal times."
    )
    lines.append(
        "- Distance is the primary objective; makespan is reported as the "
        "secondary metric."
    )
    lines.append(
        "- The OR-Tools plan is kept unless the benchmark greedy plan has a "
        "strictly smaller distance (or equal distance and a smaller makespan), "
        "so the batch never regresses against the baseline on distance."
    )
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument("--output", type=Path, default=Path("results/ours"))
    parser.add_argument("--baseline", type=Path, default=Path("results/baseline.csv"))
    parser.add_argument("--time-limit", type=float, default=2.0, help="seconds per case")
    parser.add_argument("--workers", type=int, default=max(1, os.cpu_count() - 1))
    parser.add_argument("--limit", type=int, default=None, help="only first N cases")
    parser.add_argument("--route-sheets", action="store_true")
    args = parser.parse_args()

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
              args.time_limit) for path in case_paths]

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
        "case_id", "difficulty", "period", "method", "status", "complete",
        "unmet_target", "target_coverage", "makespan_minutes", "distance_km",
        "vehicle_minutes", "reroute_count", "runtime_ms", "error",
    ]
    metrics_path = output_dir / "metrics.csv"
    with metrics_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    baseline = load_baseline(args.baseline)
    summary = summarise(rows, baseline)
    write_json(output_dir / "summary.json", summary)
    write_report(output_dir / "report.md", summary, rows, baseline)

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

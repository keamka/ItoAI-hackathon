"""Build the greedy baseline in the explicit ``edge_ids`` evaluation mode.

The published ``results/baseline.csv`` was produced without ``edge_ids``, so it
belongs to the auxiliary stops-only table.  The main comparison table requires
both sides to submit explicit paths.  This script takes the official greedy
stop plan, attaches closure-aware explicit paths, and evaluates it with the
official evaluator.
"""

import argparse
import csv
import time
from pathlib import Path

from benchmark import RoadGraph, evaluate, greedy, read_json, write_json
from path_planner import attach_explicit_paths

FIELDS = [
    "case_id", "difficulty", "period", "method", "path_mode", "status",
    "complete", "unmet_target", "target_coverage", "makespan_minutes",
    "distance_km", "vehicle_minutes", "reroute_count", "runtime_ms", "error",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument(
        "--output", type=Path, default=Path("results/baseline_explicit.csv")
    )
    parser.add_argument("--solutions", type=Path)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    paths = sorted(args.cases.glob("*.json"))
    if args.limit:
        paths = paths[: args.limit]
    if not paths:
        parser.error(f"No cases in {args.cases}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.solutions is not None:
        args.solutions.mkdir(parents=True, exist_ok=True)

    failures = 0
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for i, path in enumerate(paths, 1):
            case = read_json(path)
            started = time.perf_counter()
            row = {
                "case_id": case["id"],
                "difficulty": case["difficulty"],
                "period": case["period"],
                "method": "greedy",
                "path_mode": "explicit",
            }
            try:
                solution = attach_explicit_paths(
                    case, RoadGraph(case), greedy(case)
                )
                if solution is None:
                    raise ValueError("no explicit path under closures")
                result = evaluate(case, solution)
                row.update(result, status="ok")
                if args.solutions is not None:
                    write_json(
                        args.solutions / f"{case['id']}.greedy.json", solution
                    )
            except (ValueError, KeyError, TypeError) as error:
                failures += 1
                row.update(status="error", error=str(error))
            row["runtime_ms"] = (time.perf_counter() - started) * 1000
            writer.writerow(row)
            if i % 100 == 0 or i == len(paths):
                print(f"  {i}/{len(paths)} cases", flush=True)

    print(f"{len(paths)} cases, {failures} errors -> {args.output}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

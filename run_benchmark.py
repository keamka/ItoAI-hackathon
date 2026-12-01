"""Run all algorithms on the benchmark corpus; every solution is checked by the
official evaluator (benchmarks/benchmark.py).

    python run_benchmark.py                          # all cases, all algorithms
    python run_benchmark.py --algos greedy sa --step 10 --time-scale 0.5
    python run_benchmark.py --seeds 1 2 3 --step 20  # spread over algorithm seeds
"""

import argparse
import csv
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "benchmarks"))
import benchmark as B  # noqa: E402

from solver.algorithms import ALGORITHMS, DESCRIPTIONS, solve  # noqa: E402

FIELDS = ["case_id", "difficulty", "period", "method", "seed", "status", "unmet_target",
          "uncollected", "target_coverage", "collection_coverage", "distance_km",
          "vehicle_minutes", "makespan_min", "score", "lower_bound_unmet", "runtime_ms", "error"]


def run_one(job):
    path, algo, seed, scale, sol_dir = job
    case = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    row = {"case_id": case["id"], "difficulty": case["difficulty"], "period": case["period"],
           "method": algo, "seed": seed}
    t = time.perf_counter()
    try:
        if algo == "baseline_greedy":
            sol, info = B.greedy(case), {}
        elif algo == "no_op":
            sol, info = {"routes": []}, {}
        else:
            sol, info = solve(case, algo, seed=seed, time_scale=scale)
        m = B.evaluate(case, sol)  # raises on any infeasibility
        row.update({k: v for k, v in m.items() if k != "routes"})
        row["makespan_min"] = max((r["minutes"] for r in m["routes"]), default=0.0)
        row["lower_bound_unmet"] = info.get("lower_bound_unmet", "")
        row["status"] = "ok"
        if sol_dir:
            out = Path(sol_dir) / f"{case['id']}.{algo}.s{seed}.json"
            out.write_text(json.dumps(sol, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # report, never hide
        row.update(status="error", error=repr(e))
    row["runtime_ms"] = (time.perf_counter() - t) * 1000
    return row


def summarize(rows, algos):
    ok = [r for r in rows if r["status"] == "ok"]
    groups = defaultdict(list)
    for r in ok:
        groups[(r["difficulty"], r["method"])].append(r)
        groups[("all", r["method"])].append(r)
    base = {(r["case_id"], r["seed"]): float(r["score"]) for r in ok if r["method"] == "baseline_greedy"}
    base_any = {r["case_id"]: float(r["score"]) for r in ok if r["method"] == "baseline_greedy"}
    lines = ["| level | method | cases | mean score | unmet | uncollected | km | makespan, min | "
             "target cov. | better / equal / worse vs baseline | runtime, s |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|"]
    for level in ("easy", "medium", "hard", "edge", "all"):
        for algo in algos:
            g = groups.get((level, algo))
            if not g:
                continue
            mean = lambda k: statistics.fmean(float(r[k]) for r in g)  # noqa: E731
            cmp_ = [0, 0, 0]
            for r in g:
                b = base.get((r["case_id"], r["seed"]), base_any.get(r["case_id"]))
                if b is None:
                    continue
                s = float(r["score"])
                cmp_[0 if s < b - 1e-6 else 1 if abs(s - b) <= 1e-6 else 2] += 1
            lines.append(f"| {level} | {algo} | {len(g)} | {mean('score'):.1f} | {mean('unmet_target'):.2f} | "
                         f"{mean('uncollected'):.2f} | {mean('distance_km'):.1f} | {mean('makespan_min'):.1f} | "
                         f"{mean('target_coverage'):.3f} | {cmp_[0]} / {cmp_[1]} / {cmp_[2]} | "
                         f"{mean('runtime_ms') / 1000:.2f} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=Path, default=ROOT / "benchmarks" / "cases")
    ap.add_argument("--algos", nargs="+", default=["baseline_greedy"] + list(ALGORITHMS),
                    help="baseline_greedy, no_op, " + ", ".join(ALGORITHMS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[1])
    ap.add_argument("--step", type=int, default=1, help="use every N-th case")
    ap.add_argument("--time-scale", type=float, default=1.0, help="multiply search budgets")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--output", type=Path, default=ROOT / "results" / "all_algorithms.csv")
    ap.add_argument("--solutions", type=Path, help="directory for solution JSON files")
    a = ap.parse_args()
    paths = sorted(a.cases.glob("*.json"))[::a.step]
    if a.solutions:
        a.solutions.mkdir(parents=True, exist_ok=True)
    jobs = [(str(p), algo, seed, a.time_scale, a.solutions)
            for p in paths for algo in a.algos
            for seed in (a.seeds if algo not in ("baseline_greedy", "no_op", "greedy") else a.seeds[:1])]
    # longest jobs first for better load balancing
    jobs.sort(key=lambda j: ("hard" not in j[0], "medium" not in j[0]))
    print(f"{len(paths)} cases x {len(a.algos)} methods -> {len(jobs)} runs on {a.workers} workers")
    t = time.perf_counter()
    rows = []
    with ProcessPoolExecutor(a.workers) as ex:
        for k, row in enumerate(ex.map(run_one, jobs, chunksize=1), 1):
            rows.append(row)
            if k % 200 == 0:
                print(f"  {k}/{len(jobs)} runs, {time.perf_counter() - t:.0f}s", flush=True)
    rows.sort(key=lambda r: (r["case_id"], r["method"], r["seed"]))
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    errors = [r for r in rows if r["status"] != "ok"]
    table = summarize(rows, a.algos)
    md = a.output.with_suffix(".md")
    desc = "\n".join(f"- `{k}` - {v}" for k, v in DESCRIPTIONS.items() if k in a.algos)
    md.write_text(f"# Benchmark results\n\n{len(paths)} cases, seeds {a.seeds}, time scale {a.time_scale}, "
                  f"{len(errors)} errors. Lower score is better.\n\n{desc}\n- `baseline_greedy` - "
                  f"greedy from benchmarks/benchmark.py\n\n{table}\n", encoding="utf-8")
    print(table)
    print(f"{len(rows)} runs, {len(errors)} errors, {time.perf_counter() - t:.0f}s -> {a.output}, {md}")
    for r in errors[:10]:
        print("ERROR", r["case_id"], r["method"], r["error"])
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

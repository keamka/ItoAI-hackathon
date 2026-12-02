"""Solve one benchmark v2 case: allocation plan, route sheets, final metrics.

    python solve.py benchmarks/cases/hard_morning_s11.json --algo sa_ls --output results/demo/x.json

Road closures from the case are revealed to the planner only at their minute
(real-time re-planning). The executed routes, with our own road paths
(``edge_ids``), are checked by the official evaluator benchmarks/benchmark.py.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "benchmarks"))
import benchmark as B  # noqa: E402

from solver.algorithms import ALGORITHMS, solve  # noqa: E402
from solver.model import DEFAULT_MAKESPAN_WEIGHT  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("case", type=Path)
    ap.add_argument("--algo", default="sa_ls", choices=list(ALGORITHMS))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--time", type=float, help="search budget, seconds")
    ap.add_argument("--makespan-weight", type=float, default=DEFAULT_MAKESPAN_WEIGHT,
                    help="objective = 1000*unmet + km + w * makespan")
    ap.add_argument("--output", type=Path, help="solution JSON (benchmark format, with edge_ids)")
    a = ap.parse_args()
    case = B.read_json(a.case)
    sol, info = solve(case, a.algo, seed=a.seed, time_limit=a.time, makespan_weight=a.makespan_weight)
    m = B.evaluate(case, sol)
    print(f"{case['id']}: {len(case['stations'])} stations, {len(case['trucks'])} vans, period {case['period']}, "
          f"deadline {case['deadline_minutes']} min, algorithm {a.algo}")
    print(f"initial plan: makespan {info['plans'][0]['makespan']:.1f} min, {info['plans'][0]['km']:.1f} km, "
          f"computed in {info['plans'][0]['compute_s']:.2f}s")
    for ev in info["events"]:
        print(f"closure at minute {ev['minute']:g}: {', '.join(ev['closed_edge_ids'])}; affected "
              f"{', '.join(ev['affected_vans']) or 'none'}; A* paths invalidated {ev['astar_pairs_invalidated']}; "
              f"{ev['decision']} in {ev['compute_s'] * 1000:.0f} ms")
    print("\nAllocation plan (van -> stations):")
    for r in sol["routes"]:
        print(f"  {r['truck_id']}: {', '.join(dict.fromkeys(s['station_id'] for s in r['stops']))}")
    by_truck = {r["truck_id"]: r for r in m["routes"]}
    for r in sol["routes"]:
        rep = by_truck[r["truck_id"]]
        print(f"\nRoute sheet {r['truck_id']} (finish {rep['minutes']:.1f} min, {rep['distance_km']:.2f} km):")
        tr = iter(rep["traversals"])
        for stop, visit in zip(r["stops"], rep["visits"]):
            legs = [next(tr) for _ in stop["edge_ids"]]
            depart = legs[0]["depart_minute"] if legs else visit["at_minute"]
            act = ", ".join(f"{k} {stop[k]}" for k in ("pickup", "drop") if stop.get(k)) or "no action"
            path = " > ".join(stop["edge_ids"]) if stop["edge_ids"] else "-"
            print(f"  {depart:6.1f} -> {visit['at_minute']:6.1f} min  {stop['station_id']:<6} [{act}]"
                  f"  load {visit['load_after']:2d}  via {path}")
    base = B.evaluate(case, B.greedy(case))
    print(f"\ncomplete {m['complete']}, unmet {m['unmet_target']}; metric 1 makespan {m['makespan_minutes']:.1f} min; "
          f"metric 2 distance {m['distance_km']:.1f} km")
    print(f"baseline greedy: makespan {base['makespan_minutes']:.1f} min, distance {base['distance_km']:.1f} km")
    if a.output:
        B.write_json(a.output, sol)
        B.write_json(a.output.with_suffix(".report.json"), {"metrics": m, "planner": info})
        print(f"-> {a.output}")


if __name__ == "__main__":
    main()

"""Solve one benchmark case and print the allocation plan and route sheets.

    python solve.py benchmarks/cases/hard_night_s11.json --algo sa_ls --output results/plan.json

The solution is checked by benchmarks/benchmark.py evaluate (Euclidean model).
For the road graph with traffic and road blocking use:
    python -m solver.simulate CASE --algo sa_ls --blocks 2 --output results/simulations/x.json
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


def route_sheet(case, solution):
    """Per van: legs with distance, travel time, arrival and service times."""
    pts = {"depot": case["depot"], **{s["id"]: s for s in case["stations"]}}
    speed, svc = case["speed_kmh"], case["service_minutes_per_scooter"]
    sheets = []
    for route in solution["routes"]:
        clock, pos, load = 0.0, "depot", 0
        legs = []
        stops = list(route["stops"])
        if not stops or stops[-1]["station_id"] != "depot":
            stops.append({"station_id": "depot"})  # automatic return
        for stop in stops:
            sid = stop["station_id"]
            km = B.distance(pts[pos], pts[sid])
            travel = km / speed * 60
            arrive = clock + travel
            act = {k: stop[k] for k in ("drop", "pickup", "collect") if stop.get(k)}
            units = sum(act.values()) if sid != "depot" else load
            load = 0 if sid == "depot" else load - act.get("drop", 0) + act.get("pickup", 0) + act.get("collect", 0)
            clock = arrive + units * svc
            legs.append({"from": pos, "to": sid, "km": round(km, 3), "travel_min": round(travel, 2),
                         "arrive_min": round(arrive, 2), "done_min": round(clock, 2),
                         "actions": act or ({"unload": units} if sid == "depot" else {}), "load_after": load})
            pos = sid
        sheets.append({"truck_id": route["truck_id"], "legs": legs, "finish_min": round(clock, 2)})
    return sheets


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("case", type=Path)
    ap.add_argument("--algo", default="sa_ls", choices=list(ALGORITHMS))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--time", type=float, help="search budget, seconds")
    ap.add_argument("--makespan-weight", type=float, default=DEFAULT_MAKESPAN_WEIGHT,
                    help="objective = score + w * makespan")
    ap.add_argument("--output", type=Path, help="solution JSON (benchmark format)")
    a = ap.parse_args()
    case = json.loads(a.case.read_text(encoding="utf-8-sig"))
    sol, info = solve(case, a.algo, seed=a.seed, time_limit=a.time, makespan_weight=a.makespan_weight)
    m = B.evaluate(case, sol)
    print(f"{case['id']}: {len(case['stations'])} zones, {len(case['trucks'])} vans, algorithm {a.algo}, "
          f"{info['runtime_s']:.2f}s")
    print("\nAllocation plan (van -> zones):")
    for r in sol["routes"]:
        zones = [s["station_id"] for s in r["stops"] if s["station_id"] != "depot"]
        print(f"  {r['truck_id']}: {', '.join(dict.fromkeys(zones))}")
    for sheet in route_sheet(case, sol):
        print(f"\nRoute sheet {sheet['truck_id']} (finish {sheet['finish_min']:.1f} min):")
        for leg in sheet["legs"]:
            act = ", ".join(f"{k} {v}" for k, v in leg["actions"].items())
            print(f"  {leg['from']:>6} -> {leg['to']:<6} {leg['km']:6.2f} km {leg['travel_min']:6.1f} min"
                  f"  arrive {leg['arrive_min']:6.1f}  [{act}]  load {leg['load_after']}")
    makespan = max((r["minutes"] for r in m["routes"]), default=0.0)
    print(f"\nunmet {m['unmet_target']} (lower bound {info['lower_bound_unmet']}), uncollected {m['uncollected']}, "
          f"distance {m['distance_km']:.1f} km, makespan {makespan:.1f} min, score {m['score']:.1f}")
    base = B.evaluate(case, B.greedy(case))["score"]
    print(f"baseline greedy score {base:.1f}")
    if a.output:
        B.write_json(a.output, sol)
        B.write_json(a.output.with_suffix(".sheets.json"), {"metrics": m, "route_sheets": route_sheet(case, sol)})
        print(f"-> {a.output}")


if __name__ == "__main__":
    main()

"""Quick dev check: run one algorithm on a sample of cases and validate with the
official evaluator. Usage: python -m solver.devcheck ALGO [STEP] [TIME_SCALE]"""

import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "benchmarks"))
import benchmark as B  # noqa: E402

from .algorithms import ALGORITHMS, solve  # noqa: E402


def main():
    algo = sys.argv[1] if len(sys.argv) > 1 else "greedy"
    step = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    scale = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    assert algo in ALGORITHMS, list(ALGORITHMS)
    agg = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    paths = sorted((ROOT / "benchmarks" / "cases").glob("*.json"))[::step]
    for p in paths:
        case = json.loads(p.read_text(encoding="utf-8"))
        t = time.perf_counter()
        sol, info = solve(case, algo, seed=1, time_scale=scale)
        dt = time.perf_counter() - t
        m = B.evaluate(case, sol)
        assert abs(m["score"] - info["score"]) < 1e-6, (p.name, m["score"], info["score"])
        a = agg[case["difficulty"]]
        a[0] += 1
        a[1] += m["unmet_target"]
        a[2] += m["uncollected"]
        a[3] += m["distance_km"]
        a[4] += dt
    for k, a in sorted(agg.items()):
        n = a[0]
        print(f"{algo:8s} {k:7s} n={n:4d} unmet={a[1]/n:7.2f} uncol={a[2]/n:7.2f} "
              f"km={a[3]/n:7.1f} s/case={a[4]/n:.3f}")


if __name__ == "__main__":
    main()

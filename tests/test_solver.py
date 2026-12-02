"""Run from hackathon/:  python -m unittest discover -s tests -v"""

import json
import math
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
import benchmark as B  # noqa: E402

from solver.algorithms import ALGORITHMS, solve  # noqa: E402
from solver.construct import greedy_solve  # noqa: E402
from solver.decoder import decode  # noqa: E402
from solver.graph import RoadNetwork  # noqa: E402
from solver.hybrid import _moves_for, descent  # noqa: E402
from solver.local_search import neighbour  # noqa: E402
from solver.model import Problem  # noqa: E402
from solver.population import pmx  # noqa: E402

CASES = ROOT / "benchmarks" / "cases"


def load(name):
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


SAMPLE = ["easy_morning_s11", "medium_night_s33", "hard_daytime_s11", "hard_evening_s22"]
EDGE = sorted(p.stem for p in CASES.glob("edge_*.json"))


def problem(name):
    case = load(name)
    return Problem(case, RoadNetwork(case))


class SolverTests(unittest.TestCase):
    def test_every_algorithm_is_valid_and_complete(self):
        for name in SAMPLE + EDGE:
            case = load(name)
            for algo in ALGORITHMS:
                with self.subTest(case=name, algo=algo):
                    sol, _ = solve(case, algo, seed=3, time_limit=0.1)
                    m = B.evaluate(case, sol)  # raises on closed roads, deadline, stock
                    self.assertTrue(m["complete"])
                    for route in sol["routes"]:
                        self.assertTrue(all("edge_ids" in s for s in route["stops"]))

    def test_edge_cases_not_worse_than_reference(self):
        for name in EDGE:
            ref = json.loads((ROOT / "benchmarks" / "reference" / f"{name}.json").read_text("utf-8"))
            sol, _ = solve(load(name), "sa_ls", seed=1, time_limit=0.2)
            m = B.evaluate(load(name), sol)
            with self.subTest(case=name):
                self.assertTrue(m["complete"])
                self.assertLessEqual(m["makespan_minutes"], ref["expected"]["makespan_minutes"] + 1e-6)
                self.assertLessEqual(m["distance_km"], ref["expected"]["distance_km"] + 1e-6)

    def test_closures_are_revealed_in_real_time(self):
        case = load("edge_closure_detour")
        sol, info = solve(case, "sa_ls", seed=1, time_limit=0.1)
        self.assertEqual(len(info["events"]), 1)
        self.assertEqual(info["events"][0]["minute"], case["events"][0]["at_minute"])
        closed = set(case["events"][0]["edge_ids"])
        m = B.evaluate(case, sol)
        for r in m["routes"]:
            for tr in r["traversals"]:
                if tr["edge_id"] in closed:
                    self.assertLess(tr["depart_minute"], case["events"][0]["at_minute"])

    def test_beats_baseline_on_sample(self):
        for name in SAMPLE:
            case = load(name)
            base = B.evaluate(case, B.greedy(case))
            ours = B.evaluate(case, solve(case, "greedy", seed=1)[0])
            with self.subTest(case=name):
                self.assertLessEqual(ours["makespan_minutes"] + ours["distance_km"],
                                     base["makespan_minutes"] + base["distance_km"] + 1e-6)

    def test_incremental_decoding(self):
        rng = random.Random(0)
        for name in SAMPLE:
            prob = problem(name)
            cur = greedy_solve(prob)
            cur_r = decode(prob, cur)
            for _ in range(200):
                cand, _, lo = neighbour(cur, rng, prob)
                self.assertEqual(cand[:lo], cur[:lo])
                self.assertEqual(sorted(cand), sorted(cur))
                a = decode(prob, cand, resume=(cur_r, lo))
                self.assertAlmostEqual(a.objective, decode(prob, cand).objective, places=6)
                if rng.random() < 0.5:
                    cur, cur_r = cand, a

    def test_build_routes_end_empty(self):
        rng = random.Random(2)
        for name in SAMPLE:
            prob = problem(name)
            perm = greedy_solve(prob)
            for _ in range(30):
                perm, _, _ = neighbour(perm, rng, prob)
                res = decode(prob, perm, build=True)
                for stops in res.routes:
                    load = 0
                    for s in stops:
                        load -= s.get("drop", 0)
                        self.assertGreaterEqual(load, 0)
                        load += s.get("pickup", 0)
                        self.assertLessEqual(load, 10)
                    self.assertEqual(load, 0)

    def test_descent_reaches_local_optimum(self):
        prob = problem("medium_night_s33")
        perm = greedy_solve(prob)
        start = decode(prob, perm)
        p, r, _ = descent(prob, perm, start, random.Random(0), time.perf_counter() + 30)
        self.assertLessEqual(r.objective, start.objective)
        pos_of = {x: k for k, x in enumerate(p)}
        for t in p:
            for cand, _ in _moves_for(prob, p, pos_of, t, random.Random(1), 5):
                self.assertGreaterEqual(decode(prob, cand).objective, r.objective - 1e-6)

    def test_pmx(self):
        rng = random.Random(1)
        for _ in range(200):
            n = rng.randint(2, 30)
            a = rng.sample(range(n), n)
            b = rng.sample(range(n), n)
            self.assertEqual(sorted(pmx(a, b, rng)), list(range(n)))


class GraphTests(unittest.TestCase):
    @staticmethod
    def reference(net, src):
        """Test-only exhaustive relaxation (Bellman-Ford) on open roads."""
        dist = [math.inf] * len(net.node_ids)
        dist[src] = 0.0
        changed = True
        while changed:
            changed = False
            for k in range(len(net.edge_ids)):
                if k in net.closed:
                    continue
                a, b = net.e_from[k], net.e_to[k]
                if dist[a] + net.e_min[k] < dist[b] - 1e-12:
                    dist[b] = dist[a] + net.e_min[k]
                    changed = True
        return dist

    def test_astar_optimal_and_closure_cache(self):
        case = load("hard_morning_s11")
        net = RoadNetwork(case)
        nodes = list(range(0, len(net.node_ids), 5))
        net.matrices(nodes)
        net.close(case["events"][0]["edge_ids"] + case["events"][1]["edge_ids"])
        km, tm = net.matrices(nodes)
        for i, a in enumerate(nodes[:4]):
            dist = self.reference(net, a)
            for j, b in enumerate(nodes):
                self.assertAlmostEqual(tm[i][j], dist[b], places=9)
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes):
                if a != b:
                    self.assertAlmostEqual(tm[i][j], net.astar(a, b)[0], places=9)

    def test_no_coordinates_uses_zero_heuristic(self):
        net = RoadNetwork(load("edge_closure_detour"))
        self.assertFalse(net.has_xy)
        self.assertTrue(math.isfinite(net.astar(0, len(net.node_ids) - 1)[0]))


if __name__ == "__main__":
    unittest.main()

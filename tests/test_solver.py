"""Run from hackathon/:  python -m unittest discover -s tests -v"""

import json
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
import benchmark as B  # noqa: E402

from solver.algorithms import ALGORITHMS, solve  # noqa: E402
from solver.construct import greedy_solve  # noqa: E402
from solver.decoder import decode  # noqa: E402
from solver.hybrid import descent  # noqa: E402
from solver.graph import CityGraph  # noqa: E402
from solver.local_search import neighbour  # noqa: E402
from solver.model import Problem  # noqa: E402
from solver.population import pmx  # noqa: E402
from solver.simulate import run_simulation  # noqa: E402

CASES = ROOT / "benchmarks" / "cases"


def load(name):
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


SAMPLE = ["easy_morning_s11", "easy_night_s22", "medium_night_s33", "hard_daytime_s11",
          "hard_night_s11"]
EDGE = sorted(p.stem for p in CASES.glob("edge_*.json"))


class SolverTests(unittest.TestCase):
    def test_every_algorithm_is_feasible(self):
        for name in SAMPLE + EDGE:
            case = load(name)
            for algo in ALGORITHMS:
                with self.subTest(case=name, algo=algo):
                    sol, info = solve(case, algo, seed=3, time_limit=0.15)
                    m = B.evaluate(case, sol)  # raises if infeasible
                    self.assertAlmostEqual(m["score"], info["score"], places=6)
                    self.assertGreaterEqual(m["unmet_target"], info["lower_bound_unmet"])

    def test_edge_cases_match_reference(self):
        for name in EDGE:
            ref = json.loads((ROOT / "benchmarks" / "reference" / f"{name}.json").read_text("utf-8"))
            case = load(name)
            sol, _ = solve(case, "sa", seed=1, time_limit=0.2)
            m = B.evaluate(case, sol)
            with self.subTest(case=name):
                self.assertLessEqual(m["score"], ref["expected"]["score"] + 1e-6)

    def test_beats_baseline_on_sample(self):
        for name in SAMPLE:
            case = load(name)
            base = B.evaluate(case, B.greedy(case))["score"]
            prob = Problem(case)
            ours = decode(prob, greedy_solve(prob)).score
            with self.subTest(case=name):
                self.assertLessEqual(ours, base + 1e-6)

    def test_incremental_decoding(self):
        rng = random.Random(0)
        for name in SAMPLE:
            prob = Problem(load(name))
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

    def test_descent_reaches_local_optimum(self):
        import time
        prob = Problem(load("medium_night_s33"))
        perm = greedy_solve(prob)
        start = decode(prob, perm)
        p, r, _ = descent(prob, perm, start, random.Random(0), time.perf_counter() + 30)
        self.assertLessEqual(r.objective, start.objective)
        self.assertAlmostEqual(r.objective, decode(prob, p).objective, places=6)
        # no single move of the descent neighbourhood improves the result
        from solver.hybrid import _moves_for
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
    def reference_distances(g, src):
        """Test-only exhaustive check (Bellman-Ford style relaxation)."""
        dist = [float("inf")] * len(g.xy)
        dist[src] = 0.0
        changed = True
        while changed:
            changed = False
            for e, d in enumerate(g.edges):
                w = g.edge_minutes(e)
                for a, b in ((d["u"], d["v"]), (d["v"], d["u"])):
                    if dist[a] + w < dist[b] - 1e-12:
                        dist[b] = dist[a] + w
                        changed = True
        return dist

    def test_astar_is_optimal_and_blocking(self):
        case = load("medium_morning_s11")
        g = CityGraph.from_case(case, seed=2)
        rng = random.Random(0)
        dist = self.reference_distances(g, g.poi[0])
        for _ in range(30):
            goal = rng.choice(g.poi)
            self.assertAlmostEqual(g.astar(g.poi[0], goal)[0], dist[goal], places=9)
        goal = g.poi[5]
        before, _, path = g.astar(g.poi[0], goal)
        e = next(e for e in g.path_edges(path) if g.edges[e]["cls"] != "link")
        g.block(e)
        after, _, path2 = g.astar(g.poi[0], goal)
        self.assertNotIn(e, g.path_edges(path2))
        self.assertGreaterEqual(after, before - 1e-9)

    def test_cache_invalidation_matches_fresh_astar(self):
        case = load("hard_morning_s11")
        g = CityGraph.from_case(case, seed=3)
        nodes = g.poi[:20]
        km, tm = g.matrices(nodes)
        _, _, path = g.astar(nodes[0], nodes[7])
        e = next(e for e in g.path_edges(path) if g.edges[e]["cls"] != "link")
        g.block(e)
        g.jam(next(iter(g.path_edges(g.astar(nodes[1], nodes[9])[2]))), 2.5)
        km2, tm2 = g.matrices(nodes)
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                self.assertAlmostEqual(tm2[i][j], g.astar(nodes[i], nodes[j])[0], places=9)
        self.assertGreater(tm2[0][7], tm[0][7] - 1e-9)

    def test_traffic_depends_on_period(self):
        case = load("medium_morning_s11")
        g = CityGraph.from_case(case, seed=1)
        morning = sum(d["mult"] for d in g.edges)
        g.set_period("night")
        self.assertGreater(morning, sum(d["mult"] for d in g.edges))


class SimulationTests(unittest.TestCase):
    def test_blocking_and_replanning_is_valid(self):
        for name in ["easy_night_s11", "medium_morning_s22", "edge_capacity_multiple_trips"]:
            sim = run_simulation(load(name), "sa", seed=1, plan_time=0.2, replan_time=0.1,
                                 auto_blocks=2)
            self.assertTrue(sim.validate())
            self.assertEqual(len(sim.events_log), 2)
            for e in sim.events_log:
                self.assertIn(e["edge"], sim.graph.blocked)

    def test_noop_event_keeps_plan(self):
        case = load("medium_night_s11")
        sim = run_simulation(case, "greedy", events=[{"time": 30, "type": "jam", "edge": 0,
                                                      "factor": 1.0}], replan_time=0)
        self.assertAlmostEqual(sim.plans[0]["score"], sim.metrics()["score"], places=6)


if __name__ == "__main__":
    unittest.main()

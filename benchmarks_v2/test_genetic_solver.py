import random
import time
import unittest
from unittest.mock import patch

from benchmark import ROOT, RoadGraph, evaluate, read_json
from genetic_solver import (
    Individual,
    Problem,
    balanced_chunks,
    build_routes,
    educate,
    is_feasible,
    mutate,
    solve_case,
)
from scooter_solver import solve_with_fallback


class ChunkingTests(unittest.TestCase):
    def test_balanced_chunks_respects_capacity(self):
        for balance in range(-40, 41):
            chunks = balanced_chunks(balance)
            self.assertEqual(sum(chunks), balance)
            for chunk in chunks:
                self.assertLessEqual(abs(chunk), 10)
            if balance:
                self.assertEqual(len(chunks), (abs(balance) + 9) // 10)

    def test_chunks_are_near_equal(self):
        self.assertEqual(balanced_chunks(12), [6, 6])
        self.assertEqual(balanced_chunks(23), [8, 8, 7])
        self.assertEqual(balanced_chunks(-23), [-8, -8, -7])


class MatrixTests(unittest.TestCase):
    def test_distance_matrix_matches_road_graph(self):
        case = read_json(ROOT / "cases" / "hard_daytime_s100.json")
        problem = Problem(case)
        graph = RoadGraph(case)
        node_of = {}
        for station in case["stations"]:
            node_of[station["id"]] = station["node_id"]
        for truck in case["trucks"]:
            node_of[truck["id"]] = truck["start_node_id"]
        # Map chunk index and vehicle index back to graph nodes.
        points = [node_of[sid] for sid in problem.station_ids]
        points.extend(node_of[vid] for vid in problem.vehicle_ids)
        checked = 0
        for i in range(0, len(points), 7):
            for j in range(0, len(points), 11):
                if i == j:
                    continue
                path = graph.path(points[i], points[j])
                if path is None:
                    continue
                self.assertAlmostEqual(problem.dist[i][j], path[2], places=9)
                checked += 1
        self.assertGreater(checked, 0)


class InvariantTests(unittest.TestCase):
    def test_construction_and_moves_preserve_feasibility(self):
        for case_id in ("easy_daytime_s11", "medium_daytime_s100"):
            case = read_json(ROOT / "cases" / f"{case_id}.json")
            problem = Problem(case)
            rng = random.Random(7)
            for _ in range(15):
                routes = build_routes(problem, rng)
                self.assertIsNotNone(routes, case_id)
                self.assertTrue(is_feasible(problem, routes), case_id)
                individual = Individual(routes, problem)
                educate(problem, individual, rng, time.perf_counter() + 0.05)
                self.assertTrue(is_feasible(problem, individual.routes), case_id)
                mutate(problem, individual, rng)
                self.assertTrue(is_feasible(problem, individual.routes), case_id)


class SolverTests(unittest.TestCase):
    def _assert_complete(self, case_id, time_limit=0.3):
        case = read_json(ROOT / "cases" / f"{case_id}.json")
        solution = solve_case(case, time_limit=time_limit, restarts=1)
        self.assertIsNotNone(solution)
        result = evaluate(case, solution)
        self.assertTrue(result["complete"], case_id)
        for route in result["routes"]:
            self.assertEqual(route["load"], 0, case_id)
        return result

    def test_easy_case_complete(self):
        result = self._assert_complete("easy_daytime_s11")
        self.assertAlmostEqual(result["distance_km"], 7.82, places=2)

    def test_medium_case_complete(self):
        self._assert_complete("medium_daytime_s100")

    def test_hard_case_complete(self):
        self._assert_complete("hard_daytime_s100", time_limit=0.5)

    def test_closure_case_complete(self):
        result = self._assert_complete("edge_closure_detour", time_limit=0.2)
        self.assertAlmostEqual(result["distance_km"], 4.9, places=2)

    def test_finer_chunks_recover_cases_that_previously_needed_greedy(self):
        for case_id in ("easy_daytime_s38", "easy_daytime_s77"):
            with self.subTest(case_id=case_id):
                case = read_json(ROOT / "cases" / f"{case_id}.json")
                solution, result, method = solve_with_fallback(
                    case, time_limit=0.3, restarts=2, paths="explicit"
                )
                self.assertEqual(method, "ga")
                self.assertTrue(result["complete"])
                self.assertTrue(all(
                    "edge_ids" in stop
                    for route in solution["routes"] for stop in route["stops"]
                ))

    def test_explicit_mode_never_uses_automatic_greedy(self):
        case = read_json(ROOT / "cases" / "edge_closure_detour.json")
        with patch("scooter_solver.attach_explicit_paths", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "No complete explicit solution"):
                solve_with_fallback(case, time_limit=0.1, restarts=1)


if __name__ == "__main__":
    unittest.main()

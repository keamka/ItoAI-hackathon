import unittest

from benchmark import ROOT, RoadGraph, evaluate, greedy, read_json
from path_planner import attach_explicit_paths


class ExplicitPathTests(unittest.TestCase):
    def test_closure_detour_matches_reference(self):
        case = read_json(ROOT / "cases" / "edge_closure_detour.json")
        solution = attach_explicit_paths(case, RoadGraph(case), greedy(case))
        self.assertIsNotNone(solution)
        for route in solution["routes"]:
            for stop in route["stops"]:
                self.assertIn("edge_ids", stop)
        result = evaluate(case, solution)
        self.assertTrue(result["complete"])
        self.assertAlmostEqual(result["distance_km"], 4.9)
        self.assertAlmostEqual(result["makespan_minutes"], 8.0)

    def test_all_reference_cases_get_explicit_paths(self):
        for path in sorted((ROOT / "cases").glob("edge_*.json")):
            case = read_json(path)
            solution = attach_explicit_paths(case, RoadGraph(case), greedy(case))
            self.assertIsNotNone(solution, path.name)
            result = evaluate(case, solution)
            self.assertTrue(result["complete"], path.name)
            for route in solution["routes"]:
                for stop in route["stops"]:
                    self.assertIn("edge_ids", stop, path.name)


if __name__ == "__main__":
    unittest.main()

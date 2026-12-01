import tempfile
import unittest
from pathlib import Path

from bayesian_search import next_candidate
from benchmark import write_json
from tune_solver import rank, recommend, sample_cases, search_space, surrogate_scores


def metrics(complete, distance, makespan):
    return {
        "complete": complete, "cases": 2,
        "avg_distance_km": distance, "avg_makespan_minutes": makespan,
    }


class TuningTests(unittest.TestCase):
    def test_stratified_samples_are_disjoint_and_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for difficulty in ("easy", "hard", "edge"):
                for period in ("morning", "night"):
                    for i in range(3):
                        write_json(root / f"{difficulty}_{period}_{i}.json", {
                            "difficulty": difficulty, "period": period,
                        })
            tuning, holdout = sample_cases(root, per_group=1, seed=42)
            self.assertEqual((tuning, holdout), sample_cases(root, per_group=1, seed=42))
            self.assertTrue(set(tuning).isdisjoint(holdout))
            expected = {"easy_morning", "easy_night", "hard_morning", "hard_night"}
            for sample in (tuning, holdout):
                self.assertEqual(len(sample), len(expected))
                self.assertEqual({path.stem.rsplit("_", 1)[0] for path in sample}, expected)

    def test_ranking_prioritises_completeness_then_distance_then_makespan(self):
        self.assertLess(rank(metrics(2, 20, 90)), rank(metrics(1, 1, 1)))
        self.assertLess(rank(metrics(2, 20, 90)), rank(metrics(2, 21, 1)))
        self.assertLess(rank(metrics(2, 20, 50)), rank(metrics(2, 20, 90)))

    def test_winner_must_confirm_improvement_on_holdout(self):
        tuning = {"default": metrics(2, 20, 60), "candidate": metrics(2, 19, 61)}
        holdout = {"default": metrics(2, 20, 60), "candidate": metrics(2, 20, 65)}
        self.assertEqual(recommend("candidate", tuning, holdout), "default")
        holdout["candidate"] = metrics(1, 18, 40)
        self.assertEqual(recommend("candidate", tuning, holdout), "default")
        holdout["candidate"] = metrics(2, 19, 65)
        self.assertEqual(recommend("candidate", tuning, holdout), "candidate")

    def test_bayesian_choice_responds_to_observed_scores(self):
        points = {str(i): (i / 8,) for i in range(9)}
        left = next_candidate(points, {"0": 0, "4": 3, "8": 6}, warmup=3)
        right = next_candidate(points, {"0": 6, "4": 3, "8": 0}, warmup=3)
        self.assertIn(left, {"1", "2", "3"})
        self.assertIn(right, {"5", "6", "7"})

    def test_search_space_contains_default_and_surrogate_penalises_failures(self):
        settings, points = search_space()
        self.assertEqual(len(settings), 81)
        self.assertEqual(len(set(points.values())), len(settings))
        self.assertEqual(points["default"], (0.5, 0.5, 0.5, 0.5))
        scores = surrogate_scores({"default": metrics(2, 20, 90), "failed": metrics(1, 1, 1)})
        self.assertGreater(scores["failed"], scores["default"])


if __name__ == "__main__":
    unittest.main()

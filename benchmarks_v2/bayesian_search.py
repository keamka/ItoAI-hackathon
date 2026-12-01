"""Gaussian-process expected improvement over a finite parameter space."""

import math
import statistics


def _distance_squared(first, second):
    return sum((a - b) ** 2 for a, b in zip(first, second))


def _kernel(first, second):
    # Matérn 5/2, with a length scale of 0.5 on normalised coordinates.
    r = math.sqrt(5 * _distance_squared(first, second)) / 0.5
    return (1 + r + r * r / 3) * math.exp(-r)


def _factor(points):
    """Lower Cholesky factor of the covariance with observation noise."""
    lower = []
    for i, point in enumerate(points):
        row = []
        for j in range(i):
            covariance = _kernel(point, points[j])
            row.append((covariance - sum(a * b for a, b in zip(row, lower[j])))
                       / lower[j][j])
        row.append(math.sqrt(1.05 - sum(value * value for value in row)))
        lower.append(row)
    return lower


def _forward_solve(lower, vector):
    solution = []
    for row, value in zip(lower, vector):
        value -= sum(a * b for a, b in zip(row, solution))
        solution.append(value / row[len(solution)])
    return solution


def next_candidate(candidates, observed, warmup=4):
    """Choose an untried key; coordinates in candidates must be normalised."""
    remaining = [name for name in candidates if name not in observed]
    if not remaining:
        raise ValueError("No untried candidates")
    if not observed:
        return remaining[0]
    points = [candidates[name] for name in observed]
    if len(points) < warmup:
        return max(remaining, key=lambda name: min(
            _distance_squared(candidates[name], point) for point in points
        ))

    values = list(observed.values())
    center = statistics.mean(values)
    scale = statistics.pstdev(values) or 1.0
    y = [(value - center) / scale for value in values]
    incumbent = min(y)
    lower = _factor(points)
    projected_y = _forward_solve(lower, y)

    def expected_improvement(name):
        k = [_kernel(point, candidates[name]) for point in points]
        projected = _forward_solve(lower, k)
        mean = sum(a * b for a, b in zip(projected, projected_y))
        variance = max(1e-12, 1 - sum(value * value for value in projected))
        sd = math.sqrt(variance)
        gain = incumbent - mean
        z = gain / sd
        return gain * math.erfc(-z / math.sqrt(2)) / 2 + (
            sd * math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
        )

    return max(remaining, key=expected_improvement)

"""Hybrid genetic search (HGS) for the scooter rebalancing benchmark.

Pure Python: the solver is implemented from scratch and does not import
OR-Tools, PyVRP or any other routing library.

Representation
--------------
Every station whose stock differs from its target contributes a signed net
demand.  A demand larger than the van capacity is split into the smallest
number of near-equal chunks.  A *trip* is a zero-sum sequence of chunks whose
running load stays in ``[0, capacity]``.  A van route is a feasible sequence of
chunks: it starts at load zero, keeps the load in ``[0, capacity]`` and ends at
load zero.  Any feasible route can be cut at its zero-load points into trips,
so trips are the atomic unit for moves between vans while the whole sequence is
optimised inside a van.

Algorithm
---------
Hybrid genetic search:

* population initialised by randomised trip construction and greedy insertion;
* route crossover: some vans inherit their trips from one parent, the rest
  from the other; conflicting trips are dropped and the remaining nodes are
  rebuilt into new trips;
* mutation: ruin-and-recreate, trip relocation and intra-route reordering;
* education: local search with intra-route 2-opt/or-opt/swap, inter-route
  trip relocation/swap, pickup/drop re-pairing and equal-demand node swaps;
* tournament selection with diversity-aware replacement keeps the population
  varied;
* several independent restarts per case; the best plan is kept.
"""

from __future__ import annotations

import random
import time
import zlib
from dataclasses import dataclass

CAP = 10
EPS = 1e-9
INF = float("inf")

TOURNAMENT = 3
CROWDING_TOLERANCE = 1.0
RESTART_PERIOD = 0


@dataclass(frozen=True)
class SearchParameters:
    population_size: int = 16
    max_stale: int = 300
    copy_parent_prob: float = 0.5

    def __post_init__(self):
        if self.population_size < 1 or self.max_stale < 1:
            raise ValueError("population size and max stale must be positive")
        if not 0 <= self.copy_parent_prob <= 1:
            raise ValueError("copy parent probability must be between 0 and 1")


DEFAULT_PARAMETERS = SearchParameters()
DEFAULT_RESTARTS = 8
DEFAULT_TIME_LIMIT = 4.0
MIN_TIME_LIMIT = 0.02


# --------------------------------------------------------------------------- #
# Problem model
# --------------------------------------------------------------------------- #

def balanced_chunks(balance, capacity=CAP):
    """Split a signed balance into the fewest near-equal pieces of size <= cap."""
    if balance == 0:
        return []
    sign = 1 if balance > 0 else -1
    quantity = abs(balance)
    parts = (quantity + capacity - 1) // capacity
    base, remainder = divmod(quantity, parts)
    return [sign * (base + 1)] * remainder + [sign * base] * (parts - remainder)


def _floyd_warshall(case):
    """Lexicographic (minutes, km) all-pairs shortest paths on the road graph."""
    node_ids = [node["id"] for node in case["nodes"]]
    position = {node_id: i for i, node_id in enumerate(node_ids)}
    size = len(node_ids)
    dist = [[INF] * size for _ in range(size)]
    dur = [[INF] * size for _ in range(size)]
    for i in range(size):
        dist[i][i] = 0.0
        dur[i][i] = 0.0
    for edge in case["edges"]:
        a = position[edge["from"]]
        b = position[edge["to"]]
        minutes = edge["travel_minutes"][case["period"]]
        km = edge["distance_km"]
        if minutes < dur[a][b] - EPS or (
            abs(minutes - dur[a][b]) <= EPS and km < dist[a][b] - EPS
        ):
            dur[a][b] = minutes
            dist[a][b] = km
    for k in range(size):
        dist_k = dist[k]
        dur_k = dur[k]
        for i in range(size):
            dur_ik = dur[i][k]
            if dur_ik == INF:
                continue
            dist_i = dist[i]
            dur_i = dur[i]
            dist_ik = dist[i][k]
            for j in range(size):
                candidate = dur_ik + dur_k[j]
                if candidate < dur_i[j] - EPS or (
                    abs(candidate - dur_i[j]) <= EPS
                    and dist_ik + dist_k[j] < dist_i[j] - EPS
                ):
                    dur_i[j] = candidate
                    dist_i[j] = dist_ik + dist_k[j]
    return node_ids, dist, dur


class Problem:
    """Chunked instance with a static distance/time matrix."""

    __slots__ = (
        "n", "v", "deltas", "station_ids", "vehicle_ids", "dist", "dur",
        "deadline",
    )

    def __init__(self, case, chunk_limit=CAP):
        chunks = []
        for station in case["stations"]:
            balance = station["available"] - station["target"]
            for delta in balanced_chunks(balance, chunk_limit):
                chunks.append((delta, station["id"], station["node_id"]))

        self.n = len(chunks)
        self.deltas = [chunk[0] for chunk in chunks]
        self.station_ids = [chunk[1] for chunk in chunks]
        trucks = case["trucks"]
        self.v = len(trucks)
        self.vehicle_ids = [truck["id"] for truck in trucks]
        self.deadline = float(case["deadline_minutes"])

        node_ids, node_dist, node_dur = _floyd_warshall(case)
        position = {node_id: i for i, node_id in enumerate(node_ids)}
        points = [position[chunk[2]] for chunk in chunks]
        points.extend(position[truck["start_node_id"]] for truck in trucks)
        size = len(points)
        dist = [[0.0] * size for _ in range(size)]
        dur = [[0.0] * size for _ in range(size)]
        for i in range(size):
            source = points[i]
            row_dist = dist[i]
            row_dur = dur[i]
            for j in range(size):
                if i == j:
                    continue
                row_dist[j] = node_dist[source][points[j]]
                row_dur[j] = node_dur[source][points[j]]
        self.dist = dist
        self.dur = dur


# --------------------------------------------------------------------------- #
# Solution statistics
# --------------------------------------------------------------------------- #

def route_stats(problem, route, vehicle):
    distance = 0.0
    minutes = 0.0
    previous = problem.n + vehicle
    for node in route:
        distance += problem.dist[previous][node]
        minutes += problem.dur[previous][node]
        previous = node
    return distance, minutes


def feasible_route(problem, route):
    load = 0
    deltas = problem.deltas
    for node in route:
        load += deltas[node]
        if load < 0 or load > CAP:
            return False
    return load == 0


def is_feasible(problem, routes):
    """True when every chunk is used exactly once and every route is feasible."""
    seen = set()
    for route in routes:
        if not feasible_route(problem, route):
            return False
        for node in route:
            if node in seen:
                return False
            seen.add(node)
    return len(seen) == problem.n


def excursions(problem, route):
    """Split a feasible route at its zero-load points."""
    result = []
    start = 0
    load = 0
    deltas = problem.deltas
    for index, node in enumerate(route):
        load += deltas[node]
        if load == 0:
            result.append(route[start:index + 1])
            start = index + 1
    return result


def boundaries(problem, route):
    """Indices where the running load is zero (valid insertion points)."""
    result = [0]
    load = 0
    deltas = problem.deltas
    for index, node in enumerate(route):
        load += deltas[node]
        if load == 0:
            result.append(index + 1)
    return result


class Individual:
    __slots__ = ("routes", "dist", "makespan", "cost")

    def __init__(self, routes, problem):
        self.routes = routes
        self.refresh(problem)

    def refresh(self, problem):
        distance = 0.0
        makespan = 0.0
        for vehicle, route in enumerate(self.routes):
            route_distance, route_minutes = route_stats(problem, route, vehicle)
            distance += route_distance
            if route_minutes > makespan:
                makespan = route_minutes
        self.dist = distance
        self.makespan = makespan
        penalty = 0.0
        if makespan > problem.deadline:
            penalty = 1000.0 * (makespan - problem.deadline)
        # Distance is the primary objective; makespan only breaks ties.
        self.cost = distance + 1e-6 * makespan + penalty


# --------------------------------------------------------------------------- #
# Construction
# --------------------------------------------------------------------------- #

def _choose_node(problem, candidates, position, rng, bias):
    if position is not None and bias > 0.0 and rng.random() < bias:
        return min(candidates, key=lambda node: problem.dist[position][node])
    return rng.choice(candidates)


def _choose_drop(problem, candidates, load, position, rng, bias):
    exact = [node for node in candidates if -problem.deltas[node] == load]
    if exact and rng.random() < 0.7:
        return _choose_node(problem, exact, position, rng, bias)
    if rng.random() < 0.5:
        return max(candidates, key=lambda node: -problem.deltas[node])
    return _choose_node(problem, candidates, position, rng, bias)


def _attempt_trips(problem, positives, negatives, rng, bias):
    """One randomised attempt to partition the nodes into zero-sum trips."""
    remaining_positive = list(positives)
    remaining_negative = list(negatives)
    rng.shuffle(remaining_positive)
    rng.shuffle(remaining_negative)
    deltas = problem.deltas
    trips = []
    position = None
    while remaining_positive or remaining_negative:
        trip = []
        load = 0
        while True:
            if load == 0:
                if not remaining_positive:
                    return None
                node = _choose_node(
                    problem, remaining_positive, position, rng, bias
                )
                remaining_positive.remove(node)
                trip.append(node)
                load = deltas[node]
                position = node
                continue
            fitting = [n for n in remaining_negative if -deltas[n] <= load]
            if fitting:
                node = _choose_drop(problem, fitting, load, position, rng, bias)
                remaining_negative.remove(node)
                trip.append(node)
                load += deltas[node]
                position = node
                if load == 0:
                    break
                continue
            fitting = [n for n in remaining_positive if load + deltas[n] <= CAP]
            if fitting:
                node = _choose_node(problem, fitting, position, rng, bias)
                remaining_positive.remove(node)
                trip.append(node)
                load += deltas[node]
                position = node
                continue
            return None
        trips.append(trip)
    return trips


def _partition_trips(problem, nodes, rng, bias=0.5, attempts=200):
    positives = [node for node in nodes if problem.deltas[node] > 0]
    negatives = [node for node in nodes if problem.deltas[node] < 0]
    if not positives and not negatives:
        return []
    for _ in range(attempts):
        trips = _attempt_trips(problem, positives, negatives, rng, bias)
        if trips is not None:
            return trips
    return None


def _insertion_delta(problem, route, vehicle, block, index):
    previous = problem.n + vehicle if index == 0 else route[index - 1]
    add_distance = problem.dist[previous][block[0]]
    add_minutes = problem.dur[previous][block[0]]
    for a, b in zip(block, block[1:]):
        add_distance += problem.dist[a][b]
        add_minutes += problem.dur[a][b]
    remove_distance = 0.0
    remove_minutes = 0.0
    if index < len(route):
        following = route[index]
        add_distance += problem.dist[block[-1]][following]
        add_minutes += problem.dur[block[-1]][following]
        remove_distance = problem.dist[previous][following]
        remove_minutes = problem.dur[previous][following]
    return add_distance - remove_distance, add_minutes - remove_minutes


def _removal_delta(problem, route, vehicle, start, stop):
    previous = problem.n + vehicle if start == 0 else route[start - 1]
    removed_distance = problem.dist[previous][route[start]]
    removed_minutes = problem.dur[previous][route[start]]
    for index in range(start + 1, stop):
        a = route[index - 1]
        b = route[index]
        removed_distance += problem.dist[a][b]
        removed_minutes += problem.dur[a][b]
    added_distance = 0.0
    added_minutes = 0.0
    if stop < len(route):
        removed_distance += problem.dist[route[stop - 1]][route[stop]]
        removed_minutes += problem.dur[route[stop - 1]][route[stop]]
        added_distance = problem.dist[previous][route[stop]]
        added_minutes = problem.dur[previous][route[stop]]
    return added_distance - removed_distance, added_minutes - removed_minutes


def insert_best(problem, routes, block):
    """Insert a zero-sum block at the cheapest feasible (zero-load) position."""
    best = None
    for vehicle in range(problem.v):
        route = routes[vehicle]
        for index in boundaries(problem, route):
            distance, minutes = _insertion_delta(
                problem, route, vehicle, block, index
            )
            key = (distance, minutes)
            if best is None or key < best[0]:
                best = (key, vehicle, index)
    _, vehicle, index = best
    routes[vehicle][index:index] = block


def build_routes(problem, rng):
    trips = _partition_trips(problem, range(problem.n), rng)
    if trips is None:
        return None
    order = list(range(len(trips)))
    rng.shuffle(order)
    routes = [[] for _ in range(problem.v)]
    for index in order:
        insert_best(problem, routes, trips[index])
    return routes


# --------------------------------------------------------------------------- #
# Local search ("education")
# --------------------------------------------------------------------------- #

def _improve_route(problem, route, vehicle):
    """2-opt, or-opt and swap inside one route, keeping the route feasible."""
    best = route[:]
    best_distance, best_minutes = route_stats(problem, best, vehicle)
    improved = True
    while improved:
        improved = False
        length = len(best)
        # 2-opt
        for i in range(length - 1):
            for j in range(i + 2, length + 1):
                candidate = best[:i] + best[i:j][::-1] + best[j:]
                if not feasible_route(problem, candidate):
                    continue
                distance, minutes = route_stats(problem, candidate, vehicle)
                if distance < best_distance - EPS or (
                    abs(distance - best_distance) <= EPS
                    and minutes < best_minutes - EPS
                ):
                    best, best_distance, best_minutes = candidate, distance, minutes
                    improved = True
                    break
            if improved:
                break
        if improved:
            continue
        # or-opt
        for i in range(length):
            for j in range(length):
                if i == j:
                    continue
                node = best[i]
                candidate = best[:i] + best[i + 1:]
                candidate.insert(j, node)
                if not feasible_route(problem, candidate):
                    continue
                distance, minutes = route_stats(problem, candidate, vehicle)
                if distance < best_distance - EPS or (
                    abs(distance - best_distance) <= EPS
                    and minutes < best_minutes - EPS
                ):
                    best, best_distance, best_minutes = candidate, distance, minutes
                    improved = True
                    break
            if improved:
                break
        if improved:
            continue
        # swap
        for i in range(length - 1):
            for j in range(i + 1, length):
                candidate = best[:]
                candidate[i], candidate[j] = candidate[j], candidate[i]
                if not feasible_route(problem, candidate):
                    continue
                distance, minutes = route_stats(problem, candidate, vehicle)
                if distance < best_distance - EPS or (
                    abs(distance - best_distance) <= EPS
                    and minutes < best_minutes - EPS
                ):
                    best, best_distance, best_minutes = candidate, distance, minutes
                    improved = True
                    break
            if improved:
                break
    return best


def _educate_intra(problem, routes):
    changed = False
    for vehicle in range(problem.v):
        route = routes[vehicle]
        if len(route) < 2:
            continue
        improved = _improve_route(problem, route, vehicle)
        if improved != route:
            # Compare with the correct start node.
            old_distance, old_minutes = route_stats(problem, route, vehicle)
            new_distance, new_minutes = route_stats(problem, improved, vehicle)
            if new_distance < old_distance - EPS or (
                abs(new_distance - old_distance) <= EPS
                and new_minutes < old_minutes - EPS
            ):
                routes[vehicle] = improved
                changed = True
    return changed


def _educate_relocate(problem, routes, rng):
    moves = []
    for vehicle in range(problem.v):
        route = routes[vehicle]
        for start, stop in _excursion_ranges(problem, route):
            moves.append((vehicle, start, stop))
    rng.shuffle(moves)
    for vehicle, start, stop in moves:
        block = routes[vehicle][start:stop]
        targets = list(range(problem.v))
        rng.shuffle(targets)
        for target in targets:
            if vehicle == target:
                continue
            for index in boundaries(problem, routes[target]):
                removal_distance, removal_minutes = _removal_delta(
                    problem, routes[vehicle], vehicle, start, stop
                )
                insertion_distance, insertion_minutes = _insertion_delta(
                    problem, routes[target], target, block, index
                )
                distance = removal_distance + insertion_distance
                minutes = removal_minutes + insertion_minutes
                if distance < -EPS or (abs(distance) <= EPS and minutes < -EPS):
                    del routes[vehicle][start:stop]
                    routes[target][index:index] = block
                    return True
    return False


def _excursion_ranges(problem, route):
    result = []
    start = 0
    load = 0
    deltas = problem.deltas
    for index, node in enumerate(route):
        load += deltas[node]
        if load == 0:
            result.append((start, index + 1))
            start = index + 1
    return result


def _educate_swap(problem, routes, rng):
    moves = []
    for vehicle in range(problem.v):
        for start, stop in _excursion_ranges(problem, routes[vehicle]):
            moves.append((vehicle, start, stop))
    rng.shuffle(moves)
    for first in range(len(moves)):
        v, a, b = moves[first]
        for second in range(first + 1, len(moves)):
            w, c, d = moves[second]
            if v == w:
                continue
            removal_v = _removal_delta(problem, routes[v], v, a, b)
            removal_w = _removal_delta(problem, routes[w], w, c, d)
            shortened_v = routes[v][:a] + routes[v][b:]
            shortened_w = routes[w][:c] + routes[w][d:]
            insertion_v = _insertion_delta(
                problem, shortened_v, v, routes[w][c:d], a
            )
            insertion_w = _insertion_delta(
                problem, shortened_w, w, routes[v][a:b], c
            )
            distance = (
                removal_v[0] + removal_w[0] + insertion_v[0] + insertion_w[0]
            )
            minutes = (
                removal_v[1] + removal_w[1] + insertion_v[1] + insertion_w[1]
            )
            if distance < -EPS or (abs(distance) <= EPS and minutes < -EPS):
                block_v = routes[v][a:b]
                block_w = routes[w][c:d]
                routes[v] = shortened_v
                routes[v][a:a] = block_w
                routes[w] = shortened_w
                routes[w][c:c] = block_v
                return True
    return False


def _educate_node_swap(problem, routes, rng):
    """Swap nodes with equal demand between vans; this re-pairs pickups/drops."""
    nodes = []
    for vehicle in range(problem.v):
        for index, node in enumerate(routes[vehicle]):
            nodes.append((vehicle, index, problem.deltas[node]))
    rng.shuffle(nodes)
    checked = 0
    for first in range(len(nodes)):
        v, i, delta_v = nodes[first]
        for second in range(first + 1, len(nodes)):
            w, j, delta_w = nodes[second]
            if v == w or delta_v != delta_w:
                continue
            checked += 1
            if checked > 600:
                return False
            route_v = routes[v]
            route_w = routes[w]
            old_distance = (
                route_stats(problem, route_v, v)[0]
                + route_stats(problem, route_w, w)[0]
            )
            route_v[i], route_w[j] = route_w[j], route_v[i]
            if feasible_route(problem, route_v) and feasible_route(problem, route_w):
                new_distance = (
                    route_stats(problem, route_v, v)[0]
                    + route_stats(problem, route_w, w)[0]
                )
                if new_distance < old_distance - EPS:
                    return True
            route_v[i], route_w[j] = route_w[j], route_v[i]
    return False


def _educate_pair_relocate(problem, routes, rng):
    """Move a zero-sum pickup/drop pair to another route as a new excursion.

    Whole-excursion moves cannot change which pickup is paired with which drop
    when the pair lives inside a larger excursion.  This move re-pairs nodes
    across vans and is cheap because the pair is inserted at a zero-load
    boundary.
    """
    deltas = problem.deltas
    for vehicle in range(problem.v):
        route = routes[vehicle]
        if len(route) < 2:
            continue
        by_delta = {}
        for index, node in enumerate(route):
            by_delta.setdefault(deltas[node], []).append(index)
        pairs = []
        for i, node in enumerate(route):
            for j in by_delta.get(-deltas[node], []):
                if i < j:
                    pairs.append((i, j))
        if not pairs:
            continue
        rng.shuffle(pairs)
        old_distance, old_minutes = route_stats(problem, route, vehicle)
        for i, j in pairs:
            candidate = [
                node for k, node in enumerate(route) if k != i and k != j
            ]
            if not feasible_route(problem, candidate):
                continue
            removed_distance, removed_minutes = route_stats(
                problem, candidate, vehicle
            )
            removed_distance -= old_distance
            removed_minutes -= old_minutes
            first, second = route[i], route[j]
            block = [first, second] if deltas[first] > 0 else [second, first]
            for target in range(problem.v):
                if target == vehicle:
                    continue
                for index in boundaries(problem, routes[target]):
                    added_distance, added_minutes = _insertion_delta(
                        problem, routes[target], target, block, index
                    )
                    distance = removed_distance + added_distance
                    minutes = removed_minutes + added_minutes
                    if distance < -EPS or (
                        abs(distance) <= EPS and minutes < -EPS
                    ):
                        routes[vehicle] = candidate
                        routes[target][index:index] = block
                        return True
    return False


def educate(problem, individual, rng, deadline):
    routes = individual.routes
    while time.perf_counter() < deadline:
        changed = _educate_intra(problem, routes)
        if _educate_relocate(problem, routes, rng):
            changed = True
        if _educate_swap(problem, routes, rng):
            changed = True
        if _educate_pair_relocate(problem, routes, rng):
            changed = True
        if _educate_node_swap(problem, routes, rng):
            changed = True
        if not changed:
            break
    individual.refresh(problem)


# --------------------------------------------------------------------------- #
# Genetic operators
# --------------------------------------------------------------------------- #

def crossover(problem, first, second, rng):
    """Route crossover with a feasible repair of the uncovered nodes."""
    vehicles = list(range(problem.v))
    take = [rng.random() < 0.5 for _ in vehicles]
    if not any(take):
        take[rng.randrange(problem.v)] = True
    if all(take):
        take[rng.randrange(problem.v)] = False

    routes = [[] for _ in vehicles]
    used = set()
    for vehicle in vehicles:
        if take[vehicle]:
            for block in excursions(problem, second.routes[vehicle]):
                routes[vehicle].extend(block)
                used.update(block)

    for vehicle in vehicles:
        if take[vehicle]:
            continue
        for block in excursions(problem, first.routes[vehicle]):
            if used.isdisjoint(block):
                routes[vehicle].extend(block)
                used.update(block)

    uncovered = [node for node in range(problem.n) if node not in used]
    if uncovered:
        trips = _partition_trips(problem, uncovered, rng)
        if trips is None:
            return None
        for trip in trips:
            insert_best(problem, routes, trip)
    return routes


def mutate(problem, individual, rng):
    routes = individual.routes
    moves = []
    for vehicle in range(problem.v):
        for start, stop in _excursion_ranges(problem, routes[vehicle]):
            moves.append((vehicle, start, stop))
    if not moves:
        return
    roll = rng.random()
    if roll < 0.35:
        ruin_recreate(problem, routes, rng, strength=3)
    elif roll < 0.55:
        vehicle, start, stop = rng.choice(moves)
        block = routes[vehicle][start:stop]
        del routes[vehicle][start:stop]
        target = rng.randrange(problem.v)
        index = rng.choice(boundaries(problem, routes[target]))
        routes[target][index:index] = block
    elif roll < 0.9:
        count = 1 if len(moves) == 1 or rng.random() < 0.7 else 2
        chosen = rng.sample(moves, count)
        blocks = []
        for vehicle, start, stop in sorted(chosen, reverse=True):
            blocks.append(routes[vehicle][start:stop])
            del routes[vehicle][start:stop]
        nodes = [node for block in blocks for node in block]
        trips = _partition_trips(problem, nodes, rng)
        if trips is None:
            # The removed excursions are feasible by construction; reuse them
            # rather than inserting an unordered block that may break the load.
            trips = blocks
        for trip in trips:
            insert_best(problem, routes, trip)
    else:
        vehicle = rng.randrange(problem.v)
        if len(routes[vehicle]) >= 2:
            i, j = rng.sample(range(len(routes[vehicle])), 2)
            routes[vehicle][i], routes[vehicle][j] = (
                routes[vehicle][j],
                routes[vehicle][i],
            )
            if not feasible_route(problem, routes[vehicle]):
                routes[vehicle][i], routes[vehicle][j] = (
                    routes[vehicle][j],
                    routes[vehicle][i],
                )
    individual.refresh(problem)


def ruin_recreate(problem, routes, rng, strength=3):
    """Remove a spatially compact set of excursions and rebuild it."""
    if problem.n == 0:
        return
    seed_node = rng.randrange(problem.n)
    items = []
    for vehicle in range(problem.v):
        for start, stop in _excursion_ranges(problem, routes[vehicle]):
            block = routes[vehicle][start:stop]
            distance = min(problem.dist[seed_node][node] for node in block)
            items.append((distance, vehicle, start, stop))
    if not items:
        return
    items.sort(key=lambda item: item[0])
    count = min(len(items), rng.randint(1, max(1, strength)))
    chosen = items[:count]
    blocks = []
    for _, vehicle, start, stop in sorted(
        chosen, key=lambda item: (item[1], item[2]), reverse=True
    ):
        blocks.append(routes[vehicle][start:stop])
        del routes[vehicle][start:stop]
    nodes = [node for block in blocks for node in block]
    trips = _partition_trips(problem, nodes, rng)
    if trips is None:
        # Reuse the original feasible excursions instead of an unordered block.
        trips = blocks
    for trip in trips:
        insert_best(problem, routes, trip)


def _tournament(population, rng):
    contenders = rng.sample(population, min(TOURNAMENT, len(population)))
    return min(contenders, key=lambda individual: individual.cost)


def _assignment(routes):
    assignment = {}
    for vehicle, route in enumerate(routes):
        for node in route:
            assignment[node] = vehicle
    return assignment


def _similarity(first, second, size):
    if size == 0:
        return 1.0
    same = sum(
        1 for node, vehicle in first.items() if second.get(node) == vehicle
    )
    return same / size


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #

def _seed_for(case_id):
    return zlib.crc32(case_id.encode("utf-8"))


def _search(problem, deadline, rng, parameters):
    """One evolutionary run until *deadline*; return the best Individual."""
    population = []
    best = None
    failed_attempts = 0
    while len(population) < parameters.population_size and time.perf_counter() < deadline:
        routes = build_routes(problem, rng)
        if routes is None:
            failed_attempts += 1
            if failed_attempts >= 200:
                break
            continue
        individual = Individual(routes, problem)
        educate(problem, individual, rng, deadline)
        if not is_feasible(problem, individual.routes):
            failed_attempts += 1
            if failed_attempts >= 200:
                break
            continue
        population.append(individual)
        if best is None or individual.cost < best.cost:
            best = individual

    if best is None:
        return None

    stale = 0
    while time.perf_counter() < deadline and stale < parameters.max_stale:
        first = _tournament(population, rng)
        second = _tournament(population, rng)
        if rng.random() < parameters.copy_parent_prob:
            child_routes = [route[:] for route in first.routes]
        else:
            child_routes = crossover(problem, first, second, rng)
        stale += 1
        if child_routes is None:
            continue
        child = Individual(child_routes, problem)
        mutate(problem, child, rng)
        educate(problem, child, rng, deadline)
        if not is_feasible(problem, child.routes):
            continue
        if child.cost < best.cost - EPS:
            best = child
            stale = 0
        # Crowding: replace the most similar individual, not just the worst,
        # so the population keeps several structurally different solutions.
        child_assignment = _assignment(child.routes)
        similar = max(
            range(len(population)),
            key=lambda k: _similarity(
                child_assignment,
                _assignment(population[k].routes),
                problem.n,
            ),
        )
        if child.cost < population[similar].cost * CROWDING_TOLERANCE:
            population[similar] = child
        else:
            worst = max(range(len(population)), key=lambda k: population[k].cost)
            if child.cost < population[worst].cost - EPS:
                population[worst] = child
        if RESTART_PERIOD and stale and stale % RESTART_PERIOD == 0:
            # Restart the weakest half while keeping the best solution.
            order = sorted(range(len(population)), key=lambda k: population[k].cost)
            keep = max(2, len(population) // 2)
            for index in order[keep:]:
                routes = build_routes(problem, rng)
                if routes is None:
                    continue
                fresh = Individual(routes, problem)
                educate(problem, fresh, rng, deadline)
                population[index] = fresh
    return best


def solve(problem, time_limit=DEFAULT_TIME_LIMIT, seed=0, restarts=DEFAULT_RESTARTS,
          *, parameters=DEFAULT_PARAMETERS):
    """Run several independent evolutionary runs and keep the best routes.

    ``time_limit`` is the budget for a single run, so the worst case cost is
    ``time_limit * restarts``.  Easy and medium instances converge long before
    their slice ends and return immediately, so the extra restarts cost almost
    nothing there while hard instances benefit from independent restarts.
    """
    if problem.n == 0:
        return []
    if problem.v == 0:
        return None
    restarts = max(1, int(restarts))
    budget = max(MIN_TIME_LIMIT, time_limit) * restarts
    deadline = time.perf_counter() + budget
    best = None
    for attempt in range(restarts):
        now = time.perf_counter()
        if now >= deadline:
            break
        slice_deadline = now + (deadline - now) / (restarts - attempt)
        rng = random.Random(seed + attempt * 7919)
        individual = _search(problem, slice_deadline, rng, parameters)
        if individual is None:
            continue
        if best is None or individual.cost < best.cost - EPS:
            best = individual
    return None if best is None else best.routes


def routes_to_solution(problem, routes):
    """Convert chunk routes into the benchmark's stops-only solution format."""
    output = []
    for vehicle, route in enumerate(routes):
        stops = []
        for node in route:
            delta = problem.deltas[node]
            station_id = problem.station_ids[node]
            if stops and stops[-1]["station_id"] == station_id:
                last = stops[-1]
                if delta > 0:
                    last["pickup"] = last.get("pickup", 0) + delta
                else:
                    last["drop"] = last.get("drop", 0) - delta
            elif delta > 0:
                stops.append({"station_id": station_id, "pickup": delta})
            else:
                stops.append({"station_id": station_id, "drop": -delta})
        if stops:
            output.append({"truck_id": problem.vehicle_ids[vehicle], "stops": stops})
    return {"routes": output}


def solve_case(case, time_limit=DEFAULT_TIME_LIMIT, seed=None, restarts=DEFAULT_RESTARTS,
               *, parameters=DEFAULT_PARAMETERS):
    """Build the model, run the multi-start search and return a stops solution."""
    problem = Problem(case)
    if problem.n == 0:
        return {"routes": []}
    if seed is None:
        seed = _seed_for(case["id"])
    routes = solve(
        problem, time_limit=time_limit, seed=seed, restarts=restarts,
        parameters=parameters,
    )
    if routes is None and problem.v:
        # A balanced set of indivisible chunks need not admit a capacity-feasible
        # ordering. Retry with smaller chunks before giving up on the GA.
        problem = Problem(case, chunk_limit=CAP // 2)
        routes = solve(
            problem, time_limit=time_limit, seed=seed, restarts=restarts,
            parameters=parameters,
        )
    if routes is None:
        return None
    return routes_to_solution(problem, routes)

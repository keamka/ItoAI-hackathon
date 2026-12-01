"""Problem model shared by all algorithms.

Node 0 is the depot, nodes 1..n are stations (in case order).
Travel data comes from two matrices: ``km`` (distance budget, score) and
``tmin`` (travel minutes). In benchmark mode both are Euclidean, exactly like
``benchmarks/benchmark.py``. In city-graph mode they come from A* on a
road graph with traffic (see ``graph.py``).

The search space is a permutation of *tokens*:
  P  - visit a station with surplus charged scooters (pick up),
  D  - visit a station with a deficit (drop),
  C  - visit a station to collect low-battery scooters,
  DEPOT - optional unloading trip to the depot,
  SEP - separator between vans (van k gets the k-th segment; everything after
        the last separator is an unused pool).
A station gets ceil(amount / (capacity/2)) + 1 tokens of each needed type, so large
transfers can be split between trips and vans.
"""

import math

P, D, C, DEPOT, SEP = 0, 1, 2, 3, 4

# Objective = benchmark score + MAKESPAN_WEIGHT * makespan (final metric 1).
# 0.3 * 180 min = 54 < 100 (one unmet scooter): serving demand always comes
# first, then makespan and distance (final metric 2, already in the score)
# are traded at 1 min of makespan ~ 0.3 km.
DEFAULT_MAKESPAN_WEIGHT = 0.3
TYPE_NAMES = ("P", "D", "C", "DEPOT", "SEP")


def euclid(a, b):
    return math.hypot(a["x_km"] - b["x_km"], a["y_km"] - b["y_km"])


class Problem:
    def __init__(self, case, km=None, tmin=None, makespan_weight=DEFAULT_MAKESPAN_WEIGHT,
                 extra_depot_tokens=None):
        self.case = case
        self.depot = case["depot"]
        self.stations = case["stations"]
        self.ids = ["depot"] + [s["id"] for s in self.stations]
        self.points = [self.depot] + self.stations
        self.n = len(self.points)
        self.speed = case["speed_kmh"]
        self.svc = case["service_minutes_per_scooter"]
        w = case["weights"]
        self.w_unmet, self.w_unc, self.w_km = w["unmet_target"], w["uncollected"], w["distance_km"]
        self.makespan_weight = makespan_weight
        if km is None:
            km = [[euclid(a, b) for b in self.points] for a in self.points]
        if tmin is None:
            tmin = [[d / self.speed * 60 for d in row] for row in km]
        self.km, self.tmin = km, tmin
        z = [0]
        self.avail = z + [s["available"] for s in self.stations]
        self.target = z + [s["target"] for s in self.stations]
        self.low = z + [s["low_battery"] for s in self.stations]
        self.coll = z + [s["collection_required"] for s in self.stations]
        self.trucks = [(t["id"], t["capacity"], t["max_distance_km"], t["shift_minutes"])
                       for t in case["trucks"]]
        self.n_vans = len(self.trucks)
        self._build_tokens(extra_depot_tokens)

    def _build_tokens(self, extra_depot_tokens):
        cap = min((t[1] for t in self.trucks), default=1)
        chunk = max(1, cap / 2)  # half-capacity chunks: lets trips split freely
        types, nodes = [], []

        def add(kind, node, count):
            for _ in range(count):
                types.append(kind)
                nodes.append(node)

        total_coll = 0
        for i in range(1, self.n):
            surplus = self.avail[i] - self.target[i]
            if surplus > 0:
                add(P, i, math.ceil(surplus / chunk) + 1)
            elif surplus < 0:
                add(D, i, math.ceil(-surplus / chunk) + 1)
            if self.coll[i] > 0:
                add(C, i, math.ceil(self.coll[i] / chunk) + 1)
                total_coll += self.coll[i]
        if self.n_vans:
            depots = math.ceil(total_coll / cap) if extra_depot_tokens is None else extra_depot_tokens
            add(DEPOT, 0, depots)
            # n_vans separators: segment k -> van k, tokens after the last
            # separator form an unused pool (lets search drop/restore visits).
            add(SEP, 0, self.n_vans)
        self.ttype, self.tnode = types, nodes
        self.n_tokens = len(types)
        self.work_tokens = [t for t in range(self.n_tokens) if types[t] in (P, D, C)]
        self.depot_tokens = [t for t in range(self.n_tokens) if types[t] == DEPOT]
        self.sep_tokens = [t for t in range(self.n_tokens) if types[t] == SEP]
        self.task_keys = sorted({(nodes[t], types[t]) for t in self.work_tokens})

    def add_token(self, kind, node):
        """Create an extra visit token (constructive heuristics use it when a
        station still has work but all its tokens are already scheduled)."""
        t = self.n_tokens
        self.ttype.append(kind)
        self.tnode.append(node)
        self.n_tokens += 1
        (self.depot_tokens if kind == DEPOT else self.work_tokens).append(t)
        return t

    def nearest(self, node):
        """Stations sorted by distance from ``node`` (cached)."""
        cache = self.__dict__.setdefault("_nearest", {})
        if node not in cache:
            row = self.km[node]
            cache[node] = sorted((j for j in range(1, self.n) if j != node), key=row.__getitem__)
        return cache[node]

    def complete(self, perm):
        """Append tokens missing from ``perm`` to the unused pool (end)."""
        if len(perm) == self.n_tokens:
            return perm
        present = set(perm)
        return perm + [t for t in range(self.n_tokens) if t not in present]

    def lower_bound_unmet(self):
        """Unmet target that no plan can avoid (global supply shortage)."""
        need = sum(max(0, t - a) for a, t in zip(self.avail[1:], self.target[1:]))
        surplus = sum(max(0, a - t) for a, t in zip(self.avail[1:], self.target[1:]))
        return max(0, need - surplus)

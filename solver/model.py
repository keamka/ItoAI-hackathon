"""Problem model for benchmark v2 (weighted road graph).

Matrix indexes: 0..S-1 are stations (case order), S..S+V-1 are the current
locations of the vans (start nodes, or where a van is when we re-plan).
Travel minutes / km between them come from A* on the road network.

The search space is a permutation of *tokens*:
  P   - visit a station with surplus scooters (pick up),
  D   - visit a station with a deficit (drop),
  SEP - separator between vans (van k gets the k-th segment; everything after
        the last separator is an unused pool).
A station gets ceil(amount / (capacity/2)) + 1 tokens of its type, so large
transfers can be split between trips and vans; constructive heuristics add
tokens when they need more visits.

Objective (lower is better):
  W_UNMET * unmet + km_weight * total km + makespan_weight * makespan
W_UNMET = 1000 makes "all imbalances resolved" (the benchmark's ``complete``)
the first priority; then the two final metrics of the brief: makespan
(metric 1) and total distance (metric 2).
"""

import math

P, D, SEP = 0, 1, 4
TYPE_NAMES = {P: "P", D: "D", SEP: "SEP"}
W_UNMET = 1000.0
DEFAULT_MAKESPAN_WEIGHT = 1.0
DEFAULT_KM_WEIGHT = 1.0


class Problem:
    def __init__(self, case, net, stations=None, vans=None,
                 makespan_weight=DEFAULT_MAKESPAN_WEIGHT, km_weight=DEFAULT_KM_WEIGHT):
        """``stations``: current station dicts (default: case); ``vans``:
        current van states [{node, minutes, km, ready, active}] (default: start)."""
        self.case = case
        self.net = net
        stations = case["stations"] if stations is None else stations
        self.stations = stations
        self.S = len(stations)
        self.ids = [s["id"] for s in stations]
        self.trucks = [(t["id"], t["capacity"]) for t in case["trucks"]]
        self.n_vans = len(self.trucks)
        self.deadline = case["deadline_minutes"]
        if vans is None:
            vans = [{"node": net.idx[t["start_node_id"]], "minutes": 0.0, "km": 0.0,
                     "ready": t.get("initial_load", 0), "active": True} for t in case["trucks"]]
        self.graph_nodes = [net.idx[s["node_id"]] for s in stations] + [v["node"] for v in vans]
        self.n = len(self.graph_nodes)
        self.km, self.tmin = net.matrices(self.graph_nodes)
        self.starts = [{"pos": self.S + k, "minutes": v["minutes"], "km": v["km"],
                        "ready": v["ready"], "active": v.get("active", True)}
                       for k, v in enumerate(vans)]
        self.avail = [s["available"] for s in stations]
        self.target = [s["target"] for s in stations]
        self.w_unmet = W_UNMET
        self.makespan_weight = makespan_weight
        self.km_weight = km_weight
        self._build_tokens()

    def _build_tokens(self):
        cap = min((c for _, c in self.trucks), default=1)
        chunk = max(1, cap / 2)
        types, nodes = [], []
        for i in range(self.S):
            diff = self.avail[i] - self.target[i]
            if diff:
                kind = P if diff > 0 else D
                for _ in range(math.ceil(abs(diff) / chunk) + 1):
                    types.append(kind)
                    nodes.append(i)
        for _ in range(self.n_vans):
            types.append(SEP)
            nodes.append(-1)
        self.ttype, self.tnode = types, nodes
        self.n_tokens = len(types)
        self.work_tokens = [t for t in range(self.n_tokens) if types[t] != SEP]
        self.sep_tokens = [t for t in range(self.n_tokens) if types[t] == SEP]

    def add_token(self, kind, node):
        t = self.n_tokens
        self.ttype.append(kind)
        self.tnode.append(node)
        self.n_tokens += 1
        self.work_tokens.append(t)
        return t

    def complete(self, perm):
        """Append tokens missing from ``perm`` to the unused pool (end)."""
        if len(perm) == self.n_tokens:
            return perm
        present = set(perm)
        return perm + [t for t in range(self.n_tokens) if t not in present]

    def nearest(self, node):
        """Stations sorted by travel km from matrix index ``node`` (cached)."""
        cache = self.__dict__.setdefault("_nearest", {})
        if node not in cache:
            row = self.km[node]
            cache[node] = sorted((j for j in range(self.S) if j != node), key=row.__getitem__)
        return cache[node]

    def imbalance(self):
        return sum(max(0, t - a) for a, t in zip(self.avail, self.target))

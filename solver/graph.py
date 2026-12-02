"""Road network of a benchmark v2 case: directed edges, travel minutes per
period (traffic), road closures.

Shortest paths: A* only (Lecture 6). Heuristic h(u) = straight-line distance
to the goal x the smallest "minutes per straight-line km" over all roads of
the case; by the triangle inequality it never overestimates, so A* is
optimal. Cases without coordinates use h = 0 (A* = uniform-cost search).
Ties are broken by distance, like the official evaluator.

Results are cached per (from, to) pair together with the roads the path uses;
closing a road invalidates only the pairs whose path used it.
"""

import heapq
import math


class RoadNetwork:
    def __init__(self, case):
        self.period = case["period"]
        self.node_ids = [n["id"] for n in case["nodes"]]
        self.idx = {nid: k for k, nid in enumerate(self.node_ids)}
        self.xy = [(n.get("x_km"), n.get("y_km")) for n in case["nodes"]]
        self.has_xy = all(x is not None and y is not None for x, y in self.xy)
        self.edge_ids = []
        self.e_from, self.e_to, self.e_km, self.e_min = [], [], [], []
        self.out = [[] for _ in self.node_ids]
        self.eidx = {}
        for e in case["edges"]:
            k = len(self.edge_ids)
            self.eidx[e["id"]] = k
            self.edge_ids.append(e["id"])
            u, v = self.idx[e["from"]], self.idx[e["to"]]
            self.e_from.append(u)
            self.e_to.append(v)
            self.e_km.append(e["distance_km"])
            self.e_min.append(e["travel_minutes"][self.period])
            self.out[u].append((v, k))
        self.closed = set()
        self.ratio = 0.0
        if self.has_xy:
            ratios = []
            for k in range(len(self.edge_ids)):
                d = self._euclid(self.e_from[k], self.e_to[k])
                if d > 1e-12:
                    ratios.append(self.e_min[k] / d)
            self.ratio = min(ratios) if ratios else 0.0
        self.clear_cache()
        self.astar_calls = 0

    def _euclid(self, a, b):
        (x1, y1), (x2, y2) = self.xy[a], self.xy[b]
        return math.hypot(x2 - x1, y2 - y1)

    # ---------------------------------------------------------- A* ---
    def astar(self, src, goal):
        """Fastest open path src -> goal (node indexes).
        Returns (minutes, km, [edge indexes]) or (inf, inf, None)."""
        self.astar_calls += 1
        if src == goal:
            return 0.0, 0.0, []
        closed_roads = self.closed
        e_min, e_km, out = self.e_min, self.e_km, self.out
        use_h = self.has_xy and self.ratio > 0
        if use_h:
            gx, gy = self.xy[goal]
            r = self.ratio
            xy = self.xy
            hyp = math.hypot
        best = {src: (0.0, 0.0)}
        parent = {}
        heap = [(0.0, 0.0, 0.0, src)]
        done = set()
        while heap:
            _, g, km, u = heapq.heappop(heap)
            if u in done:
                continue
            if u == goal:
                path = []
                while u != src:
                    k = parent[u]
                    path.append(k)
                    u = self.e_from[k]
                return g, km, path[::-1]
            done.add(u)
            for v, k in out[u]:
                if k in closed_roads or v in done:
                    continue
                cost = (g + e_min[k], km + e_km[k])
                if cost < best.get(v, (math.inf, math.inf)):
                    best[v] = cost
                    parent[v] = k
                    if use_h:
                        x, y = xy[v]
                        h = hyp(gx - x, gy - y) * r
                    else:
                        h = 0.0
                    heapq.heappush(heap, (cost[0] + h, cost[0], cost[1], v))
        return math.inf, math.inf, None

    # ----------------------------------------------------- cache ---
    def clear_cache(self):
        self._cache = {}
        self._by_edge = {}

    def close(self, edge_ids):
        """Road closure: invalidate cached paths that used a closed road.
        Returns the number of invalidated pairs."""
        changed = 0
        for eid in edge_ids:
            k = self.eidx[eid]
            if k in self.closed:
                continue
            self.closed.add(k)
            for key in self._by_edge.pop(k, ()):
                entry = self._cache.pop(key, None)
                if entry and entry[2]:
                    changed += 1
                    for other in entry[2]:
                        if other != k and other in self._by_edge:
                            self._by_edge[other].discard(key)
        return changed

    def pair(self, a, b):
        """Cached (minutes, km, edges) of the fastest path between nodes."""
        key = (a, b)
        entry = self._cache.get(key)
        if entry is None:
            entry = self.astar(a, b)
            self._cache[key] = entry
            for k in entry[2] or ():
                self._by_edge.setdefault(k, set()).add(key)
        return entry

    def matrices(self, nodes):
        """km and minutes between the given nodes (directed, inf if no path)."""
        n = len(nodes)
        km = [[0.0] * n for _ in range(n)]
        tm = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                if i != j:
                    t, d, _ = self.pair(nodes[i], nodes[j])
                    tm[i][j] = t
                    km[i][j] = d
        return km, tm

    def path_edges(self, a, b):
        """Edge indexes of the cached fastest path a -> b (None if no path)."""
        return self.pair(a, b)[2]

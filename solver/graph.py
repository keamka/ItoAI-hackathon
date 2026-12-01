"""Simplified city road graph with period-dependent traffic and road blocking.

* Grid of intersections over the case map (``spacing`` km), every 4th row and
  column is an avenue (50 km/h), others are streets (30 km/h); a few street
  segments are removed (river, parks...) while keeping the graph connected.
* Depot and stations are POI nodes linked to the two nearest intersections.
* Traffic multiplier (>= 1) per edge depends on the period (brief):
    morning - inbound jams on roads near the centre and on avenues,
    daytime - jams in the business centre,
    evening - outbound jams (same shape as morning, slightly wider),
    night   - free flow.
* ``blocked`` edges (accidents, road repairs) have infinite travel time.

Shortest paths: A* only (Lecture 6) with the admissible heuristic
straight-line distance / maximum free-flow speed (traffic multipliers are >= 1,
so the heuristic never overestimates). Travel matrices are built from A* per
pair and cached together with the roads each path uses; a blocked or jammed
road invalidates only the pairs whose path used it (incremental re-planning).
"""

import heapq
import math
import random

STREET, AVENUE, LINK = "street", "avenue", "link"
SPEED = {STREET: 30.0, AVENUE: 50.0, LINK: 20.0}
MAX_SPEED = max(SPEED.values())


class CityGraph:
    def __init__(self):
        self.xy = []          # node -> (x, y)
        self.adj = []         # node -> [(nbr, edge_id)]
        self.edges = []       # edge_id -> dict(u, v, km, cls, mult)
        self.blocked = set()  # edge ids
        self.poi = []         # POI index (0 depot, 1..n stations) -> node id
        self.poi_ids = []
        self.period = "night"

    # ------------------------------------------------------------ build ---
    def add_node(self, x, y):
        self.xy.append((x, y))
        self.adj.append([])
        return len(self.xy) - 1

    def add_edge(self, u, v, cls):
        (x1, y1), (x2, y2) = self.xy[u], self.xy[v]
        eid = len(self.edges)
        self.edges.append({"u": u, "v": v, "km": math.hypot(x2 - x1, y2 - y1),
                           "cls": cls, "mult": 1.0})
        self.adj[u].append((v, eid))
        self.adj[v].append((u, eid))
        return eid

    @classmethod
    def from_case(cls, case, spacing=None, seed=0, removal=0.08):
        rng = random.Random(seed)
        g = cls()
        pts = [case["depot"]] + case["stations"]
        xs = [p["x_km"] for p in pts]
        ys = [p["y_km"] for p in pts]
        x0, x1 = math.floor(min(xs)), math.ceil(max(xs))
        y0, y1 = math.floor(min(ys)), math.ceil(max(ys))
        size = max(x1 - x0, y1 - y0, 1)
        if spacing is None:
            spacing = 0.5 if size <= 5 else 1.0
        nx = int(round((x1 - x0) / spacing)) + 1
        ny = int(round((y1 - y0) / spacing)) + 1
        grid = {}
        for i in range(nx):
            for j in range(ny):
                grid[i, j] = g.add_node(x0 + i * spacing, y0 + j * spacing)
        for i in range(nx):
            for j in range(ny):
                if i + 1 < nx:
                    g.add_edge(grid[i, j], grid[i + 1, j], AVENUE if j % 4 == 0 else STREET)
                if j + 1 < ny:
                    g.add_edge(grid[i, j], grid[i, j + 1], AVENUE if i % 4 == 0 else STREET)
        # remove some street segments, keep connectivity
        streets = [e for e, d in enumerate(g.edges) if d["cls"] == STREET]
        rng.shuffle(streets)
        for e in streets[:int(removal * len(streets))]:
            g.blocked.add(e)
            if not g.connected():
                g.blocked.discard(e)
        removed = set(g.blocked)
        g.blocked = set()
        g._drop_edges(removed)
        # POIs
        grid_nodes = list(grid.values())
        for p in pts:
            node = g.add_node(p["x_km"], p["y_km"])
            near = sorted(grid_nodes, key=lambda k: math.dist(g.xy[k], (p["x_km"], p["y_km"])))[:2]
            for k in near:
                g.add_edge(node, k, LINK)
            g.poi.append(node)
        g.poi_ids = ["depot"] + [s["id"] for s in case["stations"]]
        g.center = ((x0 + x1) / 2, (y0 + y1) / 2)
        g.size = size
        g.set_period(case.get("period", "night"), seed)
        return g

    def _drop_edges(self, removed):
        old = self.edges
        self.edges = []
        self.adj = [[] for _ in self.xy]
        for e, d in enumerate(old):
            if e not in removed:
                self.add_edge(d["u"], d["v"], d["cls"])

    def connected(self):
        seen = {0}
        stack = [0]
        while stack:
            u = stack.pop()
            for v, e in self.adj[u]:
                if e not in self.blocked and v not in seen:
                    seen.add(v)
                    stack.append(v)
        return len(seen) == len(self.xy)

    # ---------------------------------------------------------- traffic ---
    def set_period(self, period, seed=0):
        """Traffic multipliers for a period of the working day."""
        self.period = period
        rng = random.Random(f"{seed}-{period}")
        cx, cy = self.center
        radius = self.size / 2 or 1
        for d in self.edges:
            (x1, y1), (x2, y2) = self.xy[d["u"]], self.xy[d["v"]]
            r = math.hypot((x1 + x2) / 2 - cx, (y1 + y2) / 2 - cy) / radius  # 0 centre
            if period in ("morning", "evening"):
                width = 0.6 if period == "morning" else 0.8
                jam = 1.0 + 0.8 * math.exp(-(r / width) ** 2)
                if d["cls"] == AVENUE:
                    jam += 0.3
            elif period == "daytime":
                jam = 1.0 + 0.6 * math.exp(-(r / 0.4) ** 2)
            else:
                jam = 1.0
            d["mult"] = jam * (1.0 + 0.15 * rng.random()) if jam > 1 else 1.0
        self.clear_cache()

    def edge_minutes(self, e):
        if e in self.blocked:
            return math.inf
        d = self.edges[e]
        return d["km"] / SPEED[d["cls"]] * 60 * d["mult"]

    def _refresh_weights(self):
        self._w = [self.edge_minutes(e) for e in range(len(self.edges))]

    # -------------------------------------------------- road events ---
    def block(self, e):
        """Accident / road repair: edge becomes impassable. Only cached
        paths that used this edge are invalidated (they get longer)."""
        self.blocked.add(e)
        self._invalidate(e)

    def jam(self, e, factor):
        """Traffic jam on one road: travel time multiplied by ``factor``."""
        self.edges[e]["mult"] *= factor
        if factor >= 1:
            self._invalidate(e)
        else:
            self.clear_cache()

    def unblock(self, e):
        """Road reopened: any path may become shorter -> drop the cache."""
        self.blocked.discard(e)
        self.clear_cache()

    def edge_between(self, u, v):
        for w, e in self.adj[u]:
            if w == v:
                return e
        return None

    # ---------------------------------------------------- shortest paths ---
    def heuristic(self, u, goal):
        (x1, y1), (x2, y2) = self.xy[u], self.xy[goal]
        return math.hypot(x2 - x1, y2 - y1) / MAX_SPEED * 60

    def astar(self, src, goal):
        """A* fastest path. Returns (minutes, km, [nodes]) or (inf, inf, [])."""
        w = self.__dict__.get("_w")
        if w is None or len(w) != len(self.edges):
            self._refresh_weights()
            w = self._w
        xy, adj, edges = self.xy, self.adj, self.edges
        gx, gy = xy[goal]
        k = 60.0 / MAX_SPEED
        hyp = math.hypot
        g_cost = {src: 0.0}
        km = {src: 0.0}
        parent = {src: None}
        x0, y0 = xy[src]
        heap = [(hyp(gx - x0, gy - y0) * k, 0.0, src)]
        closed = set()
        expanded = 0
        while heap:
            _, g, u = heapq.heappop(heap)
            if u in closed:
                continue
            if u == goal:
                path = []
                while u is not None:
                    path.append(u)
                    u = parent[u]
                self.last_expanded = expanded
                return g, km[goal], path[::-1]
            closed.add(u)
            expanded += 1
            for v, e in adj[u]:
                we = w[e]
                if we == math.inf or v in closed:
                    continue
                ng = g + we
                if ng < g_cost.get(v, math.inf):
                    g_cost[v] = ng
                    km[v] = km[u] + edges[e]["km"]
                    parent[v] = u
                    xv, yv = xy[v]
                    heapq.heappush(heap, (ng + hyp(gx - xv, gy - yv) * k, ng, v))
        self.last_expanded = expanded
        return math.inf, math.inf, []

    # ------------------------------------------------------- path cache ---
    def clear_cache(self):
        self._refresh_weights()
        self._cache = {}        # (a, b), a <= b -> (minutes, km, edge ids)
        self._by_edge = {}      # edge id -> set of cached pairs using it

    def _invalidate(self, e):
        if "_cache" not in self.__dict__:
            self.clear_cache()
            return
        self._w[e] = self.edge_minutes(e)
        for key in self._by_edge.pop(e, ()):
            entry = self._cache.pop(key, None)
            if entry:
                for other in entry[2]:
                    if other != e:
                        self._by_edge.get(other, set()).discard(key)

    def pair(self, a, b):
        """Cached A* result between graph nodes a and b (roads are two-way)."""
        if "_cache" not in self.__dict__:
            self.clear_cache()
        if a == b:
            return 0.0, 0.0
        key = (a, b) if a < b else (b, a)
        entry = self._cache.get(key)
        if entry is None:
            minutes, km, path = self.astar(*key)
            used = self.path_edges(path)
            entry = (minutes, km, used)
            self._cache[key] = entry
            for e in used:
                self._by_edge.setdefault(e, set()).add(key)
            self.astar_calls = getattr(self, "astar_calls", 0) + 1
        return entry[0], entry[1]

    def matrices(self, nodes):
        """Travel km and minutes between the given graph nodes: A* per pair,
        cached; after a block/jam only pairs whose path used the changed road
        are recomputed."""
        n = len(nodes)
        km = [[0.0] * n for _ in range(n)]
        tm = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                t, d = self.pair(nodes[i], nodes[j])
                tm[i][j] = tm[j][i] = t
                km[i][j] = km[j][i] = d
        return km, tm

    def path_edges(self, path):
        return [self.edge_between(a, b) for a, b in zip(path, path[1:])]

    def to_json(self):
        return {
            "nodes": [{"x_km": x, "y_km": y} for x, y in self.xy],
            "edges": [{"u": d["u"], "v": d["v"], "km": d["km"], "class": d["cls"],
                       "traffic": round(d["mult"], 3),
                       "minutes": round(self.edge_minutes(e), 4) if e not in self.blocked else None}
                      for e, d in enumerate(self.edges)],
            "poi": {pid: node for pid, node in zip(self.poi_ids, self.poi)},
            "period": self.period,
            "blocked": sorted(self.blocked),
        }

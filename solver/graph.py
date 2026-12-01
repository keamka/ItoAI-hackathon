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

Shortest paths: Dijkstra (one source -> all, used for POI time matrices) and
A* (point-to-point, used for re-routing) with the admissible heuristic
straight-line distance / maximum free-flow speed.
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

    def edge_minutes(self, e):
        if e in self.blocked:
            return math.inf
        d = self.edges[e]
        return d["km"] / SPEED[d["cls"]] * 60 * d["mult"]

    def block(self, e):
        self.blocked.add(e)

    def unblock(self, e):
        self.blocked.discard(e)

    def edge_between(self, u, v):
        for w, e in self.adj[u]:
            if w == v:
                return e
        return None

    # ---------------------------------------------------- shortest paths ---
    def dijkstra(self, src):
        """Fastest paths from src: (minutes, km, parent) lists."""
        n = len(self.xy)
        dist = [math.inf] * n
        km = [math.inf] * n
        parent = [-1] * n
        dist[src] = 0.0
        km[src] = 0.0
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for v, e in self.adj[u]:
                w = self.edge_minutes(e)
                nd = d + w
                if nd < dist[v]:
                    dist[v] = nd
                    km[v] = km[u] + self.edges[e]["km"]
                    parent[v] = u
                    heapq.heappush(heap, (nd, v))
        return dist, km, parent

    def heuristic(self, u, goal):
        (x1, y1), (x2, y2) = self.xy[u], self.xy[goal]
        return math.hypot(x2 - x1, y2 - y1) / MAX_SPEED * 60

    def astar(self, src, goal):
        """A* fastest path. Returns (minutes, km, [nodes]) or (inf, inf, [])."""
        g_cost = {src: 0.0}
        km = {src: 0.0}
        parent = {src: None}
        heap = [(self.heuristic(src, goal), 0.0, src)]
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
            for v, e in self.adj[u]:
                w = self.edge_minutes(e)
                if w == math.inf or v in closed:
                    continue
                ng = g + w
                if ng < g_cost.get(v, math.inf):
                    g_cost[v] = ng
                    km[v] = km[u] + self.edges[e]["km"]
                    parent[v] = u
                    heapq.heappush(heap, (ng + self.heuristic(v, goal), ng, v))
        self.last_expanded = expanded
        return math.inf, math.inf, []

    def matrices(self, nodes):
        """Travel minutes and km between the given graph nodes (Dijkstra)."""
        tm, km = [], []
        for s in nodes:
            dist, k, _ = self.dijkstra(s)
            tm.append([dist[t] for t in nodes])
            km.append([k[t] for t in nodes])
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

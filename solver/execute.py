"""Real-time execution of a plan on the case's road network (benchmark v2).

Closures from ``case["events"]`` are NOT known when planning; they are
revealed at their minute, as in the brief ("while the van is following the
route, information is received that a road is blocked"):

1. t = 0: A* travel matrices, the chosen algorithm plans stops for all vans.
2. Every leg is expanded into roads (A*) with entry/exit minutes.
3. At a closure minute t_e: everything a van has already started is
   committed (a van on a road finishes it; a road entered at t_e or later is
   not committed - the evaluator applies closures before new entries in the
   same minute). Station stock and van loads are updated, the closed roads
   are removed, A* recomputes only paths that used them, and the remaining
   work is re-planned from the vans' current positions:
     repair - same order of remaining stops, new paths,
     replan - the same algorithm warm-started from the repair (25 % budget).
   The better plan (objective) is executed.
4. The executed routes are returned with ``edge_ids`` for every stop, so the
   official evaluator checks our own paths and entry times.
"""

import copy
import time

from .algorithms import solve_problem
from .decoder import decode
from .graph import RoadNetwork
from .model import D, DEFAULT_MAKESPAN_WEIGHT, P, Problem

EPS = 1e-9


def routes_to_perm(prob, remaining):
    """Encode remaining stops [(station index, pickup, drop)] per van as a
    token permutation (warm start for re-planning)."""
    free = {}
    for t in prob.work_tokens:
        free.setdefault((prob.tnode[t], prob.ttype[t]), []).append(t)
    perm = []
    for v in range(prob.n_vans):
        for node, pickup, drop in remaining[v]:
            kind = P if pickup and not drop else D
            lst = free.get((node, kind))
            perm.append(lst.pop() if lst else prob.add_token(kind, node))
        perm.append(prob.sep_tokens[v])
    return prob.complete(perm)


class RealTimeRun:
    def __init__(self, case, algo="sa_ls", seed=0, time_limit=None, time_scale=1.0,
                 makespan_weight=DEFAULT_MAKESPAN_WEIGHT, replan_share=0.25):
        self.case = case
        self.algo = algo
        self.seed = seed
        self.time_limit = time_limit
        self.time_scale = time_scale
        self.makespan_weight = makespan_weight
        self.replan_share = replan_share
        self.net = RoadNetwork(case)
        self.station_index = {s["id"]: k for k, s in enumerate(case["stations"])}
        self.stations = copy.deepcopy(case["stations"])
        self.trucks = case["trucks"]
        self.info = {"algorithm": algo, "seed": seed, "events": [], "plans": []}

    # ------------------------------------------------------------ plan ---
    def _plan(self, vans, start_perm=None, budget=None, label="initial"):
        t0 = time.perf_counter()
        prob = Problem(self.case, self.net, stations=self.stations, vans=vans,
                       makespan_weight=self.makespan_weight)
        res, perm, info = solve_problem(prob, self.algo, self.seed, budget,
                                        1.0 if budget is not None else self.time_scale,
                                        start=start_perm)
        return prob, res, perm, info, time.perf_counter() - t0

    def _expand(self, prob, res, vans):
        """Future timeline per van: items ('edge', k, depart, arrive) and
        ('stop', station index, pickup, drop, minute)."""
        net = self.net
        future = []
        for v, van in enumerate(vans):
            items = []
            node, clock = van["node"], van["minutes"]
            for stop in res.routes[v] if van["active"] else []:
                st = stop["node"]
                target = net.idx[self.case["stations"][st]["node_id"]]
                path = net.path_edges(node, target)
                if path is None:
                    raise RuntimeError(f"no open road to {stop['station_id']}")
                for k in path:
                    items.append(("edge", k, clock, clock + net.e_min[k]))
                    clock += net.e_min[k]
                node = target
                items.append(("stop", st, stop.get("pickup", 0), stop.get("drop", 0), clock))
            future.append(items)
        return future

    # ------------------------------------------------------------- run ---
    def run(self):
        n_vans = len(self.trucks)
        vans = [{"node": self.net.idx[t["start_node_id"]], "minutes": 0.0, "km": 0.0,
                 "ready": t.get("initial_load", 0), "active": True} for t in self.trucks]
        prob, res, perm, info, dt = self._plan(vans, budget=self.time_limit)
        self.info["plans"].append({"minute": 0.0, "reason": "initial", "objective": res.objective,
                                   "makespan": res.makespan, "km": res.km, "unmet": res.unmet,
                                   "compute_s": dt, "iterations": {k: v for k, v in info.items()
                                                                   if k in ("iterations", "generations",
                                                                            "sa_iterations", "ls_runs")}})
        self.history = [[] for _ in range(n_vans)]
        future = self._expand(prob, res, vans)
        budget0 = info["time_limit_s"]
        for event in sorted(self.case["events"], key=lambda e: e["at_minute"]):
            t_e = event["at_minute"]
            vans, remaining = self._commit(future, t_e)
            calls0 = self.net.astar_calls
            invalidated = self.net.close(event["edge_ids"])
            affected = [self.trucks[v]["id"] for v in range(n_vans)
                        if any(it[0] == "edge" and self.net.edge_ids[it[1]] in event["edge_ids"]
                               for it in future[v] if it[0] == "edge" and it[2] >= t_e - EPS)]
            t0 = time.perf_counter()
            prob = Problem(self.case, self.net, stations=self.stations, vans=vans,
                           makespan_weight=self.makespan_weight)
            warm = routes_to_perm(prob, remaining)
            repair = decode(prob, warm, build=True)
            best, how = repair, "repair"
            budget = max(0.05, budget0 * self.replan_share)
            # greedy re-plans from scratch, metaheuristics start from the repair
            res2, _, _ = solve_problem(prob, self.algo, self.seed, budget, 1.0,
                                       start=None if self.algo == "greedy" else warm)
            if res2.objective < repair.objective - EPS:
                best, how = res2, "replan"
            future = self._expand(prob, best, vans)
            dt = time.perf_counter() - t0
            rec = {"minute": t_e, "closed_edge_ids": list(event["edge_ids"]), "affected_vans": affected,
                   "decision": how, "objective_repair": repair.objective,
                   "objective_final": best.objective, "astar_pairs_invalidated": invalidated,
                   "astar_calls": self.net.astar_calls - calls0, "compute_s": dt}
            self.info["events"].append(rec)
            self.info["plans"].append({"minute": t_e, "reason": "closure", "objective": best.objective,
                                       "makespan": best.makespan, "km": best.km, "unmet": best.unmet,
                                       "compute_s": dt})
        self._commit(future, float("inf"))
        return self._solution()

    def _commit(self, future, t_e):
        """Move everything started before t_e into history; return van states
        and the remaining (not started) stops per van."""
        vans, remaining = [], []
        for v, items in enumerate(future):
            k = 0
            while k < len(items):
                it = items[k]
                start = it[2] if it[0] == "edge" else it[4]
                if start >= t_e - EPS:
                    break
                k += 1
            done, rest = items[:k], items[k:]
            self.history[v].extend(done)
            for it in done:
                if it[0] == "stop":
                    st = self.stations[it[1]]
                    st["available"] += it[3] - it[2]
            h = self.history[v]
            node = self.net.idx[self.trucks[v]["start_node_id"]]
            clock = km = 0.0
            load = self.trucks[v].get("initial_load", 0)
            for it in h:
                if it[0] == "edge":
                    node = self.net.e_to[it[1]]
                    clock = it[3]
                    km += self.net.e_km[it[1]]
                else:
                    load += it[2] - it[3]
                    clock = max(clock, it[4])
            vans.append({"node": node, "minutes": clock, "km": km, "ready": load, "active": True})
            remaining.append([(it[1], it[2], it[3]) for it in rest if it[0] == "stop"])
        return vans, remaining

    def _solution(self):
        """Executed routes with edge_ids per stop (evaluator format)."""
        routes = []
        net = self.net
        for v, h in enumerate(self.history):
            stops, pending = [], []
            node = net.idx[self.trucks[v]["start_node_id"]]
            clock = 0.0
            for it in h:
                if it[0] == "edge":
                    pending.append(net.edge_ids[it[1]])
                    node = net.e_to[it[1]]
                    clock = it[3]
                else:
                    stop = {"station_id": self.case["stations"][it[1]]["id"]}
                    if it[2]:
                        stop["pickup"] = it[2]
                    if it[3]:
                        stop["drop"] = it[3]
                    stop["edge_ids"] = pending
                    stops.append(stop)
                    pending = []
            if pending:
                # a van stopped by a re-plan in the middle of a leg: end the
                # route at the nearest station (no action) so the evaluator
                # replays exactly the roads it drove
                stop = self._park(node, clock)
                stop["edge_ids"] = pending + stop.pop("extra")
                stops.append(stop)
            if stops:
                routes.append({"truck_id": self.trucks[v]["id"], "stops": stops})
        return {"routes": routes}

    def _park(self, node, clock):
        best = None
        for k, s in enumerate(self.case["stations"]):
            target = self.net.idx[s["node_id"]]
            t, _, path = self.net.pair(node, target)
            if path is not None and clock + t <= self.case["deadline_minutes"] + EPS:
                if best is None or t < best[0]:
                    best = (t, s["id"], [self.net.edge_ids[e] for e in path])
        if best is None:
            raise RuntimeError("no station reachable to end the route")
        self.info["parked"] = self.info.get("parked", 0) + 1
        return {"station_id": best[1], "extra": best[2]}

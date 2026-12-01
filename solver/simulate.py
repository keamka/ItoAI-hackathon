"""Shift simulation on the city graph with real-time re-planning.

1. Plan: POI travel matrices by A* on the traffic graph (cached), then the chosen
   algorithm (default SA) produces the allocation and stop order.
2. Execute: every leg between stops is expanded into a road path (A*), with
   times for each edge and each service operation.
3. Events at given minutes: ``block`` (accident / road repair), ``unblock``,
   ``jam`` (multiply travel time of an edge). On an event every van's state is
   frozen at that moment (a van on an edge finishes that edge), the graph is
   updated and the remaining work is re-planned from the current state:
     * repair  - same task order, new fastest paths (A*),
     * replan  - short SA + local search warm-started from the repaired plan.
   The better of the two (decoder objective) is executed.
4. Output: route sheets, executed timeline, metrics (makespan = max van time)
   and a JSON log for visualisation.
"""

import copy
import json
import math
import random
import time

from .algorithms import solve_problem
from .decoder import decode
from .graph import CityGraph
from .model import C, D, DEFAULT_MAKESPAN_WEIGHT, DEPOT, P, Problem

EPS = 1e-9


def graph_problem(case, graph, stations=None, vans=None, makespan_weight=DEFAULT_MAKESPAN_WEIGHT):
    """Problem on the road graph. ``stations``: current station state (list of
    dicts); ``vans``: current van states -> virtual start nodes and budgets."""
    case = copy.deepcopy(case)
    if stations is not None:
        case["stations"] = copy.deepcopy(stations)
    nodes = list(graph.poi)
    starts = None
    if vans is not None:
        starts = []
        for k, van in enumerate(vans):
            gx, gy = graph.xy[van["node"]]
            case["stations"].append({"id": f"@{van['id']}", "kind": "van", "x_km": gx, "y_km": gy,
                                     "available": 0, "low_battery": 0, "target": 0,
                                     "collection_required": 0})
            nodes.append(van["node"])
            starts.append({"pos": len(nodes) - 1, "km": van["km"], "minutes": van["minutes"],
                           "ready": van["ready"], "low": van["low"], "active": van["active"]})
    km, tm = graph.matrices(nodes)
    prob = Problem(case, km=km, tmin=tm, makespan_weight=makespan_weight)
    prob.starts = starts
    prob.graph_nodes = nodes
    return prob


def routes_to_perm(prob, routes):
    """Encode planned stops (list per van of (poi, actions)) as a token
    permutation of ``prob`` (warm start for re-planning)."""
    free = {}
    for t in prob.work_tokens:
        free.setdefault((prob.tnode[t], prob.ttype[t]), []).append(t)
    depots = list(prob.depot_tokens)
    perm = []
    for v in range(prob.n_vans):
        for poi, act in routes[v] if v < len(routes) else []:
            if poi == 0:
                perm.append(depots.pop() if depots else prob.add_token(DEPOT, 0))
                continue
            # one token per stop: every visit drops and picks up (look-ahead),
            # only C-tokens collect, so the strongest action defines the kind
            kind = C if act.get("collect") else P if act.get("pickup") else D
            lst = free.get((poi, kind))
            perm.append(lst.pop() if lst else prob.add_token(kind, poi))
        perm.append(prob.sep_tokens[v])
    return prob.complete(perm)


class Simulation:
    def __init__(self, case, algo="sa_ls", seed=0, graph_seed=0, plan_time=None,
                 replan_time=0.5, time_scale=1.0, makespan_weight=DEFAULT_MAKESPAN_WEIGHT):
        self.case = case
        self.algo = algo
        self.seed = seed
        self.rng = random.Random(seed)
        self.graph = CityGraph.from_case(case, seed=graph_seed)
        self.plan_time = plan_time
        self.replan_time = replan_time
        self.time_scale = time_scale
        self.makespan_weight = makespan_weight
        self.svc = case["service_minutes_per_scooter"]
        self.trucks = case["trucks"]
        self.events_log = []
        self.plans = []

    # ----------------------------------------------------------- plan ---
    def initial_plan(self):
        t = time.perf_counter()
        prob = graph_problem(self.case, self.graph, makespan_weight=self.makespan_weight)
        res, perm, info = solve_problem(prob, self.algo, self.seed, self.plan_time, self.time_scale)
        self.prob = prob
        self.history = [{"moves": [], "stops": []} for _ in self.trucks]
        self.stations = copy.deepcopy(self.case["stations"])
        self._schedule(prob, res, start_states=None)
        self.plans.append({"time": 0.0, "reason": "initial", "algorithm": self.algo,
                           "objective": res.objective, "score": res.score,
                           "compute_s": time.perf_counter() - t, "routes": self._plan_json()})
        return info

    def _schedule(self, prob, res, start_states):
        """Expand decoded routes into timed road paths (future part)."""
        g = self.graph
        self.future = []
        for v, truck in enumerate(self.trucks):
            moves, stops = [], []
            if start_states:
                st = start_states[v]
                node, clock, ready, low = st["node"], st["minutes"], st["ready"], st["low"]
                active = st["active"]
            else:
                node, clock, ready, low, active = g.poi[0], 0.0, 0, 0, True
            planned = res.routes[v] if active else []
            legs = []
            for stop in planned:
                sid = stop["station_id"]
                poi = 0 if sid == "depot" else prob.ids.index(sid)
                legs.append((poi, stop))
            if active and (node != g.poi[0] or ready + low > 0 or legs):
                legs.append((0, {"station_id": "depot", "final": True}))
            for poi, stop in legs:
                target = g.poi[poi]
                _, _, path = g.astar(node, target)
                if not path:
                    raise RuntimeError(f"{truck['id']}: no road to {stop['station_id']}")
                for a, b in zip(path, path[1:]):
                    e = g.edge_between(a, b)
                    dt = g.edge_minutes(e)
                    moves.append({"t0": clock, "t1": clock + dt, "u": a, "v": b, "edge": e,
                                  "km": g.edges[e]["km"]})
                    clock += dt
                node = target
                if poi == 0:
                    units = ready + low
                    act = {}
                    ready = low = 0
                else:
                    act = {k: stop[k] for k in ("drop", "pickup", "collect") if stop.get(k)}
                    units = sum(act.values())
                    ready += act.get("pickup", 0) - act.get("drop", 0)
                    low += act.get("collect", 0)
                stops.append({"t_arrive": clock, "t_done": clock + units * self.svc, "poi": poi,
                              "station_id": stop["station_id"], "actions": act,
                              "load_after": [ready, low], "final": bool(stop.get("final"))})
                clock += units * self.svc
            self.future.append({"moves": moves, "stops": stops})

    def _plan_json(self):
        out = []
        for v, f in enumerate(self.future):
            out.append({"truck_id": self.trucks[v]["id"],
                        "stops": [{k: s[k] for k in ("station_id", "actions", "t_arrive", "t_done")}
                                  for s in f["stops"]],
                        "path": [f["moves"][0]["u"]] + [m["v"] for m in f["moves"]] if f["moves"] else []})
        return out

    # -------------------------------------------------------- execute ---
    def _cut(self, t):
        """Commit everything that happens before ``t`` to history and return
        van states at the decision moment."""
        states = []
        for v, f in enumerate(self.future):
            h = self.history[v]
            moves, stops = f["moves"], f["stops"]
            # a van on an edge at time t finishes that edge (no U-turns)
            k = 0
            while k < len(moves) and moves[k]["t0"] < t - EPS:
                k += 1
            end_t = moves[k - 1]["t1"] if k else -math.inf
            # stops reached by the committed moves (or before t) are done;
            # a stop whose service already started is finished
            j = 0
            while j < len(stops) and (stops[j]["t_arrive"] <= end_t + EPS
                                      or stops[j]["t_arrive"] < t - EPS):
                j += 1
            h["moves"].extend(moves[:k])
            h["stops"].extend(stops[:j])
            for st in stops[:j]:
                self._apply(st)
            km_done = sum(m["km"] for m in h["moves"])
            node = h["moves"][-1]["v"] if h["moves"] else self.graph.poi[0]
            clock = h["moves"][-1]["t1"] if h["moves"] else 0.0
            if h["stops"]:
                clock = max(clock, h["stops"][-1]["t_done"])
            finished = bool(h["stops"]) and h["stops"][-1]["final"]
            if not finished and t != math.inf:
                clock = max(clock, t)  # an idle van starts now, not in the past
            ready, low = h["stops"][-1]["load_after"] if h["stops"] else (0, 0)
            states.append({"id": self.trucks[v]["id"], "node": node, "minutes": clock, "km": km_done,
                           "ready": ready, "low": low, "active": not finished,
                           "remaining": [(st["poi"], st["actions"]) for st in stops[j:] if not st["final"]],
                           "future_edges": {m["edge"] for m in moves[k:]}})
        return states

    def _apply(self, s):
        if s["poi"] == 0:
            return
        st = self.stations[s["poi"] - 1]
        a = s["actions"]
        st["available"] += a.get("drop", 0) - a.get("pickup", 0)
        st["low_battery"] -= a.get("collect", 0)
        st["collection_required"] = max(0, st["collection_required"] - a.get("collect", 0))

    def handle_event(self, event):
        t = event["time"]
        states = self._cut(t)
        g = self.graph
        e = event.get("edge")
        if event["type"] == "block" and e is None:
            e = self.pick_edge(t)
        if event["type"] == "block":
            g.block(e)
        elif event["type"] == "unblock":
            g.unblock(e)
        elif event["type"] == "jam":
            g.jam(e, event.get("factor", 3.0))
        affected = [s["id"] for s in states if e in s["future_edges"]]
        t_start = time.perf_counter()
        calls0 = getattr(g, "astar_calls", 0)
        prob = graph_problem(self.case, g, stations=self.stations, vans=states,
                             makespan_weight=self.makespan_weight)
        astar_calls = getattr(g, "astar_calls", 0) - calls0
        warm = routes_to_perm(prob, [s["remaining"] for s in states])
        repair = decode(prob, warm)
        best, best_perm, how = repair, warm, "repair"
        if self.replan_time > 0 and prob.work_tokens:
            res, perm, _ = solve_problem(prob, "sa_ls", self.seed, self.replan_time, 1.0, start=warm)
            if res.objective < repair.objective - EPS:
                best, best_perm, how = res, perm, "replan"
        best = decode(prob, best_perm, build=True)
        self._schedule(prob, best, start_states=states)
        compute = time.perf_counter() - t_start
        u, v = g.edges[e]["u"], g.edges[e]["v"]
        rec = {"time": t, "type": event["type"], "edge": e, "edge_nodes": [u, v],
               "affected_vans": affected, "decision": how, "astar_recomputed_pairs": astar_calls,
               "objective_repair": repair.objective, "objective_final": best.objective,
               "compute_s": compute}
        self.events_log.append(rec)
        self.plans.append({"time": t, "reason": f"{event['type']} edge {e}", "objective": best.objective,
                           "score": best.score, "compute_s": compute, "routes": self._plan_json()})
        return rec

    def pick_edge(self, t):
        """Block a road on the upcoming path of an active van (keeps the city
        connected); falls back to a random road."""
        g = self.graph
        cands = []
        for f in self.future:
            moves = [m for m in f["moves"] if m["t0"] >= t]
            cands.extend(m["edge"] for m in moves[2:12] if g.edges[m["edge"]]["cls"] != "link")
        self.rng.shuffle(cands)
        cands += self.rng.sample(range(len(g.edges)), len(g.edges))
        busy = {m["edge"] for f in self.future for m in f["moves"] if m["t0"] < t}
        for e in cands:
            if e in g.blocked or e in busy:
                continue
            g.blocked.add(e)  # connectivity test only, path cache untouched
            ok = g.connected()
            g.blocked.discard(e)
            if ok:
                return e
        raise RuntimeError("no edge can be blocked")

    def finish(self):
        self._cut(math.inf)
        return self.metrics()

    def metrics(self):
        unmet = sum(max(0, s["target"] - s["available"]) for s in self.stations)
        unc = sum(s["collection_required"] for s in self.stations)
        vans = []
        for v, h in enumerate(self.history):
            km = sum(m["km"] for m in h["moves"])
            end = max([h["moves"][-1]["t1"] if h["moves"] else 0.0] +
                      [s["t_done"] for s in h["stops"]])
            vans.append({"truck_id": self.trucks[v]["id"], "km": km, "minutes": end,
                         "km_budget": self.trucks[v]["max_distance_km"],
                         "shift": self.trucks[v]["shift_minutes"]})
        w = self.case["weights"]
        total_km = sum(x["km"] for x in vans)
        return {"unmet_target": unmet, "uncollected": unc, "distance_km": total_km,
                "makespan_min": max([x["minutes"] for x in vans], default=0.0),
                "vehicle_minutes": sum(x["minutes"] for x in vans),
                "score": w["unmet_target"] * unmet + w["uncollected"] * unc + w["distance_km"] * total_km,
                "vans": vans}

    def validate(self):
        """Independent replay of executed stops: capacity, stock, budgets."""
        stations = {s["id"]: dict(s) for s in self.case["stations"]}
        events = []
        for v, h in enumerate(self.history):
            for s in h["stops"]:
                events.append((s["t_arrive"], v, s))
        events.sort(key=lambda x: (x[0], x[1]))
        loads = [[0, 0] for _ in self.trucks]
        for _, v, s in events:
            cap = self.trucks[v]["capacity"]
            if s["poi"] == 0:
                loads[v] = [0, 0]
                continue
            st = stations[s["station_id"]]
            a = s["actions"]
            if a.get("drop", 0) > loads[v][0]:
                raise ValueError("drop exceeds load")
            loads[v][0] -= a.get("drop", 0)
            st["available"] += a.get("drop", 0)
            if a.get("pickup", 0) > st["available"] or a.get("collect", 0) > st["low_battery"]:
                raise ValueError("stock exceeded")
            st["available"] -= a.get("pickup", 0)
            st["low_battery"] -= a.get("collect", 0)
            loads[v][0] += a.get("pickup", 0)
            loads[v][1] += a.get("collect", 0)
            if sum(loads[v]) > cap:
                raise ValueError("capacity exceeded")
        m = self.metrics()
        for x in m["vans"]:
            if x["km"] > x["km_budget"] + 1e-6 or x["minutes"] > x["shift"] + 1e-6:
                raise ValueError(f"{x['truck_id']}: budget exceeded {x}")
            if self.history[[t["id"] for t in self.trucks].index(x["truck_id"])]["moves"]:
                last = self.history[[t["id"] for t in self.trucks].index(x["truck_id"])]["moves"][-1]
                if last["v"] != self.graph.poi[0]:
                    raise ValueError("van did not return to depot")
        return True

    def route_sheets(self):
        """Executed route sheet per van: legs with road paths and times."""
        g = self.graph
        sheets = []
        for v, h in enumerate(self.history):
            legs, mi = [], 0
            prev = "depot"
            for s in h["stops"]:
                path_moves = []
                while mi < len(h["moves"]) and h["moves"][mi]["t1"] <= s["t_arrive"] + EPS:
                    path_moves.append(h["moves"][mi])
                    mi += 1
                legs.append({"from": prev, "to": s["station_id"],
                             "depart_min": round(path_moves[0]["t0"], 2) if path_moves else round(s["t_arrive"], 2),
                             "arrive_min": round(s["t_arrive"], 2),
                             "travel_min": round(sum(m["t1"] - m["t0"] for m in path_moves), 2),
                             "km": round(sum(m["km"] for m in path_moves), 3),
                             "path": ([path_moves[0]["u"]] + [m["v"] for m in path_moves]) if path_moves else [],
                             "actions": s["actions"], "done_min": round(s["t_done"], 2)})
                prev = s["station_id"]
            sheets.append({"truck_id": self.trucks[v]["id"], "legs": legs})
        return sheets

    def log(self):
        return {"case_id": self.case["id"], "period": self.case["period"], "algorithm": self.algo,
                "graph": self.graph.to_json(),
                "initial_stations": self.case["stations"], "final_stations": self.stations,
                "plans": self.plans, "events": self.events_log,
                "timeline": [{"truck_id": self.trucks[v]["id"], "moves": h["moves"], "stops": h["stops"]}
                             for v, h in enumerate(self.history)],
                "route_sheets": self.route_sheets(), "metrics": self.metrics()}


def run_simulation(case, algo="sa_ls", events=None, seed=0, graph_seed=0, plan_time=None,
                   replan_time=0.5, auto_blocks=2, makespan_weight=DEFAULT_MAKESPAN_WEIGHT):
    """Plan, execute with events, validate. ``events``: list of dicts
    {"time": minute, "type": "block"|"unblock"|"jam", "edge": id (optional for block)}.
    Without events, ``auto_blocks`` accidents are generated on vans' paths."""
    sim = Simulation(case, algo, seed, graph_seed, plan_time, replan_time,
                     makespan_weight=makespan_weight)
    sim.initial_plan()
    if events is None:
        horizon = max([f["moves"][-1]["t1"] for f in sim.future if f["moves"]], default=0.0)
        events = [{"time": round(horizon * (k + 1) / (auto_blocks + 2), 1), "type": "block"}
                  for k in range(auto_blocks)]
    for ev in sorted(events, key=lambda e: e["time"]):
        sim.handle_event(ev)
    sim.finish()
    sim.validate()
    return sim


def main():
    import argparse
    from pathlib import Path
    ap = argparse.ArgumentParser(description="Simulate a shift on the city graph with road blocking")
    ap.add_argument("case", type=Path)
    ap.add_argument("--algo", default="sa_ls")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--graph-seed", type=int, default=0)
    ap.add_argument("--blocks", type=int, default=2, help="automatic accidents when no --event")
    ap.add_argument("--event", action="append", default=[],
                    help="TIME:block[:EDGE] | TIME:unblock:EDGE | TIME:jam:EDGE[:FACTOR]")
    ap.add_argument("--plan-time", type=float)
    ap.add_argument("--replan-time", type=float, default=0.5)
    ap.add_argument("--makespan-weight", type=float, default=DEFAULT_MAKESPAN_WEIGHT)
    ap.add_argument("--output", type=Path, help="JSON log for visualisation")
    a = ap.parse_args()
    case = json.loads(a.case.read_text(encoding="utf-8-sig"))
    events = None
    if a.event:
        events = []
        for spec in a.event:
            parts = spec.split(":")
            ev = {"time": float(parts[0]), "type": parts[1]}
            if len(parts) > 2:
                ev["edge"] = int(parts[2])
            if len(parts) > 3:
                ev["factor"] = float(parts[3])
            events.append(ev)
    sim = run_simulation(case, a.algo, events, a.seed, a.graph_seed, a.plan_time, a.replan_time,
                         a.blocks, a.makespan_weight)
    m = sim.metrics()
    print(f"case {case['id']} ({case['period']}), algorithm {a.algo}")
    for p in sim.plans[:1]:
        print(f"initial plan: score {p['score']:.1f}, computed in {p['compute_s']:.2f}s")
    for ev in sim.events_log:
        print(f"t={ev['time']:6.1f} min  {ev['type']} edge {ev['edge']} {ev['edge_nodes']}  affected {ev['affected_vans'] or '-'}"
              f"  A* pairs {ev['astar_recomputed_pairs']}  -> {ev['decision']} (objective {ev['objective_repair']:.1f} -> {ev['objective_final']:.1f},"
              f" {ev['compute_s'] * 1000:.0f} ms)")
    for sheet in sim.route_sheets():
        print(f"\n{sheet['truck_id']}:")
        for leg in sheet["legs"]:
            act = ", ".join(f"{k} {v}" for k, v in leg["actions"].items()) or "unload"
            print(f"  {leg['depart_min']:6.1f} -> {leg['arrive_min']:6.1f}  {leg['from']:>6} -> {leg['to']:<6}"
                  f" {leg['km']:5.2f} km {len(leg['path']):3d} nodes  [{act}]")
    print(f"\nunmet {m['unmet_target']}, uncollected {m['uncollected']}, km {m['distance_km']:.1f}, "
          f"makespan {m['makespan_min']:.1f} min, score {m['score']:.1f}")
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(sim.log(), ensure_ascii=False), encoding="utf-8")
        print(f"log -> {a.output}")


if __name__ == "__main__":
    main()

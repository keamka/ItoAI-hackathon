"""Explicit path planning for the scooter benchmark.

The official evaluator has two modes:

* without ``edge_ids`` it chooses the fastest path itself and reroutes when a
  road closes;
* with ``edge_ids`` it verifies the exact edge sequence, including that every
  edge is still open when the van enters it.

The main comparison table must use the second mode.  This module builds those
paths.  Because closures happen at known absolute minutes, a plain shortest
path is not enough: an edge later in the path may close before the van reaches
it.  The planner therefore runs a time-dependent Dijkstra where an edge may be
used only if the van enters it strictly before its closure minute.
"""

import heapq
import math

EPS = 1e-9


def closure_schedule(case):
    """Map edge ID -> earliest minute at which the edge is closed."""
    schedule = {}
    for event in case["events"]:
        minute = event["at_minute"]
        for edge_id in event["edge_ids"]:
            if edge_id not in schedule or minute < schedule[edge_id]:
                schedule[edge_id] = minute
    return schedule


def fastest_path(graph, case, source, target, departure, closures):
    """Return (edge_ids, arrival_minute, distance_km) or None.

    Edge availability depends on the time the van reaches the edge's tail.
    Closures only add restrictions, so the earliest arrival at a node always
    dominates a later one and Dijkstra remains valid.
    """
    if source == target:
        return (), departure, 0.0

    queue = [(departure, 0.0, source)]
    best = {source: (departure, 0.0)}
    parent = {}

    while queue:
        minutes, km, node = heapq.heappop(queue)
        if (minutes, km) != best.get(node):
            continue
        if node == target:
            route = []
            while node != source:
                edge = parent[node]
                route.append(edge["id"])
                node = edge["from"]
            route.reverse()
            return tuple(route), minutes, km
        for edge in graph.outgoing[node]:
            close = closures.get(edge["id"])
            if close is not None and minutes >= close - EPS:
                continue
            following = edge["to"]
            cost = (minutes + graph.minutes(edge), km + edge["distance_km"])
            if cost < best.get(following, (math.inf, math.inf)):
                best[following] = cost
                parent[following] = edge
                heapq.heappush(queue, (*cost, following))
    return None


def attach_explicit_paths(case, graph, solution):
    """Return a copy of *solution* with ``edge_ids`` on every stop, or None.

    A stop that is already at the van's current node gets an empty list, as
    required by the agreed rules.
    """
    stations = {station["id"]: station for station in case["stations"]}
    trucks = {truck["id"]: truck for truck in case["trucks"]}
    closures = closure_schedule(case)
    deadline = case["deadline_minutes"]
    routes = []

    for route in solution["routes"]:
        truck = trucks[route["truck_id"]]
        node = truck["start_node_id"]
        minute = 0.0
        stops = []
        for stop in route["stops"]:
            target = stations[stop["station_id"]]["node_id"]
            path = fastest_path(graph, case, node, target, minute, closures)
            if path is None:
                return None
            edge_ids, minute, _ = path
            if minute > deadline + EPS:
                return None
            explicit = dict(stop)
            explicit["edge_ids"] = list(edge_ids)
            stops.append(explicit)
            node = target
        routes.append({"truck_id": route["truck_id"], "stops": stops})
    return {"routes": routes}

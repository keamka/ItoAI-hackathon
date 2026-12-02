"""Decoder: token permutation -> feasible plan (indirect representation).

Every permutation decodes into a plan that respects capacity, stock and the
deadline, so the metaheuristics only search over orders. Quantities are
chosen greedily at each visit:

* drop   = min(load, deficit of the station),
* pickup = min(surplus, free space, deficit of stations visited later by the
           same van minus what is already on board)   (look-ahead),
* a token whose visit would do nothing, or whose arrival is after the
  deadline (or unreachable), is skipped (no travel).

Vans start at their own nodes and do not return (benchmark v2). In ``build``
mode a van that would finish with scooters on board gets its last pickups
reduced ("trim"), so every van ends empty, as ``complete`` requires.
"""

from .model import SEP

EPS = 1e-9


class Decoded:
    __slots__ = ("objective", "unmet", "km", "makespan", "van_km", "van_minutes",
                 "routes", "visits", "checkpoints")

    def as_solution(self, prob):
        routes = []
        for v, stops in enumerate(self.routes):
            if stops:
                routes.append({"truck_id": prob.trucks[v][0],
                               "stops": [{k: s[k] for k in ("station_id", "pickup", "drop") if k in s}
                                         for s in stops]})
        return {"routes": routes}


def split_segments(prob, perm, start=0, first_van=0):
    """Return [(van, start_index, tokens)] for vans first_van.. (pool ignored)."""
    out = []
    ttype = prob.ttype
    v, begin, cur = first_van, start, []
    n_vans = prob.n_vans
    for idx in range(start, len(perm)):
        t = perm[idx]
        if ttype[t] == SEP:
            out.append((v, begin, cur))
            v += 1
            if v >= n_vans:
                return out
            begin, cur = idx + 1, []
        else:
            cur.append(t)
    out.append((v, begin, cur))
    v += 1
    while v < n_vans:
        out.append((v, len(perm), []))
        v += 1
    return out


def _trim(stops, extra):
    """Reduce pickups (latest first) by ``extra`` so the van ends empty while
    every drop stays covered by the load on board."""
    loads = []  # load after drop (before pickup) at each stop
    load = stops[0]["load_before"] if stops else 0
    for s in stops:
        load -= s.get("drop", 0)
        loads.append(load)
        load += s.get("pickup", 0)
    for k in range(len(stops) - 1, -1, -1):
        if extra <= 0:
            break
        pk = stops[k].get("pickup", 0)
        if not pk:
            continue
        slack = min([loads[j] for j in range(k + 1, len(stops))], default=extra)
        x = min(extra, pk, slack)
        if x <= 0:
            continue
        stops[k]["pickup"] = pk - x
        for j in range(k + 1, len(stops)):
            loads[j] -= x
        extra -= x
    return extra


def decode(prob, perm, build=False, resume=None):
    """Return a Decoded object. ``build`` also fills routes (stops with
    station_id/pickup/drop and the matrix node index).

    ``resume=(previous_decoded, lo)``: the permutation equals the one decoded
    in ``previous_decoded`` before index ``lo``; vans that end before ``lo``
    are restored from checkpoints instead of being decoded again.
    """
    ttype, tnode = prob.ttype, prob.tnode
    km_m, t_m = prob.km, prob.tmin
    target = prob.target
    avail = prob.avail[:]
    deadline = prob.deadline + EPS
    starts = prob.starts
    total_km = 0.0
    makespan = 0.0
    van_km, van_min = [], []
    routes = [] if build else None
    visits = [] if build else None
    checkpoints = []
    first_van, first_idx = 0, 0
    if resume is not None and not build and prob.n_vans:
        prev, lo = resume
        cps = prev.checkpoints
        k = 0
        while k + 1 < len(cps) and cps[k + 1][0] <= lo:
            k += 1
        first_idx, av0, total_km, makespan, vk, vm = cps[k]
        avail = av0[:]
        van_km, van_min = vk[:k], vm[:k]
        checkpoints = cps[:k]
        first_van = k
    segs = split_segments(prob, perm, first_idx, first_van) if prob.n_vans else []
    for v, seg_start, seg in segs:
        if not build:
            checkpoints.append((seg_start, avail[:], total_km, makespan, van_km, van_min))
        cap = prob.trucks[v][1]
        st = starts[v]
        pos, t, km, ready = st["pos"], st["minutes"], st["km"], st["ready"]
        if not st["active"]:
            seg = []
        stops = [] if build else None
        # look-ahead: deficit of distinct stations visited after each position
        L = len(seg)
        suffix = [0] * (L + 1)
        seen = set()
        acc = 0
        for k in range(L - 1, -1, -1):
            suffix[k + 1] = acc
            node = tnode[seg[k]]
            if node not in seen:
                seen.add(node)
                nd = target[node] - avail[node]
                if nd > 0:
                    acc += nd
        suffix[0] = acc
        for k in range(L):
            node = tnode[seg[k]]
            av = avail[node]
            need = target[node] - av
            drop = ready if ready < need else (need if need > 0 else 0)
            pk = 0
            sur = av + drop - target[node]
            if sur > 0:
                want = suffix[k + 1] - (ready - drop)
                if want > 0:
                    free = cap - ready + drop
                    pk = min(sur, want, free)
            if drop + pk == 0:
                continue
            arr = t + t_m[pos][node]
            if arr > deadline:
                continue
            if build:
                stops.append({"station_id": prob.ids[node], "drop": drop, "pickup": pk,
                              "node": node, "from": pos, "arrive": arr, "load_before": ready})
                visits.append((v, node))
            km += km_m[pos][node]
            t = arr
            ready += pk - drop
            avail[node] = av + drop - pk
            pos = node
        if build and ready > 0:
            # trimmed scooters simply stay at their (surplus) stations
            ready = _trim(stops, ready)
            avail = _replay_avail(prob, routes + [stops], v)
        if build:
            for s in stops:
                if not s["pickup"]:
                    del s["pickup"]
                if not s["drop"]:
                    del s["drop"]
            routes.append(stops)
        total_km += km
        van_km.append(km)
        van_min.append(t)
        if t > makespan:
            makespan = t
    unmet = 0
    for i in range(prob.S):
        d = target[i] - avail[i]
        if d > 0:
            unmet += d
    res = Decoded()
    res.unmet, res.km, res.makespan = unmet, total_km, makespan
    res.objective = (prob.w_unmet * unmet + prob.km_weight * total_km
                     + prob.makespan_weight * makespan)
    res.van_km, res.van_minutes = van_km, van_min
    res.routes, res.visits = routes, visits
    res.checkpoints = checkpoints
    return res


def _replay_avail(prob, routes, upto):
    """Station stock after the given routes (used after trimming)."""
    avail = prob.avail[:]
    for stops in routes[:upto + 1]:
        for s in stops:
            avail[s["node"]] += s.get("drop", 0) - s.get("pickup", 0)
    return avail


def objective(prob, perm):
    return decode(prob, perm).objective

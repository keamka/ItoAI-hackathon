"""Decoder: token permutation -> feasible plan (indirect representation).

Every permutation decodes into a plan that satisfies capacity, stock,
distance budget and shift constraints, so all metaheuristics only search over
orders and never produce invalid solutions. Quantities are chosen greedily:

* drop = min(charged load, station deficit)  (at any visited station);
* pickup = min(surplus, free space, time slack, deficit of stations that are
  still ahead in this van's segment minus charged load)  (look-ahead);
* collect = min(required collection, free space, time slack)  (C-tokens only);
* a token whose visit would do nothing, or does not fit in the van budget,
  is skipped (no travel);
* a C/P token that is blocked only by low-battery load triggers an automatic
  depot detour when it fits.
"""

from .model import P, D, C, DEPOT, SEP

EPS = 1e-9


class Decoded:
    __slots__ = ("objective", "score", "unmet", "uncollected", "km", "makespan",
                 "van_km", "van_minutes", "routes", "visits", "checkpoints")

    def as_solution(self, prob):
        routes = []
        for v, stops in enumerate(self.routes):
            if stops:
                routes.append({"truck_id": prob.trucks[v][0], "stops": stops})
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


def decode(prob, perm, build=False, resume=None):
    """Return a Decoded object. ``build`` also fills routes (benchmark stops).

    ``resume=(previous_decoded, lo)``: the permutation equals the one decoded
    in ``previous_decoded`` before index ``lo``; vans that end before ``lo``
    are restored from checkpoints instead of being decoded again.
    """
    ttype, tnode = prob.ttype, prob.tnode
    km_m, t_m = prob.km, prob.tmin
    svc = prob.svc
    two_svc = 2 * svc
    avail = prob.avail[:]
    target = prob.target
    low = prob.low[:]
    coll = prob.coll[:]
    starts = getattr(prob, "starts", None)
    total_km = 0.0
    makespan = 0.0
    van_km, van_min = [], []
    routes = [] if build else None
    visits = [] if build else None  # (van, node) sequence for pheromones etc.
    checkpoints = []
    first_van, first_idx = 0, 0
    if resume is not None and not build and prob.n_vans:
        prev, lo = resume
        cps = prev.checkpoints
        k = 0
        while k + 1 < len(cps) and cps[k + 1][0] <= lo:
            k += 1
        first_idx, av0, low0, coll0, total_km, makespan, vk, vm = cps[k]
        avail, low, coll = av0[:], low0[:], coll0[:]
        van_km, van_min = vk[:k], vm[:k]
        checkpoints = cps[:k]
        first_van = k
    segs = split_segments(prob, perm, first_idx, first_van) if prob.n_vans else []
    for v, seg_start, seg in segs:
        if not build:
            checkpoints.append((seg_start, avail[:], low[:], coll[:], total_km, makespan,
                                van_km, van_min))
        _, cap, maxkm, shift = prob.trucks[v]
        if starts:
            st = starts[v]
            pos, km, mins, ready, lowl = st["pos"], st["km"], st["minutes"], st["ready"], st["low"]
            if not st.get("active", True):
                seg = []
        else:
            pos, km, mins, ready, lowl = 0, 0.0, 0.0, 0, 0
        stops = [] if build else None
        # Look-ahead: deficit of distinct stations visited strictly after each
        # position and before the next depot token (depot unloads charged load).
        L = len(seg)
        suffix = [0] * (L + 1)
        seen = set()
        acc = 0
        for k in range(L - 1, -1, -1):
            suffix[k + 1] = acc
            t = seg[k]
            if ttype[t] == DEPOT:
                acc = 0
                seen = set()
            elif ttype[t] <= C:  # any station visit can drop (P, D, C)
                node = tnode[t]
                if node not in seen:
                    seen.add(node)
                    nd = target[node] - avail[node]
                    if nd > 0:
                        acc += nd
        suffix[0] = acc
        for k in range(L):
            t = seg[k]
            kind = ttype[t]
            if kind == DEPOT:
                if lowl > 0 and pos != 0:
                    km += km_m[pos][0]
                    mins += t_m[pos][0] + svc * (ready + lowl)
                    ready = lowl = 0
                    pos = 0
                    if build:
                        stops.append({"station_id": "depot"})
                        visits.append((v, 0))
                continue
            node = tnode[t]
            # quantities
            av = avail[node]
            need = target[node] - av
            drop = ready if ready < need else (need if need > 0 else 0)
            load_after = ready - drop + lowl
            free = cap - load_after
            av2 = av + drop
            pk = 0
            sur = av2 - target[node]
            if sur > 0:
                want = suffix[k + 1] - (ready - drop)
                if want > 0:
                    pk = min(sur, want)
            cl = coll[node] if kind == C else 0
            desired = pk + cl
            if desired > free and lowl > 0 and ready == 0 and pos != 0 and kind != D:
                # depot detour to empty the van, then come back
                dk = km + km_m[pos][0] + km_m[0][node] + km_m[node][0]
                base = (mins + t_m[pos][0] + svc * lowl + t_m[0][node] + t_m[node][0])
                if dk <= maxkm + EPS and base + two_svc * min(desired, cap) <= shift + EPS:
                    km += km_m[pos][0]
                    mins += t_m[pos][0] + svc * lowl
                    lowl = 0
                    pos = 0
                    if build:
                        stops.append({"station_id": "depot"})
                        visits.append((v, 0))
                    load_after = 0
                    free = cap
            if pk > free:
                pk = free
            if cl > free - pk:
                cl = free - pk
            if drop + pk + cl == 0:
                continue
            dk = km + km_m[pos][node] + km_m[node][0]
            if dk > maxkm + EPS:
                continue
            base = mins + t_m[pos][node] + t_m[node][0] + svc * (ready + lowl)
            if base > shift + EPS:
                continue
            if svc > 0:
                units = int((shift - base + EPS) / two_svc)
                if pk > units:
                    pk = units
                if cl > units - pk:
                    cl = units - pk
                if drop + pk + cl == 0:
                    continue
            km += km_m[pos][node]
            mins += t_m[pos][node] + svc * (drop + pk + cl)
            ready += pk - drop
            lowl += cl
            avail[node] = av2 - pk
            low[node] -= cl
            coll[node] -= cl
            pos = node
            if build:
                stop = {"station_id": prob.ids[node]}
                if drop:
                    stop["drop"] = drop
                if pk:
                    stop["pickup"] = pk
                if cl:
                    stop["collect"] = cl
                # Consecutive visits of one station stay separate stops (0 km),
                # which keeps the evaluator's drop->pickup->collect order valid.
                stops.append(stop)
                visits.append((v, node))
        if pos != 0 or ready + lowl > 0:
            km += km_m[pos][0]
            mins += t_m[pos][0] + svc * (ready + lowl)
        total_km += km
        van_km.append(km)
        van_min.append(mins)
        if mins > makespan:
            makespan = mins
        if build:
            routes.append(stops)
    unmet = 0
    unc = 0
    for i in range(1, prob.n):
        d = target[i] - avail[i]
        if d > 0:
            unmet += d
        if coll[i] > 0:
            unc += coll[i]
    res = Decoded()
    res.unmet, res.uncollected, res.km, res.makespan = unmet, unc, total_km, makespan
    res.score = prob.w_unmet * unmet + prob.w_unc * unc + prob.w_km * total_km
    res.objective = res.score + prob.makespan_weight * makespan
    res.van_km, res.van_minutes = van_km, van_min
    res.routes, res.visits = routes, visits
    res.checkpoints = checkpoints
    return res


def objective(prob, perm):
    return decode(prob, perm).objective

"""Constructive heuristics: greedy "value per km" insertion and its stochastic
variant used by Ant Colony Optimization.

Each van starts at the depot (or its replanning start state) and repeatedly
chooses the next token with the best ratio

    value = w_unmet * drop + w_unc * collect + k * w_unmet * pickup
    ratio = value / (travel minutes + service minutes + 0.5)   (or per km)

among feasible tokens (the van must still be able to return to the depot within
its km and shift budgets). When the van is blocked by low-battery load it goes
to the depot. The result is encoded as a token permutation for the decoder.
"""

from .decoder import decode
from .model import C, DEPOT, P

EPS = 1e-9


def construct(prob, rng=None, tau=None, alpha=1.0, beta=2.0, candidates=12,
              pk_weight=1.2, per_minute=True):
    """Greedy when ``rng`` is None, otherwise roulette (ACO) over top candidates.

    Returns (perm, edges) where edges are (from_node, to_node) moves used for
    pheromone updates.
    """
    ttype, tnode = prob.ttype, prob.tnode
    km_m, t_m, svc = prob.km, prob.tmin, prob.svc
    avail = prob.avail[:]
    target = prob.target
    coll = prob.coll[:]
    starts = getattr(prob, "starts", None)
    free_tokens = {}
    for t in prob.work_tokens:
        free_tokens.setdefault((tnode[t], ttype[t]), []).append(t)
    for lst in free_tokens.values():
        lst.reverse()
    keys = list(free_tokens)
    depot_pool = list(prob.depot_tokens)
    seps = list(prob.sep_tokens)
    perm, edges = [], []
    global_need = sum(max(0, target[i] - avail[i]) for i in range(1, prob.n))
    for v in range(prob.n_vans):
        _, cap, maxkm, shift = prob.trucks[v]
        if starts:
            st = starts[v]
            pos, km, mins, ready, lowl = st["pos"], st["km"], st["minutes"], st["ready"], st["low"]
            active = st.get("active", True)
        else:
            pos, km, mins, ready, lowl = 0, 0.0, 0.0, 0, 0
            active = True
        while active:
            best = []
            for key in keys:
                node, kind = key
                av = avail[node]
                need = target[node] - av
                drop = min(ready, need) if need > 0 else 0
                free = cap - (ready - drop) - lowl
                sur = av + drop - target[node]
                pk = 0
                if kind == P and sur > 0:
                    pk = max(0, min(sur, free, global_need - (ready - drop)))
                cl = min(coll[node], free - pk) if kind == C else 0
                if drop + pk + cl == 0:
                    continue
                if km + km_m[pos][node] + km_m[node][0] > maxkm + EPS:
                    continue
                base = mins + t_m[pos][node] + t_m[node][0] + svc * (ready + lowl)
                if base > shift + EPS:
                    continue
                if svc > 0:
                    units = int((shift - base + EPS) / (2 * svc))
                    pk = min(pk, units)
                    cl = min(cl, units - pk)
                    if drop + pk + cl == 0:
                        continue
                value = prob.w_unmet * drop + prob.w_unc * cl + pk_weight * prob.w_unmet * pk
                if per_minute:
                    eta = value / (t_m[pos][node] + svc * (drop + 2 * (pk + cl)) + 0.5)
                else:
                    eta = value / (km_m[pos][node] + 0.2)
                best.append((eta, key, drop, pk, cl))
            if not best:
                if lowl > 0 and pos != 0 and _any_collect_left(keys, coll):
                    # empty the van and try again
                    t = depot_pool.pop() if depot_pool else prob.add_token(DEPOT, 0)
                    perm.append(t)
                    edges.append((pos, 0))
                    km += km_m[pos][0]
                    mins += t_m[pos][0] + svc * (ready + lowl)
                    ready = lowl = 0
                    pos = 0
                    continue
                break
            if rng is None:
                choice = max(best)
            else:
                best.sort(reverse=True)
                best = best[:candidates]
                weights = [(b[0] ** beta) * ((tau[pos][b[1][0]] if tau else 1.0) ** alpha)
                           for b in best]
                r = rng.random() * sum(weights)
                acc = 0.0
                choice = best[-1]
                for b, w in zip(best, weights):
                    acc += w
                    if acc >= r:
                        choice = b
                        break
            _, key, drop, pk, cl = choice
            node = key[0]
            lst = free_tokens[key]
            t = lst.pop() if lst else prob.add_token(key[1], node)
            perm.append(t)
            edges.append((pos, node))
            km += km_m[pos][node]
            mins += t_m[pos][node] + svc * (drop + pk + cl)
            ready += pk - drop
            lowl += cl
            avail[node] += drop - pk
            coll[node] -= cl
            global_need -= drop
            pos = node
            # if the van is full of low-battery scooters, plan a depot trip
            if lowl > 0 and cap - ready - lowl <= 0 and ready == 0:
                t = depot_pool.pop() if depot_pool else prob.add_token(DEPOT, 0)
                perm.append(t)
                edges.append((pos, 0))
                km += km_m[pos][0]
                mins += t_m[pos][0] + svc * lowl
                lowl = 0
                pos = 0
        perm.append(seps[v])
    for lst in free_tokens.values():
        perm.extend(lst)
    perm.extend(depot_pool)
    return prob.complete(perm), edges


def _any_collect_left(keys, coll):
    return any(kind == C and coll[node] > 0 for node, kind in keys)


GREEDY_PORTFOLIO = [dict(pk_weight=w, per_minute=pm) for w in (0.7, 1.2, 1.5) for pm in (True, False)]


def greedy_solve(prob):
    """Best of a small portfolio of greedy rules (value per minute / per km,
    different weights of a pickup that is still to be delivered)."""
    best, best_f = None, float("inf")
    for kw in GREEDY_PORTFOLIO:
        perm, _ = construct(prob, **kw)
        f = decode(prob, perm).objective
        if f < best_f:
            best, best_f = perm, f
    return prob.complete(best)

"""Constructive heuristics: greedy "value per minute/km" and its stochastic
variant used by Ant Colony Optimization.

Vans are built one after another (the same order in which the decoder
replays them, so the decoded plan equals the constructed one). Each van
starts at its current location and repeatedly chooses the next station with
the best ratio

    value = drop + k * pickup            (scooters moved towards the target)
    ratio = value / (travel minutes + 0.5)   or   value / (travel km + 0.1)

among stations reachable before the deadline. To spread work over the fleet
(low makespan) every van except the last stops taking new pickups at a time
cap and only delivers what it carries; ``greedy_solve`` tries several caps
and also the "interleaved" order (the van that is free earliest moves next).
The result is encoded as a token permutation for the decoder.
"""

from .decoder import decode
from .model import D, P

EPS = 1e-9


def construct(prob, rng=None, tau=None, alpha=1.0, beta=2.0, candidates=8,
              pk_weight=0.7, per_minute=True, time_cap=None, interleave=False):
    """Greedy when ``rng`` is None, otherwise roulette (ACO) over top candidates.
    Returns (perm, edges) where edges are (from, to) matrix-index moves."""
    ttype, tnode = prob.ttype, prob.tnode
    km_m, t_m = prob.km, prob.tmin
    avail = prob.avail[:]
    target = prob.target
    free_tokens = {}
    for t in prob.work_tokens:
        free_tokens.setdefault((tnode[t], ttype[t]), []).append(t)
    for lst in free_tokens.values():
        lst.reverse()
    keys = list(free_tokens)
    need_total = sum(max(0, target[i] - avail[i]) for i in range(prob.S))
    state = []
    for v, st in enumerate(prob.starts):
        state.append([st["minutes"], st["pos"], st["ready"], st["active"]])
    seqs = [[] for _ in range(prob.n_vans)]
    edges = []
    deadline = prob.deadline + EPS
    if time_cap is None:
        time_cap = getattr(prob, "greedy_cap", None) or float("inf")
    last_van = max((v for v, s in enumerate(state) if s[3]), default=-1)
    while True:
        if interleave:
            # the van that is free earliest acts next (balanced, but the
            # decoder replays vans one by one, so shared stations may differ)
            order = sorted((s[0], v) for v, s in enumerate(state) if s[3])
            if not order:
                break
            v = order[0][1]
            capped = False
        else:
            # vans in decoder order; the next one starts when this one is done
            order = [v for v, s in enumerate(state) if s[3]]
            if not order:
                break
            v = order[0]
            capped = v != last_van and state[v][0] >= time_cap
        t, pos, ready, _ = state[v]
        cap = prob.trucks[v][1]
        best = []
        for key in keys:
            node, kind = key
            av = avail[node]
            need = target[node] - av
            drop = min(ready, need) if need > 0 else 0
            pk = 0
            sur = av + drop - target[node]
            if kind == P and sur > 0 and not capped:
                pk = max(0, min(sur, cap - ready + drop, need_total - (ready - drop)))
            if drop + pk == 0:
                continue
            arr = t + t_m[pos][node]
            if arr > deadline:
                continue
            value = drop + pk_weight * pk
            cost = (t_m[pos][node] + 0.5) if per_minute else (km_m[pos][node] + 0.1)
            best.append((value / cost, key, drop, pk))
        if not best:
            state[v][3] = False
            continue
        if rng is None:
            choice = max(best)
        else:
            best.sort(reverse=True)
            best = best[:candidates]
            weights = [(b[0] ** beta) * ((tau[pos][b[1][0]] if tau else 1.0) ** alpha) for b in best]
            r = rng.random() * sum(weights)
            acc = 0.0
            choice = best[-1]
            for b, w in zip(best, weights):
                acc += w
                if acc >= r:
                    choice = b
                    break
        _, key, drop, pk = choice
        node = key[0]
        lst = free_tokens[key]
        tok = lst.pop() if lst else prob.add_token(key[1], node)
        seqs[v].append(tok)
        edges.append((pos, node))
        state[v][0] = t + t_m[pos][node]
        state[v][1] = node
        state[v][2] = ready + pk - drop
        avail[node] += drop - pk
        need_total -= drop
    perm = []
    for v in range(prob.n_vans):
        perm.extend(seqs[v])
        perm.append(prob.sep_tokens[v])
    for lst in free_tokens.values():
        perm.extend(lst)
    return prob.complete(perm), edges


GREEDY_PORTFOLIO = [dict(pk_weight=w, per_minute=pm) for w in (0.5, 1.0) for pm in (True, False)]
CAP_FACTORS = (0.6, 0.8, 1.0, 1.2)


def greedy_solve(prob):
    """Best of a small portfolio: greedy rules x {interleaved fleet, vans one
    by one with a time cap}. The cap is a share of the time one van alone
    would need (T1 / number of vans). The interleaved variant is usually the
    best balanced; the capped one is always consistent with the decoder."""
    active = sum(1 for s in prob.starts if s["active"]) or 1
    best, best_f, best_cap = None, float("inf"), None
    for kw in GREEDY_PORTFOLIO:
        perm, _ = construct(prob, interleave=True, **kw)
        obj = decode(prob, perm).objective
        if obj < best_f:
            best, best_f, best_cap = perm, obj, None
        alone, _ = construct(prob, time_cap=0.0, **kw)  # only the last van works
        res = decode(prob, alone)
        t1 = max(res.van_minutes) if res.van_minutes else 0.0
        t0 = min(s["minutes"] for s in prob.starts)
        for f in CAP_FACTORS:
            cap = t0 + (t1 - t0) / active * f
            perm, _ = construct(prob, time_cap=cap, **kw)
            obj = decode(prob, perm).objective
            if obj < best_f:
                best, best_f, best_cap = perm, obj, cap
    prob.greedy_cap = best_cap  # reused by the ACO ants
    return prob.complete(best)


__all__ = ["construct", "greedy_solve", "D", "P"]

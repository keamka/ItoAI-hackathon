"""Trajectory metaheuristics over token permutations: hill climbing,
simulated annealing and tabu search. They share one neighbourhood:

* swap      - exchange two tokens (also moves visits between vans/pool),
* insert    - remove a token and reinsert it elsewhere (or-opt for 1 token),
* block     - move a block of 2-3 consecutive tokens (or-opt),
* reverse   - reverse a segment (2-opt),
* geo-insert- move a token right next to a visit of one of the geographically
              nearest stations (also pulls tokens out of the unused pool).

Separator tokens take part in the moves, so the split of work between vans
and the set of skipped visits are optimised together with the visit order.
Candidates are evaluated incrementally: vans before the first changed
position are restored from decoder checkpoints.
"""

import math
import time

from .decoder import decode


def neighbour(perm, rng, prob=None, near=0.7, window=10):
    """Return (new_perm, attribute, lo): attribute is the moved token and
    ``lo`` the first index where the new permutation differs."""
    n = len(perm)
    if n < 2:
        return perm[:], None, 0
    kind = rng.random()
    if prob is not None and kind < 0.3:
        res = _geo_insert(perm, rng, prob)
        if res is not None:
            return res
        kind = 0.3 + 0.7 * rng.random()
    i = rng.randrange(n)
    if rng.random() < near:
        j = min(n - 1, max(0, i + rng.randint(-window, window)))
        if j == i:
            j = (i + 1) % n
    else:
        j = rng.randrange(n)
        if j == i:
            j = (i + 1) % n
    p = perm[:]
    lo = i if i < j else j
    if kind < 0.5:
        p[i], p[j] = p[j], p[i]
        attr = p[j]
    elif kind < 0.75:
        t = p.pop(i)
        p.insert(j, t)
        attr = t
    elif kind < 0.85:
        length = rng.randint(2, 3)
        block = p[i:i + length]
        del p[i:i + length]
        j = min(j, len(p))
        p[j:j] = block
        attr = block[0]
        lo = min(i, j)
    else:
        a, b = (i, j) if i < j else (j, i)
        p[a:b + 1] = p[a:b + 1][::-1]
        attr = p[a]
    return p, attr, lo


def _geo_insert(perm, rng, prob):
    work = prob.work_tokens
    t = work[rng.randrange(len(work))]
    node = prob.tnode[t]
    near = prob.nearest(node)
    target_node = near[rng.randrange(min(8, len(near)))] if near else 0
    try:
        i = perm.index(t)
    except ValueError:
        return None
    tnode = prob.tnode
    cand = [k for k, x in enumerate(perm) if tnode[x] == target_node and x != t]
    if not cand:
        return None
    k = cand[rng.randrange(len(cand))] + (1 if rng.random() < 0.5 else 0)
    p = perm[:]
    p.pop(i)
    if k > i:
        k -= 1
    p.insert(k, t)
    return p, t, min(i, k)


def hill_climbing(prob, perm, rng, time_limit, **_):
    """Stochastic hill climbing: accept non-worsening neighbours."""
    cur = perm
    cur_r = decode(prob, cur)
    deadline = time.perf_counter() + time_limit
    it = 0
    while True:
        if it & 15 == 0 and time.perf_counter() > deadline:
            break
        it += 1
        cand, _, lo = neighbour(cur, rng, prob)
        r = decode(prob, cand, resume=(cur_r, lo))
        if r.objective <= cur_r.objective:
            cur, cur_r = cand, r
    return cur, {"iterations": it}


def simulated_annealing(prob, perm, rng, time_limit, t0=2.0, t_end=0.05, **_):
    """SA with geometric cooling driven by elapsed time (Metropolis rule).

    Objective units: 1 = 1 km or 1 minute of makespan, 1000 = one unmet
    scooter. T0=2 accepts ~1.4 km/min of worsening early on with p=0.5;
    tuned on benchmark v2 (T0 0.5/2/5/10).
    """
    cur = perm
    cur_r = decode(prob, cur)
    cur_f = cur_r.objective
    best, best_f = cur, cur_f
    t0 = max(t0, t_end * 1.01)
    start = time.perf_counter()
    it = 0
    temp = t0
    while True:
        if it & 15 == 0:
            frac = (time.perf_counter() - start) / time_limit if time_limit > 0 else 1
            if frac >= 1:
                break
            temp = t0 * (t_end / t0) ** frac
        it += 1
        cand, _, lo = neighbour(cur, rng, prob)
        r = decode(prob, cand, resume=(cur_r, lo))
        d = r.objective - cur_f
        if d <= 0 or rng.random() < math.exp(-d / temp):
            cur, cur_r, cur_f = cand, r, r.objective
            if cur_f < best_f:
                best, best_f = cand, cur_f
    return best, {"iterations": it, "t0": t0}


def tabu_search(prob, perm, rng, time_limit, sample=30, tenure=(7, 15), **_):
    """Tabu search: best of a sampled neighbourhood, moved tokens are tabu,
    aspiration when a move beats the best known solution."""
    cur = perm
    cur_r = decode(prob, cur)
    best, best_f = cur, cur_r.objective
    tabu = {}
    deadline = time.perf_counter() + time_limit
    it = 0
    while time.perf_counter() < deadline:
        it += 1
        chosen = None
        for _ in range(sample):
            cand, attr, lo = neighbour(cur, rng, prob)
            r = decode(prob, cand, resume=(cur_r, lo))
            f = r.objective
            if tabu.get(attr, 0) > it and f >= best_f:
                continue
            if chosen is None or f < chosen[0]:
                chosen = (f, cand, attr, r)
        if chosen is None:
            continue
        f, cur, attr, cur_r = chosen
        tabu[attr] = it + rng.randint(*tenure)
        if f < best_f:
            best, best_f = cur, f
    return best, {"iterations": it}

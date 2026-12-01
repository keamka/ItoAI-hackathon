"""Simulated annealing with local search (SA+LS hybrid).

SA explores (random moves, Metropolis acceptance, cooling) but it improves a
solution only by luck: most random moves are bad, so it rarely reaches the
bottom of the basin it is in. Systematic local search (descent) does exactly
that, but stops in the first local optimum. The hybrid uses both:

1. start:   greedy construction -> descent (local optimum),
2. explore: SA with random moves (same neighbourhood as hc/sa/tabu),
3. intensify: every time SA finds a new best solution, a short descent is run
   from it; SA continues from the improved solution (the hot spot is exploited
   immediately, not only at the end),
4. polish:  the last 30 % of the time budget is a full descent on the best.

Tuned on two disjoint samples of 80 cases (ls_evals 50/100/150/400, polish
15/30 %, T0 5/10/20, restarts); differences between variants are ~1 %, the
chosen setting was best with the 3x time budget.

Descent (first improvement, random order, don't-look bits) over structured
neighbourhoods:
* relocate  - token next to a visit of one of the k nearest stations
              (before/after), into the unused pool, or out of it;
* separator - shift a van boundary by 1..3 positions (re-balances vans,
              which is what reduces makespan);
* 2-opt     - reverse a short window inside a van route.
"""

import math
import time

from .decoder import decode
from .local_search import neighbour
from .model import DEPOT, SEP

EPS = 1e-9


def _moves_for(prob, perm, pos_of, t, rng, k_near):
    """Candidate permutations (new_perm, lo) for token t."""
    i = pos_of[t]
    kind = prob.ttype[t]
    n = len(perm)
    out = []
    if kind == SEP:
        for d in (-3, -2, -1, 1, 2, 3):
            j = i + d
            if 0 <= j < n:
                p = perm[:]
                p.pop(i)
                p.insert(j, t)
                out.append((p, min(i, j)))
        return out
    node = prob.tnode[t]
    near = prob.nearest(node)[:k_near]
    if kind == DEPOT:
        near = prob.nearest(0)[:k_near]
    tnode = prob.tnode
    targets = set()
    near_set = set(near)
    for k, x in enumerate(perm):
        if x != t and tnode[x] in near_set and prob.ttype[x] != SEP:
            targets.add(k)
            targets.add(k + 1)
    last_sep = max(pos_of[s] for s in prob.sep_tokens)
    if i < last_sep:
        targets.add(n)  # drop the visit into the unused pool
    for k in targets:
        if k == i or k == i + 1 or (i > last_sep and k > last_sep):
            continue  # no-op, or a move inside the unused pool
        p = perm[:]
        p.pop(i)
        kk = k - 1 if k > i else k
        p.insert(kk, t)
        out.append((p, min(i, kk)))
    # short 2-opt windows starting at t (inside routes only)
    if i < last_sep:
        for w in (2, 3, 4, 6):
            j = i + w
            if j < last_sep:
                p = perm[:]
                p[i:j + 1] = p[i:j + 1][::-1]
                out.append((p, i))
    rng.shuffle(out)
    return out


def _segment(prob, perm, at):
    """[start, end) of the van segment (or pool) containing position ``at``."""
    sep = prob.ttype
    a = at
    while a > 0 and sep[perm[a - 1]] != SEP:
        a -= 1
    b = at
    while b < len(perm) and sep[perm[b]] != SEP:
        b += 1
    return a, b


def descent(prob, perm, res, rng, deadline, max_evals=10 ** 9, k_near=5):
    """First-improvement local search with don't-look bits: a token whose
    neighbourhood gave no improvement is skipped until a move changes
    something near it (classic speed-up of 2-opt/or-opt descents).
    Stops in a local optimum, at the deadline or after ``max_evals``.
    Returns (perm, decoded, evaluations)."""
    evals = 0
    tnode = prob.tnode
    active = list(perm)
    rng.shuffle(active)
    in_active = set(active)
    pos_of = {x: k for k, x in enumerate(perm)}
    by_node = {}
    for x in perm:
        by_node.setdefault(tnode[x], []).append(x)
    improved_since_full = False
    while True:
        if not active:
            # don't-look bits are a heuristic: confirm the local optimum with
            # one full pass before stopping
            if not improved_since_full:
                break
            improved_since_full = False
            active = list(perm)
            rng.shuffle(active)
            in_active = set(active)
        t = active.pop()
        in_active.discard(t)
        for cand, lo in _moves_for(prob, perm, pos_of, t, rng, k_near):
            r = decode(prob, cand, resume=(res, lo))
            evals += 1
            if r.objective < res.objective - EPS:
                perm, res = cand, r
                improved_since_full = True
                pos_of = {x: k for k, x in enumerate(perm)}
                # wake up: whole van routes that changed (shared stock and the
                # van's time budget couple their visits), nearby stations,
                # separators
                wake = [t] + list(prob.sep_tokens)
                for m in [tnode[t]] + prob.nearest(tnode[t])[:k_near]:
                    wake.extend(by_node.get(m, ()))
                for at in (lo, pos_of[t]):
                    a_, b_ = _segment(prob, perm, at)
                    wake.extend(perm[a_:b_])
                for x in wake:
                    if x not in in_active:
                        in_active.add(x)
                        active.insert(rng.randrange(len(active) + 1), x)
                break
            if evals >= max_evals or (evals & 31 == 0 and time.perf_counter() > deadline):
                return perm, res, evals
    return perm, res, evals


def sa_local_search(prob, perm, rng, time_limit, t0=10.0, t_end=0.5,
                    ls_on_best=True, ls_evals=50, polish_share=0.3,
                    start_ls=True, restart_after=None, **_):
    start = time.perf_counter()
    deadline = start + time_limit
    sa_end = start + time_limit * (1 - polish_share)
    cur_r = decode(prob, perm)
    cur = perm
    stats = {"ls_runs": 0, "ls_evals": 0, "ls_gain": 0.0, "sa_iterations": 0}
    if start_ls:
        before = cur_r.objective
        cur, cur_r, ev = descent(prob, cur, cur_r, rng, start + time_limit * 0.25)
        stats["ls_runs"] += 1
        stats["ls_evals"] += ev
        stats["ls_gain"] += before - cur_r.objective
    best, best_r = cur, cur_r
    sa_start = time.perf_counter()
    span = max(sa_end - sa_start, 1e-6)
    temp = t0
    it = 0
    last_best_it = 0
    while True:
        if it & 15 == 0:
            now = time.perf_counter()
            if now >= sa_end:
                break
            temp = t0 * (t_end / t0) ** ((now - sa_start) / span)
        it += 1
        if restart_after and it - last_best_it > restart_after:
            cur, cur_r = best, best_r  # stagnation: continue from the best
            last_best_it = it
        cand, _, lo = neighbour(cur, rng, prob)
        r = decode(prob, cand, resume=(cur_r, lo))
        d = r.objective - cur_r.objective
        if d <= 0 or rng.random() < math.exp(-d / temp):
            cur, cur_r = cand, r
            if r.objective < best_r.objective - EPS:
                if ls_on_best:
                    before = r.objective
                    cur, cur_r, ev = descent(prob, cur, cur_r, rng, sa_end, max_evals=ls_evals)
                    stats["ls_runs"] += 1
                    stats["ls_evals"] += ev
                    stats["ls_gain"] += before - cur_r.objective
                best, best_r = cur, cur_r
                last_best_it = it
    stats["sa_iterations"] = it
    if polish_share > 0:
        before = best_r.objective
        best, best_r, ev = descent(prob, best, best_r, rng, deadline)
        stats["ls_runs"] += 1
        stats["ls_evals"] += ev
        stats["ls_gain"] += before - best_r.objective
    stats["ls_gain"] = round(stats["ls_gain"], 3)
    return best, stats


def local_search_only(prob, perm, rng, time_limit, **_):
    """Ablation: descent only, restarted from a perturbed local optimum
    (3 random moves) - random-restart hill climbing around the incumbent."""
    deadline = time.perf_counter() + time_limit
    res = decode(prob, perm)
    best, best_r, _ = descent(prob, perm, res, rng, deadline)
    cur, cur_r = best, best_r
    kicks = 0
    while time.perf_counter() < deadline:
        p = cur
        for _ in range(3):
            p, _, _ = neighbour(p, rng, prob)
        r = decode(prob, p)
        p, r, _ = descent(prob, p, r, rng, deadline)
        kicks += 1
        if r.objective <= cur_r.objective:
            cur, cur_r = p, r
            if r.objective < best_r.objective:
                best, best_r = p, r
    return best, {"kicks": kicks}

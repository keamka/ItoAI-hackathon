"""Population-based metaheuristics: Genetic Algorithm (PMX crossover,
tournament selection), Ant Colony Optimization and Particle Swarm Optimization
with random-key encoding. All of them reuse the token decoder, so every
individual / ant / particle is a feasible plan."""

import time

from .construct import construct
from .decoder import decode
from .local_search import neighbour


# ----------------------------------------------------------------- GA ---

def pmx(a, b, rng):
    """Partially-mapped crossover (Lecture 10) for permutations of ints."""
    n = len(a)
    if n < 2:
        return a[:]
    i, j = sorted(rng.sample(range(n), 2))
    child = [None] * n
    child[i:j + 1] = a[i:j + 1]
    in_child = set(a[i:j + 1])
    pos_in_b = {g: k for k, g in enumerate(b)}
    for k in range(i, j + 1):
        g = b[k]
        if g in in_child:
            continue
        # follow the mapping a[k] -> position of a[k] in b until a free slot
        p = k
        while i <= p <= j:
            p = pos_in_b[a[p]]
        child[p] = g
        in_child.add(g)
    for k in range(n):
        if child[k] is None:
            child[k] = b[k]
    return child


def tournament(pop, fit, rng, k=3):
    idx = rng.sample(range(len(pop)), min(k, len(pop)))
    return pop[min(idx, key=lambda x: fit[x])]


def genetic_algorithm(prob, perm, rng, time_limit, pop_size=30, elite=2,
                      p_cross=0.9, p_mut=0.4, **_):
    deadline = time.perf_counter() + time_limit
    pop = [perm]
    while len(pop) < pop_size // 2:
        pop.append(construct(prob, rng=rng, beta=3.0)[0])
    pop = [prob.complete(p) for p in pop]  # constructions may add tokens
    while len(pop) < pop_size:
        p = pop[rng.randrange(len(pop))]
        for _ in range(rng.randint(1, 5)):
            p, _, _ = neighbour(p, rng, prob)
        pop.append(p)
    fit = [decode(prob, p).objective for p in pop]
    gens = 0
    while time.perf_counter() < deadline:
        gens += 1
        order = sorted(range(len(pop)), key=lambda x: fit[x])
        new = [pop[x] for x in order[:elite]]
        new_fit = [fit[x] for x in order[:elite]]
        while len(new) < pop_size:
            a = tournament(pop, fit, rng)
            b = tournament(pop, fit, rng)
            child = pmx(a, b, rng) if rng.random() < p_cross else a[:]
            if rng.random() < p_mut:
                for _ in range(rng.randint(1, 3)):
                    child, _, _ = neighbour(child, rng, prob)
            new.append(child)
            new_fit.append(decode(prob, child).objective)
        pop, fit = new, new_fit
    b = min(range(len(pop)), key=lambda x: fit[x])
    return pop[b], {"generations": gens}


# ---------------------------------------------------------------- ACO ---

def ant_colony(prob, perm, rng, time_limit, ants=8, alpha=1.0, beta=2.0,
               rho=0.1, tau_min=0.05, tau_max=5.0, **_):
    """Ants build van routes with the greedy rule biased by pheromone on
    station->station moves (Lecture 11, MAX-MIN style bounds)."""
    deadline = time.perf_counter() + time_limit
    n = prob.n
    tau = [[1.0] * n for _ in range(n)]
    best, best_f = perm, decode(prob, perm).objective
    iters = 0

    def deposit(p, f, amount):
        res = decode(prob, p, build=True)
        prev = {}
        for v, node in res.visits:
            a = prev.get(v, prob.starts[v]["pos"])
            tau[a][node] = min(tau_max, tau[a][node] + amount * best_f / max(f, 1e-9))
            prev[v] = node

    deposit(best, best_f, 1.0)
    while time.perf_counter() < deadline:
        iters += 1
        it_best, it_f = None, float("inf")
        for _ in range(ants):
            p, _ = construct(prob, rng=rng, tau=tau, alpha=alpha, beta=beta)
            f = decode(prob, p).objective
            if f < it_f:
                it_best, it_f = p, f
            if time.perf_counter() > deadline:
                break
        if it_f < best_f:
            best, best_f = it_best, it_f
        for row in tau:
            for j in range(n):
                row[j] = max(tau_min, row[j] * (1 - rho))
        deposit(it_best, it_f, 0.5)
        deposit(best, best_f, 1.0)
    return best, {"iterations": iters}


# ---------------------------------------------------------------- PSO ---

def keys_to_perm(keys):
    return sorted(range(len(keys)), key=keys.__getitem__)


def perm_to_keys(perm):
    n = len(perm)
    keys = [0.0] * n
    for rank, t in enumerate(perm):
        keys[t] = rank / n
    return keys


def particle_swarm(prob, perm, rng, time_limit, swarm=20, w=0.7, c1=1.5, c2=1.5,
                   vmax=0.1, **_):
    """PSO (Lecture 11) with random keys: a particle is a real vector, the
    permutation is the argsort of its keys."""
    deadline = time.perf_counter() + time_limit
    seeds = [perm] + [construct(prob, rng=rng, beta=3.0)[0] for _ in range(swarm // 2 - 1)]
    seeds = [prob.complete(p) for p in seeds]  # constructions may add tokens
    n = prob.n_tokens
    xs = [perm_to_keys(seeds[0])]
    for p in seeds[1:]:
        xs.append([k + rng.gauss(0, 0.01) for k in perm_to_keys(p)])
    while len(xs) < swarm:
        xs.append([rng.random() for _ in range(n)])
    vs = [[rng.uniform(-vmax, vmax) for _ in range(n)] for _ in xs]
    fs = [decode(prob, keys_to_perm(x)).objective for x in xs]
    pbest = [x[:] for x in xs]
    pbest_f = fs[:]
    g = min(range(len(xs)), key=lambda k: fs[k])
    gbest, gbest_f = xs[g][:], fs[g]
    iters = 0
    while time.perf_counter() < deadline:
        iters += 1
        for k in range(len(xs)):
            x, v, pb = xs[k], vs[k], pbest[k]
            for d in range(n):
                vel = (w * v[d] + c1 * rng.random() * (pb[d] - x[d])
                       + c2 * rng.random() * (gbest[d] - x[d]))
                if vel > vmax:
                    vel = vmax
                elif vel < -vmax:
                    vel = -vmax
                v[d] = vel
                x[d] += vel
            f = decode(prob, keys_to_perm(x)).objective
            if f < pbest_f[k]:
                pbest[k], pbest_f[k] = x[:], f
                if f < gbest_f:
                    gbest, gbest_f = x[:], f
    return keys_to_perm(gbest), {"iterations": iters}

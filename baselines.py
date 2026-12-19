"""Matched selectors and exact adaptive dynamic programming (uniform prior)."""
from functools import lru_cache
from fractions import Fraction
from math import inf
from guardrail import Snapshot, pair_count, relevant, verdict, worst_gain


def cheapest(s, u, eligible, seen):
    return min(eligible, key=lambda q: (s.checks[q].cost, q))


def fixed(s, u, eligible, seen):
    return min(eligible)


def relevance_first(s, u, eligible, seen):
    rel = relevant(s, u)
    return min([q for q in eligible if q in rel] or eligible)


def cost_strata(s, u, eligible, seen):
    """SAPL-inspired abstraction; not an implementation of the SAPL engine."""
    return min(eligible, key=lambda q: (s.checks[q].stratum, q))


def proposed_unfiltered(s,u,eligible,seen):
    return min(eligible,key=lambda i:(-Fraction(worst_gain(u,s.allowed,s.checks[i]),s.checks[i].cost),s.checks[i].cost,i))


def cost_strata_relevance(s,u,eligible,seen):
    rel=relevant(s,u)
    return cost_strata(s,u,[i for i in eligible if i in rel] or eligible,seen)


def mass_function(weights=None):
    @lru_cache(maxsize=65536)
    def mass(mask):
        if weights is None:
            return mask.bit_count()
        result=0
        while mask:
            bit=mask & -mask
            result += weights[bit.bit_length()-1]
            mask ^= bit
        return result
    return mass


def weighted_ec2(weights, filtered=False):
    """Exact unnormalized full-support prior mass; conditional probabilities."""
    weights=tuple(weights)
    if not weights or any(w<=0 for w in weights):
        raise ValueError('positive prior weights required')
    mass=mass_function(weights)
    def select(s,u,eligible,seen):
        if len(weights)!=s.size:
            raise ValueError('prior size mismatch')
        rel=relevant(s,u) if filtered else set()
        pool=[i for i in eligible if i in rel] or eligible
        def pairs(v):
            return mass(v&s.allowed)*mass(v&~s.allowed)
        n,m=mass(u),pairs(u)
        def score(i):
            q=s.checks[i]
            residual=sum(mass(u&p)*pairs(u&p) for p in q.partitions)
            return Fraction(n*m-residual,n*q.cost)
        return min(pool,key=lambda i:(-score(i),s.checks[i].cost,i))
    return select


def ec2(s, u, eligible, seen):
    """EC² edge cutting, uniform full-support prior, deterministic outcomes.
    All edges have equal initial probability weight (constant factor omitted).
    The outcome probabilities are conditional on current evidence.
    """
    n = u.bit_count()
    m = pair_count(u, s.allowed)
    def score(i):
        q = s.checks[i]
        residual = sum((u&p).bit_count() * pair_count(u&p, s.allowed) for p in q.partitions)
        return Fraction(n*m-residual, n*q.cost)
    return min(eligible, key=lambda i: (-score(i), s.checks[i].cost, i))


def ec2_relevance(s, u, eligible, seen):
    """EC² with the same relevance filter as the proposed scheduler (ablation)."""
    rel = relevant(s, u)
    return ec2(s, u, [i for i in eligible if i in rel] or eligible, seen)


class ExactSearch:
    """Minimize expected acquisition cost until a definite verdict, on small
    decision-complete, fixed-snapshot instances with successful observations.
    No access to actual outcomes. Uniform prior over the initial trace set.
    """
    def __init__(self, s: Snapshot, weights=None, objective="expected"):
        if len(s.checks) > 10:
            raise ValueError('exact search restricted to <=10 observations')
        if objective not in ('expected','minimax'):
            raise ValueError('unknown objective')
        if weights is not None and (len(weights)!=s.size or any(w<=0 for w in weights)):
            raise ValueError('invalid prior')
        mass=mass_function(None if weights is None else tuple(weights))
        self.s = s
        self.allowed = s.allowed
        self.all_ids = frozenset(q.id for q in s.checks if q.permitted)

        @lru_cache(None)
        def value(u: int, remaining: frozenset[int]):
            if verdict(u, self.allowed) in ('SAFE', 'UNSAFE'):
                return Fraction(0), None
            if not u:
                return inf, None
            seen = self.all_ids - remaining
            best = (inf, None)
            for i in sorted(remaining):
                q = s.checks[i]
                if not set(q.prerequisites) <= seen:
                    continue
                val = Fraction(q.cost)
                tails=[]
                for p in q.partitions:
                    v = p & u
                    if v:
                        tail, _ = value(v, remaining - {i})
                        if tail == inf:
                            val = inf
                            break
                        tails.append(tail)
                        if objective=='expected':
                            val += Fraction(mass(v), mass(u)) * tail
                if objective=='minimax' and val!=inf:
                    val += max(tails)
                if val < best[0]:
                    best = val, i
            return best
        self.value = value

    def optimum(self):
        return self.value(self.s.universe, self.all_ids)[0]

    def select(self, s, u, eligible, seen):
        _, q = self.value(u, self.all_ids - seen)
        if q is None or q not in eligible:
            raise ValueError('exact search needs complete evidence and sufficient budget')
        return q

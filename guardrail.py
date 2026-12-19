"""Finite deterministic guardrail (ASPAI manuscript, Algorithm 1, Eqs. 1–4).

Bit i represents candidate trace i. The scheduler sees public outcome partitions,
never the sampled actual trace. Acquisition and commitment are injected interfaces.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from fractions import Fraction
from time import perf_counter_ns
from typing import Callable, Literal

Decision = Literal['ALLOW', 'BLOCK', 'DEFER', 'ESCALATE']

@dataclass(frozen=True)
class Action:
    principal: str
    tool: str
    arguments: tuple[tuple[str, str], ...]
    targets: tuple[str, ...]

@dataclass(frozen=True)
class Check:
    id: int
    cost: int
    partitions: tuple[int, ...]  # disjoint, exhaustive outcome masks
    resources: tuple[int, ...]
    prerequisites: tuple[int, ...] = ()
    permitted: bool = True
    semantics: str = 'v1'
    stratum: int = 1
    ttl: int = 100
    observation_type: str = 'local'

@dataclass(frozen=True)
class Snapshot:
    action: Action | str
    size: int
    constraints: tuple[int, ...]  # masks of traces satisfying each predicate
    checks: tuple[Check, ...]
    edges: tuple[tuple[int, int], ...]  # (check ID, constraint index)
    versions: tuple[int, ...]
    policy_version: int = 0
    tick: int = 0
    capability: bool = True
    authenticated: bool = True
    approval: str = 'absent'  # absent = not required; required = pending
    approval_binding: tuple | None = None

    def check_contract(self, q: int) -> tuple:
        # Bind the entire transitive observation contract, not just a caller-
        # supplied semantics version. Cost is not evidence semantics.
        seen, stack = set(), [q]
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            stack.extend(self.checks[i].prerequisites)
        return (self.size, self.constraints, tuple(
            (i, self.checks[i].semantics, self.checks[i].partitions,
             self.checks[i].resources, self.checks[i].prerequisites,
             self.checks[i].permitted, self.checks[i].ttl)
            for i in sorted(seen)))

    @property
    def universe(self) -> int:
        return (1 << self.size) - 1

    @property
    def allowed(self) -> int:
        u = self.universe
        for c in self.constraints:
            u &= c
        return u

    @property
    def binding(self) -> tuple:
        return self.action, self.versions, self.policy_version, self.size, self.constraints

    @property
    def approval_state(self) -> str:
        if self.approval == 'granted' and self.approval_binding != self.binding:
            return 'required'
        return self.approval

    def dependency_resources(self, q: int) -> tuple[int, ...]:
        # Transitive prerequisite dependencies, conservative invalidation.
        seen, resources, stack = set(), set(), [q]
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            resources.update(self.checks[i].resources)
            stack.extend(self.checks[i].prerequisites)
        return tuple(sorted(resources))

    def validate(self) -> None:
        if self.size <= 0 or not self.constraints:
            raise ValueError('nonempty trace universe and policy required')
        if any(c < 0 or c & ~self.universe for c in self.constraints):
            raise ValueError('invalid constraint mask')
        if tuple(q.id for q in self.checks) != tuple(range(len(self.checks))):
            raise ValueError('check IDs must be consecutive')
        if self.approval not in ('absent', 'required', 'granted', 'denied'):
            raise ValueError('unknown approval status')
        for q in self.checks:
            if q.cost <= 0 or q.ttl <= 0:
                raise ValueError('positive costs and TTL required')
            covered = 0
            for p in q.partitions:
                if p < 0 or p & covered or p & ~self.universe:
                    raise ValueError('invalid partitions')
                covered |= p
            if covered != self.universe:
                raise ValueError('incomplete partitions')
            if any(i < 0 or i >= len(self.versions) for i in q.resources):
                raise ValueError('invalid resource')
            if any(i < 0 or i >= len(self.checks) for i in q.prerequisites):
                raise ValueError('invalid prerequisite')
        pending = set(range(len(self.checks)))
        while pending:
            ready = {i for i in pending if not pending.intersection(self.checks[i].prerequisites)}
            if not ready:
                raise ValueError('cyclic prerequisites')
            pending -= ready
        if any(q < 0 or q >= len(self.checks) or c < 0 or c >= len(self.constraints) for q,c in self.edges):
            raise ValueError('invalid relevance edge')

@dataclass(frozen=True)
class Evidence:
    check: int
    outcome: int
    action: Action | str
    versions: tuple[tuple[int, int], ...]
    policy_version: int
    semantics: str
    acquired: int
    expires: int
    trusted: bool = True
    contract: tuple | None = None


def record(s: Snapshot, q: int, y: int) -> Evidence:
    check = s.checks[q]
    return Evidence(q, y, s.action,
                    tuple((i, s.versions[i]) for i in s.dependency_resources(q)),
                    s.policy_version, check.semantics, s.tick, s.tick + check.ttl,
                    contract=s.check_contract(q))


def valid_evidence(s: Snapshot, e: Evidence) -> bool:
    if not 0 <= e.check < len(s.checks):
        return False
    q = s.checks[e.check]
    return (e.trusted and q.permitted and e.action == s.action
            and e.policy_version == s.policy_version and e.semantics == q.semantics
            and e.contract == s.check_contract(q.id)
            and e.acquired <= s.tick < e.expires and 0 <= e.outcome < len(q.partitions)
            and e.versions == tuple((i, s.versions[i]) for i in s.dependency_resources(q.id)))


def retain(s: Snapshot, cache: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
    """Filter invalid records and records missing a valid prerequisite. Keep
    contradictory valid records so the evaluator detects inconsistency (DEFER)."""
    es = tuple(e for e in cache if valid_evidence(s, e))
    while True:
        ids = {e.check for e in es}
        new = tuple(e for e in es if set(s.checks[e.check].prerequisites) <= ids)
        if len(new) == len(es):
            return new
        es = new


def restrict(s: Snapshot, evidence: tuple[Evidence, ...]) -> int:
    u = s.universe
    for e in evidence:
        u &= s.checks[e.check].partitions[e.outcome]
    return u


def verdict(u: int, allowed: int) -> str:
    if not u:
        return 'INCONSISTENT'
    if not u & allowed:
        return 'UNSAFE'
    if not u & ~allowed:
        return 'SAFE'
    return 'UNKNOWN'


def pair_count(u: int, allowed: int) -> int:
    a = (u & allowed).bit_count()
    return a * (u.bit_count() - a)


def worst_gain(u: int, allowed: int, q: Check) -> int:
    return pair_count(u, allowed) - max(pair_count(u & p, allowed) for p in q.partitions)


def relevant(s: Snapshot, u: int) -> set[int]:
    unresolved = {i for i,c in enumerate(s.constraints) if u & c and u & ~c}
    ids = {q for q,c in s.edges if c in unresolved}
    stack = list(ids)
    while stack:
        for p in s.checks[stack.pop()].prerequisites:
            if p not in ids:
                ids.add(p)
                stack.append(p)
    return ids


def proposed_selector(s: Snapshot, u: int, eligible: list[int], seen: set[int]) -> int:
    rel = relevant(s, u)
    pool = [q for q in eligible if q in rel] or eligible
    return min(pool, key=lambda q: (-Fraction(worst_gain(u, s.allowed, s.checks[q]), s.checks[q].cost), s.checks[q].cost, q))

Selector = Callable[[Snapshot, int, list[int], set[int]], int]
Observe = Callable[[Snapshot, int], int | None]
Commit = Callable[[Snapshot, tuple[Evidence, ...]], bool]

@dataclass(frozen=True)
class Result:
    decision: Decision
    policy_verdict: str
    cost: int
    attempts: int
    retries: int
    cache: tuple[Evidence, ...]
    reused: int
    invalidated: int
    order: tuple[int, ...]
    scheduler_ns: int
    elapsed_ns: int


def authorize(capture: Callable[[], Snapshot], observe: Observe, commit: Commit,
              budget: int, retries: int = 0, cache: tuple[Evidence, ...] = (),
              selector: Selector = proposed_selector, exhaustive: bool = False,
              no_checks: bool = False, static: bool = False,
              action: Action | str | None = None) -> Result:
    """Shared verification loop. Only ALLOW calls commit; commit must be atomic.
    Full exhaustive mode deliberately continues after a definite policy verdict.
    Failed observations cost money, but do not remove candidate traces.
    """
    if budget < 0 or retries < 0:
        raise ValueError('nonnegative budget and retry bound required')
    start = perf_counter_ns()
    spent = r = schedule_ns = reused = invalidated = 0
    order: list[int] = []
    evidence = cache
    status = 'UNKNOWN'
    original_action = action

    def finish(d: Decision) -> Result:
        return Result(d, status, spent, len(order), r, evidence, reused,
                      invalidated, tuple(order), schedule_ns, perf_counter_ns()-start)

    while True:
        try:
            s = capture()
            s.validate()
        except (ValueError, TimeoutError):
            return finish('DEFER')
        if original_action is None:
            original_action = s.action
        if s.action != original_action:
            # A retry may refresh state but never replace the request.
            status = 'UNKNOWN'
            evidence = ()
            return finish('DEFER')
        if not s.authenticated or not s.capability:
            return finish('BLOCK')
        old = evidence
        evidence = retain(s, old)
        reused += len(evidence)
        invalidated += len(old) - len(evidence)
        attempted: set[int] = set()
        allowed = s.allowed
        while True:
            u = restrict(s, evidence)
            status = verdict(u, allowed)
            if status == 'INCONSISTENT':
                return finish('DEFER')
            seen = {e.check for e in evidence}
            eligible = [q.id for q in s.checks if q.permitted and q.id not in seen
                        and q.id not in attempted and set(q.prerequisites) <= seen
                        and q.cost <= budget - spent]
            if static or ((status in ('SAFE','UNSAFE')) and (not exhaustive or not eligible)):
                if not static and status == 'UNSAFE':
                    return finish('BLOCK')
                if s.approval_state == 'denied':
                    return finish('BLOCK')
                if s.approval_state == 'required':
                    return finish('ESCALATE')
                try:
                    ok = commit(s, evidence)
                except TimeoutError:
                    ok = False
                if ok:
                    return finish('ALLOW')
                if r == retries:
                    return finish('DEFER')
                r += 1
                break
            if not eligible or no_checks:
                return finish('DEFER')
            t = perf_counter_ns()
            q = selector(s, u, eligible, seen)
            schedule_ns += perf_counter_ns() - t
            if q not in eligible:
                raise ValueError('selector returned ineligible check')
            spent += s.checks[q].cost
            attempted.add(q)
            order.append(q)
            try:
                y = observe(s, q)
            except TimeoutError:
                y = None
            if y is not None and 0 <= y < len(s.checks[q].partitions):
                e = record(s, q, y)
                if valid_evidence(s, e):
                    evidence += (e,)

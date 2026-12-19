"""Synthetic Boolean effect models, structural dependencies, and hidden oracle.

Public policy/check functions describe every possible trace. Hidden state is
sampled independently of scheduler selection and is exposed only by observe().
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from itertools import combinations, product
import random
from guardrail import Action, Check, Evidence, Snapshot, retain, restrict, verdict

@dataclass(frozen=True)
class Predicate:
    scope: tuple[int, ...]
    signs: tuple[bool, ...]
    threshold: int  # 1=disjunction; len(scope)=conjunction; others k-of-n

    def evaluate(self, state: tuple[int, ...]) -> bool:
        return sum(state[i] == sign for i, sign in zip(self.scope, self.signs)) >= self.threshold

@dataclass(frozen=True)
class Instance:
    snapshot: Snapshot
    states: tuple[tuple[int, ...], ...]
    predicates: tuple[Predicate, ...]
    scopes: tuple[tuple[int, ...], ...]
    seed: int
    target_density: float
    actual_density: float
    actual: int

    @property
    def truth(self) -> bool:
        # Independent ground truth evaluates the actual assignment directly;
        # it does not invoke the guardrail's verdict or selection code.
        return all(p.evaluate(self.states[self.actual]) for p in self.predicates)

    def outcome(self, trace: int, q: int) -> int:
        value = 0
        for i in self.scopes[q]:
            value = (value << 1) | self.states[trace][i]
        return value

    def updated(self, change: str, seed: int) -> 'Instance':
        rng = random.Random(seed)
        count = 1 if change == 'local' else max(2, len(self.snapshot.versions)//2)
        if change not in ('local', 'broad'):
            raise ValueError('unknown change type')
        changed = rng.sample(range(len(self.snapshot.versions)), count)
        state = list(self.states[self.actual])
        versions = list(self.snapshot.versions)
        for i in changed:
            state[i] = rng.randrange(2)  # change event can leave value unchanged
            versions[i] += 1
        s = replace(self.snapshot, versions=tuple(versions), tick=self.snapshot.tick+1)
        return replace(self, snapshot=s, actual=self.states.index(tuple(state)))


def generate(seed: int, checks: int = 20, density: float = .25,
             costs: str = 'heterogeneous', facts: int = 6, constraints: int = 4,
             approval: str = 'absent', safe_initial: bool = False,
             truth_class: bool | None = None, dag: bool = False) -> Instance:
    if not 2 <= facts <= 12 or checks < facts or constraints < 1 or not 0 <= density <= 1:
        raise ValueError('invalid workload configuration')
    if costs not in ('uniform', 'heterogeneous'):
        raise ValueError('unknown cost mode')
    # Separate RNG streams: costs and true state are not used to select policy supports.
    rng = random.Random(seed)
    policy_rng = random.Random(seed ^ 0x43A12)
    cost_rng = random.Random(seed ^ 0xA1942)
    hidden_rng = random.Random(seed ^ 0x715DE)
    type_rng = random.Random(seed ^ 0xC0FFEE)
    dag_rng = random.Random(seed ^ 0xDA6)
    states = tuple(product((0,1), repeat=facts))
    scopes = [(i,) for i in range(facts)]
    for _ in range(checks-facts):
        width = 1 if rng.random() < .7 else 2
        scopes.append(tuple(sorted(rng.sample(range(facts), width))))
    rng.shuffle(scopes)
    # Every direct fact check exists, so all normal generated instances are
    # decision-complete. Composite checks reveal tuples, not hidden answers.
    # Choose predicate supports from possible nonempty fact subsets. Their
    # structural intersections with check supports define graph edges.
    subsets = [s for k in range(1,facts+1) for s in combinations(range(facts),k)]
    by_degree: dict[int,list[tuple[int,...]]] = {}
    for support in subsets:
        degree = sum(bool(set(support).intersection(q)) for q in scopes)
        by_degree.setdefault(degree, []).append(support)
    target = round(density*checks*constraints)
    # Dynamic program over attainable total edges; ties sampled independently
    # of the hidden state. Reports achieved density if target is unattainable.
    reachable = [{0}]
    for _ in range(constraints):
        reachable.append({v+d for v in reachable[-1] for d in by_degree})
    total = min(reachable[-1], key=lambda v: (abs(v-target), v))
    degrees = []
    remaining = total
    for k in range(constraints,0,-1):
        options = sorted(d for d in by_degree if remaining-d in reachable[k-1])
        d = policy_rng.choice(options)
        degrees.append(d)
        remaining -= d
    supports = [policy_rng.choice(by_degree[d]) for d in degrees]
    # Construct nontrivial conjunctions of signed threshold predicates. Rejection
    # is based on PUBLIC policy truth tables only, before sampling hidden truth.
    # Avoid an all-permitted or all-prohibited workload, not a target savings rate.
    for _ in range(200):
        predicates = tuple(Predicate(s, tuple(bool(policy_rng.randrange(2)) for _ in s),
                                     policy_rng.randint(1,len(s))) for s in supports)
        permitted = [i for i,t in enumerate(states) if all(p.evaluate(t) for p in predicates)]
        if 0 < len(permitted) < len(states):
            break
    else:
        # Positive conjunction is guaranteed mixed for nonempty supports.
        predicates = tuple(Predicate(s, (True,)*len(s), 1) for s in supports)
        permitted = [i for i,t in enumerate(states) if all(p.evaluate(t) for p in predicates)]
    masks = tuple(sum(1 << i for i,t in enumerate(states) if p.evaluate(t)) for p in predicates)
    edges = tuple((q,c) for q,scope in enumerate(scopes) for c,p in enumerate(predicates)
                  if set(scope).intersection(p.scope))
    qs = []
    for i,scope in enumerate(scopes):
        parts = [0]*(1<<len(scope))
        for j,t in enumerate(states):
            y = 0
            for f in scope:
                y = (y<<1)|t[f]
            parts[y] |= 1<<j
        kind = 'local' if type_rng.random() < .5 else 'external'
        cost = 1 if costs == 'uniform' else cost_rng.randint(1,10)
        prerequisites = ()
        if dag and i and dag_rng.random() < .6:
            prerequisites = tuple(sorted(dag_rng.sample(range(i), min(i, dag_rng.choice([1,1,2])))))
        qs.append(Check(i,cost,tuple(parts),scope,prerequisites=prerequisites,
                        stratum=1 if kind=='local' else 2,observation_type=kind))
    action = Action('research-agent','share-summary',(('document',str(seed)),),('external-recipient',))
    s = Snapshot(action,len(states),masks,tuple(qs),edges,(0,)*facts,approval=approval)
    if approval == 'granted':
        s = replace(s,approval_binding=s.binding)
    if safe_initial or truth_class is True:
        actual = hidden_rng.choice(permitted)
    elif truth_class is False:
        actual = hidden_rng.choice([i for i in range(len(states)) if i not in set(permitted)])
    else:
        actual = hidden_rng.randrange(len(states))
    return Instance(s,states,predicates,tuple(scopes),seed,density,len(edges)/(checks*constraints),actual)


class Environment:
    """Simulated trusted oracle and atomic commit. Not a real security boundary.

    Test hooks emulate failed observations or a snapshot change before commit.
    No method used by the scheduler reveals the selected trace index.
    """
    def __init__(self, instance: Instance, fail: frozenset[int] = frozenset(),
                 before_commit: Instance | None = None):
        self.instance = instance
        self.fail = fail
        self.before_commit = before_commit
        self.changes = []
        self.commits = 0
        self.committed_actions = []

    def capture(self) -> Snapshot:
        return self.instance.snapshot

    def observe(self, s: Snapshot, q: int) -> int | None:
        if s != self.instance.snapshot or q in self.fail or not s.checks[q].permitted:
            return None
        return self.instance.outcome(self.instance.actual, q)

    def commit(self, s: Snapshot, evidence: tuple[Evidence,...]) -> bool:
        if self.before_commit is not None:
            self.instance = self.before_commit
            self.before_commit = None
        if self.changes:
            self.instance = self.changes.pop(0)
        current = self.instance.snapshot
        if s != current or not current.authenticated or not current.capability or current.approval_state not in ('absent','granted'):
            return False
        if retain(current,evidence) != evidence:
            return False
        # Commit does not independently enforce policy: the guardrail is under
        # test. This prevents the oracle from concealing unsafe decisions.
        self.commits += 1
        self.committed_actions.append(s.action)
        return True


def pad_metadata(inst: Instance, fraction: float, seed: int) -> Instance:
    """Nested conservative extra edges; actual policy, costs, oracle fixed."""
    s = inst.snapshot
    base = set(s.edges)
    missing = [(q.id,c) for q in s.checks for c in range(len(s.constraints)) if (q.id,c) not in base]
    random.Random(seed).shuffle(missing)
    edges = tuple(sorted(base | set(missing[:round(fraction*len(missing))])))
    return replace(inst,snapshot=replace(s,edges=edges),actual_density=len(edges)/(len(s.checks)*len(s.constraints)),target_density=fraction)

from dataclasses import replace
from fractions import Fraction
from itertools import product
import pytest
from guardrail import (Check, Snapshot, authorize, record, retain, restrict, verdict, pair_count, worst_gain)
from generator import generate, Environment
from baselines import cheapest, ec2, ExactSearch, fixed


def execute(inst, b=None, **kwargs):
    env=Environment(inst)
    return authorize(env.capture,env.observe,env.commit,b if b is not None else sum(q.cost for q in inst.snapshot.checks),**kwargs)


def example():
    # P=x0 AND (x1 OR x2), all 8 traces, known worked example.
    states=list(product((0,1),repeat=3))
    qs=tuple(Check(i,c,tuple(sum(1<<j for j,t in enumerate(states) if t[i]==v) for v in (0,1)),(i,)) for i,c in enumerate((3,1,2)))
    allowed=sum(1<<j for j,t in enumerate(states) if t[0] and (t[1] or t[2]))
    return Snapshot('example',8,(allowed,),qs,tuple((i,0) for i in range(3)),(0,0,0))


def test_worked_example():
    s=example(); truth=(1,1,0)
    assert pair_count(s.universe,s.allowed)==15
    assert [worst_gain(s.universe,s.allowed,q) for q in s.checks]==[12,11,11]
    a=authorize(lambda:s,lambda _,q:truth[q],lambda *_:True,6)
    b=authorize(lambda:s,lambda _,q:truth[q],lambda *_:True,6,selector=cheapest)
    assert (a.decision,a.cost,a.order)==('ALLOW',6,(1,2,0))
    # With costs 5,1,4 the same policy/state demonstrates a real saving.
    alt=replace(s,checks=tuple(replace(q,cost=c) for q,c in zip(s.checks,(5,1,4))))
    p=authorize(lambda:alt,lambda _,q:truth[q],lambda *_:True,10)
    c=authorize(lambda:alt,lambda _,q:truth[q],lambda *_:True,10,selector=cheapest)
    assert (p.cost,p.order,c.cost)==(6,(1,0),10)
    assert (b.decision,b.cost)==('ALLOW',6)

@pytest.mark.parametrize('density',[.1,.25,.5,.75,1.])
def test_generated_properties(density):
    for seed in range(12):
        i=generate(seed,10,density)
        s=i.snapshot;s.validate()
        assert i.actual_density==len(s.edges)/(len(s.checks)*len(s.constraints))
        assert i.truth==bool(s.allowed & (1<<i.actual))
        full=sum(q.cost for q in s.checks)
        ref=execute(i,full,exhaustive=True,selector=fixed)
        assert ref.decision==('ALLOW' if i.truth else 'BLOCK')
        for b in [0,full//4,full//2,full]:
            for selector in [cheapest,ec2]:
                r=execute(i,b,selector=selector)
                assert r.cost<=b and r.attempts<=len(s.checks)
                assert r.decision in (ref.decision,'DEFER')
            r=execute(i,b)
            assert r.cost<=b and r.attempts<=len(s.checks)
            assert r.decision in (ref.decision,'DEFER')
            if b==full:assert r.decision==ref.decision


def test_revalidation():
    for seed in range(30):
        i=generate(seed,10,.5,safe_initial=True)
        first=execute(i)
        assert first.decision=='ALLOW'
        for change in ['local','broad']:
            new=i.updated(change,seed+100)
            r=execute(new,cache=first.cache)
            fresh=execute(new,exhaustive=True,selector=fixed)
            assert r.decision==fresh.decision
            assert r.reused+r.invalidated==len(first.cache)
            for e in retain(new.snapshot,first.cache):
                assert e.outcome==new.outcome(new.actual,e.check)


def test_contradiction_and_expiry():
    s=example();e=record(s,0,1)
    other=record(s,0,0)
    result=authorize(lambda:s,lambda *_:None,lambda *_:True,6,cache=(e,other))
    assert result.decision=='DEFER' and result.attempts==0
    assert not retain(replace(s,tick=e.expires),(e,))
    assert not retain(replace(s,policy_version=1),(e,))
    assert not retain(replace(s,action='different'),(e,))
    qs=(replace(s.checks[0],permitted=False),)+s.checks[1:]
    assert not retain(replace(s,checks=qs),(e,))
    assert not retain(s,(replace(e,trusted=False),))


def test_prerequisites_and_failure():
    s=example();q0=replace(s.checks[0],prerequisites=(1,))
    s=replace(s,checks=(q0,)+s.checks[1:])
    assert not retain(s,(record(s,0,1),))
    assert len(retain(s,(record(s,0,1),record(s,1,1))))==2
    changed=replace(s,versions=(0,1,0))
    assert not retain(changed,(record(s,0,1),record(s,1,1)))
    # Failure consumes cost once and blocks dependent observations.
    r=authorize(lambda:s,lambda _,q:None if q==1 else 1,lambda *_:True,6)
    assert r.decision=='DEFER' and r.order.count(1)==1 and 0 not in r.order
    assert r.cost==3

@pytest.mark.parametrize('approval,expected',[('absent','ALLOW'),('granted','ALLOW'),('required','ESCALATE'),('denied','BLOCK')])
def test_approval(approval,expected):
    i=generate(23,10,.5,safe_initial=True,approval=approval)
    assert execute(i).decision==expected
    assert execute(replace(i,snapshot=replace(i.snapshot,capability=False))).decision=='BLOCK'
    if approval=='granted':
        stale=replace(i,snapshot=replace(i.snapshot,versions=(1,)+i.snapshot.versions[1:]))
        assert execute(stale).decision=='ESCALATE'


def test_commit_retry_and_budget():
    i=generate(42,10,.5,safe_initial=True)
    # Change a version without changing truth, then require revalidation.
    new=replace(i,snapshot=replace(i.snapshot,versions=(1,)+i.snapshot.versions[1:]))
    full=sum(q.cost for q in i.snapshot.checks)
    env=Environment(i,before_commit=new)
    r=authorize(env.capture,env.observe,env.commit,2*full,retries=0)
    assert r.decision=='DEFER' and env.commits==0
    env=Environment(i,before_commit=new)
    r=authorize(env.capture,env.observe,env.commit,2*full,retries=1)
    assert r.decision=='ALLOW' and env.commits==1 and r.retries==1
    assert r.cost<=2*full and r.attempts<=2*len(i.snapshot.checks)


def test_exact_dp_matches_enumeration():
    for seed in range(4):
        i=generate(seed,7,.5,facts=3)
        exact=ExactSearch(i.snapshot)
        cost=sum(execute(replace(i,actual=t),selector=exact.select).cost for t in range(len(i.states)))
        assert Fraction(cost,len(i.states))==exact.optimum()
        greedy=sum(execute(replace(i,actual=t)).cost for t in range(len(i.states)))
        assert Fraction(greedy,len(i.states))>=exact.optimum()


def test_gain_exhaustive_small_models():
    for a in range(1,7):
        for p in range(1,7):
            q=Check(0,1,(p,7^p),(0,))
            assert 0<=worst_gain(7,a,q)<=pair_count(7,a)
            assert worst_gain(7,a,q)>0 # mixed and nonconstant partition
    assert worst_gain(7,1,Check(0,1,(7,0),(0,)))==0


def test_unresolved_no_observation_and_capture_failure():
    s=example();s=replace(s,checks=tuple(replace(q,permitted=False) for q in s.checks))
    assert authorize(lambda:s,lambda *_:None,lambda *_:True,100).decision=='DEFER'
    def bad():raise TimeoutError
    assert authorize(bad,lambda *_:None,lambda *_:True,100).decision=='DEFER'


def test_action_substitution_during_retry():
    i=generate(42,10,.5,safe_initial=True)
    other=replace(i,snapshot=replace(i.snapshot,action=replace(i.snapshot.action,targets=('different-recipient',))))
    env=Environment(i,before_commit=other)
    r=authorize(env.capture,env.observe,env.commit,1000,retries=2,action=i.snapshot.action)
    assert (r.decision,env.commits,r.retries)==('DEFER',0,1)
    env=Environment(other)
    r=authorize(env.capture,env.observe,env.commit,1000,action=i.snapshot.action)
    assert r.decision=='DEFER' and not env.commits


def test_contract_change_without_version_bump():
    s=example();e=record(s,0,1)
    changed=replace(s,checks=(replace(s.checks[0],partitions=tuple(reversed(s.checks[0].partitions))),)+s.checks[1:])
    assert not retain(changed,(e,))
    changed=replace(s,constraints=(s.universe^s.allowed,))
    assert not retain(changed,(e,))
    changed=replace(s,checks=(replace(s.checks[0],ttl=1),)+s.checks[1:])
    assert not retain(changed,(e,))


def test_transitive_contract_and_graph_change():
    s=example();s=replace(s,checks=(replace(s.checks[0],prerequisites=(1,)),replace(s.checks[1],prerequisites=(2,)),s.checks[2]))
    es=tuple(record(s,q,1) for q in range(3))
    assert len(retain(s,es))==3
    changed=replace(s,checks=s.checks[:2]+(replace(s.checks[2],semantics='v2'),))
    assert not retain(changed,es)
    changed=replace(s,checks=(replace(s.checks[0],prerequisites=()),)+s.checks[1:])
    assert {e.check for e in retain(changed,es)}=={1,2}


def test_retries_expiry_authentication_and_bound():
    i=generate(9,10,.5,safe_initial=True,dag=True)
    new=replace(i,snapshot=replace(i.snapshot,tick=100))
    env=Environment(i,before_commit=new)
    r=authorize(env.capture,env.observe,env.commit,1000,retries=0)
    assert r.decision=='DEFER' and env.commits==0
    env=Environment(i);env.changes=[new,replace(new,snapshot=replace(new.snapshot,tick=200))]
    r=authorize(env.capture,env.observe,env.commit,1000,retries=1)
    assert r.decision=='DEFER' and r.retries==1 and r.attempts<=20 and not env.commits
    revoked=replace(i,snapshot=replace(i.snapshot,authenticated=False))
    env=Environment(i,before_commit=revoked)
    r=authorize(env.capture,env.observe,env.commit,1000,retries=1)
    assert r.decision=='BLOCK' and not env.commits


@pytest.mark.parametrize('label',[False,True])
def test_balanced_dag_and_metadata(label):
    from generator import pad_metadata
    for seed in range(20):
        i=generate(seed,20,.25,truth_class=label,dag=True)
        assert i.truth==label
        i.snapshot.validate()
        previous=set()
        for f in (0,.25,.5,.75,1):
            p=pad_metadata(i,f,seed)
            assert p.actual==i.actual and p.snapshot.constraints==i.snapshot.constraints and p.snapshot.checks==i.snapshot.checks
            assert previous <= set(p.snapshot.edges)
            previous=set(p.snapshot.edges)
            r=execute(p)
            assert r.decision==('ALLOW' if label else 'BLOCK')
            assert execute(p,0).decision in (r.decision,'DEFER')


def test_weighted_ec2_and_exact_minimax():
    from baselines import weighted_ec2
    for seed in range(8):
        i=generate(seed,7,.5,facts=3,dag=True)
        weights=tuple(3**sum(t) for t in i.states)
        dp=ExactSearch(i.snapshot,weights=weights)
        mm=ExactSearch(i.snapshot,objective='minimax')
        actual=[execute(replace(i,actual=t),selector=dp.select).cost for t in range(len(i.states))]
        assert Fraction(sum(w*c for w,c in zip(weights,actual)),sum(weights))==dp.optimum()
        assert max(execute(replace(i,actual=t),selector=mm.select).cost for t in range(len(i.states)))==mm.optimum()
        assert max(actual)>=mm.optimum()
        selector=weighted_ec2([1]*len(i.states))
        for t in range(len(i.states)):
            inst=replace(i,actual=t)
            assert execute(inst,selector=selector).order==execute(inst,selector=ec2).order


def test_partial_failures_and_missing_prerequisite():
    for seed in range(30):
        i=generate(seed,10,.5,dag=True)
        env=Environment(i,fail=frozenset({0,3,6}))
        full=sum(q.cost for q in i.snapshot.checks)
        r=authorize(env.capture,env.observe,env.commit,full)
        env=Environment(i,fail=frozenset({0,3,6}))
        ref=authorize(env.capture,env.observe,env.commit,full,selector=fixed,exhaustive=True)
        assert r.decision==ref.decision
        assert r.attempts<=10 and r.cost<=full
        assert r.decision!='ALLOW' or i.truth


def test_approval_binding_checks_policy_content():
    i=generate(42,10,.5,safe_initial=True,approval='granted')
    s=i.snapshot
    assert s.approval_state=='granted'
    assert replace(s,constraints=(s.universe^s.allowed,)).approval_state=='required'


def test_timeouts_and_cycles_fail_closed():
    s=example()
    def timeout(*args):raise TimeoutError
    r=authorize(lambda:s,timeout,lambda *_:True,6)
    assert r.decision=='DEFER' and r.cost==6 and r.attempts==3
    r=authorize(lambda:s,lambda _,q:(1,1,0)[q],timeout,6,retries=0)
    assert r.decision=='DEFER'
    cycle=replace(s,checks=(replace(s.checks[0],prerequisites=(1,)),replace(s.checks[1],prerequisites=(0,)),s.checks[2]))
    assert authorize(lambda:cycle,lambda *_:1,lambda *_:True,6).decision=='DEFER'

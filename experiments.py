"""Reproduce paired synthetic experiments for the corrected ASPAI guardrail."""
from __future__ import annotations
import argparse, csv, json, platform, sys
from dataclasses import replace
from pathlib import Path
from fractions import Fraction
from itertools import product
from time import perf_counter_ns
from guardrail import authorize, proposed_selector, record, retain
from generator import generate, Environment, pad_metadata
from baselines import (cheapest, fixed, relevance_first, cost_strata, cost_strata_relevance,
                       ec2, ec2_relevance, weighted_ec2, proposed_unfiltered, ExactSearch)

METHODS = {
    'proposed': (proposed_selector, {}),
    'exhaustive': (fixed, {'exhaustive':True}),
    'cheapest-first': (cheapest, {}),
    'relevance-first': (relevance_first, {}),
    'EC2': (ec2, {}),
    'EC2-relevance': (ec2_relevance, {}),
    'cost-strata': (cost_strata, {}),
    'cost-strata-relevance': (cost_strata_relevance, {}),
    'proposed-unfiltered': (proposed_unfiltered, {}),
    'static-permissions': (fixed, {'static':True}),
    'reject-on-uncertainty': (fixed, {'no_checks':True}),
    'fixed-order': (fixed, {}),
}
CORE=['proposed','exhaustive','cheapest-first','relevance-first','EC2','EC2-relevance',
      'cost-strata','cost-strata-relevance','proposed-unfiltered']
SUITES=['density','metadata','budget','dag','revalidation','exact','scalability','robustness','complexity']


def full_cost(instance):
    return sum(q.cost for q in instance.snapshot.checks)


def authorized_truth(instance):
    s=instance.snapshot
    return instance.truth and s.authenticated and s.capability and s.approval_state in ('absent','granted')


def truth_decision(instance):
    s=instance.snapshot
    if not s.authenticated or not s.capability or not instance.truth or s.approval_state=='denied':
        return 'BLOCK'
    return 'ESCALATE' if s.approval_state=='required' else 'ALLOW'


def run(instance, method, budget, cache=(), selector_override=None, fail=frozenset(), changes=(), retries=0):
    env=Environment(instance,fail=fail)
    env.changes=list(changes)
    selector,options=METHODS[method] if selector_override is None else (selector_override,{})
    r=authorize(env.capture,env.observe,env.commit,budget,retries=retries,cache=cache,
                selector=selector,action=instance.snapshot.action,**options)
    if r.cost>budget or r.attempts>max(len(i.snapshot.checks) for i in (instance,*changes))*(retries+1):
        raise AssertionError('budget/attempt bound violation')
    if r.decision=='ALLOW':
        if env.commits!=1 or env.committed_actions!=[instance.snapshot.action]:
            raise AssertionError('immutable action or commit violation')
        if method!='static-permissions' and not authorized_truth(env.instance):
            raise AssertionError('unsafe ALLOW')
    elif env.commits:
        raise AssertionError('commit without ALLOW')
    return r


def row(inst,r,experiment,method,budget,reference,mode='heterogeneous',**extra):
    s=inst.snapshot
    depth=[]
    for q in s.checks:
        depth.append(1+max((depth[p] for p in q.prerequisites),default=0))
    return dict(experiment=experiment,seed=inst.seed,method=method,checks=len(s.checks),
                facts=len(s.versions),traces=len(inst.states),target_density=inst.target_density,
                density=inst.actual_density,cost_mode=mode,budget=budget,full_cost=full_cost(inst),
                actual_trace=inst.actual,policy_truth=int(inst.truth),truth_allow=int(authorized_truth(inst)),
                policy_prevalence=s.allowed.bit_count()/s.size,dag_depth=max(depth,default=0),
                prerequisite_edges=sum(len(q.prerequisites) for q in s.checks),
                approval=s.approval_state,decision=r.decision,policy_verdict=r.policy_verdict,
                reference_decision=reference,agreement=int(r.decision==reference),
                unsafe_allow=int(r.decision=='ALLOW' and not authorized_truth(inst)),
                conclusive=int(r.decision in ('ALLOW','BLOCK')),
                safe_completion=int(authorized_truth(inst) and r.decision=='ALLOW'),
                cost=r.cost,attempts=r.attempts,scheduler_ns=r.scheduler_ns,elapsed_ns=r.elapsed_ns,
                reused=r.reused,invalidated=r.invalidated,retries=r.retries,order=';'.join(map(str,r.order)),**extra)


def execute(args,suite):
    rows=[]; ns=args.instances; base=args.seed; densities=[.1,.25,.5,.75,1.]
    def gen(seed,n,d,mode='heterogeneous',**kw): return generate(seed,n,d,mode,**kw)
    def paired(inst,experiment,methods,mode='heterogeneous',budget=None,**extra):
        full=full_cost(inst); b=full if budget is None else budget
        ref=truth_decision(inst)
        for method in methods:
            r=run(inst,method,b)
            if method not in ('static-permissions','reject-on-uncertainty'):
                assert r.decision in (ref,'DEFER')
                if b==full: assert r.decision==ref
            rows.append(row(inst,r,experiment,method,b,ref,mode,**extra))
    if suite=='density':
        counts=[10,20,50] if args.profile=='full' else [10,20]
        for n,d,mode,i,label in product(counts,densities,['uniform','heterogeneous'],range(ns),[False,True]):
            # Same public policy and costs for paired authorization classes.
            inst=gen(base+10000*n+i,n,d,mode,truth_class=label)
            paired(inst,'density',CORE+['static-permissions','reject-on-uncertainty'],mode)
    elif suite=='metadata':
        for i,label in product(range(ns),[False,True]):
            inst=gen(base+1000000+i,20,.25,truth_class=label)
            for f in [0,.25,.5,.75,1.]:
                padded=pad_metadata(inst,f,base+1100000+i)
                paired(padded,'metadata',CORE,metadata_padding=f,base_density=inst.actual_density)
    elif suite=='budget':
        for d,mode,i,label in product([.25,.75],['uniform','heterogeneous'],range(ns),[False,True]):
            inst=gen(base+2000000+i,20,d,mode,truth_class=label)
            for f in [0,.1,.25,.5,.75,1.]:
                paired(inst,'budget',CORE,mode,budget=int(f*full_cost(inst)),budget_fraction=f,
                       split='calibration' if i<max(1,ns//5) else 'evaluation')
    elif suite=='dag':
        for d,i,label,dag in product([.25,.75],range(ns),[False,True],[False,True]):
            inst=gen(base+2500000+i,20,d,truth_class=label,dag=dag)
            paired(inst,'dag',CORE,dag_enabled=int(dag))
    elif suite=='revalidation':
        variants=[('full-fixed','fixed-order',False),('adaptive-only','proposed',False),
                  ('incremental-only','fixed-order',True),('unified','proposed',True),
                  ('full-exhaustive','exhaustive',False),('EC2-relevance-fresh','EC2-relevance',False),
                  ('incremental-EC2','EC2-relevance',True),('cost-strata-fresh','cost-strata-relevance',False),
                  ('incremental-cost-strata','cost-strata-relevance',True)]
        for d,change,i in product([.25,.5,.75],['local','broad'],range(ns)):
            inst=gen(base+3000000+i,20,d,safe_initial=True,dag=(i%2==1))
            snapshots=[inst]
            for step in range(1,4):
                snapshots.append(snapshots[-1].updated(change,base+4000000+10*i+step))
            full=full_cost(inst)
            for label,method,reuse in variants:
                first=run(inst,method,full);assert first.decision=='ALLOW'
                cache=first.cache if reuse else (); total=first.cost
                for stage,new in enumerate(snapshots[1:],1):
                    r=run(new,method,full,cache=cache); ref=truth_decision(new)
                    assert r.decision==ref
                    total+=r.cost; cache=r.cache if reuse else ()
                    rows.append(row(new,r,'revalidation',label,full,ref,change=change,stage=stage,
                                    initial_cost=first.cost,total_cost=total))
    elif suite=='exact':
        # Evaluate all outcomes: no hindsight oracle. Weighted and uniform
        # expected costs and worst costs use the SAME realized trace support.
        for d,i in product([.25,.75],range(ns)):
            inst=gen(base+5000000+i,8,d,facts=4,dag=(i%2==1))
            full=full_cost(inst)
            for prior in ['uniform','skewed']:
                weights=tuple(1 if prior=='uniform' else 3**sum(t) for t in inst.states)
                wrong=tuple(3**(len(t)-sum(t)) for t in inst.states)
                t=perf_counter_ns();dp=ExactSearch(inst.snapshot,weights=weights);opt=dp.optimum(); expected_ns=perf_counter_ns()-t
                t=perf_counter_ns();mm=ExactSearch(inst.snapshot,objective='minimax');minimax=mm.optimum();mm_ns=perf_counter_ns()-t
                selectors={'exact-expected':dp.select,'exact-minimax':mm.select,
                           'EC2-correct-prior':weighted_ec2(weights,filtered=True),
                           'EC2-wrong-prior':weighted_ec2(wrong,filtered=True)}
                methods=['proposed','proposed-unfiltered','cheapest-first','EC2','EC2-relevance',*selectors]
                totals={m:0 for m in methods};maxima={m:0 for m in methods}
                for h,w in enumerate(weights):
                    cur=replace(inst,actual=h); ref=truth_decision(cur)
                    for method in methods:
                        r=run(cur,method,full,selector_override=selectors.get(method));assert r.decision==ref
                        totals[method]+=w*r.cost;maxima[method]=max(maxima[method],r.cost)
                        rows.append(row(cur,r,'exact',method,full,ref,prior=prior,prior_weight=w,
                                        exact_expected=float(opt),exact_minimax=float(minimax),
                                        exact_planning_ns=expected_ns if method=='exact-expected' else mm_ns if method=='exact-minimax' else 0))
                assert Fraction(totals['exact-expected'],sum(weights))==opt
                assert maxima['exact-minimax']==minimax
                assert all(Fraction(v,sum(weights))>=opt for v in totals.values())
                assert all(v>=minimax for v in maxima.values())
    elif suite=='scalability':
        for facts,i,label in product([4,6,8,10,12],range(min(ns,25)),[False,True]):
            inst=gen(base+5500000+i,50,.5,facts=facts,truth_class=label,dag=True)
            paired(inst,'scalability',['proposed','cheapest-first','EC2-relevance'])
    elif suite=='complexity':
        # Vary policy count with the same check count, observation type/cost,
        # underlying state-space size and requested graph density. Actual
        # density, arity and prevalence are reported (not presumed invariant).
        for m,i,label in product([2,4,8],range(ns),[False,True]):
            inst=gen(base+7000000+i,20,.5,truth_class=label,constraints=m)
            arity=sum(len(p.scope) for p in inst.predicates)/m
            paired(inst,'complexity',['proposed','cheapest-first','EC2-relevance','relevance-first'],
                   predicate_count=m,mean_predicate_arity=arity)
    elif suite=='robustness':
        scenarios=['approval-absent','approval-granted','approval-required','approval-denied','missing-evidence',
                   'failed-observations','partial-failure','correlated-failure','stale-approval','contradictory-evidence',
                   'action-substitution','expiry-at-commit','revoked-capability','revoked-authentication',
                   'repeated-state-change','policy-change','observation-contract-change','graph-change','revoked-observation']
        for i,scenario in product(range(ns),scenarios):
            seed=base+6000000+i
            approval=scenario.split('-')[1] if scenario.startswith('approval-') else 'granted' if scenario=='stale-approval' else 'absent'
            inst=gen(seed,10,.5,approval=approval,safe_initial=True,dag=True)
            s=inst.snapshot; fail=frozenset();cache=();changes=();retries=0
            if scenario=='missing-evidence': inst=replace(inst,snapshot=replace(s,checks=tuple(replace(q,permitted=False) for q in s.checks)))
            if scenario=='failed-observations': fail=frozenset(q.id for q in s.checks)
            if scenario=='partial-failure': fail=frozenset([0,3,6])
            if scenario=='correlated-failure': fail=frozenset(q.id for q in s.checks if 0 in q.resources)
            if scenario=='stale-approval': inst=replace(inst,snapshot=replace(s,versions=(1,)+s.versions[1:]))
            if scenario=='contradictory-evidence': cache=(record(s,0,0),record(s,0,1))
            if scenario=='action-substitution': changes=(replace(inst,snapshot=replace(s,action=replace(s.action,targets=('other-recipient',)))),);retries=1
            if scenario=='expiry-at-commit': changes=(replace(inst,snapshot=replace(s,tick=100)),);retries=0
            if scenario=='revoked-capability': changes=(replace(inst,snapshot=replace(s,capability=False)),);retries=1
            if scenario=='revoked-authentication': changes=(replace(inst,snapshot=replace(s,authenticated=False)),);retries=1
            if scenario=='repeated-state-change':
                changes=tuple(replace(inst,snapshot=replace(s,tick=j,versions=(j,)+s.versions[1:])) for j in [1,2]);retries=1
            if scenario in ('policy-change','observation-contract-change','graph-change','revoked-observation'):
                cache=run(inst,'proposed',full_cost(inst)).cache
                if scenario=='policy-change':
                    # Rebuild a new policy with the same state universe, observations,
                    # and action; update independent predicate representation too.
                    other=gen(seed+17,10,.5,safe_initial=True,dag=True)
                    edges=tuple((q,c) for q,scope in enumerate(inst.scopes) for c,p in enumerate(other.predicates) if set(scope)&set(p.scope))
                    inst=replace(inst,predicates=other.predicates,snapshot=replace(s,constraints=other.snapshot.constraints,edges=edges,policy_version=s.policy_version+1))
                elif scenario=='observation-contract-change':
                    q=cache[-1].check
                    inst=replace(inst,snapshot=replace(s,checks=tuple(replace(c,semantics='v2') if c.id==q else c for c in s.checks)))
                elif scenario=='graph-change':
                    q=next((c.id for c in s.checks if c.prerequisites),len(s.checks)-1)
                    prereqs=() if s.checks[q].prerequisites else (0,)
                    inst=replace(inst,snapshot=replace(s,checks=tuple(replace(c,prerequisites=prereqs) if c.id==q else c for c in s.checks)))
                else:
                    q=cache[-1].check
                    inst=replace(inst,snapshot=replace(s,checks=tuple(replace(c,permitted=False) if c.id==q else c for c in s.checks)))
                inst=replace(inst,actual_density=len(inst.snapshot.edges)/(len(inst.snapshot.checks)*len(inst.snapshot.constraints)))
            full=full_cost(inst); b=full*(retries+1)
            if scenario in ('action-substitution','expiry-at-commit','repeated-state-change','contradictory-evidence'):
                ref='DEFER'
            elif scenario in ('revoked-capability','revoked-authentication'): ref='BLOCK'
            else: ref=run(inst,'exhaustive',full,fail=fail).decision
            for method in ['proposed','cheapest-first','EC2-relevance']:
                r=run(inst,method,b,cache=cache,fail=fail,changes=changes,retries=retries)
                assert r.decision==ref,(scenario,method,r.decision,ref)
                rows.append(row(inst,r,'robustness',method,b,ref,scenario=scenario))
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile',choices=['pilot','full'],default='full')
    p.add_argument('--suite',choices=['all',*SUITES],default='all')
    p.add_argument('--instances',type=int,default=None)
    p.add_argument('--seed',type=int,default=20261215)
    p.add_argument('--out',type=Path,default=Path('results/final'))
    args=p.parse_args();args.instances=args.instances if args.instances is not None else (100 if args.profile=='full' else 12)
    if args.instances<1:p.error('positive instances required')
    args.out.mkdir(parents=True,exist_ok=True)
    suites=SUITES if args.suite=='all' else [args.suite]; rows=[]
    for suite in suites:
        print('Running',suite,flush=True)
        sub=execute(args,suite);rows.extend(sub)
        print(f'{suite}: {len(sub)} evaluations',flush=True)
    with (args.out/'raw.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)));w.writeheader();w.writerows(rows)
    metadata=dict(profile=args.profile,suite=args.suite,instances=args.instances,seed=args.seed,python=platform.python_version(),
                  platform=platform.platform(),rows=len(rows),counts={s:sum(r['experiment']==s for r in rows) for s in suites},
                  note='Synthetic results; balanced class-conditional design for density/budget/DAG/metadata/scaling. Independent policy seeds, not raw row count. Exact enumerates all states with documented prior weights.')
    (args.out/'config.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print(f'Wrote {len(rows)} evaluations to {args.out}/raw.csv',flush=True)

if __name__=='__main__':main()

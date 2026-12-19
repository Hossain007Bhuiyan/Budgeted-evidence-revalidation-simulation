"""Paired seed-level analysis; no raw algorithm executions treated as independent."""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SEED=20261216
B=4000
BASES=['exhaustive','cheapest-first','relevance-first','EC2','EC2-relevance','cost-strata','cost-strata-relevance','proposed-unfiltered']
LABEL={'exhaustive':'Exhaustive','cheapest-first':'Cheapest-first','relevance-first':'Relevance-first','EC2':'EC²',
       'EC2-relevance':'EC² + relevance','cost-strata':'Cost strata','cost-strata-relevance':'Cost strata + relevance',
       'proposed-unfiltered':'Worst-case, no filter','proposed':'Proposed','unified':'Unified',
       'incremental-EC2':'Incremental EC²','incremental-cost-strata':'Incremental cost strata','adaptive-only':'Adaptive only',
       'incremental-only':'Incremental only','full-fixed':'Fixed order, fresh','full-exhaustive':'Exhaustive, fresh',
       'EC2-relevance-fresh':'EC², fresh','cost-strata-fresh':'Cost strata, fresh','exact-expected':'Exact expected',
       'exact-minimax':'Exact minimax','EC2-correct-prior':'EC², correct prior','EC2-wrong-prior':'EC², wrong prior'}


def boot(values):
    x=np.asarray(values,dtype=float);x=x[np.isfinite(x)]
    if not len(x):return (np.nan,np.nan,np.nan)
    sample=np.random.default_rng(SEED).choice(x,size=(B,len(x)),replace=True).mean(axis=1)
    return float(x.mean()),*map(float,np.quantile(sample,[.025,.975]))


def paired(a,b):
    # Inputs are paired seed averages (the two class-conditional traces are
    # not independent). Ratio of means, not mean of per-instance percentages.
    a=np.asarray(a,dtype=float);b=np.asarray(b,dtype=float)
    dif,lo,hi=boot(a-b)
    indices=np.random.default_rng(SEED).integers(0,len(a),size=(B,len(a)))
    A=a[indices].mean(axis=1);D=(a-b)[indices].mean(axis=1)
    ratio=np.divide(100*D,A,out=np.full_like(A,np.nan),where=A>0)
    pct=100*(a.mean()-b.mean())/a.mean() if a.mean()>0 else np.nan
    limits=np.nanquantile(ratio,[.025,.975]) if np.isfinite(ratio).any() else [np.nan,np.nan]
    return dict(n_seeds=len(a),baseline_mean=a.mean(),proposed_mean=b.mean(),mean_savings=dif,ci_low=lo,ci_high=hi,
                savings_pct=pct,pct_ci_low=limits[0],pct_ci_high=limits[1])


def save(fig,path):
    fig.tight_layout();fig.savefig(path.with_suffix('.png'),dpi=300,bbox_inches='tight');fig.savefig(path.with_suffix('.svg'),bbox_inches='tight');plt.close(fig)


def plot_lines(table,x,y,series,path,xlabel,ylabel,selected,lower=None,upper=None):
    fig,ax=plt.subplots(figsize=(6.6,4.1))
    for method in selected:
        g=table[table[series]==method].sort_values(x)
        if g.empty:continue
        l=ax.plot(g[x],g[y],marker='o',linewidth=1.5,markersize=4,label=LABEL.get(method,method))[0]
        if lower and upper:ax.fill_between(g[x],g[lower],g[upper],color=l.get_color(),alpha=.12)
    ax.axhline(0,color='gray',linewidth=.7);ax.set(xlabel=xlabel,ylabel=ylabel)
    ax.grid(alpha=.2);ax.legend(fontsize=7.5,loc='upper center',bbox_to_anchor=(.5,-.17),ncol=2,frameon=False);save(fig,path)


def summarize(d):
    s=d.groupby(['experiment','method']).agg(evaluations=('decision','size'),mean_cost=('cost','mean'),
        mean_attempts=('attempts','mean'),agreement=('agreement','mean'),conclusive=('conclusive','mean'),
        unsafe_allow=('unsafe_allow','sum'),allowed=('decision',lambda x:(x=='ALLOW').sum()),
        deferrals=('decision',lambda x:(x=='DEFER').sum()),escalations=('decision',lambda x:(x=='ESCALATE').sum()),
        authorizable=('truth_allow','sum'),safe_completed=('safe_completion','sum'),
        mean_scheduler_ms=('scheduler_ns',lambda x:x.mean()/1e6),mean_elapsed_ms=('elapsed_ns',lambda x:x.mean()/1e6)).reset_index()
    s['not_authorizable']=s.evaluations-s.authorizable
    s['unsafe_rate_among_grants']=s.unsafe_allow/s.allowed.replace(0,np.nan)
    s['unsafe_rate_among_non_authorizable']=s.unsafe_allow/s.not_authorizable.replace(0,np.nan)
    s['safe_completion_rate']=s.safe_completed/s.authorizable.replace(0,np.nan)
    return s


def density_analysis(df,path):
    d=df[df.experiment=='density'];
    if d.empty:return
    grouping=['checks','cost_mode','target_density']; contrasts=[];means=[]
    for key,g in d.groupby(grouping):
        meta=dict(zip(grouping,key));actual=g.drop_duplicates(['seed','policy_truth']).density.mean()
        for name,subset in [('balanced',g),('permitted',g[g.policy_truth==1]),('prohibited',g[g.policy_truth==0])]:
            w=subset.groupby(['seed','method']).cost.mean().unstack()
            for method in w:
                m,lo,hi=boot(w[method]);means.append(dict(**meta,truth_class=name,mean_achieved_density=actual,method=method,n_seeds=len(w),mean_cost=m,ci_low=lo,ci_high=hi))
            for baseline in BASES:
                if baseline in w:contrasts.append(dict(**meta,truth_class=name,mean_achieved_density=actual,baseline=baseline,**paired(w[baseline],w.proposed)))
    a=pd.DataFrame(contrasts);a.to_csv(path/'density_savings.csv',index=False)
    pd.DataFrame(means).to_csv(path/'density_costs_by_class.csv',index=False)
    p=a[(a.checks==20)&(a.cost_mode=='heterogeneous')&(a.truth_class=='balanced')].copy()
    p['density_pct']=p.mean_achieved_density*100;p.to_csv(path/'density_primary.csv',index=False)
    if len(p):plot_lines(p,'density_pct','savings_pct','baseline',path/'density_savings','Mean achieved dependency density (%)','Acquisition cost savings (%)',['exhaustive','cheapest-first','relevance-first','EC2-relevance','cost-strata-relevance'],'pct_ci_low','pct_ci_high')
    # Primary aggregate across the five density cells; same seed cluster, equal cells/classes.
    raw=d[(d.checks==20)&(d.cost_mode=='heterogeneous')]
    if len(raw):
        w=raw.groupby(['seed','method']).cost.mean().unstack()
        pd.DataFrame([dict(baseline=b,**paired(w[b],w.proposed)) for b in BASES if b in w]).to_csv(path/'density_primary_pooled.csv',index=False)


def metadata_analysis(df,path):
    d=df[df.experiment=='metadata'];
    if d.empty:return
    records=[]
    for f,g in d.groupby('metadata_padding'):
        w=g.groupby(['seed','method']).cost.mean().unstack()
        for b in ['cheapest-first','EC2-relevance','cost-strata-relevance','proposed-unfiltered']:
            records.append(dict(metadata_padding=f,mean_achieved_density=g.density.mean(),baseline=b,**paired(w[b],w.proposed)))
    a=pd.DataFrame(records);a['density_pct']=100*a.mean_achieved_density;a.to_csv(path/'metadata_savings.csv',index=False)
    # Unfiltered methods cannot depend on padding, checked per instance.
    w=d[d.method=='proposed-unfiltered'].pivot(index=['seed','policy_truth'],columns='metadata_padding',values='cost')
    assert (w.max(axis=1)==w.min(axis=1)).all()
    plot_lines(a,'density_pct','savings_pct','baseline',path/'metadata_savings','Mean achieved density (fixed policies) (%)','Acquisition cost savings (%)',['cheapest-first','EC2-relevance','proposed-unfiltered'],'pct_ci_low','pct_ci_high')


def budget_analysis(df,path):
    d=df[df.experiment=='budget'];
    if d.empty:return
    dims=['target_density','cost_mode','method','budget_fraction','split']
    x=d.groupby(dims).agg(mean_cost=('cost','mean'),conclusive=('conclusive','mean'),n=('cost','size'),unsafe=('unsafe_allow','sum')).reset_index()
    x.to_csv(path/'budget_frontier.csv',index=False)
    records=[]
    for (density,mode,method),g in x.groupby(['target_density','cost_mode','method']):
        for eta in [.9,.95,1.]:
            feasible=g[(g.split=='calibration')&(g.conclusive>=eta)]
            rec=dict(target_density=density,cost_mode=mode,method=method,eta=eta)
            if feasible.empty:records.append(dict(**rec,status='infeasible-calibration'));continue
            b=feasible.sort_values(['mean_cost','budget_fraction']).iloc[0]
            t=g[(g.split=='evaluation')&(g.budget_fraction==b.budget_fraction)]
            if t.empty:records.append(dict(**rec,status='no-heldout-data'));continue
            h=t.iloc[0];records.append(dict(**rec,budget_fraction=b.budget_fraction,calibration_conclusive=b.conclusive,
                      heldout_conclusive=h.conclusive,heldout_mean_cost=h.mean_cost,heldout_n=h.n,
                      status='met' if h.conclusive>=eta else 'missed-heldout-target'))
    pd.DataFrame(records).to_csv(path/'matched_conclusiveness.csv',index=False)
    g=x[(x.target_density==.75)&(x.cost_mode=='heterogeneous')&(x.split=='evaluation')].copy()
    g['budget_pct']=g.budget_fraction*100;g['conclusive_pct']=g.conclusive*100
    if len(g):
        plot_lines(g,'budget_pct','conclusive_pct','method',path/'budget_conclusiveness','Budget (% of all-check cost)','Conclusive decisions (%)',['proposed','cheapest-first','EC2-relevance','cost-strata-relevance','exhaustive'])
        plot_lines(g,'budget_pct','mean_cost','method',path/'budget_cost','Budget (% of all-check cost)','Mean acquisition cost (units)',['proposed','cheapest-first','EC2-relevance','cost-strata-relevance','exhaustive'])


def revalidation_analysis(df,path):
    d=df[df.experiment=='revalidation'];
    if d.empty:return
    out=d.groupby(['target_density','change','stage','method']).agg(n=('cost','size'),mean_reacquisition=('cost','mean'),mean_total=('total_cost','mean'),agreement=('agreement','mean')).reset_index()
    out.to_csv(path/'revalidation_summary.csv',index=False)
    last=d[d.stage==3];records=[]
    for (density,change),g in last.groupby(['target_density','change']):
        w=g.pivot(index='seed',columns='method',values='total_cost')
        for b in w:
            if b!='unified':records.append(dict(target_density=density,change=change,baseline=b,**paired(w[b],w.unified)))
    pd.DataFrame(records).to_csv(path/'revalidation_paired.csv',index=False)
    w=last.groupby(['seed','method']).total_cost.mean().unstack()
    pd.DataFrame([dict(baseline=b,**paired(w[b],w.unified)) for b in w if b!='unified']).to_csv(path/'revalidation_pooled.csv',index=False)
    records=[]
    for method,g in d.groupby('method'):
        w=g.groupby('seed').cost.mean();m,lo,hi=boot(w);records.append(dict(method=method,mean_reacquisition=m,ci_low=lo,ci_high=hi,mean_total=last[last.method==method].total_cost.mean(),agreement=g.agreement.mean()))
    pd.DataFrame(records).to_csv(path/'revalidation_overall.csv',index=False)
    rec=[]
    for change,sub in [('all',d),('local',d[d.change=='local']),('broad',d[d.change=='broad'])]:
        w=sub.groupby(['seed','method']).cost.mean().unstack()
        for b in w:
            if b!='unified':rec.append(dict(change=change,baseline=b,**paired(w[b],w.unified)))
    pd.DataFrame(rec).to_csv(path/'reacquisition_pooled.csv',index=False)
    g=out.groupby(['stage','method']).mean(numeric_only=True).reset_index()
    plot_lines(g,'stage','mean_total','method',path/'revalidation','Resource updates after initial authorization','Cumulative acquisition cost (units)',['unified','adaptive-only','incremental-only','incremental-EC2','incremental-cost-strata','full-fixed'])


def exact_analysis(df,path):
    d=df[df.experiment=='exact'];
    if d.empty:return
    d=d.assign(weighted_cost=d.cost*d.prior_weight)
    per=d.groupby(['seed','target_density','prior','method']).agg(weighted_cost=('weighted_cost','sum'),weight=('prior_weight','sum'),worst_cost=('cost','max'),exact_expected=('exact_expected','first'),exact_minimax=('exact_minimax','first')).reset_index()
    per['expected_cost']=per.weighted_cost/per.weight
    per['expected_gap']=per.expected_cost-per.exact_expected
    per['worst_gap']=per.worst_cost-per.exact_minimax
    assert (per.expected_gap>=-1e-10).all() and (per.worst_gap>=0).all()
    per.to_csv(path/'exact_optimality.csv',index=False)
    summary=per.groupby(['prior','method'])[['expected_cost','worst_cost','expected_gap','worst_gap']].mean().reset_index()
    summary.to_csv(path/'exact_summary.csv',index=False)
    contrasts=[]
    for prior,g in per.groupby('prior'):
        for metric in ['expected_cost','worst_cost']:
            w=g.groupby(['seed','method'])[metric].mean().unstack()
            for b in w:
                if b!='proposed':contrasts.append(dict(prior=prior,metric=metric,baseline=b,**paired(w[b],w.proposed)))
    pd.DataFrame(contrasts).to_csv(path/'exact_paired.csv',index=False)
    methods=['exact-expected','exact-minimax','proposed','EC2-relevance','EC2-correct-prior','EC2-wrong-prior','cheapest-first']
    g=summary[summary.method.isin(methods)].pivot(index='method',columns='prior',values='expected_cost').reindex(methods)
    g.index=[LABEL.get(m,m) for m in g.index]
    ax=g.plot.bar(figsize=(7.3,4.2));ax.set(ylabel='Expected acquisition cost (units)',xlabel='');ax.tick_params(axis='x',rotation=25,labelsize=8);ax.grid(axis='y',alpha=.2);save(ax.figure,path/'exact_cost')


def other_analysis(df,path):
    d=df[df.experiment=='dag']
    if len(d):
        d.groupby(['target_density','dag_enabled','method']).agg(n=('cost','size'),mean_depth=('dag_depth','mean'),mean_cost=('cost','mean'),agreement=('agreement','mean')).reset_index().to_csv(path/'dag_summary.csv',index=False)
    d=df[df.experiment=='scalability']
    if len(d):
        g=d.groupby(['facts','traces','method']).agg(n=('cost','size'),mean_cost=('cost','mean'),median_elapsed_ms=('elapsed_ns',lambda x:x.median()/1e6),median_scheduler_ms=('scheduler_ns',lambda x:x.median()/1e6),agreement=('agreement','mean')).reset_index();g.to_csv(path/'scalability_summary.csv',index=False)
        plot_lines(g,'traces','median_elapsed_ms','method',path/'scalability','Number of candidate traces','Median simulated runtime (ms)',['proposed','cheapest-first','EC2-relevance'])
    d=df[df.experiment=='complexity']
    if len(d):
        d.groupby(['predicate_count','method']).agg(n=('cost','size'),mean_arity=('mean_predicate_arity','mean'),mean_density=('density','mean'),mean_policy_prevalence=('policy_prevalence','mean'),mean_cost=('cost','mean'),agreement=('agreement','mean')).reset_index().to_csv(path/'complexity_summary.csv',index=False)
    d=df[df.experiment=='robustness']
    if len(d):d.groupby(['scenario','method','decision']).agg(n=('cost','size'),agreement=('agreement','mean'),unsafe=('unsafe_allow','sum')).reset_index().to_csv(path/'robustness_summary.csv',index=False)


def analyze(path):
    d=pd.read_csv(path/'raw.csv',low_memory=False);assert (d.cost<=d.budget).all()
    assert not d[d.method!='static-permissions'].unsafe_allow.any()
    summarize(d).to_csv(path/'summary.csv',index=False)
    for f in [density_analysis,metadata_analysis,budget_analysis,revalidation_analysis,exact_analysis,other_analysis]:f(d,path)
    print(f'Analyzed {len(d)} evaluations; paired seed bootstrap ({B} replicates).')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('results/final'));analyze(p.parse_args().out)

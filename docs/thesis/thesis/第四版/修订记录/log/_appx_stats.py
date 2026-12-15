import yaml,glob,os,collections,sys
for cap in ['distribution_reporting','checklist_review','parameter_adjustment']:
    d=cap
    def cnt(sub,pat='*.yaml'):
        return sorted(glob.glob(f'{d}/{sub}/**/{pat}',recursive=True))
    agents=cnt('agents','*.md')+cnt('agents','*.yaml')
    tasks=cnt('tasks'); wfs=cnt('workflows'); tools=cnt('tools'); contracts=cnt('contracts'); rec=cnt('recovery'); inter=cnt('interactions'); outs=cnt('outputs')
    kinds=collections.Counter(); nact=0; maps=[];par=0;fe=0;maxit=0;lead=0;where=0;goto=0;sub=0
    for w in wfs:
        y=yaml.safe_load(open(w))
        if y.get('max_iterations'): maxit+=1
        for a in y.get('actions',[]):
            nact+=1;kinds[a['kind']]+=1
            if a['kind']=='map':
                maps.append(a.get('max_concurrency'))
                if a.get('lead_seconds'): lead+=1
                if a.get('where'): where+=1
    tk=collections.Counter()
    for t in tasks:
        y=yaml.safe_load(open(t))
        for k in ['attention_budget','context_fields','static_first','shared_fields','needs_history','image_input','images','recovery']:
            if k in y and y[k] not in (None,[],False,{}): tk[k]+=1
        tk['tools_nonempty']+= bool(y.get('tools'))
    print(cap,'agents',len(agents),'tasks',len(tasks),'workflows',len(wfs),'tools',len(tools),'contracts',len(contracts),'recovery',len(rec),'inter',len(inter),'outputs',len(outs))
    print(' actions',nact,'kinds',len(kinds),dict(kinds))
    print(' maps',len(maps),'conc',sorted(set(map(str,maps))),'lead',lead,'where',where,'maxit wfs',maxit)
    print(' taskdecl',dict(tk))

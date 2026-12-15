import yaml, glob, os, collections, sys
base='/home/user/manyselves/manyselves/capabilities'
allk=set()
for cap in ['distribution_reporting','checklist_review','parameter_adjustment']:
    kinds=collections.Counter(); maps=[]; pars=[]; fe=0; maxsteps=0; nwf=0; nact=0; convmodes=collections.Counter()
    def walk(acts, wf):
        global fe
        for a in acts:
            yield a
            for b in (a.get('branches') or {}).values() if isinstance(a.get('branches'),dict) else (a.get('branches') or []):
                if isinstance(b,dict) and 'actions' in b: yield from walk(b['actions'],wf)
    for f in sorted(glob.glob(f'{base}/{cap}/workflows/*.yaml')):
        d=yaml.safe_load(open(f)); nwf+=1
        if d.get('max_steps') is not None: maxsteps+=1
        for a in d.get('actions',[]):
            nact+=1; k=a['kind']; kinds[k]+=1
            if k=='map': maps.append((os.path.basename(f),a['id'],a.get('max_concurrency'),a.get('where') or a.get('filter') or a.get('condition'),a.get('lead_seconds'), a.get('workflow')))
            if k=='parallel': pars.append((os.path.basename(f),a['id'],len(a.get('branches',[]))))
            if k=='for_each': fe+=1
            if 'mode' in a and 'conversation' in k: convmodes[a['mode']]+=1
    allk|=set(kinds)
    print('=='+cap, 'wf',nwf,'actions',nact,'kinds',len(kinds),'max_steps',maxsteps,'for_each',fe)
    print(dict(kinds)); print('convmodes',dict(convmodes))
    for m in maps: print(' map',m)
    for p in pars: print(' par',p)
print('union',len(allk), sorted(allk))

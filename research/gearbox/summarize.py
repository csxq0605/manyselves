"""Collect actual CLI usage, code provenance and test trajectories. No calls to models."""
from watch import *
from grade import digest
import csv,ast,difflib,collections,hashlib
def csvsave(n,rows):
    if not rows:return
    with (D/(n+'.csv')).open('w',newline='',encoding='utf-8-sig') as out:
        w=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
def tokens(p):
    tree=ast.parse(p.read_text('utf-8-sig'))
    return [ast.dump(x) for x in ast.walk(tree) if isinstance(x,(ast.Assign,ast.AugAssign,ast.Return,ast.Expr)) and not (isinstance(x,ast.Expr) and isinstance(x.value,ast.Constant))]
def reuse(a,b):
    x,y=map(lambda p:collections.Counter(tokens(p)),[a,b])
    return f'{sum((x&y).values())}/{sum(x.values())}'
def label(v):
    if 'error' in v:return 'error'
    if v.get('solids')!=4:return 'count'
    if v.get('overlaps_mm3'):return 'collision'
    if v.get('reason'):return v['reason']
    if v.get('motion',{}).get('sim_error'):return 'physics_error'
    return 'motion' if v.get('motion',{}).get('output_rpm') is not None else 'unknown'
rows=[];traj=[];handoffs=[]
for pre in ['','fixture_']:
    for key,up in [('solo',[]),('structured',[]),('merge',['first','second']),('assemble',['primitive']),('raw',['first','second'])]:
        role=pre+key
        f=D/role/'files'
        if not (f/'final.py').exists():continue
        p=f/'final.py'
        actors=[pre+i for i in up]+([role] if key!='raw' else [])
        ev=[ev for i in actors if (D/i/'events.jsonl').exists() for ev in events(D/i)]
        usage=[v['usage'] for v in ev if v['type']=='turn.completed']
        archived=[json.loads((D/i/'done.json').read_text()) for i in actors if not (D/i/'events.jsonl').exists()]
        usage.extend(v['usage'] for v in archived)
        costs={k:sum(x[k] for x in usage) for k in ['input_tokens','cached_input_tokens','output_tokens']}
        times=[json.loads((D/i/'done.json').read_text())['elapsed'] for i in actors]
        if key=='raw':elapsed=max(times)
        else:elapsed=max(times[:-1],default=0)+times[-1]
        shell=sum(v['shell'] for v in archived)+sum(v['type']=='item.completed' and v['item']['type']=='command_execution' for v in ev)
        q=f/'score.json'
        metrics=json.loads(q.read_text()) if q.exists() else {}
        m=metrics.get('metrics',{})
        native=json.loads((f/'native.json').read_text()) if (f/'native.json').exists() else {}
        trajectory=[]
        for py in sorted((f/'trials').glob('*.py')):
            j=py.with_suffix('.json')
            t=json.loads(j.read_text()) if j.exists() else dict(error='interrupted')
            a=t.get('motion',{})
            traj.append(dict(route=role,trial=py.stem,submitted=digest(py)==digest(p),state=label(t),mid=a.get('mid_rpm'),rpm=a.get('output_rpm'),stop=a.get('stop_fraction'),sha=digest(py)))
            trajectory.append(traj[-1])
        dyn=[t for t in trajectory if t['state']=='motion']
        if not native and any(t['submitted'] for t in trajectory):
            native=json.loads((f/'trials'/(next(t['trial'] for t in trajectory if t['submitted'])+'.json')).read_text())
        for k in up:
            file='gear' if k=='primitive' else k
            before=D/(pre+k)/'files'/(file+'.py')
            handoffs.append(dict(route=role,provider=k,first_use=reuse(before,f/'trials/1.py') if (f/'trials/1.py').exists() else None,final_use=reuse(before,p)))
        port=f.parent/'portable/score.json'
        comparable=json.loads(port.read_text()) if port.exists() else metrics
        phys=comparable.get('sim',[])
        rows.append(dict(compatible=comparable.get('metrics',{}).get('overall_score') if port.exists() or m.get('build_success') else None,verified_rpm=phys[0]['output_rpm'] if phys else None,route=role,agents=len(actors),shell=shell,seconds=round(elapsed),attempts=len(trajectory),simulations=len(dyn),first_motion=dyn[0]['trial'] if dyn else None,chosen=[t['trial'] for t in trajectory if t['submitted']],official=m.get('overall_score'),failure=m.get('error_message') or metrics.get('raw',{}).get('failure_reason'),native_status=label(native) if native else None,rpm=native.get('motion',{}).get('output_rpm'),**costs,sha=digest(p)))
csvsave('results',rows)
csvsave('attempts',traj)
csvsave('reuse',handoffs)
for x in rows:print(*[x[k] for k in ('route','attempts','simulations','chosen','official','failure','rpm')])

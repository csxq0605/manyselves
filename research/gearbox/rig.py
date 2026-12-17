import os,sys,json,time,subprocess,tempfile,traceback
from pathlib import Path
D=Path(__file__).resolve().parent
C=Path(os.environ['CAD_BENCH_ROOT']).resolve()
B=Path(os.environ['BLENDER_DIR']).resolve()
os.environ['PATH']=str(B)+os.pathsep+os.environ['PATH']
os.environ['CAD_BENCH_TASKS_ROOT']=str(C/'dataset')
sys.path.insert(0,str(C/'verifier'))
from tasks import utils as u
from tasks.specs import load_task_spec
spec=load_task_spec('compound_right_angle_gearbox_reverse')
sim=u._run_right_angle_compound_gearbox_simulation
sims=[]
def observe(a,b,c,x):
    result=sim(a,b,c,x)
    sims.append(result)
    return result
u._run_right_angle_compound_gearbox_simulation=observe
u._blender_command=lambda:[str(B/'blender.exe'),'--background','--factory-startup','-t','2',*u._blender_pythonpath_args()]
import hashlib,runpy,contextlib,io
def check(src,final=False):
    sims.clear()
    if final:
        x=spec.evaluate_code(src,llm_generated=False)
        return dict(metrics=x.metrics,raw=x.raw,sim=sims.copy())
    scope={'__name__':'cad_submission'}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(src,'final.py','exec'),scope)
    part=scope['part']
    gears=list(part.solids())
    out=dict(solids=len(gears),bounds=[],overlaps_mm3=[])
    for g in gears:
        bb=g.bounding_box()
        out['bounds'].append([round(float(x),3) for x in [*bb.min,*bb.max]])
    for i,g in enumerate(gears):
        for j,h in enumerate(gears[:i]):
            t=g.intersect(h)
            vol=sum(float(k.volume) for k in t.solids()) if t is not None else 0
            if vol>1e-4:out['overlaps_mm3'].append([j,i,round(vol,6)])
    if len(gears)!=4 or out['overlaps_mm3']:return out
    sel=u._select_right_angle_gearbox_solids(part,spec.expected)
    if sel.failure_reason or len(sel.compound_solids)!=2:
        out.update(reason=sel.failure_reason or 'wrong compound count',mounted=[len(sel.input_solids),len(sel.compound_solids),len(sel.output_solids)],fixture_radius_mm=spec.expected['axle_radius_mm'])
        return out
    a=u._mesh_from_part(sel.input_solids[0])
    bc=u._combine_components([u._mesh_from_part(t) for t in sel.compound_solids])
    d=u._mesh_from_part(sel.output_solids[0])
    res=sim(a,bc,d,dict(spec.expected))
    out['motion']={k:res.get(k) for k in ['mid_rpm','output_rpm','stop_fraction','input_rpm_measured','sim_error']}
    return out
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--grade':
        src=Path('final.py').read_text('utf-8-sig')
        Path('score.json').write_text(json.dumps(check(src,True),indent=2,default=str))
    else:
        log=Path('trials')
        log.mkdir(exist_ok=True)
        n=len(list(log.glob('*.py')))+1
        if n>5:sys.exit('No trials left')
        src=Path('final.py').read_text('utf-8-sig')
        (log/f'{n}.py').write_text(src,'utf8')
        try:r=check(src)
        except Exception:r={'error':traceback.format_exc()[-1200:]}
        print('TRIAL',n,json.dumps(r,default=str),flush=True)
        (log/f'{n}.json').write_text(json.dumps(r,default=str))

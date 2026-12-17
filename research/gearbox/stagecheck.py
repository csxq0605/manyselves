"""Offline pre-integration check on each worker's actual two solids."""
from rig import D,u,spec
from build123d import Compound
import runpy,json
rows=[]
for pre in ['','fixture_']:
    for k,expected in [('first',[1,1,0]),('second',[0,1,1])]:
        src=D/(pre+k)/'files'/(k+'.py')
        x,y=runpy.run_path(str(src))[k]()
        common=x.intersect(y)
        volume=sum(s.volume for s in common.solids()) if common is not None else 0.
        selection=u._select_right_angle_gearbox_solids(Compound(children=[x,y]),spec.expected)
        got=list(map(len,[selection.input_solids,selection.compound_solids,selection.output_solids]))
        rows.append(dict(role=pre+k,valid=[bool(x.is_valid),bool(y.is_valid)],volume=volume,expected=expected,mounted=got,passed=volume<=1e-4 and got==expected))
        print(rows[-1],flush=True)
        (D/'stage-checks.json').write_text(json.dumps(rows,indent=2))

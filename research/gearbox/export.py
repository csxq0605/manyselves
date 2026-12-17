from pathlib import Path
import runpy,json,sys,time
from build123d import export_step,import_step
D=Path(__file__).resolve().parent
for k in sys.argv[1:]:
    p=D/k/'files'/'final.py'
    if not p.exists():continue
    f=D/(k+'.step')
    if f.exists():continue
    solid=runpy.run_path(str(p))['part']
    assert len(solid.solids())==4
    export_step(solid,f)
    q=import_step(f)
    print(k,f.stat().st_size,len(q.solids()),q.is_valid,flush=True)
    assert len(q.solids())==4 and q.is_valid

"""Local evaluation after authoring. Archive an exact submitted file and score before diagnostic replay."""
from pathlib import Path
import json,sys,subprocess,ast,time,hashlib
from launch import D,py
def digest(p):return hashlib.sha256(p.read_text('utf-8-sig').replace('\r\n','\n').strip().encode()).hexdigest()
def grade(k):
    f=D/k/'files'
    p=f/'final.py'
    src=p.read_text('utf-8-sig')
    tree=ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n,(ast.ImportFrom,ast.Import)):
            names=[n.module] if isinstance(n,ast.ImportFrom) else [x.name for x in n.names]
            assert all(t.split('.')[0] in ('build123d','math','numpy','itertools','functools','typing','__future__','numbers','collections') for t in names),names
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name):assert n.func.id not in ['open','exec','eval','__import__','compile','input']
    if not (f/'score.json').exists():
        subprocess.run([py,'-B',D/'rig.py','--grade'],cwd=f,check=True,timeout=450)
    score=json.loads((f/'score.json').read_text())
    matched=[v.stem for v in (f/'trials').glob('*.py') if digest(v)==digest(p) and v.with_suffix('.json').exists()]
    if matched:
        native=json.loads((f/'trials'/(matched[-1]+'.json')).read_text())
    elif not (f/'native.json').exists():
        result=subprocess.run([py,'-B','-c',"import sys;sys.path.insert(0,sys.argv[1]);import rig,json;print(json.dumps(rig.check(open('final.py',encoding='utf-8-sig').read())))",D],cwd=f,capture_output=True,text=True,timeout=450)
        native=json.loads(result.stdout.splitlines()[-1]) if not result.returncode else dict(error=result.stderr[-500:])
    else:native=json.loads((f/'native.json').read_text())
    (f/'native.json').write_text(json.dumps(native,indent=2))
    print(k,matched,score['metrics'].get('overall_score'),score['raw'].get('failure_reason') or score['metrics'].get('error_message'),native.get('motion',native.get('reason')),flush=True)
if __name__=='__main__':
    for k in sys.argv[1:]:grade(k)

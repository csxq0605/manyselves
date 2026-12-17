"""Preflight proposal. Report global references missing from the upstream namespace without executing submissions."""
from pathlib import Path
import symtable,sys,json,builtins
from rig import u,D
def missing(path):
    s=symtable.symtable(path.read_text('utf-8-sig'),str(path),'exec')
    names=set(u._build123d_namespace())|set(u._safe_builtins())
    names.update(x.get_name() for x in s.get_symbols() if x.is_assigned() or x.is_imported())
    def walk(t):
        for v in t.get_symbols():
            if v.is_global() and v.is_referenced() and v.get_name() not in names:yield v.get_name()
        for child in t.get_children():yield from walk(child)
    return sorted(set(walk(s)))
if __name__=='__main__':
    if len(sys.argv)>1:
        for f in sys.argv[1:]:print(f,missing(Path(f)))
    else:
        audit={p.relative_to(D).as_posix():missing(p) for p in D.glob('*/files/*.py') if p.stem in ['final','gear','first','second'] and not (p.stem in ('first','second') and 'solo' in str(p))}
        (D/'namespace-audit.json').write_text(json.dumps(audit,indent=2))
        print(audit)

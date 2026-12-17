"""Assemble independently authored files verbatim inside namespaces. No design edits."""
from pathlib import Path
from textwrap import indent
import sys,ast
D=Path(__file__).resolve().parent
prefix=sys.argv[1] if len(sys.argv)>1 else ''
f=D/(prefix+'raw')/'files'
f.mkdir(parents=True,exist_ok=True)
source='from build123d import Compound\n'
for k in ['first','second']:
    code=(D/(prefix+k)/'files'/(k+'.py')).read_text('utf-8-sig')
    imports=[i for i in ast.parse(code).body if isinstance(i,(ast.Import,ast.ImportFrom))]
    for stmt in imports:
        if isinstance(stmt,ast.ImportFrom) and (stmt.module=='__future__' or stmt.names[0].name=='*'):
            code=code.replace(ast.get_source_segment(code,stmt),'')
            if stmt.module!='__future__':source=ast.unparse(stmt)+'\n'+source
    source+='def group_'+k+'():\n'+indent(code,'    ')+'\n    return '+k+'()\n'
source+='part=Compound(children=[*group_first(), *group_second()])\n'
ast.parse(source)
(f/'final.py').write_text(source,'utf8')

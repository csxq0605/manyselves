"""Separate diagnostics only. Keep submitted scores and sources intact."""
from grade import *
class Port(ast.NodeTransformer):
    def visit_Call(self,node):
        self.generic_visit(node)
        if isinstance(node.func,ast.Name) and node.func.id=='reversed':
            assert len(node.args)==1 and not node.keywords
            return ast.Subscript(value=ast.Call(func=ast.Name(id='list',ctx=ast.Load()),args=node.args,keywords=[]),slice=ast.Slice(step=ast.Constant(-1)),ctx=ast.Load())
        return node
for role in sys.argv[1:]:
    f=D/role/'files'
    if not (f/'score.json').exists():continue
    err=json.loads((f/'score.json').read_text())['metrics'].get('error_message')
    if err!="name 'reversed' is not defined":continue
    folder=D/role/'portable'
    folder.mkdir(exist_ok=True)
    src=(f/'final.py').read_text('utf-8-sig')
    tree=Port().visit(ast.parse(src))
    (folder/'final.py').write_text(ast.unparse(ast.fix_missing_locations(tree))+'\n','utf8')
    if not (folder/'score.json').exists():
        subprocess.run([py,'-B',D/'rig.py','--grade'],cwd=folder,check=True,timeout=520)
    r=json.loads((folder/'score.json').read_text())
    print(role,r['metrics']['overall_score'],r['metrics'].get('error_message'),[x['output_rpm'] for x in r['sim']],flush=True)

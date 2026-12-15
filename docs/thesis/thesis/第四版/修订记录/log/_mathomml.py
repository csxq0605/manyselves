import sys,re
S=sys.argv[1]
sys.path.insert(0,S+'/build')
import build_thesis as b
from lxml import etree
t=''.join(open(S+f).read() for f in ['/ch/ch3.md','/ch/ch4.md','/ch/ch6.md','/ch/ch7.md','/appendix/appendix.md'])
eqs=[b.clean_tex(m.group(1))[0] for m in re.finditer(r'\$\$(.+?)\$\$',t,re.S)]
out=b.convert_math(eqs)
M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
for k,v in out.items():
    r=etree.fromstring(v)
    ds=list(r.iter(M+'d'))
    ns=len(re.findall(r'<m:sepChr m:val=""\s*/>',v))
    multi=sum(1 for d in ds if len(d.findall(M+'e'))>1)
    chars=[]
    for d in ds:
        p=d.find(M+'dPr')
        g=lambda n:(p.find(M+n).get(M+'val') if p is not None and p.find(M+n) is not None else None)
        chars.append((g('begChr'),g('sepChr'),g('endChr'),len(d.findall(M+'e'))))
    print(k[:30],'| d',len(ds),'emptysep',ns,'multiE',multi,chars)

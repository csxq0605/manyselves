import re,glob,sys
S=sys.argv[1]
fs=sorted(glob.glob(S+'/ch/ch*.md'))+[S+'/appendix/appendix.md']
T={};F=set();E=set();SEC=set()
for f in fs:
    for l in open(f):
        m=re.match(r'表 ([0-9A-F]+\.\d+) ',l)
        if m: T[m.group(1)]=f
        m=re.match(r'!\[图 (\d+\.\d+)',l)
        if m: F.add(m.group(1))
        for m in re.finditer(r'\\tag\{([^}]+)\}',l): E.add(m.group(1))
        m=re.match(r'#+ (?:附录 )?([0-9A-F]+(?:\.\d+)*) ',l)
        if m: SEC.add(m.group(1))
        m=re.match(r'# 第(.)章',l)
bad=[]
for f in fs:
    t=open(f).read()
    for m in re.finditer(r'表 ([0-9A-F]+\.\d+)',t):
        if m.group(1) not in T: bad.append((f[-10:],'表',m.group(1)))
    for m in re.finditer(r'图 (\d+\.\d+)',t):
        if m.group(1) not in F: bad.append((f[-10:],'图',m.group(1)))
    for m in re.finditer(r'式 ?[（(]([0-9A-F]+\.\d+)[)）]',t):
        if m.group(1) not in E: bad.append((f[-10:],'式',m.group(1)))
    for m in re.finditer(r'(?<![\d.])(\d\.\d+(?:\.\d+)?) ?节',t):
        if m.group(1) not in SEC: bad.append((f[-10:],'节',m.group(1)))
    for m in re.finditer(r'(\d\.\d+)、(\d\.\d+)(?:、\d\.\d+)* ?节',t):
        for g in re.findall(r'\d\.\d+',m.group(0)):
            if g not in SEC: bad.append((f[-10:],'节',g))
print('tables',sorted(T)); print('figs',sorted(F)); print('eqs',sorted(E))
print('BAD',bad)

import re,collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/"
files=[("ch3","ch/ch3.md")]
for k,p in files:
    t=open(D+p,encoding='utf-8').read()
    t=re.sub(r"\$\$.*?\$\$","",t,flags=re.S)
    inl=re.findall(r"\$([^$]+)\$",t)
    c=collections.Counter(inl)
    print(k,len(inl),'distinct',len(c))
    print('   '+'  '.join(sorted(c,key=lambda x:-c[x])))
    eqs=len(re.findall(r"\\tag\{",open(D+p,encoding='utf-8').read()))
    print('   display eqs',eqs)

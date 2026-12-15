import sys
p='/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/ch/ch7.md'
t=open(p,encoding='utf-8').read()
def rep(a,b):
    global t
    assert t.count(a)==1,(t.count(a),a[:40])
    t=t.replace(a,b)
exec(open(sys.argv[1],encoding='utf-8').read())
open(p,'w',encoding='utf-8').write(t)

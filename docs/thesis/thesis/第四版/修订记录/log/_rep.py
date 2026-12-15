import sys,json
p=sys.argv[1]; pairs=json.load(open(sys.argv[2],encoding="utf-8"))
t=open(p,encoding="utf-8").read()
for a,b in pairs:
    n=t.count(a)
    if n!=1: print("MISS",n,a[:40]); continue
    t=t.replace(a,b)
open(p,"w",encoding="utf-8").write(t)

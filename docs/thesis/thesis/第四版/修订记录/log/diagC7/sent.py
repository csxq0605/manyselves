import re
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,8)]
S=[]
for k,p in files:
    for i,l in enumerate(open(D+p,encoding="utf-8"),1):
        if k=="front" and i>=11: break
        if l.startswith(("|",">","#","!","表")): continue
        s0=re.sub(r"\s*\[@[^\]]*\]","",l)
        s0=re.sub(r"\$\$.*?\$\$","",s0); s0=re.sub(r"\$[^$]*\$","X",s0)
        for s in re.split(r"(?<=[。！？])",s0):
            s=s.strip()
            if len(re.findall(r"[一-鿿]",s))<8: continue
            S.append((k,i,len(s),s.count("；"),s.count("，")+s.count("；"),s))
print("== longest")
for r in sorted(S,key=lambda x:-x[2])[:12]: print(r[0],r[1],r[2],"字",r[3],"分号",r[5][:90])
print("== most semicolons")
for r in sorted(S,key=lambda x:(-x[3],-x[2]))[:12]: print(r[0],r[1],r[2],"字",r[3],"分号",r[5][:90])
n=len(S); print("n",n,">100",sum(1 for r in S if r[2]>100),">150",sum(1 for r in S if r[2]>150),">=2分号",sum(1 for r in S if r[3]>=2))

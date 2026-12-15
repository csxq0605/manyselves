import re, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/"
files=[("front","front/front.md"),("mid","mid/midterm.md")]
cnt=collections.Counter(); first={}
for k,p in files:
    for i,l in enumerate(open(D+p,encoding="utf-8"),1):
        if k=="front" and i>=11: break  # skip English abstract
        s=re.sub(r"\[@[^\]]*\]","",l)
        s=re.sub(r"\$\$.*?\$\$","",s); s=re.sub(r"\$[^$]*\$","",s)
        s=re.sub(r"!\[[^\]]*\]\([^)]*\)","",s)
        for m in re.finditer(r"[A-Za-z][A-Za-z0-9+\-]*(?: [A-Z][A-Za-z0-9+\-]*)*",s):
            w=m.group(0)
            cnt[w]+=1
            first.setdefault(w,(k,i,s[max(0,m.start()-12):m.end()+16].strip()))
for w,c in sorted(cnt.items(),key=lambda x:(-x[1],x[0])):
    print(c,w,"|",*first[w])

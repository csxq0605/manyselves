import re, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/log/_diag/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,8)]+[("app","appendix/appendix.md"),("mid","mid/midterm.md")]
cls=collections.Counter(); per=collections.defaultdict(collections.Counter); lens=[]; bare=0
for k,p in files:
    for i,l in enumerate(open(D+p,encoding="utf-8"),1):
        for m in re.finditer(r"【(待补|待定)([^】]*)】",l):
            typ=m.group(1); body=m.group(2); lens.append(len(body))
            if not body: bare+=1
            after=l[m.end():m.end()+1]; before=l[max(0,m.start()-1):m.start()]
            if l.startswith("|"): c="表格单元"
            elif l.strip()==m.group(0) or (m.start()<=2): c="独立段"
            elif after in ("","。") or after=="\n": c="句末/段末"
            elif after in "，；、）": c="句中(后接标点)"
            else: c="句中(后接文字)"
            cls[c]+=1; per[k][typ]+=1
            if k!="mid": print(f"{k}:{i}\t{typ}\t{c}\t{len(body)}\t{m.group(0)[:60]}")
print(cls, "bare",bare, "mean len",sum(lens)/len(lens), "max",max(lens))
for k in per: print(k, dict(per[k]))

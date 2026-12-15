import re, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/log/_diag/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,8)]+[("app","appendix/appendix.md"),("mid","mid/midterm.md")]
def lines(k,p):
    L=open(D+p,encoding="utf-8").read().split("\n")
    if k=="front": L=L[:10]
    out=[]
    for i,l in enumerate(L,1):
        s=re.sub(r"\[@[^\]]*\]","",l)
        s=re.sub(r"\$\$.*?\$\$","",s); s=re.sub(r"\$[^$]*\$","",s)
        out.append((i,s,l.startswith("> 绘图说明")))
    return out
pats=collections.OrderedDict()
for n in range(1,5): pats[f"P{n}"]=rf"(?<![A-Za-z@])P{n}(?![0-9])"
for n in range(1,5): pats[f"RQ{n}"]=rf"RQ{n}"
pats["RQ1–RQ4(范围写法)"]=r"RQ1–RQ[34]"
for n in range(0,14): pats[f"E{n}"]=rf"(?<![A-Za-z@])E{n}(?![0-9a-c])"
for s in "abc": pats[f"E9{s}"]=rf"E9{s}"
pats["H(基线)"]=r"(?<![A-Za-z@])H(?![A-Za-z0-9+_])"
pats["H+"]=r"H\+"
pats["G(基线)"]=r"(?<![A-Za-z@_])G(?![A-Za-z0-9_])"
for n in range(1,5): pats[f"贡献 {n}"]=rf"贡献 ?{n}"
for c in "一二三四": pats[f"需求{c}"]=rf"需求{c}"
for c in "一二三四五六": pats[f"原则{c}"]=rf"原则{c}"
pats["条件 A–D"]=r"条件 ?[A-D](?:–[A-D])?|(?<![A-Za-z])[A-D] (?:默认|关闭|全量|只)|D 让"
for n in range(1,5): pats[f"研究内容（{n}）"]=rf"研究内容[（(]{n}[）)]"
pats["维度一/二/三"]=r"维度[一二三]"
pats["①②③"]=r"[①②③]"
pats["三环"]=r"三环"
pats["场景一/场景二"]=r"场景[一二]"
pats["五类问题"]=r"五类问题"
res=collections.OrderedDict()
for name,pat in pats.items():
    row={}; figc=0
    for k,p in files:
        c=0
        for i,s,isfig in lines(k,p):
            n=len(re.findall(pat,s))
            if isfig: figc+=n if k!="mid" else 0
            else: c+=n
        row[k]=c
    row["fig"]=figc
    row["tot"]=sum(v for kk,v in row.items() if kk not in("mid","fig"))
    res[name]=row
cols=["tot","fig"]+[k for k,_ in files]
print("|代号|论文正文合计(不含绘图说明)|绘图说明内|"+"|".join(k for k,_ in files)+"|")
for name,row in res.items():
    if row["tot"]+row["fig"]+row["mid"]==0: continue
    print(f"|{name}|"+"|".join(str(row[c]) for c in cols)+"|")

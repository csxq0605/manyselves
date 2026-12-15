import re, sys, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,8)]+[("app","appendix/appendix.md"),("mid","mid/midterm.md")]
texts={k:open(D+p,encoding="utf-8").read().split("\n") for k,p in files}
def strip_cites(s): return re.sub(r"\[@[^\]]*\]","",s)
pats=collections.OrderedDict([
 ("P1-P4", r"(?<![A-Za-z@])P[1-4](?![0-9])"),
 ("RQ1-RQ4", r"RQ[1-4]"),
 ("E编号(E0-E13,E9a..)", r"(?<![A-Za-z@])E(?:1[0-3]|[0-9])[a-c]?(?![0-9])"),
 ("基线H", r"基线 ?H(?!\+)|(?<![A-Za-z@])H(?=[；;、，,。 ）)与和]|$)(?!\+)"),
 ("基线G", r"基线 ?G|(?<![A-Za-z@\d])G(?=[；;、，,。 ）)与和]|$)"),
 ("H+", r"H\+"),
 ("贡献N", r"贡献 ?[1-4]"),
 ("需求一至四", r"需求[一二三四]"),
 ("原则一至六", r"原则[一二三四五六]"),
 ("条件A-D", r"条件 ?[A-D](?![A-Za-z])|(?<![A-Za-z])[A-D] (?:默认|关闭|全量)|[BCD] 只|[A-D]–[A-D]|B 只|C 只|D 让"),
 ("研究内容（N）", r"研究内容[（(][1-4][）)]"),
 ("维度一二三", r"维度[一二三]"),
 ("三环/证据链", r"三环"),
 ("圈码①②③", r"[①②③]"),
 ("式(N.N)回指", r"式 ?[（(]\d\.\d[)）]"),
 ("附录X指向", r"附录 ?[A-F]"),
 ("X.Y节指向", r"\d\.\d(?:\.\d)? ?节|\d\.\d(?:\.\d)?[–-]\d\.\d 节"),
 ("第N章指向", r"第[一二三四五六七]章"),
 ("【待补", r"【待补"),
 ("【待定", r"【待定"),
])
rows=[]
for name,pat in pats.items():
    r=[name]
    tot=0
    for k,_ in files:
        c=sum(len(re.findall(pat,strip_cites(l))) for l in texts[k])
        r.append(c)
        if k!="mid": tot+=c
    r.insert(1,tot)
    rows.append(r)
hdr=["代号","论文合计"]+[k for k,_ in files]
print("|"+"|".join(hdr)+"|")
for r in rows: print("|"+"|".join(map(str,r))+"|")

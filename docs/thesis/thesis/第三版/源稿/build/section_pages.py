#!/usr/bin/env python3
"""估计指定小节在 PDF 中所占页数（按行位置折算为小数页）。用法：section_pages.py thesis.pdf 3.6 4.9 ..."""
import re,subprocess,sys
pdf=sys.argv[1]; secs=sys.argv[2:]
out=subprocess.run(["pdftotext","-layout","-enc","UTF-8",pdf,"-"],capture_output=True,text=True,check=True).stdout
pages=out.split("\f")
def pno(t):
    m=re.findall(r"第\s*(\d+)\s*页",t); return int(m[-1]) if m else None
start=next(i for i,t in enumerate(pages) if pno(t)==1)
# flatten lines with fractional position
pos=[]
for i in range(start,len(pages)):
    L=[l for l in pages[i].splitlines() if l.strip()]
    n=max(len(L),1)
    for k,l in enumerate(L): pos.append((i+k/n,l.strip()))
headre=re.compile(r"^(\d+\.\d+)\s+\S")
chre=re.compile(r"^第\s*[一二三四五六七八]\s*章")
heads=[]
for p,l in pos:
    s=re.sub(r"\s+"," ",l)
    m=headre.match(s)
    if m and not re.search(r"\.{3,}|…",s) and len(s)<40 and not re.match(r"^\d+\.\d+\s*(节|、|至|–)",s): heads.append((p,m.group(1),s))
    elif chre.match(s) and len(s)<30: heads.append((p,"CH",s))
    elif re.sub(r"\s","",s)=="参考文献": heads.append((p,"REF",s)); break
tot=0
for sec in secs:
    idx=[k for k,h in enumerate(heads) if h[1]==sec]
    if not idx: print(sec,"not found"); continue
    k=idx[0]; a=heads[k][0]; b=heads[k+1][0]
    print(f"{sec}\t{b-a:.2f}\t{heads[k][2]}"); tot+=b-a
print(f"合计\t{tot:.2f}")

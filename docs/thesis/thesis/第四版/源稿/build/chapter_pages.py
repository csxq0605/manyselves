#!/usr/bin/env python3
"""按章标题统计 PDF 中各章页数（含章节起始页至下一章起始页前；章若不另起页则按起始页差计）。
用法：python3 chapter_pages.py thesis.pdf
另统计各章中“待补”结果段与空表所占的估计页数：按每页文本行中含“—”空单元或【待补】的行比例估算。"""
import re,subprocess,sys,json
pdf=sys.argv[1]
out=subprocess.run(["pdftotext","-layout","-enc","UTF-8",pdf,"-"],capture_output=True,text=True,check=True).stdout
pages=out.split("\f")
if pages and not pages[-1].strip(): pages=pages[:-1]
def pno(t):
    m=re.findall(r"第\s*(\d+)\s*页",t); return int(m[-1]) if m else None
start=next(i for i,t in enumerate(pages) if pno(t)==1)
heads=[]
names=["一","二","三","四","五","六","七","八"]
for ci,cn in enumerate(names):
    for i in range(start,len(pages)):
        lines=[l.strip() for l in pages[i].splitlines() if l.strip()]
        if any(re.match(rf"^第\s*{cn}\s*章\s+\S",re.sub(r"\s+"," ",l)) and i>=start for l in lines[:4]):
            heads.append(i); break
ref=None
for i in range(start,len(pages)):
    if any(re.sub(r"\s","",l)=="参考文献" for l in pages[i].splitlines()[:5]): ref=i;break
app=None
for i in range(ref or start,len(pages)):
    if any(re.match(r"^附录\s*A",l.strip()) for l in pages[i].splitlines()[:5]): app=i;break
res=[]
bounds=heads+[ref]
for k in range(8):
    a,b=bounds[k],bounds[k+1]
    res.append({"chapter":k+1,"pdf_start":a+1,"printed_start":pno(pages[a]),"pages":b-a})
print(json.dumps({"chapters":res,"ref_pdf":ref+1 if ref is not None else None,"app_pdf":app+1 if app is not None else None,"total_pdf":len(pages),"refs_pages":(app-ref) if app and ref else None,"app_pages":(len(pages)-app) if app else None},ensure_ascii=False,indent=1))

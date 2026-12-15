import subprocess, sys, re
def pages(pdf):
    n = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout).group(1))
    return n, [subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), "-layout", pdf, "-"], capture_output=True, text=True).stdout for i in range(1, n+1)]
def locate(pdf, heads):
    n, txt = pages(pdf)
    loc = {}
    for h in heads:
        hits = [i+1 for i, t in enumerate(txt) if any(l.strip().replace(" ", "") == h.replace(" ", "") for l in t.splitlines())]
        loc[h] = hits[-1] if hits else None
    return n, loc
pdf, kind = sys.argv[1], sys.argv[2]
if kind == "thesis":
    heads = ["摘要", "Abstract"] + [l.lstrip("# ").strip() for l in open("out/毕业论文初稿.md", encoding="utf-8") if re.match(r"^# 第\d章", l)] + ["参考文献"]
else:
    heads = [l.lstrip("# ").strip() for l in open("out/中期报告.md", encoding="utf-8") if re.match(r"^## ", l)]
n, loc = locate(pdf, heads)
print(pdf, "total", n)
ks = list(loc)
for i, k in enumerate(ks):
    nxt = loc[ks[i+1]] if i+1 < len(ks) else n+1
    print(f"  {k}: p{loc[k]}  span~{(nxt - loc[k]) if loc[k] and nxt else '?'}")

import re,collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis3/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,9)]+[("app","appendix/appendix.md")]
heads={};tabs={};figs={};eqs={};apps=set()
order=collections.defaultdict(list)
for k,p in files:
    for i,l in enumerate(open(D+p,encoding="utf-8"),1):
        m=re.match(r"#+ (\d+(?:\.\d+)+) (.*)",l)
        if m: heads[m.group(1)]=(k,i,m.group(2).strip())
        m=re.match(r"# 附录 ([A-F])",l)
        if m: apps.add(m.group(1))
        m=re.match(r"## ([A-F]\.\d+) (.*)",l)
        if m: heads[m.group(1)]=(k,i,m.group(2))
        m=re.match(r"表 ([0-9A-F]+\.\d+) ",l)
        if m: tabs[m.group(1)]=(k,i,l.strip()); order["tab-"+k].append(m.group(1))
        m=re.match(r"!\[图 (\d+\.\d+) ",l)
        if m: figs[m.group(1)]=(k,i); order["fig-"+k].append(m.group(1))
        for m in re.finditer(r"\\tag\{([0-9.]+)\}",l):
            eqs[m.group(1)]=(k,i); order["eq-"+k].append(m.group(1))
print("order:",dict(order))
for k,p in files:
    for i,l in enumerate(open(D+p,encoding="utf-8"),1):
        if re.match(r"#+ ",l): continue
        for m in re.finditer(r"(\d\.\d+(?:\.\d+)?)(?:[、–-](\d\.\d+(?:\.\d+)?))*\s*节",l):
            for ref in re.findall(r"\d\.\d+(?:\.\d+)?",m.group(0)):
                if ref not in heads: print("BAD sec",k,i,ref)
        for m in re.finditer(r"(?<![式图])表 ?([0-9A-F]+\.\d+)",l):
            if m.group(1) not in tabs: print("BAD tab",k,i,m.group(1))
        for m in re.finditer(r"图 ?(\d+\.\d+)",l):
            if m.group(1) not in figs: print("BAD fig",k,i,m.group(1))
        for m in re.finditer(r"式 ?\((\d+\.\d+)\)",l):
            if m.group(1) not in eqs: print("BAD eq",k,i,m.group(1))
        for m in re.finditer(r"附录 ?([A-F])",l):
            if m.group(1) not in apps: print("BAD app",k,i,m.group(1))

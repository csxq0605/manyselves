import re,sys
S="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/"
srcs=[("A 北大2024",S+"style/txt/A.body.txt"),("F 清华2021",S+"style/txt/F.body.txt"),("H 天大2023",S+"style/txt/H.body.txt"),("I 华工2020",S+"style/txt/I.body.txt")]
draft="".join(open(S+f"ch/ch{i}.md",encoding="utf-8").read() for i in range(1,8))
draft="\n".join(l for l in draft.split("\n") if not l.startswith("> 绘图说明"))
draft=re.sub(r"\[@[^\]]*\]","",draft); draft=re.sub(r"\$\$.*?\$\$","",draft,flags=re.S); draft=re.sub(r"\$[^$]*\$","X",draft)
HZ=re.compile(r"[一-鿿]")
def m(name,t):
    t2=re.sub(r"\s+","",t)
    hz=len(HZ.findall(t2))
    par=len(re.findall(r"[（(][^（）()]*[一-鿿][^（）()]*[）)]",t2))
    sents=[s for s in re.split(r"[。！？]",t2) if len(HZ.findall(s))>=8]
    semi=t2.count("；")
    secref=len(re.findall(r"\d\.\d(?:\.\d)?(?:[–-]\d\.\d)?节",t2))
    appref=len(re.findall(r"附录[A-F]?",t2))
    dj=t2.count("代价")
    colon=t2.count("：")
    print(f"|{name}|{hz}|{par/hz*1e4:.1f}|{semi/len(sents):.2f}|{colon/hz*1e4:.1f}|{secref/hz*1e4:.1f}|{appref/hz*1e4:.1f}|{dj/hz*1e4:.1f}|")
print("|文本|汉字|含汉字的括号/万字|分号/句|冒号/万字|“x.y节”指向/万字|“附录”指向/万字|“代价”/万字|")
print("|---|---|---|---|---|---|---|---|")
for n,p in srcs: m(n,open(p,encoding="utf-8",errors="ignore").read())
m("现稿 ch1–ch7",draft)

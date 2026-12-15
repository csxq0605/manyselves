import re, statistics, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/log/_diag/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,8)]+[("app","appendix/appendix.md"),("mid","mid/midterm.md")]
HZ=re.compile(r"[一-鿿]")
def clean(s):
    s=re.sub(r"\[@[^\]]*\]","",s)
    s=re.sub(r"\$\$.*?\$\$","",s); s=re.sub(r"\$[^$]*\$","X",s)
    return s
out=[]
defens=["不主张","并非本文","不是本文","不作为","不称其","只主张","不预设","如实","照实","不作显著性","只作描述","只作参照","只作辅助","不能证明","不能从语义","无法完全排除","不能全部归","效度威胁","偏差","降级","只能减轻","并非零代码","不是零代码","有先例","并非","不保证","不在设计保证","未述及"]
agg=collections.Counter()
for k,p in files:
    L=open(D+p,encoding="utf-8").read().split("\n")
    if k=="front": L=L[:10]
    body=[];table=[];fig=[];head=[]
    for l in L:
        if l.startswith("> 绘图说明"): fig.append(l)
        elif l.startswith("|"): table.append(l)
        elif l.startswith("#"): head.append(l)
        elif l.strip(): body.append(l)
    bt="\n".join(clean(x) for x in body)
    hz_all=len(HZ.findall("\n".join(L)))
    hz_body=len(HZ.findall(bt)); hz_tab=len(HZ.findall("\n".join(table))); hz_fig=len(HZ.findall("\n".join(fig)))
    paras=[x for x in body if not re.match(r"^(表|!\[|\$\$)",x)]
    boldstart=sum(1 for x in paras if x.startswith("**"))
    inlinebold=len(re.findall(r"\*\*[^*]+\*\*",bt))
    sents=[s for s in re.split(r"[。！？]",re.sub(r"\s+","",bt)) if len(HZ.findall(s))>=8]
    sl=[len(s) for s in sents]
    semi=bt.count("；"); paren=bt.count("（")
    long100=sum(1 for x in sl if x>100)
    enum=len(re.findall(r"(第[一二三四五六]，|其[一二三]，|一是|二是|三是|四是)",bt))
    xref=len(re.findall(r"[（(][^（）()]{0,20}?(?:\d\.\d(?:\.\d)?(?:[–-]\d\.\d)? ?节|附录 ?[A-F]|第[一二三四五六七]章)[^（）()]{0,10}?[）)]",bt))
    jian=len(re.findall(r"见 ?(?:\d\.\d|附录|第[一二三四五六七]章|表|图)",bt))
    daijia=bt.count("代价")
    yuqi=bt.count("预期")
    muqian=bt.count("目前")+bt.count("尚未")+bt.count("现有能力")
    nums=len(re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.]* ?节)",bt))
    d=collections.Counter({w:bt.count(w) for w in defens})
    agg+=d
    out.append((k,hz_all,hz_body,hz_tab,hz_fig,len(paras),boldstart,inlinebold,len(sl),round(statistics.mean(sl)) if sl else 0,long100,semi,round(semi/max(1,len(sl)),2),paren,round(paren/max(1,hz_body)*1000,1),enum,xref,jian,daijia,yuqi,muqian,len(table), sum(d.values())))
hdr="文件 汉字全部 正文段汉字 表格汉字 绘图说明汉字 段落数 粗体段首 行内粗体 句数 平均句长 >100字句 分号 分号/句 全角括号 括号/千字 第一第二式罗列 括号内节号指向 见X指向 代价 预期 目前/尚未 阿拉伯数字 表格行 防御性词".split()
print("|"+"|".join(hdr)+"|")
for r in out: print("|"+"|".join(map(str,r))+"|")
print(agg.most_common())

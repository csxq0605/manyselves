import re,collections,sys
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis3/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,9)]+[("app","appendix/appendix.md"),("mid","mid/midterm.md")]
HZ=re.compile(r"[一-鿿]")
scene=["报告","配电","照片","资料","成文","撰写","撰稿","正文","章节","小节","综述","总编","长文","审查","视角","返修","缺口","槽位","判断记录","依据编号","修订报告"]
bad=["第二个工程场景","第二个场景","电价","计算型","残留","修复","尚未实现","改完后","缓存命中","命中","无缝","零改动","突破","质的飞跃","首次","填补","中心化","一期","跨期","按期","未收敛","周期触发","通用运行绑定","下称","待定"]
def txt(p):
    L=open(D+p,encoding="utf-8").read().split("\n")
    return L
for k,p in files:
    L=txt(p)
    if k=="front": L=L[:6]
    body=[l for l in L if not l.startswith("> 绘图说明")]
    t="\n".join(body); t=re.sub(r"\[@[^\]]*\]","",t)
    hz=len(HZ.findall(t))
    sc=collections.Counter({w:t.count(w) for w in scene if t.count(w)})
    tot=sum(sc.values())
    print(f"{k}: 汉字{hz} 场景词{tot} 每千字{1000*tot/max(hz,1):.2f} {dict(sc)}")
    for w in bad:
        for i,l in enumerate(L,1):
            if w in l:
                print(f"   [{w}] {k}:{i}: ...{l[max(0,l.find(w)-30):l.find(w)+30]}...")

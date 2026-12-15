import sys
p=sys.argv[1]
t=open(p,encoding='utf-8').read()
R=[
("开发框架基线另在原生模型上跑一次冒烟用例，只判断失败是否来自端点不适配，不进入主结果表（附录 F）。",
 "开发框架基线另在原生模型上跑一次冒烟用例，只用于判断失败是否来自端点不适配（附录 F）。"),
("所用原语多少、是否采用能力包都不作为效果指标。","原语多少、是否采用能力包不作为效果指标。"),
("表 7.5 反映组成，不是迁移代价。","表 7.5 反映组成而非迁移代价。"),
]
for a,b in R:
    n=t.count(a); assert n==1,(n,a[:30]); t=t.replace(a,b)
open(p,'w',encoding='utf-8').write(t)
print("ok",len(R))

import sys
p=sys.argv[1]
t=open(p,encoding='utf-8').read()
R=[
("最后，与 7.1.1 节预期相反的不利结果写为适用边界。","最后，对默认配置不利的结果都写为适用边界。"),
("修改后不一致可能更多；（5）并行度为 1","修改后不一致可能更多。（5）并行度为 1"),
]
for a,b in R:
    n=t.count(a); assert n==1,(n,a[:30]); t=t.replace(a,b)
open(p,'w',encoding='utf-8').write(t)
print("ok",len(R))

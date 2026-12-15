import re,sys
t=open(sys.argv[1],encoding="utf-8").read()
cc=lambda s: len(re.findall(r'[一-鿿]',s))
secs=re.split(r'(?m)^(?=#{1,3} )',t)
tot=0;fig=0
for s in secs:
    h=s.splitlines()[0] if s else ''
    f=sum(cc(l) for l in s.splitlines() if l.startswith('> 绘图说明'))
    tb=sum(cc(l) for l in s.splitlines() if l.startswith('|'))
    print(f"{cc(s):5d} fig{f:4d} tab{tb:4d}  {h[:40]}")
    tot+=cc(s);fig+=f
print("total",tot,"fig",fig,"nofig",tot-fig)

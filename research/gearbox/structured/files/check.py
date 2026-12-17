from final import *
from build123d import Axis
for fn,o,u,v,n,k in [(stage_one,(12,0,18),(0,0,1),(1,0,0),16,23),(stage_two,(40,0,18),(1,0,0),(0,1,0),12,17)]:
    a,b=fn()
    for g in (a,b): print(g.is_valid,g.volume,g.bounding_box(),flush=True)
    for i in range(5):
        p=a.rotate(Axis(o,u),i*45/n)
        q=b.rotate(Axis(o,v),i*45/k*(1 if n==16 else -1))
        print(i,p.distance_to(q),flush=True)
        if i==0: print('intersection', (p & q),flush=True)

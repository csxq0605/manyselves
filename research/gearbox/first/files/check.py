from first import first
from build123d import Axis
def shared(p,q):
    overlap = p & q
    if overlap is None:
        return 0
    return sum(s.volume for s in overlap.solids())
a,b=first()
for s in a,b:
    print(type(s),s.is_valid,len(s.solids()),s.volume,s.bounding_box(),s.center(),flush=True)
for f in [0,.25,.5,.75]:
    p=a.rotate(Axis((12,0,18),(0,0,1)),360*f/14)
    q=b.rotate(Axis((12,0,18),(1,0,0)),360*f/20)
    print(f,p.distance_to(q), shared(p,q),flush=True)


print("Input advanced 1.3 deg with fixed mate",shared(a.rotate(Axis((12,0,18),(0,0,1)),1.3),b))

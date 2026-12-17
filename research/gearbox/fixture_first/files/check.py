from first import first, APEX
from build123d import Axis, Solid
a,b=first()
for g in (a,b):
    print(type(g),g.is_valid,g.volume,g.bounding_box(),g.center(),len(g.faces()),flush=True)
def check(a,b):
    common = a & b
    print("distance",a.distance_to(b),"overlap",0 if common is None else common.volume,flush=True)
    assert common is None
check(a,b)

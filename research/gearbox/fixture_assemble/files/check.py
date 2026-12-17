from final import part
from itertools import combinations
print(part.is_valid,part.bounding_box())
for s in part.solids():
    print(s.center(),s.bounding_box(),s.volume)
for a,b in combinations(part.solids(),2):
    if a.bounding_box().max.X < b.bounding_box().min.X: continue
    c=a.intersect(b)
    print(a.distance_to(b),c and c.volume)

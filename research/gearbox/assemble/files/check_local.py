from final import part
from itertools import combinations
s=part.solids()
for g in s: print(g.is_valid,g.volume,g.center(),g.bounding_box())
for a,b in combinations(s,2): print(a.distance_to(b))

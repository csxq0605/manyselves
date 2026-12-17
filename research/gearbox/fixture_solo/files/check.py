from final import part
from itertools import combinations
gears=part.solids()
for g in gears:
    print(g.is_valid,g.volume,g.bounding_box(),g.center(),flush=True)
for a,b in combinations(gears,2):
    print(a.distance_to(b),flush=True)

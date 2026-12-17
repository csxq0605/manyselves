from final import part
from itertools import combinations
wheels = part.solids()
print(len(wheels),part.is_valid,part.bounding_box())
for wheel in wheels:
    print(wheel.center(),wheel.bounding_box(),wheel.volume)
for a,b in combinations(wheels,2):
    print(a.distance_to(b))

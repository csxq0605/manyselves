from final import *
for g in gears:
 print(g.label,g.volume,g.is_valid,g.bounding_box(),g.center(),flush=True)
for a,b in [(0,1),(2,3)]:
 print(gears[a].distance_to(gears[b]), gears[a]&gears[b],flush=True)

from second import *
a,b=second()
for s in a,b:
    print(s.label,s.volume,s.is_valid,s.bounding_box(),s.center(),len(s.faces()),flush=True)
print("distance",a.distance_to(b),flush=True)
print("intersection",a.intersect(b),flush=True)

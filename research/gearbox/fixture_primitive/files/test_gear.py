from gear import bevel
for n,m,mod in [(12,17,.805),(14,20,.978)]:
    a=bevel(n,m,mod)
    b=bevel(m,n,mod,axis=(1,0,0),toward=(0,0,1),phase=180/m)
    for gear in [a,b]:
        print(gear.is_valid,gear.volume,gear.bounding_box(),gear.center(),flush=True)
        assert gear.is_valid and gear.volume>0
    print("common",a.intersect(b),flush=True)

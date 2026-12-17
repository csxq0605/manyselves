"""Static geometry checks for independent bevel pairs. Run with python -B check.py."""
from gear import bevel
from build123d import Axis

def check(n, m, mod):
    a = bevel(n, m, mod)
    b = bevel(m, n, mod, axis=(1,0,0), toward=(0,0,1), phase=.5)
    for g in (a, b):
        assert g.is_valid and len(g.solids()) == 1 and g.volume > 0
        print(g.volume, g.bounding_box(), g.center())
    gap = a.distance_to(b)
    assert gap > 0
    print('initial gap', gap)
    for p in [0,.125,.25,.375,.5]:
        u = a.rotate(Axis.Z, 360*p/n)
        v = b.rotate(Axis.X, -360*p/m)
        assert (u & v) is None
        # A driver advanced beyond backlash must encounter the stationary mate.
        interference = u.rotate(Axis.Z, 360*.03/n) & v
        volume = sum(s.volume for s in interference.solids())
        assert volume > 0
        print(p, 'overtravel volume', volume)

if __name__ == '__main__':
    check(14, 20, .976)
    check(12, 17, .8)
    g = bevel(12, 17, .8, apex=(40,0,18), axis=(-1,0,0), toward=(0,-1,0), bore=2)
    assert g.is_valid and len(g.solids()) == 1
    print('bored pinion', g.volume, g.center())

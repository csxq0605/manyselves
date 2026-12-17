"""Straight bevel gears. Dimensions in mm, angles in radians."""
from build123d import Compound, Solid, Shell, Wire, Face, Plane, Vector
from math import sin, cos, atan, acos, tan, pi, hypot


def bevel(apex, axis, radial, n, mate, module, inner, gap_first):
    # Local zero azimuth points down the mating shaft from the cone apex.
    origin = Vector(*apex)
    w, u = Vector(*axis), Vector(*radial)
    v = w.cross(u)
    pitch = n * module / 2
    height = mate * module / 2
    distance = hypot(pitch, height)
    c, s = height / distance, pitch / distance
    # Develop the back cone and use the involute of the virtual spur gear.
    pressure = pi / 8
    virtual = pitch / c
    base = virtual * cos(pressure)
    half = pi / (2*n) - 0.027*module/pitch
    def width(h):
        a = acos(min(1., base / (virtual + h)))
        return half + (tan(pressure)-pressure - tan(a)+a)/c

    root = -1.22*module
    levels = [root, max(base-virtual, -0.78*module),
              -0.36*module, 0., 0.32*module, 0.64*module, 0.94*module]
    def point(angle, h):
        return (u*cos(angle)+v*sin(angle))*(pitch+c*h) + w*(height-s*h)

    faces = []
    def panel(*pts):
        faces.append(Face(Wire.make_polygon(pts)))
    def wall(a,b):
        panel(origin+a*inner, origin+b*inner, origin+b, origin+a)

    roots = []
    for k in range(n):
        angle = (k + 0.5*gap_first)*2*pi/n
        tooth = [(point(angle-width(h),h),point(angle+width(h),h))
                 for h in levels]
        roots.extend(tooth[0])
        # Each flank generator passes through the common pitch apex.
        for (a,b),(d,e) in zip(tooth,tooth[1:]):
            wall(a,d)
            wall(e,b)
            for scale in (inner,1.):
                panel(*(origin+p*scale for p in (a,b,e,d)))
        wall(*tooth[-1])
    for i in range(1,len(roots),2):
        wall(roots[i],roots[(i+1)%len(roots)])
    # Flat root lands bound the annular web.
    bore = []
    for scale in (inner,1.):
        rim = Wire.make_polygon([origin+p*scale for p in roots])
        circle = Wire.make_circle(2.23,Plane(origin=origin+w*((height-s*root)*scale),
                                           x_dir=u,z_dir=w))
        bore.append(circle)
        faces.append(Face(rim,[circle]))
    faces.extend(Solid.make_loft(bore,ruled=True).faces().filter_by(
        lambda f: not f.is_planar))
    return Solid(Shell(faces))


X, Y, Z, NX = (1,0,0), (0,1,0), (0,0,1), (-1,0,0)
first, second = (12,0,18), (40,0,18)
part = Compound(children=[
    bevel(first,Z,X,14,20,0.95,0.58,False),
    bevel(first,X,Z,20,14,0.95,0.58,True),
    bevel(second,NX,Y,12,17,0.83,0.66,False),
    bevel(second,Y,NX,17,12,0.83,0.66,True),
])

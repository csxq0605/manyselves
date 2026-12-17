"""Straight bevel pair. Distances in mm, angles in radians."""
from math import acos, asin, atan2, cos, hypot, pi, sin, tan
from build123d import Face, Plane, Shell, Solid, Wire

MODULE = 0.87
PRESSURE = pi / 8
TOE = 0.64
BORE = 2.25
APEX = (12, 0, 18)


def _bevel(n, mate, input_side):
    # Local +Z points from the common apex towards the back of each wheel.
    pitch = MODULE * n / 2
    axial = MODULE * mate / 2
    distance = hypot(pitch, axial)
    delta = atan2(pitch, axial)
    base = asin(sin(delta) * cos(PRESSURE))

    def involute(angle):
        # Unwind a great-circle arc tangent to the base cone.
        t = acos(min(1.0, cos(angle) / cos(base)))
        return t / sin(base) - atan2(tan(t), sin(base))

    def section(height):
        angle = delta + atan2(height, distance)
        half = pi / (2*n) - 0.045 / pitch + involute(delta) - involute(angle)
        return pitch + height*cos(delta), axial - height*sin(delta), half

    # Straight extension below the base cone, sampled spherical involute above.
    root = -1.28 * MODULE
    start = max(root, distance * tan(base - delta))
    top = 0.96 * MODULE
    heights = [root] + [start + (top-start)*j/6 for j in range(7)]
    if start == root:
        heights.pop(0)
    profile = [section(h) for h in heights]
    step = 2*pi/n
    phase = 0 if input_side else step/2
    faces = []

    def panel(*points):
        faces.append(Face(Wire.make_polygon(points)))

    def end(scale):
        rim, foot = [], []
        for i in range(n):
            center = phase + i*step
            levels = []
            for r, z, width in profile:
                levels.append(tuple((scale*r*cos(a), scale*r*sin(a), scale*z)
                                    for a in (center-width, center+width)))
            # Each symmetric trapezoid is planar, even on the sloping back.
            for (a,b), (c,d) in zip(levels, levels[1:]):
                panel(a,c,d,b)
            foot.extend(levels[0])
            rim.extend(level[0] for level in levels)
            rim.extend(level[1] for level in reversed(levels))
            # Subdivide the root land to keep its radius close to nominal.
            r,z,_ = profile[0]
            a = center + step/2
            mid = (scale*r*cos(a), scale*r*sin(a), scale*z)
            rim.append(mid)
            foot.append(mid)
        panel(*foot)
        return rim

    heel, toe = end(1), end(TOE)
    for i in range(len(heel)):
        panel(heel[i-1], heel[i], toe[i], toe[i-1])
    blank = Solid(Shell(faces))
    if not input_side:
        # Extend the mounting land inward, clear of the input tooth tips.
        hub = Solid.make_cylinder(5.55, 3.25, Plane(origin=(0, 0, 2.25)))
        blank = blank.fuse(hub)
    wheel = blank.cut(Solid.make_cylinder(BORE, 15)).solids()[0]
    # Local X points at the mate's positive axis. Tooth faces space at rest.
    frame = (Plane(origin=APEX) if input_side else
             Plane(origin=APEX, x_dir=(0,0,1), z_dir=(1,0,0)))
    return frame.from_local_coords(wheel)


def first() -> tuple[Solid, Solid]:
    """Return (Z input, X compound stage 1), already placed and phased."""
    return _bevel(16,23,True), _bevel(23,16,False)

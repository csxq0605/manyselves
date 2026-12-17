"""First bevel pair. All dimensions in millimetres, all angles in radians."""
from math import asin, atan, atan2, acos, cos, sin, pi, hypot, radians
from build123d import Face, Wire, Shell, Solid, Plane, Vector

MODULE = 0.98
TOE = 0.52
PRESSURE = radians(22)
BORE = 1.25


def _bevel(n, mate, axis, radial, phase):
    apex = Vector(12, 0, 18)
    tangent = axis.cross(radial)
    pitch = atan(n / mate)
    distance = MODULE * hypot(n, mate) / 2
    base = asin(sin(pitch)*cos(PRESSURE))
    root = pitch - atan(1.23 * MODULE / distance)
    tip = pitch + atan(0.94 * MODULE / distance)
    step = 2*pi/n

    # Roll a great circle off the base cone. Below the base, continue
    # the flank radially. Remove 0.05 mm per flank at the pitch circle.
    def involute(theta):
        u = acos(min(1., cos(theta)/cos(base)))
        return u/sin(base) - atan2(sin(u), sin(base)*cos(u))

    width = pi/(2*n) - 0.05/(MODULE*n/2) + involute(pitch)
    start = max(base, root)
    levels = [root]
    if start > root + 1e-6:
        levels.append(start)
    levels += [(start+pitch)/2, pitch, (pitch+tip)/2, tip]
    flank = [(t, width-involute(t)) for t in levels]

    faces = []
    def panel(points):
        faces.append(Face(Wire.make_polygon(points)))

    def point(theta, a):
        return distance * (axis*cos(theta) +
                           (radial*cos(a) + tangent*sin(a))*sin(theta))

    # The toe is a scaled copy about the pitch apex. Every longitudinal
    # panel lies on a plane through that apex. Cap each tooth in strips.
    rim = []
    for k in range(n):
        center = (k + phase)*step
        left = [point(t, center-w) for t,w in flank]
        right = [point(t, center+w) for t,w in flank]
        rim.extend(left + right[::-1] + [point(root, center+step/2)])
        for i in range(1, len(left)):
            strip = [left[i-1], right[i-1], right[i], left[i]]
            panel(strip)
            panel([p*TOE for p in reversed(strip)])

    for a,b in zip(rim, rim[1:]+rim[:1]):
        panel([a,b,b*TOE,a*TOE])
    stride = 2*len(flank)+1
    disk = [p for i,p in enumerate(rim) if i%stride in (0,stride-2,stride-1)]
    panel(disk)
    panel([p*TOE for p in reversed(disk)])
    body = Solid(Shell(faces))
    bore = Solid.make_cylinder(BORE, distance+1, Plane(origin=(0,0,0), z_dir=axis))
    return body.cut(bore).solids()[0].translate(apex)


def first() -> tuple[Solid, Solid]:
    """Return input and first compound gear, in world coordinates."""
    x, down = Vector(1,0,0), Vector(0,0,-1)
    return (_bevel(14, 20, down, x, 0.0),
            _bevel(20, 14, x, down, 0.5))

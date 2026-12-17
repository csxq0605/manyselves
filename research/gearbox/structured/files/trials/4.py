from build123d import Compound, Face, Wire, Solid, Shell, Vector, Plane
from math import sin, cos, atan2, acos, hypot, pi, radians


def bevel(apex, axis, toward, teeth, mate, module, gap=False):
    # Local axial and radial directions point from the apex toward the mesh.
    origin = Vector(*apex)
    z = Vector(*axis)
    x = Vector(*toward)
    y = z.cross(x)
    pitch = atan2(teeth, mate)
    distance = module * hypot(teeth, mate) / 2
    base = acos(0) - acos(sin(pitch) * cos(radians(22.5)))

    def involute(theta):
        if theta <= base:
            return 0.
        arc = acos(cos(theta) / cos(base))
        return arc / sin(base) - atan2(sin(arc), sin(base) * cos(arc))

    # Back cone coordinates, measured normal to the pitch generator.
    half = (pi/2 - 0.095) / teeth + involute(pitch)
    profile = []
    for h in (-1.22, -0.65, -0.33, 0., 0.34, 0.65, 0.93):
        r = module * teeth / 2 + h * module * cos(pitch)
        a = module * mate / 2 - h * module * sin(pitch)
        profile.append((r, a, half - involute(atan2(r, a))))

    faces = []
    def panel(points):
        faces.append(Face(Wire.make_polygon(points)))

    # The two ends are similar back cones. Each flank facet follows
    # generators passing through the common shaft intersection.
    inner = 0.78 if teeth == 17 else 0.64
    perimeter = []
    roots = []
    for i in range(teeth):
        center = (i + 0.5 * gap) * 2*pi / teeth
        def point(r, a, angle):
            return z*a + x*(r*cos(angle)) + y*(r*sin(angle))
        left = [point(r,a,center-w) for r,a,w in profile]
        right = [point(r,a,center+w) for r,a,w in profile]
        perimeter.extend(left + right[::-1])
        roots.extend([left[0], right[0]])
        for j in range(1,len(profile)):
            strip = [left[j-1],left[j],right[j],right[j-1]]
            panel(strip)
            panel([p*inner for p in strip[::-1]])
    panel(roots)
    panel([p*inner for p in roots[::-1]])
    for p,q in zip(perimeter, perimeter[1:]+perimeter[:1]):
        panel([p*inner,q*inner,q,p])
    blank = Solid(Shell(faces))
    bore = Solid.make_cylinder(2.25, distance*2, Plane((0,0,0), z_dir=z))
    return (blank - bore).solids()[0].translate(origin)


def stage_one():
    apex = (12,0,18)
    down, east = (0,0,-1), (1,0,0)
    return (bevel(apex,down,east,16,23,0.845),
            bevel(apex,east,down,23,16,0.845,True))


def stage_two():
    apex = (40,0,18)
    west, south = (-1,0,0), (0,-1,0)
    return (bevel(apex,west,south,12,17,0.805),
            bevel(apex,south,west,17,12,0.805,True))


part = Compound(children=[*stage_one(), *stage_two()])

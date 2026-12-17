"""Second right-angle bevel pair. Dimensions in mm, shaft angles right-handed."""
from math import asin, atan2, acos, sin, cos, pi, hypot, radians
from build123d import Vector, Plane, Face, Wire, Shell, Solid

MODULE = 0.64
PINION, WHEEL = 16, 22
CONE_DISTANCE = MODULE * hypot(PINION, WHEEL) / 2
FACE_WIDTH = 3.6
APEX = Vector(40, 0, 18)
BORE_RADIUS = 1.5


def _gear(n, other, axis, radial, phase):
    # Local axis points from the apex towards the large end.
    tangent = axis.cross(radial)
    pitch = atan2(n, other)
    base = asin(sin(pitch) * cos(radians(22.5)))
    root = pitch - atan2(1.27 * MODULE, CONE_DISTANCE)
    tip = pitch + atan2(0.95 * MODULE, CONE_DISTANCE)

    def involute(angle):
        # Great-circle arc unrolled from a small circle on the unit sphere.
        arc = acos(min(1.0, cos(angle) / cos(base)))
        return arc / sin(base) - atan2(sin(arc), sin(base) * cos(arc))

    half_base = (pi / 2 - 0.08 / MODULE) / n + involute(pitch)
    start = max(base, root + 0.015)
    flank = [(root, half_base + 0.019)]
    if start > root + 0.025:
        flank.append((root + 0.014, half_base))
    for i in range(7):
        angle = start + (tip - start) * i / 6
        flank.append((angle, half_base - involute(angle)))
    outline = ([(root, -pi/n)] + [(a, -b) for a, b in flank]
               + [(tip, 0)] + flank[::-1] + [(root, pi/n)])

    def polygon(points):
        return Face(Wire.make_polygon(points))

    faces = []
    rims = [[], []]
    for tooth in range(n):
        center = (tooth + phase) * 2 * pi / n
        # Trim each tooth on planes normal to its pitch generator.
        normal = axis * cos(pitch) + (radial * cos(center) + tangent * sin(center)) * sin(pitch)
        rays = []
        for polar, offset in outline:
            az = center + offset
            ray = axis * cos(polar) + (radial * cos(az) + tangent * sin(az)) * sin(polar)
            rays.append(ray / normal.dot(ray))
        ends = []
        for j, distance in enumerate((CONE_DISTANCE - FACE_WIDTH, CONE_DISTANCE)):
            edge = [APEX + ray * distance for ray in rays]
            rims[j].append(edge[0])
            faces.append(polygon(edge if j else edge[::-1]))
            ends.append(edge)
        inner, outer = ends
        for k in range(len(inner) - 1):
            faces.append(polygon([inner[k], inner[k+1], outer[k+1], outer[k]]))
    faces.extend([polygon(rims[0][::-1]), polygon(rims[1])])
    blank = Solid(Shell(faces))
    cutter = Solid.make_cylinder(BORE_RADIUS, 12, Plane(origin=APEX, z_dir=axis))
    return blank.cut(cutter).solids()[0]


def second():
    """Return (compound X pinion, output Y wheel) as separate world solids."""
    x, y = Vector(-1, 0, 0), Vector(0, -1, 0)
    pinion = _gear(PINION, WHEEL, x, y, 0)
    wheel = _gear(WHEEL, PINION, y, x, 0.5)
    pinion.label = "Compound bevel pinion 16T"
    wheel.label = "Output bevel wheel 22T"
    return pinion, wheel

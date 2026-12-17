"""Straight bevel pair for the second mesh. Dimensions are millimetres."""
from math import acos, atan, atan2, cos, pi, radians, sin, tan
from build123d import Face, Plane, Shell, Solid, Wire

_MODULE = 0.82
_PRESSURE = radians(22.5)
_BORE = 2.30
_INNER = 0.68


def _bevel(count, mate, pinion):
    # Local axial coordinate is measured outward from the common cone apex.
    pitch = atan(count / mate)
    radius = _MODULE * count / 2
    distance = radius / sin(pitch)
    base = atan2(sin(pitch) * cos(_PRESSURE),
                 (1 - (sin(pitch) * cos(_PRESSURE))**2)**0.5)
    root = pitch - atan(1.23 * _MODULE / distance)
    tip = pitch + atan(0.94 * _MODULE / distance)

    def involute(angle):
        # Unwind a great-circle arc of length t from the unit base cone.
        t = acos(min(1., cos(angle) / cos(base)))
        return t / sin(base) - atan2(sin(t), sin(base) * cos(t))

    half = pi / (2 * count) - 0.030 / radius
    width = half + involute(pitch)
    angles = [root, base, (base + pitch)/2, pitch,
              pitch + (tip - pitch)*0.48, tip]
    flank = [(theta, width - involute(theta)) for theta in angles]
    profile = [(theta, -phi) for theta, phi in flank] + flank[::-1]

    def world(axial, radial, vertical):
        if pinion:
            return (40 - axial, radial, 18 + vertical)
        return (40 - radial, axial, 18 + vertical)

    def point(theta, phi, center, scale):
        # Clip the rays by planes normal to the tooth's pitch generator.
        length = scale * distance / (cos(pitch)*cos(theta)
                                     + sin(pitch)*sin(theta)*cos(phi))
        r = length * sin(theta)
        return world(length*cos(theta), r*cos(center+phi), r*sin(center+phi))

    faces = []

    def panel(points):
        faces.append(Face(Wire.make_polygon(points)))

    rims = []
    for scale in (_INNER, 1.0):
        rim, disk = [], []
        for index in range(count):
            center = (index + (0 if pinion else 0.5)) * 2*pi/count
            tooth = [point(theta, phi, center, scale) for theta, phi in profile]
            panel(tooth)
            disk.extend((tooth[0], tooth[-1]))
            rim.extend(tooth)
        panel(disk)
        rims.append(rim)

    small, large = rims
    for i in range(len(small)):
        panel([small[i-1], small[i], large[i], large[i-1]])
    blank = Solid(Shell(faces))
    axis = (-1, 0, 0) if pinion else (0, 1, 0)
    cutter = Solid.make_cylinder(_BORE, 12, Plane(origin=(40, 0, 18), z_dir=axis))
    return blank.cut(cutter)


def second():
    """Return (compound pinion, output gear) as independent world-space solids."""
    return _bevel(12, 17, True), _bevel(17, 12, False)

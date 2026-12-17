"""Straight bevel pairs, dimensions in millimetres."""
from math import sin, cos, atan, acos, tan, pi, radians
from build123d import Compound, Face, Wire, Shell, Solid, Plane, Vector

def bevel(name, apex, axis, radial, teeth, mate, module, inner, phase):
    origin = Vector(apex)
    direction = Vector(axis)
    u = Vector(radial)
    v = direction.cross(u)
    radius = teeth * module / 2
    distance = mate * module / 2
    delta = atan(teeth / mate)
    c, s = (cos(delta), sin(delta))
    pressure = radians(22.5)
    back_radius = radius / c
    base = back_radius * cos(pressure)
    pitch = 2 * pi / teeth

    def flank(h):
        a = acos(min(1, base / (back_radius + h * module)))
        half = (pi / 2 - 0.065) / teeth
        return half + (tan(pressure) - pressure - tan(a) + a) / c

    def ray(h, angle):
        r = radius + h * module * c
        z = distance - h * module * s
        return z * direction + r * (cos(angle) * u + sin(angle) * v)
    faces = []

    def panel(points):
        faces.append(Face(Wire.make_polygon([origin + p for p in points])))

    def side(a, b):
        panel([a, b, inner * b, inner * a])
    roots = []
    heights = [-1.24, -0.55, 0, 0.5, 0.95]
    for i in range(teeth):
        t = (i + phase) * pitch
        left = [ray(h, t - flank(h)) for h in heights]
        right = [ray(h, t + flank(h)) for h in heights]
        roots.extend([left[0], right[0]])
        for a, b, d, e in zip(left, right, right[1:], left[1:]):
            side(a, e)
            side(d, b)
            panel([a, b, d, e])
            panel([inner * e, inner * d, inner * b, inner * a])
        side(left[-1], right[-1])
    for i in range(1, len(roots), 2):
        side(roots[i], roots[(i + 1) % len(roots)])
    panel(roots)
    panel([inner * p for p in list(roots)[::-1]])
    body = Solid(Shell(faces))
    start = 2.65
    hub_plane = Plane(origin=origin + start * direction, z_dir=direction)
    hub = Solid.make_cylinder(2.42, distance - start, hub_plane)
    hole = Solid.make_cylinder(1.45, 12, Plane(origin=origin, z_dir=direction))
    gear = body.fuse(hub).cut(hole)
    gear.label = name
    return gear
first = (12, 0, 18)
second = (40, 0, 18)
gears = [bevel('Input', first, (0, 0, 1), (1, 0, 0), 14, 20, 0.975, 0.6, 0.13), bevel('Compound wheel', first, (1, 0, 0), (0, 0, 1), 20, 14, 0.975, 0.6, 0.37), bevel('Compound pinion', second, (-1, 0, 0), (0, 1, 0), 10, 14, 0.97, 0.68, 0.12), bevel('Output', second, (0, 1, 0), (-1, 0, 0), 14, 10, 0.97, 0.68, 0.38)]
part = Compound(children=gears)

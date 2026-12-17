"""Straight bevel gears with faceted spherical-involute flanks. Units are mm."""
from math import sin, cos, atan2, acos, asin, hypot, pi, radians
from build123d import Face, Wire, Shell, Solid, Plane


def bevel(teeth, mate_teeth, module, *, apex=(0, 0, 0), axis=(0, 0, 1),
          toward=(1, 0, 0), phase=0.0, inner=0.55, backlash=0.10,
          pressure=22.5, addendum=0.90, dedendum=1.20, samples=5, bore=0.0):
    """Return one gear. Axis and toward point from the apex to gear and mate.

    Phase is measured in tooth pitches around axis from the contact meridian.
    Backlash is the total pitch-circle play of a pair in outer module units.
    Bore is a diameter. Inner is the toe/heel cone-distance ratio.
    """
    if not (teeth >= 6 and mate_teeth >= 6 and module > 0 and 0 < inner < 1
            and 0 <= backlash < pi/2 and 0 < pressure < 60 and samples >= 2
            and 0 < addendum < dedendum and bore >= 0):
        raise ValueError("Invalid bevel gear parameters")
    frame = Plane(origin=apex, x_dir=toward, z_dir=axis)
    pitch = atan2(teeth, mate_teeth)
    distance = module * hypot(teeth, mate_teeth) / 2
    base = asin(sin(pitch) * cos(radians(pressure)))
    root = pitch - atan2(module * dedendum, distance)
    tip = pitch + atan2(module * addendum, distance)
    if not 0 < root < pitch < tip < pi/2:
        raise ValueError("Cone outside valid range")

    def involute(angle):
        # Unroll a great-circle arc from the base cone on the unit sphere.
        if angle <= base:
            return 0.0
        t = acos(min(1.0, cos(angle) / cos(base)))
        return t / sin(base) - atan2(sin(t), sin(base) * cos(t))

    step = 2 * pi / teeth
    half_base = (pi/2 - backlash/2) / teeth + involute(pitch)
    start = max(root, base)
    angles = [start + (tip-start)*i/samples for i in range(samples+1)]
    if root < start:
        angles.insert(0, root)
    profile = []
    for angle in angles:
        # Intersect each generator with the back cone normal to the pitch line.
        length = distance / cos(angle-pitch)
        half = half_base - involute(angle)
        if not 0 < half < step/2:
            raise ValueError("Tooth would be pointed or overlap its neighbor")
        profile.append((length*sin(angle), length*cos(angle), half))
    if bore/2 >= inner * profile[0][0] * cos(step/2):
        raise ValueError("Bore reaches the root")

    faces = []
    def panel(*points):
        faces.append(Face(Wire.make_polygon(points)))

    # Each tooth is a sequence of symmetric chords. Matching chords form
    # planar end facets. Homothetic heel/toe edges form planar side facets.
    rings = [[], []]
    for k in range(teeth):
        center = step * (k + phase)
        ends = []
        for ring, scale in zip(rings, (1, inner)):
            rows = [tuple((scale*r*cos(center+s*h), scale*r*sin(center+s*h), scale*z)
                          for s in (-1, 1)) for r,z,h in profile]
            ring.extend(rows[0])
            for (a,b),(c,d) in zip(rows,rows[1:]):
                panel(a,b,d,c)
            ends.append([row[0] for row in rows] + [row[1] for row in reversed(rows)])
        outer, toe = ends
        for a,b,c,d in zip(outer,outer[1:],toe,toe[1:]):
            panel(a,b,d,c)
    outer, toe = rings
    for i in range(1,len(outer),2):
        j = (i+1) % len(outer)
        panel(outer[i], outer[j], toe[j], toe[i])
    for ring in rings:
        panel(*ring)
    gear = Solid(Shell(faces))
    if bore:
        gear = gear.cut(Solid.make_cylinder(bore/2, 2*distance))
    return frame.location * gear

from build123d import Compound

def stage(apex, driver_axis, driven_axis, n, m, module):
    common = dict(apex=apex, bore=4.0, inner=0.64)
    if n == 8:
        common.update(inner=0.70, addendum=1.05, dedendum=1.32,
                      pressure=20, backlash=0.16, samples=3)
    return (
        bevel(n, m, module, axis=driver_axis, toward=driven_axis, **common),
        bevel(m, n, module, axis=driven_axis, toward=driver_axis,
              phase=0.5, **common),
    )

# The compound wheels face opposite ways. The outside wheels extend
# along positive Z and positive Y, giving a signed ratio of -28/55.
input_gear, large_wheel = stage((12,0,18), (0,0,1), (1,0,0), 14,20,0.976)
pinion, output_gear = stage((40,0,18), (-1,0,0), (0,1,0), 8,11,1.20)
part = Compound(children=[input_gear, large_wheel, pinion, output_gear])

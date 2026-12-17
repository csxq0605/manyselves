"""Straight bevel gears for perpendicular axes. Lengths in mm, public angles in degrees."""
from math import acos, asin, atan, atan2, cos, hypot, pi, radians, sin, tan
from build123d import Face, Plane, Shell, Solid, Wire


def bevel(teeth, mate, module, *, apex=(0, 0, 0), axis=(0, 0, 1),
          toward=(1, 0, 0), phase=0., bore=2.26, width_fraction=.28,
          pressure=18, backlash=.55):
    """Return one solid. Axis points from the common apex toward this wheel.
    'toward' is the mate's outward shaft vector. Phase zero centers a tooth
    on that ray. Bore is a radius. Backlash is total pair clearance in modules.
    """
    if min(teeth, mate) < 6 or module <= 0 or not 0 < width_fraction < 1:
        raise ValueError("Invalid gear dimensions")
    delta = atan2(teeth, mate)
    distance = module * hypot(teeth, mate) / 2
    root = delta - atan(1.32 * module / distance)
    tip = delta + atan(.90 * module / distance)
    base = asin(sin(delta) * cos(radians(pressure)))
    scale = 1 - width_fraction
    pitch = 2*pi/teeth
    if root <= 0 or tip >= pi/2 or not 0 < bore < distance*scale*sin(root)*cos(pitch/2):
        raise ValueError("Check cone angles and small-end bore clearance")

    def involute(theta):
        # Unroll a great-circle tangent from the base cone on a unit sphere.
        if theta <= base:
            return 0.
        return acos(cos(theta)/cos(base))/sin(base) - acos(tan(base)/tan(theta))

    half = (pi/2 - backlash/2)/teeth + involute(delta)
    if half >= pitch/2 or half <= involute(tip):
        raise ValueError("Overlapping roots or pointed tips")
    # One continuous flat flank from root to tip. Set pitch thickness
    # on the pitch cone and tilt the plane by the pressure angle.
    a = (pi/2 - backlash/2)/teeth
    def flank(theta):
        return a - asin(tan(radians(pressure))*sin(theta-delta)/sin(theta))
    profile = [(distance*sin(t), distance*cos(t), flank(t)) for t in (root,tip)]
    faces = []
    def panel(*vertices):
        faces.append(Face(Wire.make_polygon(vertices)))

    # Every flank panel follows two rays through the apex. Across a tooth,
    # equal-height chords are parallel, giving planar end panels as well.
    rim = []
    for i in range(teeth):
        center = radians(phase) + i*pitch
        def section(k):
            return [tuple((k*r*cos(center+s*a), k*r*sin(center+s*a), k*z)
                          for s in (-1, 1)) for r,z,a in profile]
        outer, inner = section(1.), section(scale)
        rim.append((outer[0], inner[0]))
        for j in range(len(profile)-1):
            a,b = outer[j],outer[j+1]
            c,d = inner[j],inner[j+1]
            panel(a[0], b[0], b[1], a[1])
            panel(c[1], d[1], d[0], c[0])
            panel(a[0], c[0], d[0], b[0])
            panel(b[1], d[1], c[1], a[1])
        panel(outer[-1][0], inner[-1][0], inner[-1][1], outer[-1][1])
    for i,(outer,inner) in enumerate(rim):
        prev,small = rim[i-1]
        panel(prev[1], small[1], inner[0], outer[0])
    panel(*(p for ends in rim for p in ends[0]))
    panel(*reversed([p for ends in rim for p in ends[1]]))
    blank = Solid(Shell(faces))
    drilled = blank.cut(Solid.make_cylinder(bore, distance+1))
    return Plane(origin=apex, x_dir=toward, z_dir=axis).location * drilled.solids()[0]

from build123d import Compound

X, Y, Z = (1,0,0), (0,1,0), (0,0,1)

def stage(apex, driver, driven, n, m, module):
    # Orient a tooth of the driver toward a gap in the driven gear.
    return (
        bevel(n, m, module, apex=apex, axis=driver, toward=driven),
        bevel(m, n, module, apex=apex, axis=driven, toward=driver, phase=180/m),
    )

# The compound wheels face opposite directions on the common X shaft.
first = stage((12,0,18), Z, X, 10, 14, 1.32)
second = stage((40,0,18), (-1,0,0), Y, 9, 13, 1.05)
part = Compound(children=[*first, *second])

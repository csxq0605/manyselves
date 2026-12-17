from build123d import Compound
def group_first():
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


    return first()
def group_second():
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

    return second()
part=Compound(children=[*group_first(), *group_second()])

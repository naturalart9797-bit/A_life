# SPDX-License-Identifier: GPL-3.0-or-later
"""White Clover (Trifolium repens / シロツメクサ) procedural generator for Blender.

Geometry is produced by the pure-Python ``build_clover`` function (no bpy
needed), and turned into a single mesh object with two materials,
"Clover_Leaf" (leaves, leaf mark, stems) and "Clover_Flower" (calyx, petal
base, petal, withered florets).  In each, one constant Color Ramp picks the
part's colour from the UV X coordinate; the colours come from the panel.
"""

bl_info = {
    "name": "White Clover Generator (シロツメクサ)",
    "author": "A_life",
    "version": (1, 7, 2),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar (N) > Clover  /  Add > Mesh > シロツメクサ",
    "description": "シロツメクサ（白詰草）を手続き的に生成します",
    "category": "Add Mesh",
}

import math
import random

try:
    import bpy
    from bpy.props import (BoolProperty, EnumProperty, FloatProperty,
                           FloatVectorProperty, IntProperty)
except ImportError:  # allows testing the geometry code outside Blender
    bpy = None


# ---------------------------------------------------------------------------
# Small vector helpers (plain tuples, so the generator runs without Blender)
# ---------------------------------------------------------------------------

def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def v_len(a):
    return math.sqrt(v_dot(a, a))


def v_norm(a):
    length = v_len(a)
    if length < 1e-12:
        return (0.0, 0.0, 1.0)
    return (a[0] / length, a[1] / length, a[2] / length)


def v_lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def any_perpendicular(d):
    ref = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
    return v_norm(v_cross(ref, d))


def rotate_about_axis(v, axis, angle):
    """Rodrigues rotation of v about unit axis."""
    c, s = math.cos(angle), math.sin(angle)
    return v_add(v_add(v_mul(v, c), v_mul(v_cross(axis, v), s)),
                 v_mul(axis, v_dot(axis, v) * (1.0 - c)))


def frame_from_z(z_axis, x_hint):
    """Orthonormal frame (x, y, z) whose z is z_axis and x is close to x_hint."""
    z = v_norm(z_axis)
    x = v_sub(x_hint, v_mul(z, v_dot(x_hint, z)))
    if v_len(x) < 1e-6:
        x = any_perpendicular(z)
    x = v_norm(x)
    y = v_cross(z, x)
    return x, y, z


def frame_apply(frame, origin, local):
    x, y, z = frame
    return (origin[0] + x[0] * local[0] + y[0] * local[1] + z[0] * local[2],
            origin[1] + x[1] * local[0] + y[1] * local[1] + z[1] * local[2],
            origin[2] + x[2] * local[0] + y[2] * local[1] + z[2] * local[2])


def bezier2(p0, p1, p2, t):
    a = v_lerp(p0, p1, t)
    b = v_lerp(p1, p2, t)
    return v_lerp(a, b, t)


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


UP = (0.0, 0.0, 1.0)


def curved_path(rng, start, lean, length, steps, elev0, elev1, wobble, sag,
                rise=0.6):
    """Organic stem centre line.

    Starts low (elevation ``elev0``), bends up towards ``elev1`` (radians),
    wanders sideways with low-frequency noise (``wobble``) and sags back
    near the top (``sag``) under the weight of the leaf / flower."""
    heading = math.atan2(lean[1], lean[0])
    f1, f2 = rng.uniform(0.5, 1.1), rng.uniform(1.6, 2.6)
    ph1, ph2 = rng.uniform(0, 2 * math.pi), rng.uniform(0, 2 * math.pi)
    e_ph = rng.uniform(0, 2 * math.pi)
    seg = length / steps
    pts = [start]
    pos = start
    for i in range(steps):
        t = (i + 0.5) / steps
        elev = elev0 + (elev1 - elev0) * smoothstep(0.0, rise, t) - sag * t * t
        elev += wobble * 0.35 * math.sin(2 * math.pi * f1 * t + e_ph)
        hd = heading + wobble * (math.sin(2 * math.pi * f1 * t + ph1)
                                 + 0.5 * math.sin(2 * math.pi * f2 * t + ph2))
        ce = math.cos(elev)
        d = (ce * math.cos(hd), ce * math.sin(hd), math.sin(elev))
        pos = v_add(pos, v_mul(d, seg))
        pts.append(pos)
    return pts

MAT_LEAF, MAT_STEM, MAT_FLOWER = 0, 1, 2
ATTR_NAMES = ("clover_mask", "part_t", "age", "variation")


# ---------------------------------------------------------------------------
# Mesh builder
# ---------------------------------------------------------------------------

class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.uvs = []
        self.faces = []
        self.mats = []
        self.tags = []
        self.attrs = {name: [] for name in ATTR_NAMES}

    def vert(self, co, uv=(0.0, 0.0), **attrs):
        self.verts.append(co)
        self.uvs.append(uv)
        for name in ATTR_NAMES:
            self.attrs[name].append(float(attrs.get(name, 0.0)))
        return len(self.verts) - 1

    def face(self, idx, mat, tag=None):
        self.faces.append(tuple(idx))
        self.mats.append(mat)
        self.tags.append(tag)

    # -- tube along a poly-line with parallel-transport frames ---------------
    def tube(self, pts, radii, segments, mat, cap_end=True, age=0.0,
             variation=0.0, start_normal=None, t_range=(0.0, 1.0)):
        n = len(pts)
        if n < 2:
            return
        tangents = []
        for i in range(n):
            a = pts[max(0, i - 1)]
            b = pts[min(n - 1, i + 1)]
            tangents.append(v_norm(v_sub(b, a)))

        normal = start_normal or any_perpendicular(tangents[0])
        normal = v_norm(v_sub(normal, v_mul(tangents[0], v_dot(normal, tangents[0]))))
        rings = []
        prev_t = tangents[0]
        for i in range(n):
            t = tangents[i]
            axis = v_cross(prev_t, t)
            s = v_len(axis)
            if s > 1e-9:
                ang = math.atan2(s, v_dot(prev_t, t))
                normal = rotate_about_axis(normal, v_mul(axis, 1.0 / s), ang)
            prev_t = t
            binormal = v_cross(t, normal)
            u = i / (n - 1)
            pt = t_range[0] + (t_range[1] - t_range[0]) * u
            ring = []
            for j in range(segments):
                a = 2.0 * math.pi * j / segments
                off = v_add(v_mul(normal, math.cos(a) * radii[i]),
                            v_mul(binormal, math.sin(a) * radii[i]))
                ring.append(self.vert(v_add(pts[i], off), (j / segments, u),
                                      part_t=pt, age=age, variation=variation))
            rings.append(ring)

        for i in range(n - 1):
            r0, r1 = rings[i], rings[i + 1]
            for j in range(segments):
                k = (j + 1) % segments
                self.face((r0[j], r0[k], r1[k], r1[j]), mat)

        if cap_end and radii[-1] > 1e-9:
            c = self.vert(pts[-1], (0.5, 1.0), part_t=t_range[1], age=age,
                          variation=variation)
            last = rings[-1]
            for j in range(segments):
                self.face((c, last[j], last[(j + 1) % segments]), mat)


    # -- thin ribbon surface (petals) ------------------------------------------
    def ribbon(self, centre, side, half_widths, fold, mat, cols=2, age=0.0,
               variation=0.0, t_range=(0.0, 1.0)):
        """Strip along the centre line.  ``fold`` lifts the edges along the
        surface normal, giving a shallow V / boat-shaped cross-section."""
        n = len(centre)
        rows = []
        for i in range(n):
            a = centre[max(0, i - 1)]
            b = centre[min(n - 1, i + 1)]
            tangent = v_norm(v_sub(b, a))
            normal = v_norm(v_cross(side, tangent))
            u = i / (n - 1)
            pt = t_range[0] + (t_range[1] - t_range[0]) * u
            row = []
            for c in range(-cols, cols + 1):
                f = c / cols
                off = v_add(v_mul(side, f * half_widths[i]),
                            v_mul(normal, fold * half_widths[i] * f * f))
                row.append(self.vert(v_add(centre[i], off), (0.5 + 0.5 * f, u),
                                     part_t=pt, age=age, variation=variation))
            rows.append(row)
        for i in range(n - 1):
            r0, r1 = rows[i], rows[i + 1]
            for c in range(2 * cols):
                self.face((r0[c], r0[c + 1], r1[c + 1], r1[c]), mat)


# ---------------------------------------------------------------------------
# Clover parts
# ---------------------------------------------------------------------------

def leaflet_outline(theta, p):
    """Radius of an obovate, emarginate (notched) leaflet in polar coords."""
    c = max(0.0, math.cos(theta))
    r = c ** p["shape_power"]
    r *= 1.0 - p["notch"] * math.exp(-(theta / 0.16) ** 2)
    # very fine serration of the margin
    r *= 1.0 + p["serration"] * abs(math.sin(theta * 34.0))
    return r


def add_leaflet(mb, origin, frame, length, p, fold, curl, mark, variation):
    """One leaflet in local space: base at origin, tip towards +y, face +z."""
    a_res = p["leaf_ang_res"]
    r_res = p["leaf_rad_res"]
    theta_max = math.pi * 0.5 * 0.97
    width = p["leaflet_width"]

    def local_point(theta, f):
        r = length * leaflet_outline(theta, p) * f
        x = r * math.sin(theta) * width
        y = r * math.cos(theta)
        z = fold * abs(x) - curl * (y * y) / length
        return (x, y, z)

    # Pale V-shaped mark ("chevron", apex towards the base).  It is a soft
    # gradient: every vertex gets a mark amount (clover_mask), and extra
    # rings are placed around the band so the gradient stays smooth.
    # ``mark`` = (strength, c0, slope, curve, width) chosen per plant.
    strength, c0, slope, curve, band_w = mark
    n_in = max(2, r_res // 2)
    n_out = max(2, r_res - n_in)
    band_offsets = (-2.0, -1.0, 0.0, 1.0, 2.0)

    def centre(xn):
        xr = math.sqrt(xn * xn + 0.04 * 0.04)   # slightly rounded apex
        return c0 + slope * xr + curve * xr * xr

    def g(theta, f):
        lp = local_point(theta, f)
        return lp[1] / length - centre(abs(lp[0]) / length)

    def ring_fs(theta):
        # find where the band centre crosses this ray (bisection)
        if g(theta, 0.98) > 0.0:
            lo, hi = 0.0, 0.98
            for _ in range(24):
                mid = 0.5 * (lo + hi)
                if g(theta, mid) > 0.0:
                    hi = mid
                else:
                    lo = mid
            fc = 0.5 * (lo + hi)
            slope_f = max(1e-3, (g(theta, min(0.99, fc + 0.01)) - g(theta, max(0.0, fc - 0.01))) / 0.02)
            d = band_w / slope_f
        else:
            fc, d = 0.9, 0.05
        fc = min(0.88, max(0.2, fc))
        d = min(0.09, max(0.02, d))
        band = [min(0.97, max(0.05, fc + o * d)) for o in band_offsets]
        f_lo, f_hi = band[0], band[-1]
        fs = [f_lo * j / n_in for j in range(1, n_in)]
        fs += band
        fs += [f_hi + (1.0 - f_hi) * j / n_out for j in range(1, n_out + 1)]
        # keep strictly increasing
        out = []
        for f in fs:
            out.append(max(f, out[-1] + 1e-4) if out else f)
        return out

    def mark_amount(lp, f):
        if strength <= 0.0:
            return 0.0
        xn = abs(lp[0]) / length
        yn = lp[1] / length
        m = math.exp(-((yn - centre(xn)) / band_w) ** 2)
        m *= 1.0 - smoothstep(0.72, 0.96, f)              # fades before the margin
        m *= 1.0 - 0.35 * math.exp(-(xn / 0.035) ** 2)     # midrib stays greener
        return strength * m

    base = mb.vert(origin, (0.5, 0.0), variation=variation)
    columns = []
    for k in range(a_res):
        theta = -theta_max + 2.0 * theta_max * k / (a_res - 1)
        col = []
        for f in ring_fs(theta):
            lp = local_point(theta, f)
            uv = (0.5 + lp[0] / (2.0 * length), lp[1] / length)
            col.append(mb.vert(frame_apply(frame, origin, lp), uv,
                               clover_mask=mark_amount(lp, f),
                               part_t=f, variation=variation))
        columns.append(col)

    n_rings = len(columns[0])
    for k in range(a_res - 1):
        mb.face((base, columns[k + 1][0], columns[k][0]), MAT_LEAF)
    for j in range(n_rings - 1):
        for k in range(a_res - 1):
            c0_, c1_ = columns[k], columns[k + 1]
            mb.face((c0_[j], c1_[j], c1_[j + 1], c0_[j + 1]), MAT_LEAF)


def add_leaf(mb, rng, p, start, lean, petiole_len, leaflet_len, mark, young=0.0):
    """Petiole + trifoliate (sometimes four / five) leaf blade."""
    lean = v_norm((lean[0], lean[1], 0.0))
    k = p["stem_curve"]
    steps = 14
    pts = curved_path(rng, start, lean, petiole_len, steps,
                      elev0=math.radians(rng.uniform(15.0, 45.0)),
                      elev1=math.radians(rng.uniform(68.0, 86.0)),
                      wobble=0.22 * k * rng.uniform(0.5, 1.3),
                      sag=0.35 * k * rng.uniform(0.3, 1.2))
    r0 = p["petiole_radius"]
    radii = [r0 * (1.0 - 0.35 * i / steps) for i in range(steps + 1)]
    variation = rng.random()
    mb.tube(pts, radii, p["stem_segments"], MAT_STEM, variation=variation)

    # leaflet count
    roll = rng.random()
    if roll < p["five_leaf_chance"]:
        count = 5
    elif roll < p["five_leaf_chance"] + p["four_leaf_chance"]:
        count = 4
    else:
        count = 3

    # blade orientation: mostly facing up, tilted a little toward the light
    tilt = math.radians(rng.uniform(0.0, p["leaf_tilt"]))
    tilt_dir = v_norm(v_add(lean, (rng.uniform(-0.5, 0.5), rng.uniform(-0.5, 0.5), 0.0)))
    blade_up = v_norm(v_add(UP, v_mul(tilt_dir, math.tan(tilt))))
    base_yaw = rng.uniform(0.0, 2.0 * math.pi)
    tip = pts[-1]

    fold = p["leaf_fold"] + young * 0.9
    curl = p["leaf_curl"] * (1.0 - young)
    pitch = math.radians(rng.uniform(2.0, 12.0) + young * 45.0)

    for i in range(count):
        yaw = base_yaw + 2.0 * math.pi * i / count + rng.uniform(-0.08, 0.08)
        # outward direction of this leaflet inside the blade plane
        out_h = (math.cos(yaw), math.sin(yaw), 0.0)
        bx, by, bz = frame_from_z(blade_up, out_h)  # bx ~ outward
        out_dir = bx
        side_dir = v_mul(by, -1.0)  # makes (side, out, normal) right-handed
        # pitch the leaflet up around its side axis
        ly = v_add(v_mul(out_dir, math.cos(pitch)), v_mul(bz, math.sin(pitch)))
        lz = v_add(v_mul(out_dir, -math.sin(pitch)), v_mul(bz, math.cos(pitch)))
        frame = (side_dir, ly, lz)
        length = leaflet_len * rng.uniform(0.9, 1.08) * (0.92 if count > 3 else 1.0)
        origin = v_add(tip, v_mul(ly, leaflet_len * 0.04))
        add_leaflet(mb, origin, frame, length, p, fold, curl, mark, variation)


def add_flower(mb, rng, p, start, lean, peduncle_len, wilt):
    """Peduncle + globular flower head made of many small florets."""
    lean = v_norm((lean[0], lean[1], 0.0))
    k = p["stem_curve"]
    steps = 16
    pts = curved_path(rng, start, lean, peduncle_len, steps,
                      elev0=math.radians(rng.uniform(30.0, 55.0)),
                      elev1=math.radians(rng.uniform(76.0, 89.0)),
                      wobble=0.15 * k * rng.uniform(0.5, 1.3),
                      sag=0.2 * k * rng.uniform(0.2, 1.0), rise=0.45)
    r0 = p["peduncle_radius"]
    radii = [r0 * (1.0 - 0.25 * i / steps) for i in range(steps + 1)]
    variation = rng.random()
    mb.tube(pts, radii, p["stem_segments"], MAT_STEM, variation=variation)

    tangent = v_norm(v_sub(pts[-1], pts[-2]))
    axis = v_norm(v_add(tangent, v_mul(UP, 1.5)))
    frame = frame_from_z(axis, any_perpendicular(axis))
    R = p["head_radius"] * rng.uniform(0.85, 1.12)
    centre = v_add(pts[-1], v_mul(axis, R * 0.25))

    n = p["floret_count"]
    z_min = -0.6
    golden = math.pi * (3.0 - math.sqrt(5.0))
    seg = max(3, p["floret_segments"] - 1)
    rows = max(5, p["floret_segments"] + 3)

    for i in range(n):
        z = 1.0 - (i + 0.5) / n * (1.0 - z_min)
        rad = math.sqrt(max(0.0, 1.0 - z * z))
        phi = i * golden + rng.uniform(-0.15, 0.15)
        u_local = (rad * math.cos(phi), rad * math.sin(phi), z)
        h = (z - z_min) / (1.0 - z_min)        # 0 = bottom of head, 1 = top
        age = smoothstep(0.0, 0.18, wilt - h)  # older florets are lower
        bud = smoothstep(0.8, 1.0, h) * (1.0 - wilt * 0.5)

        u = frame_apply(frame, (0.0, 0.0, 0.0), u_local)
        horiz = v_sub(u, v_mul(axis, v_dot(u, axis)))
        if v_len(horiz) < 1e-6:
            horiz = any_perpendicular(axis)
        reflexed = v_norm(v_add(v_mul(v_norm(horiz), 0.45), v_mul(axis, -1.0)))
        d = v_norm(v_lerp(u, reflexed, age))
        d = v_norm(v_add(d, (rng.uniform(-1, 1) * 0.12,
                             rng.uniform(-1, 1) * 0.12,
                             rng.uniform(-1, 1) * 0.12)))
        add_floret(mb, rng, p, v_add(centre, v_mul(u, R * 0.2)), d, axis, R,
                   age, bud, variation, seg, rows)


def add_floret(mb, rng, p, root, d, axis, R, age, bud, variation, seg, rows):
    """One pea-like floret: thin green calyx tube + flat petals
    (banner on the upper side, two wings below)."""
    length = R * rng.uniform(0.85, 1.0) * (1.0 - 0.5 * bud)
    # "upper" side of the floret: away from the head's bottom
    e = v_sub(axis, v_mul(d, v_dot(axis, d)))
    if v_len(e) < 1e-4:
        e = any_perpendicular(d)
    e = v_norm(rotate_about_axis(v_norm(e), d, rng.uniform(-0.5, 0.5)))
    side = v_norm(v_cross(d, e))
    droop = v_mul(axis, -length * 0.3 * age)

    def along(s):
        return v_add(v_add(root, v_mul(d, length * s)), v_mul(droop, s * s))

    # calyx: short, thin tube
    lc = 0.32
    cr = R * 0.05
    cpts = [along(lc * k / 3) for k in range(4)]
    mb.tube(cpts, [cr * 0.6, cr * 0.85, cr, cr * 1.1], seg, MAT_FLOWER,
            cap_end=False, age=age, variation=variation, t_range=(0.0, 0.3))

    base = cpts[-1]
    lp = length * (1.0 - lc)
    wb = R * 0.15 * (1.0 - 0.5 * bud) * (1.0 - 0.3 * age)
    curve = (0.85 * (1.0 - bud) + 0.05) * (1.0 - 0.6 * age)
    fold = 0.25 + 0.9 * bud + 0.5 * age

    def petal(direction, bend_vec, plen, pwidth, pcurve, pfold, sv, offset):
        centre, hw = [], []
        for k in range(rows):
            t = k / (rows - 1)
            q = v_add(base, v_mul(direction, plen * t))
            q = v_add(q, v_mul(bend_vec, plen * pcurve * t * t))
            q = v_add(q, v_add(v_mul(droop, 0.5 * t * t), offset))
            centre.append(q)
            # oblong petal with a rounded tip
            w = 0.45 + 0.55 * smoothstep(0.0, 0.45, t)
            if t > 0.72:
                w *= math.sqrt(max(0.0, 1.0 - ((t - 0.72) / 0.28) ** 2))
            hw.append(pwidth * max(w, 0.02))
        mb.ribbon(centre, sv, hw, pfold, MAT_FLOWER, cols=2, age=age,
                  variation=variation, t_range=(0.3, 1.0))

    # banner (standard): widest petal, curls back on the upper side
    petal(d, e, lp, wb, curve, fold, side, v_mul(e, cr))
    # wings: narrow, straighter, spread slightly to each side below the banner
    for sgn in (-1.0, 1.0):
        wdir = v_norm(v_add(d, v_add(v_mul(side, sgn * 0.22), v_mul(e, -0.12))))
        sv = v_norm(v_cross(wdir, side if sgn > 0 else v_mul(side, -1.0)))
        petal(wdir, v_mul(e, -1.0), lp * 0.8, wb * 0.6, curve * 0.3,
              0.3 + 0.6 * bud, sv, v_mul(side, sgn * cr))


def add_plant(mb, rng, p, origin):
    strength = p["mark_strength"] if rng.random() < p["mark_chance"] else 0.0
    strength *= rng.uniform(0.75, 1.0)
    # every plant has its own chevron shape
    mark = (strength,
            rng.uniform(0.24, 0.4),     # apex position (from leaflet base)
            rng.uniform(0.25, 0.6),     # how steeply the arms rise
            rng.uniform(0.0, 0.5),      # arm curvature (V -> crescent)
            rng.uniform(0.06, 0.11))    # band width

    def make_leaf(start, lean, size_f, young=0.0):
        pl = p["petiole_length"] * size_f * (1.0 + rng.uniform(-1, 1) * p["petiole_random"])
        ll = p["leaflet_length"] * (0.55 + 0.45 * size_f) * rng.uniform(0.85, 1.15)
        add_leaf(mb, rng, p, start, lean, pl, ll, mark, young)

    def maybe_flower(start, lean):
        if rng.random() < p["flower_chance"]:
            pl = p["peduncle_length"] * rng.uniform(0.8, 1.25)
            wilt = min(1.0, max(0.0, p["wilt"] + rng.uniform(-0.25, 0.25)))
            add_flower(mb, rng, p, start, lean, pl, wilt)

    crown = v_add(origin, (0.0, 0.0, p["stolon_radius"]))
    for i in range(p["center_leaves"]):
        a = rng.uniform(0.0, 2.0 * math.pi)
        make_leaf(crown, (math.cos(a), math.sin(a), 0.0), rng.uniform(0.85, 1.1))
    for i in range(max(0, p["center_leaves"] // 5)):
        a = rng.uniform(0.0, 2.0 * math.pi)
        maybe_flower(crown, (math.cos(a), math.sin(a), 0.0))

    for s in range(p["stolon_count"]):
        heading = 2.0 * math.pi * s / max(1, p["stolon_count"]) + rng.uniform(-0.5, 0.5)
        length = p["stolon_length"] * rng.uniform(0.6, 1.2)
        spacing = p["node_spacing"]
        nodes = max(2, int(length / spacing))
        pos = crown
        pts = [pos]
        node_info = []
        sub = 5
        turn = 0.0
        arch_ph = rng.uniform(0, 2 * math.pi)
        dist = 0.0
        for k in range(nodes):
            # curvature changes smoothly from node to node
            turn = 0.6 * turn + rng.uniform(-1, 1) * p["stolon_wander"] * p["stem_curve"]
            step = spacing * rng.uniform(0.8, 1.2)
            for j in range(1, sub + 1):
                heading += turn / sub
                direction = (math.cos(heading), math.sin(heading), 0.0)
                q = v_add(pos, v_mul(direction, step / sub))
                dist += step / sub
                # gently arches between rooting nodes and follows the ground
                lift = p["stolon_radius"] * (1.2 * math.sin(math.pi * j / sub) ** 2
                                             + 0.8 * math.sin(dist * 40.0 + arch_ph) ** 2)
                pts.append((q[0], q[1], p["stolon_radius"] + lift * p["stem_curve"]))
                pos = q
            pos = pts[-1]
            node_info.append((pos, direction, k))
        radii = []
        for i in range(len(pts)):
            f = i / (len(pts) - 1)
            radii.append(p["stolon_radius"] * (1.0 - 0.55 * f ** 2))
        mb.tube(pts, radii, p["stem_segments"], MAT_STEM, cap_end=True,
                variation=rng.random())

        for pos, direction, k in node_info:
            f = k / max(1, nodes - 1)              # 0 near crown, 1 at tip
            size_f = 1.0 - 0.55 * f ** 1.5
            young = smoothstep(0.75, 1.0, f) if k == nodes - 1 else 0.0
            side = 1.0 if k % 2 == 0 else -1.0
            perp = (-direction[1] * side, direction[0] * side, 0.0)
            lean = v_add(v_mul(perp, 0.8), v_mul(direction, 0.4))
            top = v_add(pos, (0.0, 0.0, p["stolon_radius"] * 0.6))
            make_leaf(top, lean, size_f, young)
            if k < nodes - 1:
                maybe_flower(top, v_add(v_mul(perp, -0.6), v_mul(direction, 0.3)))


DEFAULTS = {
    "seed": 1,
    "mode": "SINGLE",
    "plant_count": 7,
    "patch_radius": 0.3,
    "scale": 1.0,
    "stolon_count": 4,
    "stolon_length": 0.22,
    "node_spacing": 0.035,
    "stolon_wander": 0.35,
    "stolon_radius": 0.0013,
    "center_leaves": 6,
    "leaflet_length": 0.016,
    "leaflet_width": 1.25,
    "shape_power": 2.4,
    "notch": 0.09,
    "serration": 0.006,
    "leaf_fold": 0.2,
    "leaf_curl": 0.12,
    "leaf_tilt": 22.0,
    "petiole_length": 0.09,
    "petiole_random": 0.3,
    "petiole_radius": 0.0007,
    "four_leaf_chance": 0.02,
    "five_leaf_chance": 0.002,
    "mark_strength": 0.85,
    "mark_chance": 0.8,
    "flower_chance": 0.12,
    "peduncle_length": 0.13,
    "peduncle_radius": 0.0009,
    "head_radius": 0.009,
    "floret_count": 70,
    "floret_segments": 5,
    "wilt": 0.3,
    "leaf_resolution": 2,
    "stem_segments": 6,
    "stem_curve": 1.0,
}

LENGTH_KEYS = ("patch_radius", "stolon_length", "node_spacing", "stolon_radius",
               "leaflet_length", "petiole_length", "petiole_radius",
               "peduncle_length", "peduncle_radius", "head_radius")


def build_clover(params=None):
    """Return a MeshBuilder holding the whole clover (pure Python)."""
    p = dict(DEFAULTS)
    if params:
        p.update(params)
    for key in LENGTH_KEYS:
        p[key] = p[key] * p["scale"]
    res = max(0, int(p["leaf_resolution"]))
    p["leaf_ang_res"] = 9 + 4 * res
    p["leaf_rad_res"] = 3 + res

    rng = random.Random(p["seed"])
    mb = MeshBuilder()
    if p["mode"] == "PATCH":
        placed = []
        for i in range(p["plant_count"]):
            best = None
            for _ in range(12):  # loose Poisson-disc placement
                r = p["patch_radius"] * math.sqrt(rng.random())
                a = rng.uniform(0.0, 2.0 * math.pi)
                cand = (r * math.cos(a), r * math.sin(a), 0.0)
                dist = min((v_len(v_sub(cand, q)) for q in placed), default=1e9)
                if best is None or dist > best[0]:
                    best = (dist, cand)
            placed.append(best[1])
            add_plant(mb, rng, p, best[1])
    else:
        add_plant(mb, rng, p, (0.0, 0.0, 0.0))
    return mb


# ---------------------------------------------------------------------------
# Blender side: materials, mesh object, operator, UI
# ---------------------------------------------------------------------------

# --- colours / material slots ----------------------------------------------
# Every part gets its own plain Principled BSDF material whose colour comes
# from the operator panel.  Faces are sorted into slots by what they are
# (leaf, white leaf mark, stem, petal, petal base, calyx, withered floret),
# so no colour attributes or textures are needed.

COLOR_DEFAULTS = {            # linear RGB
    "leaf_color": (0.045, 0.15, 0.028),
    "mark_color": (0.36, 0.5, 0.3),
    "stem_color": (0.13, 0.22, 0.06),
    "flower_color": (0.86, 0.86, 0.8),
    "flower_base_color": (0.8, 0.6, 0.6),
    "calyx_color": (0.2, 0.3, 0.09),
    "withered_color": (0.33, 0.2, 0.09),
}

LEAF_VARIANTS = 2

# Only two materials.  Inside each one, a Color Ramp (constant
# interpolation) picks the colour of a part from the UV's X coordinate:
# every face's UV X is set to the middle of its part's band.
#   material 0  Clover_Leaf   : leaf A | leaf B | leaf mark | stem
#   material 1  Clover_Flower : calyx | petal base | petal | withered
SLOT_LEAF = 0
SLOT_MARK = LEAF_VARIANTS
SLOT_STEM = LEAF_VARIANTS + 1
SLOT_FLOWER = LEAF_VARIANTS + 2
SLOT_FLOWER_BASE = LEAF_VARIANTS + 3
SLOT_CALYX = LEAF_VARIANTS + 4
SLOT_WITHERED = LEAF_VARIANTS + 5


def face_slots(mb):
    """Material slot index for every face (pure Python)."""
    at = mb.attrs
    out = []
    for face, mat, tag in zip(mb.faces, mb.mats, mb.tags):
        n = len(face)

        def avg(name):
            vals = at[name]
            return sum(vals[i] for i in face) / n

        if mat == MAT_LEAF:
            out.append(SLOT_LEAF + min(LEAF_VARIANTS - 1,
                                       int(avg("variation") * LEAF_VARIANTS)))
        elif mat == MAT_FLOWER:
            t = avg("part_t")
            if avg("age") > 0.5:
                out.append(SLOT_WITHERED)
            elif t <= 0.3 + 1e-6:
                out.append(SLOT_CALYX)
            elif t < 0.5:
                out.append(SLOT_FLOWER_BASE)
            else:
                out.append(SLOT_FLOWER)
        else:
            out.append(SLOT_STEM)
    return out


# slot -> (material index, UV x)
SLOT_LAYOUT = {
    SLOT_LEAF: (0, 0.0), SLOT_LEAF + 1: (0, 1.0),   # + mark gradient
    SLOT_MARK: (0, 0.9), SLOT_STEM: (0, 2.5),
    SLOT_CALYX: (1, 0.5), SLOT_FLOWER_BASE: (1, 1.5),
    SLOT_FLOWER: (1, 2.5), SLOT_WITHERED: (1, 3.5),
}
MATERIALS = (
    # name, roughness, UV bands, interpolation, [(ramp position, colour key, variant)]
    # Leaf: band 0 = leaf A -> mark, band 1 = leaf B -> mark (linear
    # gradients, so the white mark has soft edges), band 2 = stem.
    ("Clover_Leaf", 0.45, 3, "LINEAR",
     [(0.05 / 3, "leaf_color", -1), (0.9 / 3, "mark_color", 0),
      (1.05 / 3, "leaf_color", 1), (1.9 / 3, "mark_color", 0),
      (2.05 / 3, "stem_color", 0)]),
    ("Clover_Flower", 0.6, 4, "CONSTANT",
     [(0.0, "calyx_color", 0), (0.25, "flower_base_color", 0),
      (0.5, "flower_color", 0), (0.75, "withered_color", 0)]),
)


def variant_color(color, offset, amount):
    """Lighter (offset > 0) or darker (offset < 0) version of ``color``."""
    import colorsys
    if not offset:
        return tuple(color)
    h, sat, val = colorsys.rgb_to_hsv(*color)
    h = (h + offset * amount * 0.03) % 1.0
    sat = min(1.0, max(0.0, sat * (1.0 - offset * amount * 0.15)))
    val = min(1.0, max(0.0, val * (1.0 + offset * amount * 0.45)))
    return colorsys.hsv_to_rgb(h, sat, val)


def _material(name, roughness, bands, interpolation, stops):
    """Texture Coordinate(UV) -> Separate XYZ -> Math(x / bands)
    -> Color Ramp (constant) -> Principled BSDF."""
    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True  # deprecated (always on) in Blender 5.x
    except (AttributeError, TypeError):
        pass
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (500, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (200, 0)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = roughness
    links.new(bsdf.outputs[0], out.inputs["Surface"])

    coord = nodes.new("ShaderNodeTexCoord")
    coord.location = (-800, 0)
    sep = nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-600, 0)
    div = nodes.new("ShaderNodeMath")
    div.location = (-420, 0)
    div.operation = "DIVIDE"
    div.inputs[1].default_value = float(bands)
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (-240, 0)
    ramp.label = "部位ごとの色"
    links.new(coord.outputs["UV"], sep.inputs[0])
    links.new(sep.outputs["X"], div.inputs[0])
    links.new(div.outputs[0], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    cr = ramp.color_ramp
    cr.interpolation = interpolation
    elements = cr.elements
    elements[0].position = stops[0][0]
    elements[1].position = stops[1][0]
    for pos, _col in stops[2:]:
        elements.new(pos)
    for el, (_pos, col) in zip(sorted(elements, key=lambda e: e.position), stops):
        el.color = (col[0], col[1], col[2], 1.0)
    first = stops[0][1]
    mat.diffuse_color = (first[0], first[1], first[2], 1.0)  # Solid view
    return mat


def make_materials(colors, variation):
    mats = []
    for name, rough, bands, interp, stops in MATERIALS:
        resolved = [(pos, variant_color(colors[key], off, variation))
                    for pos, key, off in stops]
        mats.append(_material(name, rough, bands, interp, resolved))
    return mats


def face_material_uvs(mb):
    """Material index per face and UV per face corner (flat list)."""
    slots = face_slots(mb)
    mat_idx = []
    uvs = []
    for face, slot in zip(mb.faces, slots):
        m, x = SLOT_LAYOUT[slot]
        mat_idx.append(m)
        leaf = slot < LEAF_VARIANTS
        for vi in face:
            u = x + 0.05 + 0.85 * min(1.0, mb.attrs["clover_mask"][vi]) if leaf else x
            uvs.append((u, mb.uvs[vi][1]))
    return mat_idx, uvs


def create_mesh(name, mb):
    """Mesh with two material slots (see ``MATERIALS``)."""
    me = bpy.data.meshes.new(name)
    me.from_pydata(mb.verts, [], mb.faces)
    mat_idx, corner_uvs = face_material_uvs(mb)
    me.polygons.foreach_set("material_index", mat_idx)
    try:
        me.polygons.foreach_set("use_smooth", [True] * len(mb.faces))
    except (AttributeError, TypeError, RuntimeError):
        me.shade_smooth()

    # from_pydata keeps the face / corner order, so corners map 1:1 to loops
    uv_layer = me.uv_layers.new(name="UVMap")
    flat = []
    for uv in corner_uvs:
        flat.extend(uv)
    uv_layer.data.foreach_set("uv", flat)

    me.validate(clean_customdata=False)
    me.update()
    return me


if bpy is not None:

    class MESH_OT_white_clover_add(bpy.types.Operator):
        """シロツメクサ（白詰草）を生成"""
        bl_idname = "mesh.white_clover_add"
        bl_label = "シロツメクサ (White Clover)"
        bl_options = {"REGISTER", "UNDO"}

        seed: IntProperty(name="シード", default=DEFAULTS["seed"], min=0)
        mode: EnumProperty(
            name="モード",
            items=(("SINGLE", "1株", "一株だけ生成"),
                   ("PATCH", "群生", "複数の株を範囲内に散布")),
            default=DEFAULTS["mode"])
        plant_count: IntProperty(name="株数", default=DEFAULTS["plant_count"], min=1, max=200)
        patch_radius: FloatProperty(name="群生の半径", default=DEFAULTS["patch_radius"],
                                    min=0.01, unit="LENGTH")
        scale: FloatProperty(name="全体スケール", default=DEFAULTS["scale"], min=0.01,
                             description="1.0 = 実寸（小葉 約1.4cm）")

        stolon_count: IntProperty(name="ほふく茎の本数", default=DEFAULTS["stolon_count"], min=0, max=16)
        stolon_length: FloatProperty(name="ほふく茎の長さ", default=DEFAULTS["stolon_length"],
                                     min=0.0, unit="LENGTH")
        node_spacing: FloatProperty(name="節の間隔", default=DEFAULTS["node_spacing"],
                                    min=0.005, unit="LENGTH")
        stolon_wander: FloatProperty(name="茎のうねり", default=DEFAULTS["stolon_wander"],
                                     min=0.0, max=1.5)
        stem_curve: FloatProperty(name="茎の曲がり", default=DEFAULTS["stem_curve"],
                                  min=0.0, max=3.0,
                                  description="葉柄・花茎・ほふく茎の曲がりやうねりの強さ")
        center_leaves: IntProperty(name="株元の葉の数", default=DEFAULTS["center_leaves"], min=0, max=30)

        leaflet_length: FloatProperty(name="小葉の長さ", default=DEFAULTS["leaflet_length"],
                                      min=0.001, unit="LENGTH")
        leaflet_width: FloatProperty(name="小葉の幅", default=DEFAULTS["leaflet_width"], min=0.3, max=2.5)
        shape_power: FloatProperty(name="小葉の形（先広がり）", default=DEFAULTS["shape_power"],
                                   min=0.5, max=5.0)
        notch: FloatProperty(name="先端のくぼみ", default=DEFAULTS["notch"], min=0.0, max=0.4)
        leaf_fold: FloatProperty(name="葉の折れ", default=DEFAULTS["leaf_fold"], min=-1.0, max=2.0)
        leaf_curl: FloatProperty(name="葉の反り", default=DEFAULTS["leaf_curl"], min=-1.0, max=1.0)
        leaf_tilt: FloatProperty(name="葉の傾き(度)", default=DEFAULTS["leaf_tilt"], min=0.0, max=80.0)
        petiole_length: FloatProperty(name="葉柄の長さ", default=DEFAULTS["petiole_length"],
                                      min=0.0, unit="LENGTH")
        petiole_random: FloatProperty(name="葉柄のばらつき", default=DEFAULTS["petiole_random"],
                                      min=0.0, max=0.9)
        mark_strength: FloatProperty(name="白い斑の濃さ", default=DEFAULTS["mark_strength"],
                                     min=0.0, max=1.0)
        mark_chance: FloatProperty(name="斑のある株の割合", default=DEFAULTS["mark_chance"],
                                   min=0.0, max=1.0)
        four_leaf_chance: FloatProperty(name="四つ葉の確率", default=DEFAULTS["four_leaf_chance"],
                                        min=0.0, max=1.0)
        five_leaf_chance: FloatProperty(name="五つ葉の確率", default=DEFAULTS["five_leaf_chance"],
                                        min=0.0, max=1.0)

        flower_chance: FloatProperty(name="花の付く確率", default=DEFAULTS["flower_chance"],
                                     min=0.0, max=1.0)
        peduncle_length: FloatProperty(name="花茎の長さ", default=DEFAULTS["peduncle_length"],
                                       min=0.0, unit="LENGTH")
        head_radius: FloatProperty(name="花の半径", default=DEFAULTS["head_radius"],
                                   min=0.001, unit="LENGTH")
        floret_count: IntProperty(name="小花の数", default=DEFAULTS["floret_count"], min=5, max=200)
        wilt: FloatProperty(name="しおれ具合", default=DEFAULTS["wilt"], min=0.0, max=1.0,
                            description="下側の小花が垂れて茶色くなる割合")

        leaf_resolution: IntProperty(name="葉の解像度", default=DEFAULTS["leaf_resolution"], min=0, max=6)
        stem_segments: IntProperty(name="茎の分割数", default=DEFAULTS["stem_segments"], min=3, max=16)
        floret_segments: IntProperty(name="小花の分割数", default=DEFAULTS["floret_segments"], min=3, max=12)
        leaf_color: FloatVectorProperty(name="葉", subtype="COLOR", size=3, min=0.0, max=1.0,
                                        default=COLOR_DEFAULTS["leaf_color"])
        mark_color: FloatVectorProperty(name="葉の白い斑", subtype="COLOR", size=3, min=0.0, max=1.0,
                                        default=COLOR_DEFAULTS["mark_color"])
        stem_color: FloatVectorProperty(name="茎", subtype="COLOR", size=3, min=0.0, max=1.0,
                                        default=COLOR_DEFAULTS["stem_color"])
        flower_color: FloatVectorProperty(name="花びら", subtype="COLOR", size=3, min=0.0, max=1.0,
                                          default=COLOR_DEFAULTS["flower_color"])
        flower_base_color: FloatVectorProperty(name="花びらの根元", subtype="COLOR", size=3,
                                               min=0.0, max=1.0,
                                               default=COLOR_DEFAULTS["flower_base_color"])
        calyx_color: FloatVectorProperty(name="がく", subtype="COLOR", size=3, min=0.0, max=1.0,
                                         default=COLOR_DEFAULTS["calyx_color"])
        withered_color: FloatVectorProperty(name="しおれた花", subtype="COLOR", size=3,
                                            min=0.0, max=1.0,
                                            default=COLOR_DEFAULTS["withered_color"])
        color_variation: FloatProperty(name="葉の色のばらつき", default=0.4, min=0.0, max=1.0,
                                       description="葉ごとに明るさ・色味を少し変える")
        use_materials: BoolProperty(name="マテリアルを作成", default=True)

        def draw(self, context):
            layout = self.layout
            col = layout.column(align=True)
            col.prop(self, "seed")
            col.prop(self, "mode", expand=True)
            if self.mode == "PATCH":
                col.prop(self, "plant_count")
                col.prop(self, "patch_radius")
            col.prop(self, "scale")

            box = layout.box()
            box.label(text="ほふく茎", icon="CURVE_PATH")
            c = box.column(align=True)
            for key in ("stolon_count", "stolon_length", "node_spacing",
                        "stolon_wander", "stem_curve", "center_leaves"):
                c.prop(self, key)

            box = layout.box()
            box.label(text="葉", icon="OUTLINER_OB_FORCE_FIELD")
            c = box.column(align=True)
            for key in ("leaflet_length", "leaflet_width", "shape_power", "notch",
                        "leaf_fold", "leaf_curl", "leaf_tilt", "petiole_length",
                        "petiole_random", "mark_strength", "mark_chance",
                        "four_leaf_chance", "five_leaf_chance"):
                c.prop(self, key)

            box = layout.box()
            box.label(text="花", icon="OUTLINER_OB_POINTCLOUD")
            c = box.column(align=True)
            for key in ("flower_chance", "peduncle_length", "head_radius",
                        "floret_count", "wilt"):
                c.prop(self, key)

            box = layout.box()
            box.label(text="色", icon="COLOR")
            c = box.column(align=True)
            for key in ("leaf_color", "mark_color", "stem_color", "color_variation"):
                c.prop(self, key)
            c.separator()
            for key in ("flower_color", "flower_base_color", "calyx_color", "withered_color"):
                c.prop(self, key)
            c.separator()
            c.prop(self, "use_materials")

            box = layout.box()
            box.label(text="品質", icon="MOD_SUBSURF")
            c = box.column(align=True)
            for key in ("leaf_resolution", "stem_segments", "floret_segments"):
                c.prop(self, key)

        def execute(self, context):
            params = {key: getattr(self, key, DEFAULTS[key]) for key in DEFAULTS}
            mb = build_clover(params)
            me = create_mesh("WhiteClover", mb)
            if self.use_materials:
                colors = {key: tuple(getattr(self, key)) for key in COLOR_DEFAULTS}
                for mat in make_materials(colors, self.color_variation):
                    me.materials.append(mat)

            obj = bpy.data.objects.new("WhiteClover", me)
            context.collection.objects.link(obj)
            obj.location = context.scene.cursor.location
            for o in context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            self.report({"INFO"}, "シロツメクサを生成しました（頂点 %d）" % len(mb.verts))
            return {"FINISHED"}

    class VIEW3D_PT_white_clover(bpy.types.Panel):
        bl_label = "シロツメクサ"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Clover"

        def draw(self, context):
            layout = self.layout
            col = layout.column(align=True)
            op = col.operator(MESH_OT_white_clover_add.bl_idname, text="1株を生成", icon="ADD")
            op.mode = "SINGLE"
            op = col.operator(MESH_OT_white_clover_add.bl_idname, text="群生を生成", icon="PARTICLES")
            op.mode = "PATCH"
            op = col.operator(MESH_OT_white_clover_add.bl_idname, text="花いっぱい", icon="OUTLINER_OB_POINTCLOUD")
            op.mode = "PATCH"
            op.flower_chance = 0.8
            op = col.operator(MESH_OT_white_clover_add.bl_idname, text="四つ葉さがし", icon="VIEWZOOM")
            op.mode = "PATCH"
            op.four_leaf_chance = 0.15
            layout.label(text="生成後 F9 / 左下パネルで調整", icon="INFO")

    def menu_func(self, context):
        self.layout.operator(MESH_OT_white_clover_add.bl_idname,
                             text="シロツメクサ", icon="OUTLINER_OB_FORCE_FIELD")

    classes = (MESH_OT_white_clover_add, VIEW3D_PT_white_clover)

    def register():
        for cls in classes:
            bpy.utils.register_class(cls)
        bpy.types.VIEW3D_MT_mesh_add.append(menu_func)

    def unregister():
        bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
        for cls in reversed(classes):
            bpy.utils.unregister_class(cls)

    if __name__ == "__main__":
        register()

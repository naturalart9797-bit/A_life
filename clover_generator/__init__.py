# SPDX-License-Identifier: GPL-3.0-or-later
"""White Clover (Trifolium repens / シロツメクサ) procedural generator for Blender.

Geometry is produced by the pure-Python ``build_clover`` function (no bpy
needed), and turned into a single mesh object with three material slots:
0 = leaf, 1 = stem (stolon / petiole / peduncle), 2 = flower.

Per-vertex float attributes written to the mesh (usable in shaders):
    clover_mask  white V-shaped "chevron" mark on the leaflets (0..1)
    part_t       position along a tube (0 = base, 1 = tip)
    age          floret age (0 = fresh white, 1 = withered brown)
    variation    random value per leaf / flower head (0..1)
"""

bl_info = {
    "name": "White Clover Generator (シロツメクサ)",
    "author": "A_life",
    "version": (1, 1, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar (N) > Clover  /  Add > Mesh > シロツメクサ",
    "description": "シロツメクサ（白詰草）を手続き的に生成します",
    "category": "Add Mesh",
}

import math
import random

try:
    import bpy
    from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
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
        self.attrs = {name: [] for name in ATTR_NAMES}

    def vert(self, co, uv=(0.0, 0.0), **attrs):
        self.verts.append(co)
        self.uvs.append(uv)
        for name in ATTR_NAMES:
            self.attrs[name].append(float(attrs.get(name, 0.0)))
        return len(self.verts) - 1

    def face(self, idx, mat):
        self.faces.append(tuple(idx))
        self.mats.append(mat)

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

    def chevron(x, y):
        # pale V-shaped band, apex towards the base of the leaflet
        xn = abs(x) / length
        yn = y / length
        centre = 0.30 + 0.75 * xn
        band = math.exp(-((yn - centre) / 0.075) ** 2)
        return band * mark

    base = mb.vert(origin, (0.5, 0.0), variation=variation)
    rings = []
    for j in range(1, r_res + 1):
        f = j / r_res
        ring = []
        for k in range(a_res):
            theta = -theta_max + 2.0 * theta_max * k / (a_res - 1)
            lp = local_point(theta, f)
            # chevron fades out towards the margin
            m = chevron(lp[0], lp[1]) * (1.0 - smoothstep(0.82, 1.0, f))
            uv = (0.5 + lp[0] / (2.0 * length), lp[1] / length)
            ring.append(mb.vert(frame_apply(frame, origin, lp), uv,
                                clover_mask=m, part_t=f, variation=variation))
        rings.append(ring)

    first = rings[0]
    for k in range(a_res - 1):
        mb.face((base, first[k + 1], first[k]), MAT_LEAF)
    for j in range(r_res - 1):
        r0, r1 = rings[j], rings[j + 1]
        for k in range(a_res - 1):
            mb.face((r0[k], r0[k + 1], r1[k + 1], r1[k]), MAT_LEAF)


def add_leaf(mb, rng, p, start, lean, petiole_len, leaflet_len, mark, young=0.0):
    """Petiole + trifoliate (sometimes four / five) leaf blade."""
    lean = v_norm((lean[0], lean[1], 0.0))
    p0 = start
    p1 = v_add(p0, v_add(v_mul(UP, petiole_len * 0.55), v_mul(lean, petiole_len * 0.22)))
    p2 = v_add(p0, v_add(v_mul(UP, petiole_len * 0.88), v_mul(lean, petiole_len * 0.42)))
    p2 = v_add(p2, (rng.uniform(-1, 1) * petiole_len * 0.05,
                    rng.uniform(-1, 1) * petiole_len * 0.05, 0.0))
    steps = 8
    pts = [bezier2(p0, p1, p2, i / steps) for i in range(steps + 1)]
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
    p0 = start
    p1 = v_add(p0, v_add(v_mul(UP, peduncle_len * 0.5), v_mul(lean, peduncle_len * 0.18)))
    p2 = v_add(p0, v_add(v_mul(UP, peduncle_len * 0.95), v_mul(lean, peduncle_len * 0.15)))
    steps = 10
    pts = [bezier2(p0, p1, p2, i / steps) for i in range(steps + 1)]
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
    mark = p["mark_strength"] if rng.random() < p["mark_chance"] else 0.0
    mark *= rng.uniform(0.7, 1.0)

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
    for i in range(max(0, p["center_leaves"] // 3)):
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
        sub = 3
        for k in range(nodes):
            heading += rng.uniform(-1, 1) * p["stolon_wander"]
            step = spacing * rng.uniform(0.8, 1.2)
            direction = (math.cos(heading), math.sin(heading), 0.0)
            for j in range(1, sub + 1):
                q = v_add(pos, v_mul(direction, step * j / sub))
                lift = p["stolon_radius"] * 0.8 * math.sin(math.pi * j / sub) * rng.uniform(0.0, 1.0)
                pts.append((q[0], q[1], p["stolon_radius"] + lift))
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
    "flower_chance": 0.35,
    "peduncle_length": 0.13,
    "peduncle_radius": 0.0009,
    "head_radius": 0.009,
    "floret_count": 70,
    "floret_segments": 5,
    "wilt": 0.3,
    "leaf_resolution": 2,
    "stem_segments": 6,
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

def _set_input(node, names, value):
    for name in names:
        if name in node.inputs:
            node.inputs[name].default_value = value
            return True
    return False


def _socket(nodes, links, value, target):
    if isinstance(value, tuple):
        target.default_value = value if len(value) == 4 else (*value, 1.0)
    else:
        links.new(value, target)


def _mix_rgb(nodes, links, fac, a, b):
    """Colour mix that works with both the new Mix node and legacy MixRGB."""
    try:
        node = nodes.new("ShaderNodeMix")
        node.data_type = "RGBA"
        fac_in = [s for s in node.inputs if s.name == "Factor" and s.type == "VALUE"][0]
        in_a = [s for s in node.inputs if s.name == "A" and s.type == "RGBA"][0]
        in_b = [s for s in node.inputs if s.name == "B" and s.type == "RGBA"][0]
        out = [s for s in node.outputs if s.name == "Result" and s.type == "RGBA"][0]
    except (RuntimeError, IndexError, TypeError):
        node = nodes.new("ShaderNodeMixRGB")
        fac_in, in_a, in_b = node.inputs["Fac"], node.inputs["Color1"], node.inputs["Color2"]
        out = node.outputs["Color"]
    if isinstance(fac, float):
        fac_in.default_value = fac
    else:
        links.new(fac, fac_in)
    _socket(nodes, links, a, in_a)
    _socket(nodes, links, b, in_b)
    return out


def _attr(nodes, name):
    node = nodes.new("ShaderNodeAttribute")
    node.attribute_name = name
    return node.outputs["Fac"]


def _map_range(nodes, links, src, f0, f1, t0, t1):
    node = nodes.new("ShaderNodeMapRange")
    node.clamp = True
    links.new(src, node.inputs["Value"])
    node.inputs["From Min"].default_value = f0
    node.inputs["From Max"].default_value = f1
    node.inputs["To Min"].default_value = t0
    node.inputs["To Max"].default_value = t1
    return node.outputs["Result"]


def _new_material(name, translucency, roughness):
    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True  # deprecated (always on) in Blender 5.x
    except (AttributeError, TypeError):
        pass
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 100)
    _set_input(bsdf, ("Roughness",), roughness)
    trans = nodes.new("ShaderNodeBsdfTranslucent")
    trans.location = (100, -300)
    mix = nodes.new("ShaderNodeMixShader")
    mix.location = (400, 0)
    mix.inputs[0].default_value = translucency
    links.new(bsdf.outputs[0], mix.inputs[1])
    links.new(trans.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])
    try:
        mat.blend_method = "OPAQUE"
    except (AttributeError, TypeError):
        pass
    return mat, nodes, links, bsdf, trans


def get_materials():
    mats = []

    name = "Clover_Leaf"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat, nodes, links, bsdf, trans = _new_material(name, 0.25, 0.42)
        mask = _attr(nodes, "clover_mask")
        var = _attr(nodes, "variation")
        green = _mix_rgb(nodes, links, var, (0.035, 0.13, 0.02), (0.07, 0.19, 0.03))
        col = _mix_rgb(nodes, links, mask, green, (0.32, 0.45, 0.26))
        links.new(col, bsdf.inputs["Base Color"])
        links.new(col, trans.inputs["Color"])
        mat.diffuse_color = (0.05, 0.16, 0.03, 1.0)
    mats.append(mat)

    name = "Clover_Stem"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat, nodes, links, bsdf, trans = _new_material(name, 0.15, 0.5)
        var = _attr(nodes, "variation")
        col = _mix_rgb(nodes, links, var, (0.12, 0.22, 0.06), (0.2, 0.2, 0.07))
        links.new(col, bsdf.inputs["Base Color"])
        links.new(col, trans.inputs["Color"])
        mat.diffuse_color = (0.15, 0.22, 0.07, 1.0)
    mats.append(mat)

    name = "Clover_Flower"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat, nodes, links, bsdf, trans = _new_material(name, 0.3, 0.55)
        part = _attr(nodes, "part_t")
        age = _attr(nodes, "age")
        white_f = _map_range(nodes, links, part, 0.3, 0.45, 0.0, 1.0)
        pink_f = _map_range(nodes, links, part, 0.45, 0.95, 0.35, 0.0)
        petal = _mix_rgb(nodes, links, pink_f, (0.85, 0.85, 0.8), (0.8, 0.5, 0.55))
        fresh = _mix_rgb(nodes, links, white_f, (0.18, 0.3, 0.08), petal)
        col = _mix_rgb(nodes, links, age, fresh, (0.35, 0.22, 0.1))
        links.new(col, bsdf.inputs["Base Color"])
        links.new(col, trans.inputs["Color"])
        mat.diffuse_color = (0.85, 0.85, 0.8, 1.0)
    mats.append(mat)
    return mats


def create_mesh(name, mb):
    me = bpy.data.meshes.new(name)
    me.from_pydata(mb.verts, [], mb.faces)
    me.polygons.foreach_set("material_index", mb.mats)
    try:
        me.polygons.foreach_set("use_smooth", [True] * len(mb.faces))
    except (AttributeError, TypeError, RuntimeError):
        me.shade_smooth()

    uv_layer = me.uv_layers.new(name="UVMap")
    loop_vi = [0] * len(me.loops)
    me.loops.foreach_get("vertex_index", loop_vi)
    flat = []
    for vi in loop_vi:
        flat.extend(mb.uvs[vi])
    uv_layer.data.foreach_set("uv", flat)

    for attr_name in ATTR_NAMES:
        attr = me.attributes.new(attr_name, "FLOAT", "POINT")
        attr.data.foreach_set("value", mb.attrs[attr_name])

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
                        "stolon_wander", "center_leaves"):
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
            box.label(text="品質", icon="MOD_SUBSURF")
            c = box.column(align=True)
            for key in ("leaf_resolution", "stem_segments", "floret_segments", "use_materials"):
                c.prop(self, key)

        def execute(self, context):
            params = {key: getattr(self, key, DEFAULTS[key]) for key in DEFAULTS}
            mb = build_clover(params)
            me = create_mesh("WhiteClover", mb)
            if self.use_materials:
                for mat in get_materials():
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

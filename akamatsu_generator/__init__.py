# SPDX-License-Identifier: GPL-3.0-or-later
"""アカマツ (Japanese red pine, Pinus densiflora) procedural generator for Blender."""

bl_info = {
    "name": "Akamatsu Generator (アカマツ生成)",
    "author": "A_life",
    "version": (1, 1, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar (N) > アカマツ  /  Add > Mesh > アカマツ",
    "description": "アカマツ(赤松)の木・林をプロシージャルに生成します。背景用の軽量な葉の塊モード付き",
    "category": "Add Mesh",
}

import math
import random

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    if e1 == e0:
        return 1.0 if x >= e1 else 0.0
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def any_perpendicular(v):
    other = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(other).normalized()


def rotate(v, axis, angle):
    return Matrix.Rotation(angle, 3, axis) @ v


class SmoothNoise:
    """Cheap, seedable 1D smooth noise made from a few sines (one per axis)."""

    def __init__(self, rng, octaves=3):
        self.terms = []
        for _ in range(3):
            axis_terms = []
            for o in range(octaves):
                freq = (1.3 + rng.random()) * (2.0 ** o)
                axis_terms.append((freq, rng.random() * math.tau, 1.0 / (1.6 ** o)))
            self.terms.append(axis_terms)

    def __call__(self, t):
        return Vector([sum(a * math.sin(f * t * math.tau + p) for f, p, a in axis)
                       for axis in self.terms])


# ---------------------------------------------------------------------------
# Geometry builder
# ---------------------------------------------------------------------------

class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.uvs = []        # one (u, v) list per face, matching face vertex order
        self.mat = []        # material index per face
        self.attr = []       # float attribute per vertex
        self.smooth = []

    def add_tube(self, points, radii, sides, attr_fn, irregular=None, cap_base=False):
        """Sweep a ring along `points` with parallel-transported frames."""
        n = len(points)
        if n < 2:
            return
        tangents = []
        for i in range(n):
            if i == 0:
                t = points[1] - points[0]
            elif i == n - 1:
                t = points[-1] - points[-2]
            else:
                t = points[i + 1] - points[i - 1]
            tangents.append(t.normalized())

        normal = any_perpendicular(tangents[0])
        base = len(self.verts)
        circumference = math.tau * max(radii[0], 1e-4)
        arc = 0.0
        vcoord = []
        for i in range(n):
            if i > 0:
                prev_t, t = tangents[i - 1], tangents[i]
                axis = prev_t.cross(t)
                if axis.length > 1e-6:
                    ang = prev_t.angle(t)
                    normal = rotate(normal, axis.normalized(), ang)
                arc += (points[i] - points[i - 1]).length
            binormal = tangents[i].cross(normal)
            vcoord.append(arc)
            a_val = attr_fn(points[i], i / (n - 1))
            for s in range(sides):
                ang = s / sides * math.tau
                r = radii[i]
                if irregular is not None:
                    r *= irregular(ang, i / (n - 1))
                off = normal * (math.cos(ang) * r) + binormal * (math.sin(ang) * r)
                self.verts.append(points[i] + off)
                self.attr.append(a_val)

        uscale = circumference
        for i in range(n - 1):
            for s in range(sides):
                s2 = (s + 1) % sides
                a = base + i * sides + s
                b = base + i * sides + s2
                c = base + (i + 1) * sides + s2
                d = base + (i + 1) * sides + s
                self.faces.append((a, b, c, d))
                u0 = s / sides * uscale
                u1 = (s + 1) / sides * uscale
                self.uvs.append(((u0, vcoord[i]), (u1, vcoord[i]),
                                 (u1, vcoord[i + 1]), (u0, vcoord[i + 1])))
                self.mat.append(0)
                self.smooth.append(True)

        # Close the tip with a fan.
        tip = len(self.verts)
        self.verts.append(points[-1] + tangents[-1] * radii[-1] * 0.5)
        self.attr.append(self.attr[-1])
        last = base + (n - 1) * sides
        for s in range(sides):
            s2 = (s + 1) % sides
            self.faces.append((last + s, last + s2, tip))
            u0 = s / sides * uscale
            u1 = (s + 1) / sides * uscale
            self.uvs.append(((u0, arc), (u1, arc), ((u0 + u1) * 0.5, arc + radii[-1])))
            self.mat.append(0)
            self.smooth.append(True)

        if cap_base:
            center = len(self.verts)
            self.verts.append(points[0].copy())
            self.attr.append(self.attr[base])
            for s in range(sides):
                s2 = (s + 1) % sides
                self.faces.append((base + s2, base + s, center))
                self.uvs.append(((0, 0), (0, 0), (0, 0)))
                self.mat.append(0)
                self.smooth.append(True)

    def add_triangle(self, a, b, c, attr_val, mat_index):
        i = len(self.verts)
        self.verts.extend((a, b, c))
        self.attr.extend((attr_val, attr_val, attr_val))
        self.faces.append((i, i + 1, i + 2))
        self.uvs.append(((0.0, 0.0), (1.0, 0.0), (0.5, 1.0)))
        self.mat.append(mat_index)
        self.smooth.append(False)

    def to_mesh(self, name, attr_name):
        me = bpy.data.meshes.new(name)
        me.from_pydata([tuple(v) for v in self.verts], [], self.faces)
        uv_layer = me.uv_layers.new(name="UVMap")
        flat_uv = [c for face in self.uvs for uv in face for c in uv]
        uv_layer.data.foreach_set("uv", flat_uv)
        me.polygons.foreach_set("material_index", self.mat)
        me.polygons.foreach_set("use_smooth", self.smooth)
        attr = me.attributes.new(attr_name, 'FLOAT', 'POINT')
        attr.data.foreach_set("value", self.attr)
        me.update()
        return me


# ---------------------------------------------------------------------------
# Tree model
# ---------------------------------------------------------------------------

class Branch:
    __slots__ = ("points", "radii", "level", "length")

    def __init__(self, points, radii, level, length):
        self.points = points
        self.radii = radii
        self.level = level
        self.length = length


class AkamatsuTree:
    def __init__(self, p):
        self.p = p
        self.rng = random.Random(p.seed)
        self.branches = []
        self.tufts = []          # (position, direction, scale)
        self.garden = p.style == 'GARDEN'
        self.clump = getattr(p, 'foliage_mode', 'CLUMP') == 'CLUMP'
        self.clump_size = p.clump_size

    # -- trunk --------------------------------------------------------------
    def build_trunk(self):
        p, rng = self.p, self.rng
        H = p.height
        steps = max(16, int(H * 3))
        lean = math.radians(p.lean)
        phi = math.radians(p.lean_direction)
        lean_dir = Vector((math.cos(phi), math.sin(phi), 0.0))
        noise = SmoothNoise(rng)
        seg = H / steps

        pts = [Vector((0.0, 0.0, 0.0))]
        pos = Vector((0.0, 0.0, 0.0))
        for i in range(1, steps + 1):
            t = i / steps
            # Lean strongest near the base, the top turns back toward the sky.
            a = lean * (1.0 - 0.65 * t)
            d = (lean_dir * math.sin(a) + UP * math.cos(a))
            wig = noise(t * 0.9) * (p.trunk_bend * 0.35)
            wig.z = 0.0
            d = (d + wig).normalized()
            pos = pos + d * seg
            pts.append(pos.copy())

        R = p.trunk_radius
        radii = []
        for i in range(len(pts)):
            t = i / (len(pts) - 1)
            r = R * (1.0 - 0.88 * t) ** 0.85
            flare = R * 0.55 * math.exp(-t * H / (R * 3.0 + 0.3))
            radii.append(max(r + flare, 0.01))

        k = rng.random() * math.tau

        def irregular(ang, t):
            # Root buttresses + lumpy plated bark on the lower trunk.
            butt = 0.18 * math.exp(-t * H / (R * 4.0 + 0.4)) * max(0.0, math.sin(ang * 5 + k)) ** 2
            lump = 0.04 * math.sin(ang * 3 + t * 23.0 + k) * math.sin(t * 41.0 + ang * 2)
            return 1.0 + butt + lump

        self.trunk = Branch(pts, radii, 0, H)
        self.trunk_irregular = irregular
        return self.trunk

    def sample(self, branch, t):
        """Position, tangent and radius at parameter t (0..1) along a branch."""
        pts, radii = branch.points, branch.radii
        f = t * (len(pts) - 1)
        i = min(int(f), len(pts) - 2)
        u = f - i
        pos = pts[i].lerp(pts[i + 1], u)
        tan = (pts[i + 1] - pts[i]).normalized()
        rad = lerp(radii[i], radii[i + 1], u)
        return pos, tan, rad

    # -- generic branch growth ---------------------------------------------
    def grow(self, start, direction, length, radius, level, droop, upturn, flat=False):
        p, rng = self.p, self.rng
        seg_len = max(0.06, min(0.35, length / 8.0))
        steps = max(3, int(length / seg_len))
        seg = length / steps
        d = direction.normalized()
        pts = [start - d * radius * 0.6]
        pos = start.copy()
        noise = SmoothNoise(rng, 2)
        wiggle = 0.12 + 0.18 * p.trunk_bend
        radii = [radius]
        for i in range(1, steps + 1):
            t = i / steps
            w = noise(t * 0.8 * max(1.0, length)) * wiggle * 0.25
            if flat:
                w.z *= 0.2
            # Gravity pulls the middle down, light lifts the tip.
            d = d + w + UP * (-droop * 0.10 * (1.0 - t) + upturn * 0.16 * t * t)
            if flat:
                d.z *= 0.55
            d.normalize()
            pos = pos + d * seg
            pts.append(pos.copy())
            radii.append(max(radius * (1.0 - 0.85 * t), 0.0035 if level > 1 else 0.006))
        br = Branch(pts, radii, level, length)
        self.branches.append(br)
        return br

    # -- crown --------------------------------------------------------------
    def build_crown(self):
        p, rng = self.p, self.rng
        H = p.height
        trunk = self.trunk
        cs = p.crown_start
        n_primary = p.branch_count
        longest = p.branch_length * H
        golden = math.radians(137.5)

        # Co-dominant leaders: typical irregular, umbrella-like Akamatsu crown.
        for f in range(p.leaders):
            t = lerp(cs + 0.15, 0.85, (f + 0.5) / max(1, p.leaders)) + rng.uniform(-0.04, 0.04)
            pos, tan, rad = self.sample(trunk, t)
            az = rng.random() * math.tau
            side = Vector((math.cos(az), math.sin(az), 0.0))
            d = (tan + side * rng.uniform(0.5, 0.9)).normalized()
            L = (1.0 - t) * H * rng.uniform(0.75, 1.0) + longest * 0.3
            br = self.grow(pos, d, L, rad * 0.75, 1, 0.0, 0.8)
            self.add_side_branches(br, level=2, count=max(3, p.sub_branches))

        # Pseudo-whorls of primaries.
        whorl_size = 2 if self.garden else 3
        n_whorls = max(1, int(math.ceil(n_primary / whorl_size)))
        made = 0
        for w in range(n_whorls):
            u = (w + rng.uniform(-0.3, 0.3)) / max(1, n_whorls - 1) if n_whorls > 1 else 0.5
            u = max(0.0, min(1.0, u))
            t = lerp(cs, 0.97, u)
            pos, tan, rad = self.sample(trunk, t)
            base_az = w * golden + rng.uniform(-0.4, 0.4)
            in_whorl = min(whorl_size + rng.choice((-1, 0, 0, 1)), n_primary - made)
            for k in range(max(1, in_whorl)):
                if made >= n_primary:
                    break
                made += 1
                az = base_az + k * math.tau / max(1, in_whorl) + rng.uniform(-0.35, 0.35)
                horiz = Vector((math.cos(az), math.sin(az), 0.0))
                # Lower branches droop, higher ones rise; flat top keeps upper branches long.
                elev = lerp(-p.branch_droop * 20.0, 30.0 + 30.0 * (1.0 - p.crown_flatness), u ** 1.1)
                if self.garden:
                    elev = lerp(-5.0, 15.0, u)
                elev = math.radians(elev + rng.uniform(-8, 8))
                d = horiz * math.cos(elev) + UP * math.sin(elev)
                shape = 1.0 - (u ** 2.2) * (1.0 - p.crown_flatness)
                shape *= 0.75 + 0.25 * min(1.0, u * 3.0)
                L = max(0.4, longest * shape * rng.uniform(0.75, 1.15))
                r = min(rad * 0.55, max(0.015, p.trunk_radius * 0.35 * (L / max(longest, 0.01)) ** 0.7))
                br = self.grow(pos + horiz * rad * 0.3, d, L, r, 1,
                               p.branch_droop, p.branch_upturn, flat=self.garden)
                self.add_side_branches(br, level=2, count=p.sub_branches)

        # Dead stubs on the bare lower trunk.
        if p.dead_stubs > 0:
            for _ in range(p.dead_stubs):
                t = rng.uniform(0.15, cs * 0.95)
                pos, tan, rad = self.sample(trunk, t)
                az = rng.random() * math.tau
                horiz = Vector((math.cos(az), math.sin(az), 0.0))
                d = (horiz + UP * rng.uniform(-0.3, 0.2)).normalized()
                L = rng.uniform(0.15, 0.6) * (H / 12.0)
                self.grow(pos, d, L, rad * rng.uniform(0.12, 0.2), 9, 0.3, 0.0)

    def add_side_branches(self, parent, level, count):
        p, rng = self.p, self.rng
        if level > 3 or count <= 0:
            self.add_tufts(parent)
            return
        side_sign = rng.choice((-1.0, 1.0))
        for k in range(count):
            # Spread toward the outer part of the branch: inner pine wood is bare.
            u = lerp(0.25, 0.95, (k + rng.uniform(0.2, 0.8)) / count)
            pos, tan, rad = self.sample(parent, u)
            side = tan.cross(UP)
            if side.length < 1e-4:
                side = any_perpendicular(tan)
            side.normalize()
            side_sign = -side_sign
            ang = math.radians(rng.uniform(35, 65))
            d = tan * math.cos(ang) + side * (side_sign * math.sin(ang))
            d += UP * rng.uniform(0.0, 0.25 if not self.garden else 0.05)
            L = parent.length * (0.5 if level == 2 else 0.45) * (1.0 - 0.45 * u) * rng.uniform(0.75, 1.15)
            if L < p.needle_length * 2.5:
                continue
            br = self.grow(pos, d, L, max(rad * 0.6, 0.004), level,
                           p.branch_droop * 0.5, p.branch_upturn, flat=True)
            next_count = max(0, p.sub_branches // 2) if level == 2 else 0
            if level >= 3 or next_count == 0 or L < 0.45:
                self.add_tufts(br)
            else:
                self.add_side_branches(br, level + 1, next_count)
        self.add_tufts(parent, tip_only=True)


    def add_tufts(self, branch, tip_only=False):
        p, rng = self.p, self.rng
        if branch.level == 9:
            return
        extent = p.foliage_extent
        if self.clump:
            spacing = self.clump_size * 1.1 / max(0.05, p.foliage_density)
        else:
            spacing = p.needle_length * (1.6 if not self.garden else 1.0) / max(0.05, p.foliage_density)
        start = 1.0 - extent if not tip_only else 0.85
        span = branch.length * (1.0 - start)
        n = max(1, int(span / spacing))
        for i in range(n):
            u = start + (1.0 - start) * (i + rng.uniform(0.0, 1.0)) / n
            pos, tan, rad = self.sample(branch, min(u, 1.0))
            scale = lerp(0.7, 1.1, u) * rng.uniform(0.85, 1.15)
            self.tufts.append((pos, tan, scale))
        pos, tan, rad = self.sample(branch, 1.0)
        self.tufts.append((pos, tan, 1.15))

    # -- build mesh -----------------------------------------------------------
    def build(self):
        p = self.p
        self.build_trunk()
        self.build_crown()

        bark = MeshBuilder()
        H = p.height
        red_lo = p.red_bark_height - 0.12
        red_hi = p.red_bark_height + 0.08

        def trunk_attr(pos, t):
            return smoothstep(red_lo, red_hi, pos.z / H)

        bark.add_tube(self.trunk.points, self.trunk.radii, p.trunk_sides, trunk_attr,
                      irregular=self.trunk_irregular, cap_base=True)
        for br in self.branches:
            # Fine twigs are hidden inside the foliage clumps: skip them to save polygons.
            if self.clump and p.make_needles and br.level >= 3:
                continue
            sides = max(3, p.branch_sides if br.level <= 1 else p.branch_sides - 2)
            if br.level == 9:
                bark.add_tube(br.points, br.radii, 4, lambda pos, t: 0.0)
            else:
                bark.add_tube(br.points, br.radii, sides,
                              lambda pos, t: max(0.6, smoothstep(red_lo, red_hi, pos.z / H)))

        needles = MeshBuilder()
        if p.make_needles:
            if self.clump:
                self.build_clumps(needles)
            else:
                self.build_needles(needles)
        return bark, needles

    def build_clumps(self, mb):
        """Low-poly foliage for background trees.

        Each clump is a small flattened core plus a starburst of long,
        upward-splaying spikes (needle bundles).  From a distance this reads
        as a fluffy pine tuft with a jagged, needle-like silhouette, at a
        fraction of the polygon count of real needles.
        """
        p, rng = self.p, self.rng
        core_v, core_f = ICOSPHERE
        size0 = self.clump_size
        n_spikes = p.clump_spikes
        flat = 0.42 if not self.garden else 0.32
        for pos, tan, scale in self.tufts:
            var = rng.random()
            size = size0 * scale * rng.uniform(0.75, 1.25)
            fwd = Vector((tan.x, tan.y, 0.0))
            if fwd.length < 1e-4:
                fwd = Vector((1.0, 0.0, 0.0))
            fwd.normalize()
            fwd = rotate(fwd, UP, rng.uniform(-0.6, 0.6))
            side = UP.cross(fwd).normalized()
            rl, rw, rh = size * 1.2, size, size * flat
            center = pos + UP * (rh * 0.3)

            def place(x, y, z):
                return center + fwd * x + side * y + UP * z

            # Dark inner core keeps the clump opaque.
            base = len(mb.verts)
            for v in core_v:
                j = rng.uniform(0.75, 1.15) * 0.62
                z = v.z * rh * j
                mb.verts.append(place(v.x * rl * j, v.y * rw * j, z * (0.6 if z < 0 else 1.0)))
                mb.attr.append(0.12 + 0.3 * (v.z * 0.5 + 0.5) + 0.2 * var)
            for f in core_f:
                mb.faces.append(tuple(base + i for i in f))
                mb.uvs.append(((0.0, 0.0), (1.0, 0.0), (0.5, 1.0)))
                mb.mat.append(1)
                mb.smooth.append(True)

            # Starburst of needle bundles, splaying outward and upward.
            for _ in range(n_spikes):
                az = rng.random() * math.tau
                el = max(-0.35, min(1.2, rng.gauss(0.35, 0.4)))
                dx, dy, dz = math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el)
                out = (fwd * (dx * rl) + side * (dy * rw) + UP * (dz * rh * 1.6))
                L = out.length * rng.uniform(0.85, 1.2)
                out.normalize()
                root = place(dx * rl * 0.25, dy * rw * 0.25, dz * rh * 0.2)
                sv = out.cross(UP)
                if sv.length < 1e-3:
                    sv = side.copy()
                sv = sv.normalized() * (size * rng.uniform(0.14, 0.22))
                tip = root + out * L
                i = len(mb.verts)
                mb.verts.extend((root - sv, root + sv, tip))
                lo_v = 0.15 + 0.2 * var
                hi_v = min(1.0, 0.55 + 0.25 * (dz * 0.5 + 0.5) + 0.25 * var)
                mb.attr.extend((lo_v, lo_v, hi_v))
                mb.faces.append((i, i + 1, i + 2))
                mb.uvs.append(((0.0, 0.0), (1.0, 0.0), (0.5, 1.0)))
                mb.mat.append(1)
                mb.smooth.append(False)

    def build_needles(self, mb):
        p, rng = self.p, self.rng
        nl = p.needle_length
        count = p.needles_per_tuft
        width = nl * 0.045
        for pos, tan, scale in self.tufts:
            var = rng.random()
            axis = (tan + UP * (0.5 if self.garden else 0.35)).normalized()
            perp = any_perpendicular(axis)
            # Each tuft is a small fan of young shoots ("candles"), each one a
            # bottle-brush of paired needles: this is what gives Akamatsu its
            # soft, cloud-like foliage clumps.
            n_shoots = max(1, p.shoots_per_tuft)
            for s in range(n_shoots):
                spin0 = rng.random() * math.tau
                splay0 = math.radians(rng.uniform(5, 55) if s else rng.uniform(0, 12))
                sd = axis * math.cos(splay0) + rotate(perp, axis, spin0) * math.sin(splay0)
                if self.garden:
                    sd.z *= 0.35
                sd = (sd + UP * 0.25).normalized()
                sperp = any_perpendicular(sd)
                shoot_len = nl * 1.8 * scale * rng.uniform(0.7, 1.1)
                for k in range(count):
                    along = (k + rng.random()) / count
                    base = pos + sd * (shoot_len * along)
                    spin = rng.random() * math.tau
                    # Older needles splay wide; those near the shoot tip point forward.
                    splay = math.radians(lerp(60.0, 22.0, along) + rng.uniform(-10, 10))
                    radial = rotate(sperp, sd, spin)
                    d = sd * math.cos(splay) + radial * math.sin(splay)
                    d += UP * 0.12
                    d.normalize()
                    length = nl * scale * rng.uniform(0.8, 1.1)
                    tip = base + d * length
                    side = d.cross(radial)
                    if side.length < 1e-5:
                        side = any_perpendicular(d)
                    side = side.normalized() * (width * 0.5)
                    mb.add_triangle(base - side, base + side, tip, var, 1)


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------

def _mix_color_node(nodes, links, fac_socket, a_socket, b_socket, x, y):
    """Color mix that works with both the new Mix node and the legacy MixRGB."""
    try:
        node = nodes.new("ShaderNodeMix")
        node.data_type = 'RGBA'
        ins = [s for s in node.inputs if s.type == 'RGBA']
        fac_in = next(s for s in node.inputs if s.name == "Factor" and s.type == 'VALUE')
        out = next(s for s in node.outputs if s.type == 'RGBA')
        a_in, b_in = ins[0], ins[1]
    except Exception:
        node = nodes.new("ShaderNodeMixRGB")
        fac_in, a_in, b_in = node.inputs[0], node.inputs[1], node.inputs[2]
        out = node.outputs[0]
    node.location = (x, y)
    for sock, src in ((fac_in, fac_socket), (a_in, a_socket), (b_in, b_socket)):
        if isinstance(src, (tuple, list)):
            sock.default_value = src
        elif isinstance(src, float):
            sock.default_value = src
        else:
            links.new(src, sock)
    return out


def _ramp(nodes, links, src, stops, x, y):
    node = nodes.new("ShaderNodeValToRGB")
    node.location = (x, y)
    els = node.color_ramp.elements
    els[0].position, els[0].color = stops[0]
    els[1].position, els[1].color = stops[-1]
    for pos, col in stops[1:-1]:
        e = els.new(pos)
        e.color = col
    links.new(src, node.inputs[0])
    return node.outputs[0]


def make_bark_material(name):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (0.45, 0.2, 0.1, 1.0)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (600, 0)
    bsdf.inputs["Roughness"].default_value = 0.85
    links.new(bsdf.outputs[0], out.inputs[0])

    uv = nodes.new("ShaderNodeTexCoord")
    uv.location = (-1200, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-1000, 0)
    mapping.inputs["Scale"].default_value = (1.0, 0.45, 1.0)
    links.new(uv.outputs["UV"], mapping.inputs[0])

    # Plates: stretched Voronoi gives the furrowed, plated grey bark.
    vor = nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-780, 150)
    vor.inputs["Scale"].default_value = 9.0
    try:
        vor.feature = 'DISTANCE_TO_EDGE'
    except Exception:
        pass
    links.new(mapping.outputs[0], vor.inputs["Vector"])

    noise = nodes.new("ShaderNodeTexNoise")
    noise.location = (-780, -150)
    noise.inputs["Scale"].default_value = 18.0
    noise.inputs["Detail"].default_value = 8.0
    links.new(mapping.outputs[0], noise.inputs["Vector"])

    attr = nodes.new("ShaderNodeAttribute")
    attr.location = (-780, -420)
    attr.attribute_name = "pine_bark"

    cracks = _ramp(nodes, links, vor.outputs["Distance"],
                   [(0.0, (0.02, 0.015, 0.01, 1)), (0.08, (0.12, 0.09, 0.07, 1)),
                    (1.0, (0.28, 0.22, 0.18, 1))], -520, 250)
    flakes = _ramp(nodes, links, noise.outputs["Fac"],
                   [(0.3, (0.30, 0.08, 0.03, 1)), (0.55, (0.52, 0.17, 0.06, 1)),
                    (0.75, (0.66, 0.30, 0.13, 1))], -520, -50)

    # Blend grey lower trunk -> orange-red upper trunk, with ragged transition.
    blend = nodes.new("ShaderNodeMath")
    blend.operation = 'ADD'
    blend.location = (-300, -350)
    links.new(attr.outputs["Fac"], blend.inputs[0])
    nscale = nodes.new("ShaderNodeMath")
    nscale.operation = 'MULTIPLY_ADD'
    nscale.location = (-500, -300)
    links.new(noise.outputs["Fac"], nscale.inputs[0])
    nscale.inputs[1].default_value = 0.6
    nscale.inputs[2].default_value = -0.3
    links.new(nscale.outputs[0], blend.inputs[1])
    clamp = nodes.new("ShaderNodeClamp")
    clamp.location = (-120, -350)
    links.new(blend.outputs[0], clamp.inputs[0])

    color = _mix_color_node(nodes, links, clamp.outputs[0], cracks, flakes, 150, 50)
    links.new(color, bsdf.inputs["Base Color"])

    bump = nodes.new("ShaderNodeBump")
    bump.location = (350, -250)
    bump.inputs["Strength"].default_value = 0.6
    links.new(vor.outputs["Distance"], bump.inputs["Height"])
    links.new(bump.outputs[0], bsdf.inputs["Normal"])
    return mat


def make_needle_material(name):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (0.1, 0.28, 0.06, 1.0)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (300, 0)
    bsdf.inputs["Roughness"].default_value = 0.45
    links.new(bsdf.outputs[0], out.inputs[0])
    attr = nodes.new("ShaderNodeAttribute")
    attr.location = (-300, 0)
    attr.attribute_name = "pine_bark"   # per-tuft random value lives in the same attribute
    col = _ramp(nodes, links, attr.outputs["Fac"],
                [(0.0, (0.03, 0.09, 0.02, 1)), (0.5, (0.09, 0.24, 0.05, 1)),
                 (1.0, (0.30, 0.52, 0.10, 1))], 0, 0)
    links.new(col, bsdf.inputs["Base Color"])
    return mat


def get_material(name, maker):
    """Reuse an existing material so many trees share one (and user edits survive)."""
    mat = bpy.data.materials.get(name)
    return mat if mat is not None else maker(name)


def _build_icosphere(subdiv=1):
    t = (1.0 + 5 ** 0.5) / 2.0
    verts = [Vector(v).normalized() for v in (
        (-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0),
        (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
        (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1))]
    faces = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
             (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
             (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
             (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    for _ in range(subdiv):
        cache = {}

        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                verts.append((verts[a] + verts[b]).normalized())
                cache[key] = len(verts) - 1
            return cache[key]

        new_faces = []
        for a, b, c in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            new_faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        faces = new_faces
    return verts, faces


ICOSPHERE = _build_icosphere(0)


def create_tree_object(context, p, collection, location, name="Akamatsu", materials=None):
    tree = AkamatsuTree(p)
    bark, needles = tree.build()
    bark_mat, needle_mat = materials if materials else (None, None)

    if p.separate_foliage and needles.faces:
        me = bark.to_mesh(name, "pine_bark")
        if bark_mat:
            me.materials.append(bark_mat)
        obj = bpy.data.objects.new(name, me)
        collection.objects.link(obj)
        obj.location = location
        for i in range(len(needles.mat)):
            needles.mat[i] = 0
        nme = needles.to_mesh(name + "_Foliage", "pine_bark")
        if needle_mat:
            nme.materials.append(needle_mat)
        nobj = bpy.data.objects.new(name + "_Foliage", nme)
        collection.objects.link(nobj)
        nobj.parent = obj
        faces = len(bark.faces) + len(needles.faces)
    else:
        merged = bark
        off = len(merged.verts)
        merged.verts.extend(needles.verts)
        merged.attr.extend(needles.attr)
        merged.faces.extend(tuple(i + off for i in f) for f in needles.faces)
        merged.uvs.extend(needles.uvs)
        merged.mat.extend(needles.mat)
        merged.smooth.extend(needles.smooth)
        me = merged.to_mesh(name, "pine_bark")
        if bark_mat:
            me.materials.append(bark_mat)
            me.materials.append(needle_mat)
        obj = bpy.data.objects.new(name, me)
        collection.objects.link(obj)
        obj.location = location
        faces = len(merged.faces)
    return obj, faces


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class AkamatsuTreeProps:
    style: EnumProperty(
        name="スタイル",
        items=(
            ('NATURAL', "自然樹形", "山や公園に生える、層状の葉の塊をもつ樹形"),
            ('GARDEN', "庭木(仕立て)", "枝先に平たい葉の雲(玉)をつくる日本庭園風"),
        ),
        default='NATURAL',
    )
    seed: IntProperty(name="シード", default=7, min=0)
    height: FloatProperty(name="樹高", default=12.0, min=1.0, max=60.0, unit='LENGTH')
    trunk_radius: FloatProperty(name="幹の太さ(半径)", default=0.2, min=0.02, max=2.0, unit='LENGTH')
    lean: FloatProperty(name="傾き(度)", default=8.0, min=0.0, max=60.0)
    lean_direction: FloatProperty(name="傾く方向(度)", default=30.0, min=0.0, max=360.0)
    trunk_bend: FloatProperty(name="幹の曲がり", default=0.5, min=0.0, max=2.0)
    leaders: IntProperty(name="主幹の分かれ", default=1, min=0, max=4,
                         description="樹冠部で上に伸びる副主幹の数")
    crown_start: FloatProperty(name="枝下高(比率)", default=0.42, min=0.05, max=0.9,
                               description="枝が始まる高さ(樹高に対する比率)")
    crown_flatness: FloatProperty(name="樹冠の平たさ", default=0.2, min=0.0, max=1.0,
                                  description="大きいほど上部の枝も長く、傘状の樹冠になります")
    branch_count: IntProperty(name="主枝の数", default=26, min=1, max=60)
    branch_length: FloatProperty(name="主枝の長さ(比率)", default=0.24, min=0.05, max=1.0)
    branch_droop: FloatProperty(name="枝の垂れ", default=0.4, min=0.0, max=2.0)
    branch_upturn: FloatProperty(name="枝先の反り上がり", default=0.7, min=0.0, max=2.0)
    sub_branches: IntProperty(name="小枝の数", default=6, min=0, max=20)
    dead_stubs: IntProperty(name="枯れ枝の跡", default=4, min=0, max=40)
    red_bark_height: FloatProperty(name="赤い樹皮の始まり", default=0.35, min=0.0, max=1.0,
                                   description="これより上の幹が赤褐色になります(樹高比)")

    make_needles: BoolProperty(name="葉を生成", default=True)
    foliage_mode: EnumProperty(
        name="葉の作り方",
        items=(
            ('CLUMP', "葉の塊(軽量)", "緑の塊とトゲ状の縁で葉を表現。背景・林向き"),
            ('NEEDLE', "針葉(詳細)", "針葉を1本ずつ生成。近景向き(重い)"),
        ),
        default='CLUMP',
    )
    clump_size: FloatProperty(name="葉の塊の大きさ", default=0.8, min=0.05, max=5.0, unit='LENGTH')
    clump_spikes: IntProperty(name="房の針の数", default=28, min=0, max=120,
                              description="葉の塊から放射状に伸びる針葉束(三角形)の数。輪郭が松らしくなります")
    needle_length: FloatProperty(name="針葉の長さ", default=0.13, min=0.02, max=0.5, unit='LENGTH')
    needles_per_tuft: IntProperty(name="新梢あたりの針葉数", default=16, min=3, max=120)
    shoots_per_tuft: IntProperty(name="房あたりの新梢数", default=4, min=1, max=12,
                                 description="葉の房を構成する若い枝(新梢)の数")
    foliage_density: FloatProperty(name="葉の密度", default=0.9, min=0.1, max=4.0)
    foliage_extent: FloatProperty(name="葉の付く範囲", default=0.65, min=0.05, max=1.0,
                                  description="枝先からどこまで葉が付くか(枝の長さに対する比率)")

    trunk_sides: IntProperty(name="幹の分割数", default=12, min=5, max=64)
    branch_sides: IntProperty(name="枝の分割数", default=6, min=3, max=32)
    make_materials: BoolProperty(name="マテリアルを作成", default=True)
    separate_foliage: BoolProperty(name="葉を別オブジェクトに", default=False)

    def draw_tree_props(self, layout):
        layout.use_property_split = True
        layout.use_property_decorate = False
        col = layout.column()
        col.prop(self, "style")
        col.prop(self, "seed")
        box = layout.box()
        box.label(text="幹", icon='MESH_CYLINDER')
        for k in ("height", "trunk_radius", "lean", "lean_direction", "trunk_bend",
                  "leaders", "red_bark_height", "dead_stubs"):
            box.prop(self, k)
        box = layout.box()
        box.label(text="枝・樹冠", icon='CURVE_DATA')
        for k in ("crown_start", "crown_flatness", "branch_count", "branch_length",
                  "branch_droop", "branch_upturn", "sub_branches"):
            box.prop(self, k)
        box = layout.box()
        box.label(text="葉", icon='PARTICLES')
        box.prop(self, "make_needles")
        sub = box.column()
        sub.active = self.make_needles
        sub.prop(self, "foliage_mode")
        if self.foliage_mode == 'CLUMP':
            keys = ("clump_size", "clump_spikes")
        else:
            keys = ("needle_length", "needles_per_tuft", "shoots_per_tuft")
        for k in keys + ("foliage_density", "foliage_extent"):
            sub.prop(self, k)
        box = layout.box()
        box.label(text="出力", icon='SETTINGS')
        for k in ("trunk_sides", "branch_sides", "make_materials", "separate_foliage"):
            box.prop(self, k)


TREE_KEYS = tuple(AkamatsuTreeProps.__annotations__.keys())


def _materials(p):
    if not p.make_materials:
        return None
    return (get_material("Akamatsu_Bark", make_bark_material),
            get_material("Akamatsu_Needles", make_needle_material))


class AKAMATSU_OT_generate(AkamatsuTreeProps, bpy.types.Operator):
    """アカマツ(赤松)を1本生成"""
    bl_idname = "mesh.akamatsu_generate"
    bl_label = "アカマツを生成"
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def draw(self, context):
        self.draw_tree_props(self.layout)

    def execute(self, context):
        for o in context.selected_objects:
            o.select_set(False)
        obj, faces = create_tree_object(context, self, context.collection,
                                        context.scene.cursor.location.copy(),
                                        materials=_materials(self))
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({'INFO'}, "アカマツ: %d 面" % faces)
        return {'FINISHED'}


class AKAMATSU_OT_forest(AkamatsuTreeProps, bpy.types.Operator):
    """アカマツの林(複数の木)を生成。背景用"""
    bl_idname = "mesh.akamatsu_forest"
    bl_label = "アカマツの林を生成"
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    tree_count: IntProperty(name="本数", default=12, min=1, max=500)
    area_x: FloatProperty(name="範囲 X", default=40.0, min=1.0, unit='LENGTH')
    area_y: FloatProperty(name="範囲 Y", default=20.0, min=1.0, unit='LENGTH')
    min_spacing: FloatProperty(name="最小間隔", default=4.0, min=0.0, unit='LENGTH')
    height_variation: FloatProperty(name="樹高のばらつき", default=0.3, min=0.0, max=0.9)
    lean_max: FloatProperty(name="傾きの最大(度)", default=14.0, min=0.0, max=45.0)
    forest_seed: IntProperty(name="配置シード", default=1, min=0)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        box = layout.box()
        box.label(text="林", icon='OUTLINER_COLLECTION')
        for k in ("tree_count", "area_x", "area_y", "min_spacing", "height_variation",
                  "lean_max", "forest_seed"):
            box.prop(self, k)
        self.draw_tree_props(layout)

    def execute(self, context):
        from types import SimpleNamespace
        rng = random.Random(self.forest_seed)
        base = {k: getattr(self, k) for k in TREE_KEYS}
        mats = _materials(self)

        coll = bpy.data.collections.new("Akamatsu_Forest")
        context.scene.collection.children.link(coll)
        origin = context.scene.cursor.location.copy()

        placed = []
        tries = 0
        while len(placed) < self.tree_count and tries < self.tree_count * 200:
            tries += 1
            x = rng.uniform(-0.5, 0.5) * self.area_x
            y = rng.uniform(-0.5, 0.5) * self.area_y
            if all((x - a) ** 2 + (y - b) ** 2 >= self.min_spacing ** 2 for a, b in placed):
                placed.append((x, y))

        total = 0
        for i, (x, y) in enumerate(placed):
            p = SimpleNamespace(**base)
            k = 1.0 + rng.uniform(-self.height_variation, self.height_variation)
            p.seed = rng.randrange(1 << 30)
            p.height = self.height * k
            p.trunk_radius = self.trunk_radius * k
            p.clump_size = self.clump_size * (0.6 + 0.4 * k)
            p.lean = rng.uniform(0.0, self.lean_max)
            p.lean_direction = rng.uniform(0.0, 360.0)
            p.leaders = rng.choice((0, 1, 1, 2)) if self.leaders else 0
            obj, faces = create_tree_object(context, p, coll, origin + Vector((x, y, 0.0)),
                                            name="Akamatsu.%03d" % i, materials=mats)
            obj.rotation_euler.z = rng.uniform(0.0, math.tau)
            total += faces
        self.report({'INFO'}, "アカマツの林: %d 本 / %d 面" % (len(placed), total))
        return {'FINISHED'}


GARDEN_PRESET = dict(style='GARDEN', branch_count=9, crown_start=0.35, lean=22.0, trunk_bend=0.9,
                     branch_length=0.38, foliage_extent=0.3, needles_per_tuft=16, shoots_per_tuft=7,
                     foliage_density=1.6, clump_size=0.6, height=5.0, trunk_radius=0.16,
                     leaders=0, dead_stubs=0)


class AKAMATSU_PT_panel(bpy.types.Panel):
    bl_label = "アカマツ生成"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "アカマツ"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.scale_y = 1.3
        col.operator(AKAMATSU_OT_forest.bl_idname, text="林を生成(背景用)", icon='OUTLINER_COLLECTION')
        col = layout.column(align=True)
        op = col.operator(AKAMATSU_OT_generate.bl_idname, text="1本生成(自然樹形)", icon='MESH_CONE')
        op.style = 'NATURAL'
        op = col.operator(AKAMATSU_OT_generate.bl_idname, text="1本生成(庭木仕立て)", icon='MESH_CONE')
        for k, v in GARDEN_PRESET.items():
            setattr(op, k, v)
        layout.label(text="生成後: 左下の「最後の操作を調整」", icon='INFO')
        layout.label(text="パネルで形を調整できます")


def menu_func(self, context):
    self.layout.operator(AKAMATSU_OT_generate.bl_idname, text="アカマツ (赤松)", icon='MESH_CONE')
    self.layout.operator(AKAMATSU_OT_forest.bl_idname, text="アカマツの林", icon='OUTLINER_COLLECTION')


classes = (AKAMATSU_OT_generate, AKAMATSU_OT_forest, AKAMATSU_PT_panel)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

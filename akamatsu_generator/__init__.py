# SPDX-License-Identifier: GPL-3.0-or-later
"""アカマツ (Japanese red pine, Pinus densiflora) procedural generator for Blender."""

bl_info = {
    "name": "Akamatsu Generator (アカマツ生成)",
    "author": "A_life",
    "version": (1, 2, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar (N) > アカマツ  /  Add > Mesh > アカマツ",
    "description": "アカマツ(赤松)の木・林をプロシージャルに生成します。背景用の軽量な葉カード付き",
    "category": "Add Mesh",
}

import math
import random

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))
ATLAS_NAME = "Akamatsu_FoliageAtlas"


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


def horizontal(v, fallback=Vector((1.0, 0.0, 0.0))):
    h = Vector((v.x, v.y, 0.0))
    return h.normalized() if h.length > 1e-5 else fallback.copy()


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
        self.custom_normals = {}   # vertex index -> Vector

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
                    normal = rotate(normal, axis.normalized(), prev_t.angle(t))
                arc += (points[i] - points[i - 1]).length
            binormal = tangents[i].cross(normal)
            vcoord.append(arc)
            a_val = attr_fn(points[i], i / (n - 1))
            for s in range(sides):
                ang = s / sides * math.tau
                r = radii[i]
                if irregular is not None:
                    r *= irregular(ang, i)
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

    def add_quad(self, corners, uvs, attrs, normals, mat_index):
        i = len(self.verts)
        self.verts.extend(corners)
        self.attr.extend(attrs)
        self.faces.append((i, i + 1, i + 2, i + 3))
        self.uvs.append(uvs)
        self.mat.append(mat_index)
        self.smooth.append(True)
        for k, n in enumerate(normals):
            self.custom_normals[i + k] = n

    def extend(self, other):
        off = len(self.verts)
        self.verts.extend(other.verts)
        self.attr.extend(other.attr)
        self.faces.extend(tuple(i + off for i in f) for f in other.faces)
        self.uvs.extend(other.uvs)
        self.mat.extend(other.mat)
        self.smooth.extend(other.smooth)
        for i, n in other.custom_normals.items():
            self.custom_normals[i + off] = n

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
        if self.custom_normals:
            # Foliage cards get normals pointing out of the crown, so the whole
            # canopy shades like one soft volume instead of many flat planes.
            normals = [v.normal.copy() for v in me.vertices]
            for i, n in self.custom_normals.items():
                normals[i] = n
            if hasattr(me, "use_auto_smooth"):
                me.use_auto_smooth = True
            try:
                me.normals_split_custom_set_from_vertices([tuple(n) for n in normals])
            except Exception:
                pass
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
        self.cards = getattr(p, "foliage_mode", 'CARD') == 'CARD'
        self.card_size = p.card_size

    # -- trunk --------------------------------------------------------------
    def build_trunk(self):
        """Stiff, woody trunk: a long gentle bow plus a few angular kinks,
        vertical at the root and sunk into the ground."""
        p, rng = self.p, self.rng
        H = p.height
        R = p.trunk_radius
        bury = max(0.3, R * 1.5)
        total = H + bury
        steps = max(28, int(total * 4))
        seg = total / steps
        lean = math.radians(p.lean)
        phi = math.radians(p.lean_direction)
        lean_dir = Vector((math.cos(phi), math.sin(phi), 0.0))
        bow = SmoothNoise(rng, 1)
        n_kinks = 2 + int(p.trunk_bend * 3)
        kinks = []
        for _ in range(n_kinks):
            az = rng.random() * math.tau
            mag = rng.uniform(0.04, 0.11) * p.trunk_bend
            kinks.append((rng.uniform(0.15, 0.85) * H, Vector((math.cos(az), math.sin(az), 0.0)) * mag))

        pts = [Vector((0.0, 0.0, -bury))]
        hs = [-bury]
        pos = pts[0].copy()
        for i in range(1, steps + 1):
            t = i / steps
            h = max(0.0, pos.z)
            ramp = smoothstep(0.0, 1.0 + R * 4.0, h)      # rises vertically out of the soil
            a = lean * ramp * (1.0 - 0.5 * t)
            d = lean_dir * math.sin(a) + UP * math.cos(a)
            b = bow(t * 0.5) * (0.08 * p.trunk_bend * ramp)
            b.z = 0.0
            k = Vector((0.0, 0.0, 0.0))
            for kh, kv in kinks:
                if h > kh:
                    k += kv
            d = (d + b + k * ramp).normalized()
            pos = pos + d * seg
            pts.append(pos.copy())
            hs.append(pos.z)

        radii = []
        for h in hs:
            hr = max(0.0, min(1.0, h / H))
            r = R * (1.0 - 0.93 * hr) ** 0.72
            flare = R * 0.7 * math.exp(-max(h, 0.0) / (R * 3.0))
            radii.append(max(r + flare, 0.012))

        # Root buttresses at the base and ridged bark everywhere else.
        lobes = [(rng.random() * math.tau, rng.uniform(0.25, 0.45), rng.uniform(0.6, 1.0))
                 for _ in range(rng.randint(4, 6))]
        ph = rng.random() * math.tau

        def irregular(ang, i):
            h = max(hs[i], 0.0)
            root = 0.0
            for la, w, s in lobes:
                dd = (ang - la + math.pi) % math.tau - math.pi
                root += s * math.exp(-(dd / w) ** 2)
            root *= 0.5 * math.exp(-h / (R * 2.5))
            ridge = 0.035 * math.sin(ang * 9 + ph + h * 1.7) * min(1.0, 0.4 + h / 3.0)
            ridge += 0.02 * math.sin(ang * 17 + h * 6.0)
            return 1.0 + root + ridge

        self.trunk = Branch(pts, radii, 0, total)
        self.trunk_irregular = irregular
        self.trunk_bury = bury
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

    def trunk_at_height(self, h):
        """Trunk parameter t for a height above ground."""
        total = self.trunk.length
        return max(0.0, min(1.0, (h + self.trunk_bury) / total))

    # -- generic branch growth ---------------------------------------------
    def grow(self, start, direction, length, radius, level, droop, upturn, flat=False):
        """Woody branch: mostly straight segments with occasional kinks."""
        p, rng = self.p, self.rng
        seg_len = max(0.08, min(0.4, length / 7.0))
        steps = max(3, int(length / seg_len))
        seg = length / steps
        d = direction.normalized()
        pts = [start - d * radius * 0.6]
        pos = start.copy()
        radii = [radius]
        for i in range(1, steps + 1):
            t = i / steps
            if rng.random() < 0.3:
                ax = any_perpendicular(d)
                ax = rotate(ax, d, rng.random() * math.tau)
                d = rotate(d, ax, math.radians(rng.uniform(3.0, 9.0)))
            d = d + UP * (-droop * 0.05 * (1.0 - t) + upturn * 0.10 * t * t)
            if flat:
                d.z *= 0.7
            d.normalize()
            pos = pos + d * seg
            pts.append(pos.copy())
            radii.append(max(radius * (1.0 - 0.8 * t) ** 1.1, 0.004 if level > 1 else 0.008))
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

        # Co-dominant leaders: typical irregular Akamatsu crown.
        for f in range(p.leaders):
            hh = lerp(cs + 0.12, 0.8, (f + 0.5) / max(1, p.leaders)) + rng.uniform(-0.04, 0.04)
            pos, tan, rad = self.sample(trunk, self.trunk_at_height(hh * H))
            az = rng.random() * math.tau
            side = Vector((math.cos(az), math.sin(az), 0.0))
            d = (tan + side * rng.uniform(0.4, 0.7)).normalized()
            L = (1.0 - hh) * H * rng.uniform(0.75, 0.95) + longest * 0.2
            br = self.grow(pos, d, L, rad * 0.7, 1, 0.0, 0.6)
            self.add_side_branches(br, level=2, count=max(3, p.sub_branches))

        whorl_size = 2 if self.garden else 3
        n_whorls = max(1, int(math.ceil(n_primary / whorl_size)))
        made = 0
        for w in range(n_whorls):
            u = (w + rng.uniform(-0.3, 0.3)) / max(1, n_whorls - 1) if n_whorls > 1 else 0.5
            u = max(0.0, min(1.0, u))
            pos, tan, rad = self.sample(trunk, self.trunk_at_height(lerp(cs, 0.97, u) * H))
            base_az = w * golden + rng.uniform(-0.4, 0.4)
            in_whorl = min(whorl_size + rng.choice((-1, 0, 0, 1)), n_primary - made)
            for k in range(max(1, in_whorl)):
                if made >= n_primary:
                    break
                made += 1
                az = base_az + k * math.tau / max(1, in_whorl) + rng.uniform(-0.35, 0.35)
                horiz = Vector((math.cos(az), math.sin(az), 0.0))
                elev = lerp(-p.branch_droop * 15.0, 25.0 + 30.0 * (1.0 - p.crown_flatness), u ** 1.1)
                if self.garden:
                    elev = lerp(-5.0, 15.0, u)
                elev = math.radians(elev + rng.uniform(-8, 8))
                d = horiz * math.cos(elev) + UP * math.sin(elev)
                shape = 1.0 - (u ** 2.0) * (1.0 - p.crown_flatness)
                shape *= 0.75 + 0.25 * min(1.0, u * 3.0)
                L = max(0.4, longest * shape * rng.uniform(0.7, 1.15))
                r = min(rad * 0.5, max(0.02, p.trunk_radius * 0.35 * (L / max(longest, 0.01)) ** 0.7))
                br = self.grow(pos + horiz * rad * 0.3, d, L, r, 1,
                               p.branch_droop, p.branch_upturn, flat=self.garden)
                self.add_side_branches(br, level=2, count=p.sub_branches)

        if p.dead_stubs > 0:
            for _ in range(p.dead_stubs):
                hh = rng.uniform(0.2, cs * 0.95)
                pos, tan, rad = self.sample(trunk, self.trunk_at_height(hh * H))
                az = rng.random() * math.tau
                horiz = Vector((math.cos(az), math.sin(az), 0.0))
                d = (horiz + UP * rng.uniform(-0.3, 0.2)).normalized()
                L = rng.uniform(0.15, 0.5) * (H / 12.0)
                self.grow(pos, d, L, rad * rng.uniform(0.12, 0.2), 9, 0.3, 0.0)

    def add_side_branches(self, parent, level, count):
        p, rng = self.p, self.rng
        if level > 3 or count <= 0:
            self.add_tufts(parent)
            return
        side_sign = rng.choice((-1.0, 1.0))
        for k in range(count):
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
            if L < 0.25:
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
        if self.cards:
            spacing = self.card_size * 0.42 / max(0.05, p.foliage_density)
        else:
            spacing = p.needle_length * (1.6 if not self.garden else 1.0) / max(0.05, p.foliage_density)
        start = 1.0 - extent if not tip_only else 0.85
        span = branch.length * (1.0 - start)
        n = max(1, int(span / spacing))
        for i in range(n):
            u = start + (1.0 - start) * (i + rng.uniform(0.0, 1.0)) / n
            pos, tan, rad = self.sample(branch, min(u, 1.0))
            scale = lerp(0.75, 1.1, u) * rng.uniform(0.85, 1.15)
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
            # Fine twigs are hidden inside the foliage cards: skip them to save polygons.
            if self.cards and p.make_needles and br.level >= 3:
                continue
            sides = max(3, p.branch_sides if br.level <= 1 else p.branch_sides - 2)
            if br.level == 9:
                bark.add_tube(br.points, br.radii, 4, lambda pos, t: 0.0)
            else:
                bark.add_tube(br.points, br.radii, sides,
                              lambda pos, t: max(0.6, smoothstep(red_lo, red_hi, pos.z / H)))

        foliage = MeshBuilder()
        if p.make_needles and self.tufts:
            if self.cards:
                self.build_cards(foliage)
            else:
                self.build_needles(foliage)
        return bark, foliage

    def build_cards(self, mb):
        """Foliage as crossed alpha-textured cards (needle sprays).

        Each tuft gets 2-3 cards crossing along the shoot direction, textured
        with procedurally painted pine sprays, so edges read as soft needles.
        """
        p, rng = self.p, self.rng
        n_cards = max(1, p.cards_per_tuft)
        cx = sum((t[0] for t in self.tufts), Vector()) / len(self.tufts)
        zmin = min(t[0].z for t in self.tufts)
        zmax = max(t[0].z for t in self.tufts)
        zr = max(zmax - zmin, 1e-3)

        def out_normal(v):
            d = v - cx
            d.z *= 0.5
            if d.length < 1e-4:
                d = UP.copy()
            return (d.normalized() + UP * 0.6).normalized()

        for pos, tan, scale in self.tufts:
            L = self.card_size * scale * rng.uniform(0.8, 1.2)
            W = L * 0.9
            f = rotate(horizontal(tan), UP, rng.uniform(-0.45, 0.45))
            tilt = math.radians(rng.uniform(5, 30) if not self.garden else rng.uniform(0, 12))
            f = (f * math.cos(tilt) + UP * math.sin(tilt)).normalized()
            s0 = UP.cross(f).normalized()
            var = rng.random()
            hrel = (pos.z - zmin) / zr
            shade = min(1.0, 0.25 + 0.5 * hrel + 0.25 * var)
            cell = rng.randrange(4)
            u0, v0 = (cell % 2) * 0.5, (cell // 2) * 0.5
            ua, ub = (u0, u0 + 0.5) if rng.random() < 0.5 else (u0 + 0.5, u0)
            roll0 = rng.uniform(-0.3, 0.3)
            origin = pos - f * (L * 0.1)
            for c in range(n_cards):
                roll = roll0 + (c - (n_cards - 1) / 2.0) * (math.pi / n_cards)
                side = rotate(s0, f, roll) * (W * 0.5)
                corners = (origin - side, origin + side,
                           origin + side + f * L, origin - side + f * L)
                uvs = ((ua, v0), (ub, v0), (ub, v0 + 0.5), (ua, v0 + 0.5))
                attrs = (shade * 0.75, shade * 0.75, shade, shade)
                normals = [out_normal(v) for v in corners]
                mb.add_quad(corners, uvs, attrs, normals, 1)

    def build_needles(self, mb):
        """Detailed mode: individual needle triangles on bottle-brush shoots."""
        p, rng = self.p, self.rng
        nl = p.needle_length
        count = p.needles_per_tuft
        width = nl * 0.045
        for pos, tan, scale in self.tufts:
            var = rng.random()
            axis = (tan + UP * (0.5 if self.garden else 0.35)).normalized()
            perp = any_perpendicular(axis)
            for s in range(max(1, p.shoots_per_tuft)):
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
                    splay = math.radians(lerp(60.0, 22.0, along) + rng.uniform(-10, 10))
                    radial = rotate(sperp, sd, rng.random() * math.tau)
                    d = sd * math.cos(splay) + radial * math.sin(splay)
                    d += UP * 0.12
                    d.normalize()
                    tip = base + d * (nl * scale * rng.uniform(0.8, 1.1))
                    side = d.cross(radial)
                    if side.length < 1e-5:
                        side = any_perpendicular(d)
                    side = side.normalized() * (width * 0.5)
                    mb.add_triangle(base - side, base + side, tip, var, 1)


# ---------------------------------------------------------------------------
# Procedural foliage texture (pine needle sprays painted with numpy)
# ---------------------------------------------------------------------------

def _paint_segment(rgb, alpha, a, b, w0, w1, color, opacity=1.0):
    import numpy as np
    h, w = alpha.shape
    pad = max(w0, w1) + 2
    x0 = int(max(0, math.floor(min(a[0], b[0]) - pad)))
    x1 = int(min(w, math.ceil(max(a[0], b[0]) + pad)))
    y0 = int(max(0, math.floor(min(a[1], b[1]) - pad)))
    y1 = int(min(h, math.ceil(max(a[1], b[1]) + pad)))
    if x1 <= x0 or y1 <= y0:
        return
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    l2 = max(dx * dx + dy * dy, 1e-6)
    t = np.clip(((xs - ax) * dx + (ys - ay) * dy) / l2, 0.0, 1.0)
    px = ax + t * dx - xs
    py = ay + t * dy - ys
    dist = np.sqrt(px * px + py * py)
    hw = w0 + (w1 - w0) * t
    cov = np.clip(hw + 0.5 - dist, 0.0, 1.0) * opacity
    sub_a = alpha[y0:y1, x0:x1]
    sub_c = rgb[y0:y1, x0:x1]
    col = np.asarray(color, dtype=np.float32)
    # Darken toward the needle base for depth.
    shade = (0.75 + 0.25 * t)[..., None]
    c = cov[..., None]
    sub_c[:] = sub_c * (1.0 - c) + (col * shade) * c
    sub_a[:] = sub_a + cov * (1.0 - sub_a)


def _paint_spray(rgb, alpha, rng, ox, oy, size):
    """One pine spray: a twig with side shoots, each a bottle-brush of needles."""
    def P(u, v):
        return (ox + u * size, oy + v * size)

    shoots = []
    main_ang = math.radians(90 + rng.uniform(-8, 8))
    shoots.append(((0.5, 0.03), main_ang, 0.72))
    for _ in range(rng.randint(3, 5)):
        s = rng.uniform(0.12, 0.45)
        base = (0.5 + math.cos(main_ang) * 0.72 * s, 0.03 + math.sin(main_ang) * 0.72 * s)
        side = rng.choice((-1, 1))
        ang = main_ang + side * math.radians(rng.uniform(28, 55))
        shoots.append((base, ang, rng.uniform(0.38, 0.55) * (1.0 - 0.4 * s)))

    segs = []
    twigs = []
    for (bx, by), ang, length in shoots:
        sx, sy = math.cos(ang), math.sin(ang)
        tip = (bx + sx * length, by + sy * length)
        twigs.append(((bx, by), tip))
        n = int(length / 0.009)
        for i in range(n):
            t = (i + rng.random()) / n
            if t < 0.2:
                continue
            px, py = bx + sx * length * t, by + sy * length * t
            for _ in range(2):              # needles come in pairs
                spin = rng.random() * math.tau
                spread = math.radians(lerp(65, 25, t) + rng.uniform(-10, 10))
                nl = rng.uniform(0.13, 0.19) * (1.0 - 0.35 * max(0.0, t - 0.75) / 0.25)
                # 3D needle around the shoot axis, projected onto the card.
                ca, sa = math.cos(spread), math.sin(spread)
                nx = sx * ca + (-sy) * sa * math.cos(spin)
                ny = sy * ca + sx * sa * math.cos(spin)
                depth = math.sin(spin)
                segs.append((depth, (px, py), (px + nx * nl, py + ny * nl)))

    segs.sort(key=lambda s: s[0])
    twig_col = (0.50, 0.33, 0.20)
    drawn_twigs = False
    for depth, a, b in segs:
        if not drawn_twigs and depth > 0.0:
            for ta, tb in twigs:
                _paint_segment(rgb, alpha, P(*ta), P(*tb), 2.4, 1.0, twig_col)
            drawn_twigs = True
        lum = 0.82 + 0.3 * depth + rng.uniform(-0.1, 0.1)
        g = (0.34 * lum, 0.56 * lum, 0.16 * lum)
        _paint_segment(rgb, alpha, P(*a), P(*b), 1.1, 0.45, g)
    if not drawn_twigs:
        for ta, tb in twigs:
            _paint_segment(rgb, alpha, P(*ta), P(*tb), 2.4, 1.0, twig_col)


def get_foliage_atlas(resolution=1024):
    img = bpy.data.images.get(ATLAS_NAME)
    if img is not None:
        return img
    import numpy as np
    rng = random.Random(1234)
    res = resolution
    rgb = np.zeros((res, res, 3), dtype=np.float32)
    rgb[:] = (0.30, 0.50, 0.14)        # bleed colour for transparent pixels (no dark fringes)
    alpha = np.zeros((res, res), dtype=np.float32)
    cell = res // 2
    for c in range(4):
        ox, oy = (c % 2) * cell, (c // 2) * cell
        _paint_spray(rgb, alpha, rng, ox + cell * 0.02, oy + cell * 0.01, cell * 0.96)
    pixels = np.concatenate([rgb, alpha[..., None]], axis=2)
    img = bpy.data.images.new(ATLAS_NAME, res, res, alpha=True)
    img.pixels.foreach_set(pixels.ravel())
    img.update()
    try:
        img.pack()
    except Exception:
        pass
    return img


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
        if isinstance(src, (tuple, list, float)):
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


def _new_node_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    return mat, nt.nodes, nt.links


def make_bark_material(name):
    """Akamatsu bark: thick grey-brown plates split by deep vertical furrows
    on the lower trunk, thin orange-red flaking bark higher up."""
    mat, nodes, links = _new_node_material(name)
    mat.diffuse_color = (0.3, 0.17, 0.1, 1.0)
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (1100, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (800, 0)
    bsdf.inputs["Roughness"].default_value = 0.92
    links.new(bsdf.outputs[0], out.inputs[0])

    uv = nodes.new("ShaderNodeTexCoord")
    uv.location = (-1500, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-1300, 0)
    mapping.inputs["Scale"].default_value = (1.0, 0.3, 1.0)   # plates elongated along the trunk
    links.new(uv.outputs["UV"], mapping.inputs[0])

    warp = nodes.new("ShaderNodeTexNoise")
    warp.location = (-1300, -300)
    warp.inputs["Scale"].default_value = 3.0
    warp.inputs["Detail"].default_value = 2.0
    links.new(mapping.outputs[0], warp.inputs["Vector"])
    wscale = nodes.new("ShaderNodeVectorMath")
    wscale.operation = 'SCALE'
    wscale.location = (-1100, -300)
    links.new(warp.outputs["Color"], wscale.inputs[0])
    wscale.inputs["Scale"].default_value = 0.12
    coords = nodes.new("ShaderNodeVectorMath")
    coords.operation = 'ADD'
    coords.location = (-950, -100)
    links.new(mapping.outputs[0], coords.inputs[0])
    links.new(wscale.outputs[0], coords.inputs[1])

    edge = nodes.new("ShaderNodeTexVoronoi")
    edge.location = (-750, 250)
    edge.inputs["Scale"].default_value = 9.0
    try:
        edge.feature = 'DISTANCE_TO_EDGE'
    except Exception:
        pass
    links.new(coords.outputs[0], edge.inputs["Vector"])
    cell = nodes.new("ShaderNodeTexVoronoi")
    cell.location = (-750, -50)
    cell.inputs["Scale"].default_value = 9.0
    links.new(coords.outputs[0], cell.inputs["Vector"])

    fine = nodes.new("ShaderNodeTexNoise")
    fine.location = (-750, -350)
    fine.inputs["Scale"].default_value = 25.0
    fine.inputs["Detail"].default_value = 10.0
    links.new(mapping.outputs[0], fine.inputs["Vector"])

    attr = nodes.new("ShaderNodeAttribute")
    attr.location = (-750, -600)
    attr.attribute_name = "pine_bark"

    # Furrow mask: 0 inside the crack, 1 on the plate surface.
    furrow = nodes.new("ShaderNodeMapRange")
    furrow.location = (-500, 250)
    links.new(edge.outputs["Distance"], furrow.inputs["Value"])
    furrow.inputs["From Min"].default_value = 0.0
    furrow.inputs["From Max"].default_value = 0.2

    plate = _ramp(nodes, links, cell.outputs["Color"],
                  [(0.0, (0.10, 0.085, 0.07, 1)), (0.5, (0.17, 0.14, 0.11, 1)),
                   (1.0, (0.24, 0.20, 0.16, 1))], -500, 0)
    rough = nodes.new("ShaderNodeMath")
    rough.operation = 'MULTIPLY_ADD'
    rough.location = (-500, -150)
    links.new(fine.outputs["Fac"], rough.inputs[0])
    rough.inputs[1].default_value = 0.9
    rough.inputs[2].default_value = 0.55
    plate_hsv = nodes.new("ShaderNodeHueSaturation")
    plate_hsv.location = (-330, 0)
    links.new(plate, plate_hsv.inputs["Color"])
    links.new(rough.outputs[0], plate_hsv.inputs["Value"])
    crack_col = _mix_color_node(nodes, links, furrow.outputs[0],
                                (0.012, 0.01, 0.008, 1.0), plate_hsv.outputs[0], -150, 150)

    red = _ramp(nodes, links, fine.outputs["Fac"],
                [(0.3, (0.25, 0.08, 0.03, 1)), (0.5, (0.45, 0.16, 0.06, 1)),
                 (0.7, (0.58, 0.27, 0.12, 1))], -500, -300)

    # Ragged transition grey -> red driven by height attribute + noise.
    nscale = nodes.new("ShaderNodeMath")
    nscale.operation = 'MULTIPLY_ADD'
    nscale.location = (-500, -600)
    links.new(warp.outputs["Fac"], nscale.inputs[0])
    nscale.inputs[1].default_value = 0.8
    nscale.inputs[2].default_value = -0.4
    blend = nodes.new("ShaderNodeMath")
    blend.operation = 'ADD'
    blend.use_clamp = True
    blend.location = (-300, -550)
    links.new(attr.outputs["Fac"], blend.inputs[0])
    links.new(nscale.outputs[0], blend.inputs[1])

    color = _mix_color_node(nodes, links, blend.outputs[0], crack_col, red, 100, 0)
    links.new(color, bsdf.inputs["Base Color"])

    # Height: deep furrows on the lower trunk, shallow flakes on the red bark.
    depth = nodes.new("ShaderNodeMath")
    depth.operation = 'MULTIPLY'
    depth.location = (100, -350)
    links.new(furrow.outputs[0], depth.inputs[0])
    inv = nodes.new("ShaderNodeMath")
    inv.operation = 'SUBTRACT'
    inv.location = (-100, -500)
    inv.inputs[0].default_value = 1.0
    links.new(blend.outputs[0], inv.inputs[1])
    amt = nodes.new("ShaderNodeMath")
    amt.operation = 'MULTIPLY_ADD'
    amt.location = (60, -550)
    links.new(inv.outputs[0], amt.inputs[0])
    amt.inputs[1].default_value = 0.8
    amt.inputs[2].default_value = 0.2
    links.new(amt.outputs[0], depth.inputs[1])
    height = nodes.new("ShaderNodeMath")
    height.operation = 'MULTIPLY_ADD'
    height.location = (300, -400)
    links.new(fine.outputs["Fac"], height.inputs[0])
    height.inputs[1].default_value = 0.25
    links.new(depth.outputs[0], height.inputs[2])

    bump = nodes.new("ShaderNodeBump")
    bump.location = (550, -300)
    bump.inputs["Strength"].default_value = 1.0
    bump.inputs["Distance"].default_value = 0.03
    links.new(height.outputs[0], bump.inputs["Height"])
    links.new(bump.outputs[0], bsdf.inputs["Normal"])
    return mat


def make_needle_material(name):
    mat, nodes, links = _new_node_material(name)
    mat.diffuse_color = (0.1, 0.28, 0.06, 1.0)
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (300, 0)
    bsdf.inputs["Roughness"].default_value = 0.45
    links.new(bsdf.outputs[0], out.inputs[0])
    attr = nodes.new("ShaderNodeAttribute")
    attr.location = (-300, 0)
    attr.attribute_name = "pine_bark"
    col = _ramp(nodes, links, attr.outputs["Fac"],
                [(0.0, (0.03, 0.09, 0.02, 1)), (0.5, (0.09, 0.24, 0.05, 1)),
                 (1.0, (0.30, 0.52, 0.10, 1))], 0, 0)
    links.new(col, bsdf.inputs["Base Color"])
    return mat


def make_card_material(name):
    """Alpha-textured needle cards (works in Cycles and EEVEE)."""
    mat, nodes, links = _new_node_material(name)
    mat.diffuse_color = (0.12, 0.3, 0.07, 1.0)
    for attr_name, value in (("blend_method", 'HASHED'), ("shadow_method", 'HASHED')):
        try:
            setattr(mat, attr_name, value)
        except Exception:
            pass

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    tex = nodes.new("ShaderNodeTexImage")
    tex.location = (-500, 0)
    tex.image = get_foliage_atlas()
    tex.interpolation = 'Linear'

    attr = nodes.new("ShaderNodeAttribute")
    attr.location = (-500, -300)
    attr.attribute_name = "pine_bark"
    bright = nodes.new("ShaderNodeMath")
    bright.operation = 'MULTIPLY_ADD'
    bright.location = (-300, -300)
    links.new(attr.outputs["Fac"], bright.inputs[0])
    bright.inputs[1].default_value = 0.8
    bright.inputs[2].default_value = 0.6

    hsv = nodes.new("ShaderNodeHueSaturation")
    hsv.location = (-150, 0)
    links.new(tex.outputs["Color"], hsv.inputs["Color"])
    links.new(bright.outputs[0], hsv.inputs["Value"])

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 150)
    bsdf.inputs["Roughness"].default_value = 0.6
    links.new(hsv.outputs[0], bsdf.inputs["Base Color"])
    trans = nodes.new("ShaderNodeBsdfTranslucent")
    trans.location = (100, -150)
    links.new(hsv.outputs[0], trans.inputs["Color"])
    leaf = nodes.new("ShaderNodeMixShader")
    leaf.location = (400, 0)
    leaf.inputs[0].default_value = 0.25
    links.new(bsdf.outputs[0], leaf.inputs[1])
    links.new(trans.outputs[0], leaf.inputs[2])

    clear = nodes.new("ShaderNodeBsdfTransparent")
    clear.location = (400, 200)
    cut = nodes.new("ShaderNodeMixShader")
    cut.location = (650, 0)
    links.new(tex.outputs["Alpha"], cut.inputs[0])
    links.new(clear.outputs[0], cut.inputs[1])
    links.new(leaf.outputs[0], cut.inputs[2])
    links.new(cut.outputs[0], out.inputs[0])
    return mat


def ensure_cycles_transparency(scene):
    """Overlapping alpha cards need more transparent bounces than Cycles' default
    (8), otherwise the inside of the crown renders black."""
    cyc = getattr(scene, "cycles", None)
    if cyc is not None and getattr(cyc, "transparent_max_bounces", 64) < 64:
        cyc.transparent_max_bounces = 64


def get_material(name, maker):
    """Reuse an existing material so many trees share one (and user edits survive)."""
    mat = bpy.data.materials.get(name)
    return mat if mat is not None else maker(name)


def create_tree_object(context, p, collection, location, name="Akamatsu", materials=None):
    tree = AkamatsuTree(p)
    bark, foliage = tree.build()
    bark_mat, leaf_mat = materials if materials else (None, None)

    if p.separate_foliage and foliage.faces:
        me = bark.to_mesh(name, "pine_bark")
        if bark_mat:
            me.materials.append(bark_mat)
        obj = bpy.data.objects.new(name, me)
        collection.objects.link(obj)
        obj.location = location
        foliage.mat = [0] * len(foliage.mat)
        fme = foliage.to_mesh(name + "_Foliage", "pine_bark")
        if leaf_mat:
            fme.materials.append(leaf_mat)
        fobj = bpy.data.objects.new(name + "_Foliage", fme)
        collection.objects.link(fobj)
        fobj.parent = obj
        faces = len(bark.faces) + len(foliage.faces)
    else:
        bark.extend(foliage)
        me = bark.to_mesh(name, "pine_bark")
        if bark_mat:
            me.materials.append(bark_mat)
            me.materials.append(leaf_mat)
        obj = bpy.data.objects.new(name, me)
        collection.objects.link(obj)
        obj.location = location
        faces = len(bark.faces)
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
    lean: FloatProperty(name="傾き(度)", default=6.0, min=0.0, max=60.0)
    lean_direction: FloatProperty(name="傾く方向(度)", default=30.0, min=0.0, max=360.0)
    trunk_bend: FloatProperty(name="幹の曲がり", default=0.6, min=0.0, max=2.0)
    leaders: IntProperty(name="主幹の分かれ", default=1, min=0, max=4,
                         description="樹冠部で上に伸びる副主幹の数")
    crown_start: FloatProperty(name="枝下高(比率)", default=0.45, min=0.05, max=0.9,
                               description="枝が始まる高さ(樹高に対する比率)")
    crown_flatness: FloatProperty(name="樹冠の平たさ", default=0.2, min=0.0, max=1.0,
                                  description="大きいほど上部の枝も長く、傘状の樹冠になります")
    branch_count: IntProperty(name="主枝の数", default=24, min=1, max=60)
    branch_length: FloatProperty(name="主枝の長さ(比率)", default=0.24, min=0.05, max=1.0)
    branch_droop: FloatProperty(name="枝の垂れ", default=0.4, min=0.0, max=2.0)
    branch_upturn: FloatProperty(name="枝先の反り上がり", default=0.6, min=0.0, max=2.0)
    sub_branches: IntProperty(name="小枝の数", default=7, min=0, max=20)
    dead_stubs: IntProperty(name="枯れ枝の跡", default=4, min=0, max=40)
    red_bark_height: FloatProperty(name="赤い樹皮の始まり", default=0.35, min=0.0, max=1.0,
                                   description="これより上の幹が赤褐色になります(樹高比)")

    make_needles: BoolProperty(name="葉を生成", default=True)
    foliage_mode: EnumProperty(
        name="葉の作り方",
        items=(
            ('CARD', "葉カード(軽量)", "針葉テクスチャを貼った交差板。背景・林向き"),
            ('NEEDLE', "針葉(詳細)", "針葉を1本ずつ生成。近景向き(重い)"),
        ),
        default='CARD',
    )
    card_size: FloatProperty(name="葉カードの大きさ", default=1.1, min=0.1, max=5.0, unit='LENGTH')
    cards_per_tuft: IntProperty(name="房あたりのカード数", default=3, min=1, max=6,
                                description="1つの葉の房で交差させるカードの枚数")
    needle_length: FloatProperty(name="針葉の長さ", default=0.13, min=0.02, max=0.5, unit='LENGTH')
    needles_per_tuft: IntProperty(name="新梢あたりの針葉数", default=16, min=3, max=120)
    shoots_per_tuft: IntProperty(name="房あたりの新梢数", default=4, min=1, max=12,
                                 description="葉の房を構成する若い枝(新梢)の数")
    foliage_density: FloatProperty(name="葉の密度", default=1.4, min=0.1, max=4.0)
    foliage_extent: FloatProperty(name="葉の付く範囲", default=0.75, min=0.05, max=1.0,
                                  description="枝先からどこまで葉が付くか(枝の長さに対する比率)")

    trunk_sides: IntProperty(name="幹の分割数", default=20, min=5, max=64)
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
        if self.foliage_mode == 'CARD':
            keys = ("card_size", "cards_per_tuft")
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
    if p.foliage_mode == 'CARD':
        leaf = get_material("Akamatsu_FoliageCards", make_card_material)
    else:
        leaf = get_material("Akamatsu_Needles", make_needle_material)
    return get_material("Akamatsu_Bark", make_bark_material), leaf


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
        if self.foliage_mode == 'CARD':
            ensure_cycles_transparency(context.scene)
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
    lean_max: FloatProperty(name="傾きの最大(度)", default=12.0, min=0.0, max=45.0)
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
        if self.foliage_mode == 'CARD':
            ensure_cycles_transparency(context.scene)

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
            p.card_size = self.card_size * (0.6 + 0.4 * k)
            p.lean = rng.uniform(0.0, self.lean_max)
            p.lean_direction = rng.uniform(0.0, 360.0)
            p.leaders = rng.choice((0, 1, 1, 2)) if self.leaders else 0
            obj, faces = create_tree_object(context, p, coll, origin + Vector((x, y, 0.0)),
                                            name="Akamatsu.%03d" % i, materials=mats)
            obj.rotation_euler.z = rng.uniform(0.0, math.tau)
            total += faces
        self.report({'INFO'}, "アカマツの林: %d 本 / %d 面" % (len(placed), total))
        return {'FINISHED'}


GARDEN_PRESET = dict(style='GARDEN', branch_count=9, crown_start=0.35, lean=22.0, trunk_bend=1.0,
                     branch_length=0.38, foliage_extent=0.5, needles_per_tuft=16, shoots_per_tuft=7,
                     foliage_density=2.6, card_size=0.75, sub_branches=8, cards_per_tuft=4, height=5.0, trunk_radius=0.16,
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
        layout.label(text="葉はマテリアルプレビュー/レンダーで表示", icon='SHADING_RENDERED')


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

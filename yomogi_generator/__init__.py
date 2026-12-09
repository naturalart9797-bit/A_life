# SPDX-License-Identifier: GPL-3.0-or-later
"""
Yomogi Generator  -  ヨモギ (Artemisia indica var. maximowiczii) をプロシージャル生成する Blender アドオン

特徴
  * 羽状深裂の葉 (裂片数・切れ込みの深さ・鋸歯・前向きの傾き) を数式で生成
  * 茎は根元が紫褐色、上部ほど緑のテーパー付きチューブ
  * 葉は 137.5° の螺旋葉序で配置、上の葉ほど小さく細く切れ込みが浅くなる
  * 葉裏は白い綿毛を表現 (Backfacing で銀白色に切り替え + Sheen)
  * 季節: 春 (若芽/ロゼット) / 夏 (成長) / 秋 (開花: 円錐花序と頭花)
  * 1 オブジェクトにまとめて出力、UV 付き
"""

bl_info = {
    "name": "Yomogi Generator (ヨモギ生成)",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > ヨモギ / サイドバー > ヨモギ",
    "description": "ヨモギ (Japanese mugwort) をプロシージャルに生成します",
    "category": "Add Mesh",
}

import math
import random

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
)
from mathutils import Matrix, Vector

TAU = math.tau
GOLDEN_ANGLE = math.radians(137.5)
WORLD_Z = Vector((0.0, 0.0, 1.0))

MAT_LEAF, MAT_STEM, MAT_FLOWER = 0, 1, 2


# ---------------------------------------------------------------------------
# Geometry accumulator
# ---------------------------------------------------------------------------

class MeshBuilder:
    """Collects verts / faces / per-vertex data and writes them to one mesh."""

    def __init__(self):
        self.verts = []
        self.faces = []
        self.face_mat = []
        self.uv = []
        self.attr_h = []    # 0 = 根元, 1 = 先端 (茎の色グラデーション用)
        self.attr_var = []  # 葉ごとの乱数 (色ゆらぎ)
        self.attr_dry = []  # 枯れ具合

    def add(self, verts, faces, mat, uvs, h, var=0.0, dry=0.0):
        off = len(self.verts)
        n = len(verts)
        self.verts.extend((v[0], v[1], v[2]) for v in verts)
        self.uv.extend(uvs)
        if isinstance(h, (int, float)):
            self.attr_h.extend([float(h)] * n)
        else:
            self.attr_h.extend(h)
        self.attr_var.extend([float(var)] * n)
        self.attr_dry.extend([float(dry)] * n)
        for f in faces:
            self.faces.append(tuple(i + off for i in f))
            self.face_mat.append(mat)

    def to_mesh(self, name):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)

        me.polygons.foreach_set("material_index", self.face_mat)
        me.polygons.foreach_set("use_smooth", [True] * len(self.faces))

        uv_layer = me.uv_layers.new(name="UVMap")
        loop_vi = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", loop_vi)
        flat = []
        uv = self.uv
        for vi in loop_vi:
            flat.extend(uv[vi])
        uv_layer.data.foreach_set("uv", flat)

        for aname, data in (("yomogi_h", self.attr_h),
                            ("yomogi_var", self.attr_var),
                            ("yomogi_dry", self.attr_dry)):
            a = me.attributes.new(aname, 'FLOAT', 'POINT')
            a.data.foreach_set("value", data)

        me.update()
        return me


# ---------------------------------------------------------------------------
# Leaf
# ---------------------------------------------------------------------------

def leaf_geometry(length, width_ratio, lobes, depth, slant, teeth, petiole,
                  fold, droop, curl, detail=1.0, rng=None):
    """ヨモギの羽状深裂葉を局所座標で生成する.

    局所座標: +Y = 葉の先端方向, +X = 横, +Z = 葉の表 (向軸面).
    Returns (verts, faces, uvs).
    """
    rng = rng or random.Random(0)
    half_w = length * width_ratio * 0.5
    m = lobes + 0.5                       # 側裂片 + 頂裂片
    rows = max(10, int((18 + 14 * lobes) * detail))
    cols = max(2, int(round(3 * detail)))  # 片側の列数
    min_w = length * 0.012
    asym = rng.uniform(-0.04, 0.04)       # わずかな左右非対称
    tooth_phase = rng.uniform(0, TAU)

    verts, uvs = [], []
    for i in range(rows + 1):
        t = i / rows
        if t < petiole:
            # 葉柄: 細く、先に向かって少し翼状に広がる
            k = t / max(petiole, 1e-6)
            hw = min_w * (0.8 + 1.5 * k * k)
        else:
            u = (t - petiole) / (1.0 - petiole)
            env = math.sin(math.pi * min(1.0, u ** 0.72)) ** 0.7
            if lobes > 0:
                # 三角波: 裂片の先は尖り、裂片間 (湾入) は V 字に深く切れ込む
                ph = u * m
                tri = 1.0 - 2.0 * abs((ph % 1.0) - 0.5)
                lobe = tri ** 0.6
                if ph > lobes:          # 頂裂片は大きく
                    lobe = max(lobe, min(1.0, (ph - lobes) * 2.2))
                fac = 1.0 - depth * (1.0 - 0.35 * u) * (1.0 - lobe)
                if teeth > 0.0:         # 裂片の縁の二次的な鋸歯
                    tw = 1.0 - 2.0 * abs(((ph * 3.0 + tooth_phase) % 1.0) - 0.5)
                    fac *= 1.0 - teeth * 0.35 * lobe * (1.0 - tw)
            else:
                fac = 1.0
                if teeth > 0.0:
                    tw = 1.0 - 2.0 * abs(((u * 7.0 + tooth_phase) % 1.0) - 0.5)
                    fac *= 1.0 - teeth * 0.12 * (1.0 - tw)
            fac = max(fac, 0.07)
            hw = max(half_w * env * fac, min_w)

        for j in range(-cols, cols + 1):
            s = j / cols
            x = hw * s * (1.0 + asym * s)
            ax = abs(x)
            nx = ax / max(half_w, 1e-6)
            y = t * length + slant * ax           # 裂片を先端方向へ傾ける
            z = (fold * ax                       # 中肋で V 字に折れる
                 + curl * half_w * nx * nx       # 縁の反り
                 - droop * length * t * t)       # 先端の垂れ
            verts.append((x, y, z))
            uvs.append((0.5 + x / (2.0 * max(half_w, 1e-6)), t))

    ncol = 2 * cols + 1
    faces = []
    for i in range(rows):
        for j in range(ncol - 1):
            a = i * ncol + j
            faces.append((a, a + 1, a + 1 + ncol, a + ncol))
    return verts, faces, uvs


def leaf_frame(direction, roll=0.0):
    """葉の向き (Y 軸) から 3x3 回転行列を作る. Z (表) が上を向く."""
    y = direction.normalized()
    x = y.cross(WORLD_Z)
    if x.length < 1e-4:
        x = Vector((1.0, 0.0, 0.0))
    x.normalize()
    z = x.cross(y).normalized()
    if roll:
        r = Matrix.Rotation(roll, 3, y)
        x = r @ x
        z = r @ z
    return Matrix((x, y, z)).transposed()


def add_leaf(builder, origin, direction, roll, params, h, var, dry):
    verts, faces, uvs = leaf_geometry(**params)
    rot = leaf_frame(direction, roll)
    world = [origin + rot @ Vector(v) for v in verts]
    builder.add(world, faces, MAT_LEAF, uvs, h, var, dry)


# ---------------------------------------------------------------------------
# Stems / tubes / flower heads
# ---------------------------------------------------------------------------

def add_tube(builder, pts, radii, hs, sides, mat, cap=True):
    n = len(pts)
    verts, faces, uvs, hv = [], [], [], []
    prev_n = None
    for i, p in enumerate(pts):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == n - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        t.normalize()
        if prev_n is None:
            ref = Vector((1, 0, 0)) if abs(t.x) < 0.9 else Vector((0, 1, 0))
            nrm = (ref - t * ref.dot(t)).normalized()
        else:
            nrm = prev_n - t * prev_n.dot(t)
            if nrm.length < 1e-6:
                nrm = Vector((1, 0, 0))
            nrm.normalize()
        prev_n = nrm
        bn = t.cross(nrm)
        for k in range(sides):
            a = TAU * k / sides
            verts.append(p + (nrm * math.cos(a) + bn * math.sin(a)) * radii[i])
            uvs.append((k / sides, i / (n - 1)))
            hv.append(hs[i])
    for i in range(n - 1):
        for k in range(sides):
            a = i * sides + k
            b = i * sides + (k + 1) % sides
            faces.append((a, b, b + sides, a + sides))
    if cap:
        faces.append(tuple((n - 1) * sides + k for k in range(sides)))
    builder.add(verts, faces, mat, uvs, hv)


def add_ellipsoid(builder, center, axis, length, radius, h, segs=6, rings=4):
    axis = axis.normalized()
    ref = Vector((1, 0, 0)) if abs(axis.x) < 0.9 else Vector((0, 1, 0))
    nn = (ref - axis * ref.dot(axis)).normalized()
    bn = axis.cross(nn)
    verts = [center - axis * (length * 0.5)]
    uvs = [(0.5, 0.0)]
    for r in range(1, rings):
        phi = math.pi * r / rings
        z = -math.cos(phi) * length * 0.5
        rr = math.sin(phi) * radius
        for k in range(segs):
            a = TAU * k / segs
            verts.append(center + axis * z + (nn * math.cos(a) + bn * math.sin(a)) * rr)
            uvs.append((k / segs, r / rings))
    verts.append(center + axis * (length * 0.5))
    uvs.append((0.5, 1.0))
    top = len(verts) - 1
    faces = []
    for k in range(segs):
        faces.append((0, 1 + (k + 1) % segs, 1 + k))
    for r in range(rings - 2):
        base = 1 + r * segs
        for k in range(segs):
            a = base + k
            b = base + (k + 1) % segs
            faces.append((a, b, b + segs, a + segs))
    last = 1 + (rings - 2) * segs
    for k in range(segs):
        faces.append((last + k, last + (k + 1) % segs, top))
    builder.add(verts, faces, MAT_FLOWER, uvs, h)


def sample_path(pts, s):
    """折れ線上の位置 s (0..1) の点と接線."""
    f = s * (len(pts) - 1)
    i = min(int(f), len(pts) - 2)
    k = f - i
    p = pts[i].lerp(pts[i + 1], k)
    t = (pts[i + 1] - pts[i]).normalized()
    return p, t


# ---------------------------------------------------------------------------
# Plant assembly
# ---------------------------------------------------------------------------

STAGE_SETTINGS = {
    #          height, leaves, leaf_size, rosette, flowers
    'SPRING': (0.22, 0.45, 0.85, 2.0, False),
    'SUMMER': (1.00, 1.00, 1.00, 1.0, False),
    'AUTUMN': (1.00, 1.00, 0.95, 0.6, True),
}


def build_yomogi(p):
    rng = random.Random(p.seed)
    b = MeshBuilder()
    h_mul, leaf_mul, size_mul, ros_mul, flowering = STAGE_SETTINGS[p.stage]
    flowering = flowering and p.flower_density > 0.0

    def leaf_params(length, lobes, depth, width_ratio, droop, local_rng):
        return dict(
            length=length,
            width_ratio=width_ratio,
            lobes=lobes,
            depth=depth,
            slant=p.lobe_slant,
            teeth=p.teeth,
            petiole=0.16 + 0.05 * (lobes > 1),
            fold=p.fold * local_rng.uniform(0.6, 1.3),
            droop=droop,
            curl=p.curl * local_rng.uniform(0.5, 1.4),
            detail=p.detail,
            rng=local_rng,
        )

    # ---- 株元の位置 (地下茎で広がる) ----
    bases = []
    for i in range(p.stem_count):
        if i == 0:
            r, a = 0.0, 0.0
        else:
            r = p.spread * math.sqrt(rng.random())
            a = rng.uniform(0, TAU)
        bases.append(Vector((r * math.cos(a), r * math.sin(a), 0.0)))

    for si, base in enumerate(bases):
        srng = random.Random(p.seed * 7919 + si * 104729)
        height = p.height * h_mul * max(0.2, 1.0 + srng.uniform(-1, 1) * p.height_var)
        lean_a = srng.uniform(0, TAU)
        if base.length > 1e-6:  # 外側の茎は外へ傾く
            lean_a = math.atan2(base.y, base.x) + srng.uniform(-0.6, 0.6)
        lean_dir = Vector((math.cos(lean_a), math.sin(lean_a), 0.0))
        lean = p.lean * srng.uniform(0.4, 1.2)
        phase = srng.uniform(0, TAU)

        segs = max(8, int(24 * p.detail))
        pts = []
        for i in range(segs + 1):
            s = i / segs
            wob = Vector((math.sin(s * 5.0 + phase), math.cos(s * 4.3 + phase * 1.3), 0.0))
            pts.append(base + Vector((0, 0, height * s))
                       + lean_dir * (lean * height * s ** 1.6)
                       + wob * (height * 0.012))
        r0 = p.stem_radius * (0.6 + 0.4 * height / max(p.height, 1e-6))
        radii = [r0 * (1.0 - 0.75 * (i / segs)) for i in range(segs + 1)]
        hs = [i / segs for i in range(segs + 1)]
        add_tube(b, pts, radii, hs, p.stem_sides, MAT_STEM)

        # ---- 茎の葉 (螺旋葉序) ----
        n_leaves = max(3, int(round(p.leaves_per_stem * leaf_mul * srng.uniform(0.85, 1.15))))
        az0 = srng.uniform(0, TAU)
        upper_leaves = []
        for k in range(n_leaves):
            s = 0.06 + 0.92 * (k / max(n_leaves - 1, 1)) ** 0.85
            pos, tan = sample_path(pts, s)
            az = az0 + k * GOLDEN_ANGLE + srng.uniform(-0.15, 0.15)
            elev = math.radians(12 + 50 * s) + srng.uniform(-0.12, 0.12)
            if p.stage == 'SPRING':
                elev = math.radians(25 + 40 * s)
            d = Vector((math.cos(az) * math.cos(elev),
                        math.sin(az) * math.cos(elev),
                        math.sin(elev)))
            outward = Vector((math.cos(az), math.sin(az), 0.0))
            r_here = r0 * (1.0 - 0.75 * s)
            origin = pos + outward * r_here * 0.8

            size = p.leaf_length * size_mul * (1.0 - 0.72 * s ** 1.25) * srng.uniform(0.85, 1.1)
            if s < 0.12:  # 最下部の葉は少し小さめ
                size *= 0.8
            lobes_k = max(0, int(round(p.lobes * (1.08 - 0.95 * s))))
            depth_k = p.lobe_depth * (1.0 - 0.55 * s)
            width_k = p.leaf_width * (1.0 - 0.5 * s ** 1.5)
            droop_k = p.droop * (1.0 - 0.6 * s)
            dry = p.wither * max(0.0, 1.0 - s / 0.35) * srng.uniform(0.6, 1.0)

            lrng = random.Random(srng.random())
            add_leaf(b, origin, d, srng.uniform(-0.3, 0.3),
                     leaf_params(size, lobes_k, depth_k, width_k, droop_k, lrng),
                     h=s, var=srng.random(), dry=dry)
            if s > p.flower_start:
                upper_leaves.append((s, az, origin))

        # ---- 花序 (秋) ----
        if flowering:
            fs = p.flower_start
            for (s, az, origin) in upper_leaves:
                rel = (s - fs) / max(1.0 - fs, 1e-6)
                blen = height * (0.22 * (1.0 - rel) + 0.04) * srng.uniform(0.8, 1.15)
                elev = math.radians(58 + 15 * rel)
                d = Vector((math.cos(az) * math.cos(elev),
                            math.sin(az) * math.cos(elev),
                            math.sin(elev)))
                add_panicle_branch(b, origin, d, blen, p, srng)
            # 頂生の穂
            add_heads_on_axis(b, pts, 0.86, 1.0, p, srng)

    # ---- ロゼット葉 (根生葉) ----
    n_ros = int(round(p.rosette_leaves * ros_mul))
    if n_ros > 0:
        for ci, base in enumerate(bases):
            crng = random.Random(p.seed * 31 + ci * 977)
            count = n_ros if ci == 0 else max(0, int(n_ros * crng.uniform(0.3, 0.8)))
            az0 = crng.uniform(0, TAU)
            for k in range(count):
                az = az0 + k * GOLDEN_ANGLE + crng.uniform(-0.2, 0.2)
                elev = math.radians(crng.uniform(18, 40)
                                    if p.stage == 'SPRING' else crng.uniform(5, 22))
                d = Vector((math.cos(az) * math.cos(elev),
                            math.sin(az) * math.cos(elev),
                            math.sin(elev)))
                size = p.leaf_length * size_mul * crng.uniform(0.9, 1.25)
                if p.stage == 'SPRING':
                    size *= 0.75 + 0.5 * (1.0 - k / max(count, 1))
                dry = p.wither * crng.uniform(0.7, 1.0) if p.stage != 'SPRING' else 0.0
                lrng = random.Random(crng.random())
                params = leaf_params(size, p.lobes, p.lobe_depth, p.leaf_width,
                                     p.droop * 1.4, lrng)
                params["petiole"] = 0.25
                add_leaf(b, base + Vector((0, 0, 0.004)), d, crng.uniform(-0.25, 0.25),
                         params, h=0.0, var=crng.random(), dry=dry)
    return b


def add_panicle_branch(b, origin, d, blen, p, rng):
    """葉腋から出る花序の枝と、うつむく頭花."""
    nseg = 6
    side = d.cross(WORLD_Z)
    if side.length < 1e-4:
        side = Vector((1, 0, 0))
    side.normalize()
    pts = [origin + d * (blen * u) + WORLD_Z * (blen * 0.25 * u * u)
           for u in (i / nseg for i in range(nseg + 1))]
    r0 = p.stem_radius * 0.3
    add_tube(b, pts, [r0 * (1.0 - 0.6 * i / nseg) for i in range(nseg + 1)],
             [1.0] * (nseg + 1), 4, MAT_STEM)

    # 小さな線形の苞葉
    for u in (0.2, 0.55):
        pos, tan = sample_path(pts, u)
        az_side = side if rng.random() < 0.5 else -side
        bd = (tan * 0.5 + az_side * 0.7 + WORLD_Z * 0.2).normalized()
        lrng = random.Random(rng.random())
        params = dict(length=p.leaf_length * 0.22 * rng.uniform(0.7, 1.2),
                      width_ratio=0.22, lobes=0, depth=0.0, slant=0.0, teeth=0.0,
                      petiole=0.05, fold=0.1, droop=0.1, curl=0.0,
                      detail=min(p.detail, 0.6), rng=lrng)
        add_leaf(b, pos, bd, 0.0, params, h=1.0, var=rng.random(), dry=0.0)

    add_heads_on_axis(b, pts, 0.18, 1.0, p, rng, side_hint=side)


def add_heads_on_axis(b, pts, s0, s1, p, rng, side_hint=None):
    """軸に沿って頭花 (小さな楕円体) を互生させる."""
    total = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)) * (s1 - s0)
    spacing = 0.009 / max(p.flower_density, 0.05)
    n = max(2, int(total / spacing))
    L = p.head_size
    for k in range(n):
        s = s0 + (s1 - s0) * (k + rng.uniform(0.0, 0.6)) / n
        s = min(s, s1)
        pos, tan = sample_path(pts, s)
        ref = side_hint if side_hint is not None else Vector((1, 0, 0))
        side = tan.cross(ref)
        if side.length < 1e-4:
            side = tan.cross(Vector((0, 1, 0)))
        side.normalize()
        ang = k * 2.4 + rng.uniform(-0.4, 0.4)
        out = (Matrix.Rotation(ang, 3, tan) @ side).normalized()
        axis = (out * 0.65 - WORLD_Z * 0.75 + tan * 0.1).normalized()  # うつむく
        size = L * rng.uniform(0.8, 1.15)
        center = pos + out * (size * 0.45) + axis * (size * 0.45)
        add_ellipsoid(b, center, axis, size, size * 0.42, h=1.0)


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------

def _set_input(node, names, value):
    for n in names:
        sock = node.inputs.get(n)
        if sock is not None:
            try:
                sock.default_value = value
            except (TypeError, ValueError):
                pass
            return sock
    return None


def _socket(sockets, identifier):
    for s in sockets:
        if s.identifier == identifier:
            return s
    return None


def _mix_color(nt, a, b, fac, loc):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.location = loc
    links = nt.links
    fin = _socket(m.inputs, "Factor_Float")
    ain = _socket(m.inputs, "A_Color")
    bin_ = _socket(m.inputs, "B_Color")
    for sock, val in ((fin, fac), (ain, a), (bin_, b)):
        if isinstance(val, bpy.types.NodeSocket):
            links.new(val, sock)
        else:
            sock.default_value = val
    return _socket(m.outputs, "Result_Color")


def _new_material(name):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except AttributeError:
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    return mat, nt


def _attr(nt, name, loc):
    n = nt.nodes.new("ShaderNodeAttribute")
    n.attribute_name = name
    n.location = loc
    return n.outputs["Fac"]


def make_leaf_material(p):
    mat, nt = _new_material("Yomogi_Leaf")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (300, 100)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-600, -300)

    top = tuple(p.leaf_color) + (1.0,)
    top_alt = (top[0] * 0.75 + 0.03, top[1] * 0.85 + 0.02, top[2] * 0.6, 1.0)
    under = tuple(p.underside_color) + (1.0,)
    dry_col = (0.36, 0.28, 0.12, 1.0)

    c1 = _mix_color(nt, top, top_alt, _attr(nt, "yomogi_var", (-900, 200)), (-500, 200))
    dry_fac = _attr(nt, "yomogi_dry", (-900, 0))
    c2 = _mix_color(nt, c1, dry_col, dry_fac, (-250, 200))
    u2 = _mix_color(nt, under, (0.55, 0.5, 0.4, 1.0), dry_fac, (-250, -100))
    col = _mix_color(nt, c2, u2, geo.outputs["Backfacing"], (0, 100))

    nt.links.new(col, bsdf.inputs["Base Color"])
    _set_input(bsdf, ["Roughness"], 0.62)
    _set_input(bsdf, ["Sheen Weight", "Sheen"], 0.6)
    _set_input(bsdf, ["Sheen Roughness"], 0.4)

    trans = nt.nodes.new("ShaderNodeBsdfTranslucent")
    trans.location = (300, -300)
    nt.links.new(col, trans.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (650, 0)
    mix.inputs[0].default_value = 0.15
    nt.links.new(bsdf.outputs[0], mix.inputs[1])
    nt.links.new(trans.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])

    mat.diffuse_color = top
    _set_backface(mat)
    return mat


def make_stem_material(p):
    mat, nt = _new_material("Yomogi_Stem")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (250, 0)
    h = _attr(nt, "yomogi_h", (-600, 0))
    pw = nt.nodes.new("ShaderNodeMath")
    pw.operation = 'POWER'
    pw.location = (-350, 0)
    nt.links.new(h, pw.inputs[0])
    pw.inputs[1].default_value = 0.6
    col = _mix_color(nt, tuple(p.stem_base_color) + (1.0,),
                     tuple(p.stem_top_color) + (1.0,), pw.outputs[0], (-100, 0))
    nt.links.new(col, bsdf.inputs["Base Color"])
    _set_input(bsdf, ["Roughness"], 0.55)
    _set_input(bsdf, ["Sheen Weight", "Sheen"], 0.4)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = tuple(p.stem_top_color) + (1.0,)
    return mat


def make_flower_material(p):
    mat, nt = _new_material("Yomogi_Flower")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = tuple(p.flower_color) + (1.0,)
    _set_input(bsdf, ["Roughness"], 0.8)
    _set_input(bsdf, ["Sheen Weight", "Sheen"], 0.5)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = tuple(p.flower_color) + (1.0,)
    return mat


def _set_backface(mat):
    for attr, val in (("use_backface_culling", False),):
        if hasattr(mat, attr):
            setattr(mat, attr, val)


# ---------------------------------------------------------------------------
# Operator / UI
# ---------------------------------------------------------------------------

class MESH_OT_yomogi_add(bpy.types.Operator):
    """ヨモギを生成して 3D カーソル位置に追加"""
    bl_idname = "mesh.yomogi_add"
    bl_label = "ヨモギを追加"
    bl_options = {'REGISTER', 'UNDO'}

    seed: IntProperty(name="シード", default=1, min=0)
    stage: EnumProperty(
        name="季節",
        items=[
            ('SPRING', "春 (若芽)", "背の低い若芽とロゼット。草餅用の摘みごろ"),
            ('SUMMER', "夏 (成長)", "茎が伸びて葉が茂った状態"),
            ('AUTUMN', "秋 (開花)", "円錐花序に小さな頭花をつける"),
        ],
        default='SUMMER',
    )

    # 株
    stem_count: IntProperty(name="茎の本数", default=5, min=1, max=60)
    spread: FloatProperty(name="広がり半径", default=0.15, min=0.0, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height: FloatProperty(name="草丈", default=0.8, min=0.05, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height_var: FloatProperty(name="草丈のばらつき", default=0.25, min=0.0, max=0.9)
    lean: FloatProperty(name="傾き", default=0.15, min=0.0, max=1.0)
    stem_radius: FloatProperty(name="茎の太さ", default=0.004, min=0.0005, max=0.05,
                               unit='LENGTH', subtype='DISTANCE')
    stem_sides: IntProperty(name="茎の分割数", default=6, min=3, max=16)

    # 葉
    leaves_per_stem: IntProperty(name="茎あたりの葉数", default=22, min=3, max=120)
    rosette_leaves: IntProperty(name="根生葉の数", default=5, min=0, max=40)
    leaf_length: FloatProperty(name="葉の長さ", default=0.09, min=0.005, max=0.5,
                               unit='LENGTH', subtype='DISTANCE')
    leaf_width: FloatProperty(name="葉の幅 (比率)", default=0.75, min=0.1, max=1.5)
    lobes: IntProperty(name="裂片数 (片側)", default=3, min=0, max=6)
    lobe_depth: FloatProperty(name="切れ込みの深さ", default=0.75, min=0.0, max=0.97,
                              subtype='FACTOR')
    lobe_slant: FloatProperty(name="裂片の前傾", default=0.25, min=0.0, max=1.5)
    teeth: FloatProperty(name="鋸歯", default=0.45, min=0.0, max=1.0, subtype='FACTOR')
    fold: FloatProperty(name="中肋の折れ", default=0.15, min=-1.0, max=1.0)
    curl: FloatProperty(name="縁の反り", default=-0.08, min=-1.0, max=1.0)
    droop: FloatProperty(name="葉先の垂れ", default=0.18, min=0.0, max=1.0)
    wither: FloatProperty(name="下葉の枯れ", default=0.15, min=0.0, max=1.0,
                          subtype='FACTOR')

    # 花
    flower_start: FloatProperty(name="花序の開始位置", default=0.55, min=0.1, max=0.95,
                                subtype='FACTOR')
    flower_density: FloatProperty(name="頭花の密度", default=1.0, min=0.0, max=4.0)
    head_size: FloatProperty(name="頭花のサイズ", default=0.0035, min=0.0005, max=0.03,
                             unit='LENGTH', subtype='DISTANCE')

    # 品質・色
    detail: FloatProperty(name="ディテール", default=1.0, min=0.3, max=3.0)
    leaf_color: FloatVectorProperty(name="葉 (表)", subtype='COLOR', size=3,
                                    default=(0.06, 0.16, 0.035), min=0.0, max=1.0)
    underside_color: FloatVectorProperty(name="葉 (裏・綿毛)", subtype='COLOR', size=3,
                                         default=(0.55, 0.6, 0.52), min=0.0, max=1.0)
    stem_base_color: FloatVectorProperty(name="茎 (根元)", subtype='COLOR', size=3,
                                         default=(0.18, 0.06, 0.07), min=0.0, max=1.0)
    stem_top_color: FloatVectorProperty(name="茎 (先端)", subtype='COLOR', size=3,
                                        default=(0.12, 0.2, 0.07), min=0.0, max=1.0)
    flower_color: FloatVectorProperty(name="頭花", subtype='COLOR', size=3,
                                      default=(0.32, 0.22, 0.12), min=0.0, max=1.0)

    def draw(self, context):
        col = self.layout.column()
        col.use_property_split = True
        col.use_property_decorate = False

        box = col.box()
        box.label(text="基本", icon='OUTLINER_OB_MESH')
        box.prop(self, "seed")
        box.prop(self, "stage")
        box.prop(self, "detail")

        box = col.box()
        box.label(text="株・茎", icon='CURVE_PATH')
        for n in ("stem_count", "spread", "height", "height_var", "lean",
                  "stem_radius", "stem_sides"):
            box.prop(self, n)

        box = col.box()
        box.label(text="葉", icon='OUTLINER_DATA_LIGHTPROBE')
        for n in ("leaves_per_stem", "rosette_leaves", "leaf_length", "leaf_width",
                  "lobes", "lobe_depth", "lobe_slant", "teeth", "fold", "curl",
                  "droop", "wither"):
            box.prop(self, n)

        box = col.box()
        box.label(text="花 (秋のみ)", icon='OUTLINER_OB_POINTCLOUD')
        box.active = self.stage == 'AUTUMN'
        for n in ("flower_start", "flower_density", "head_size"):
            box.prop(self, n)

        box = col.box()
        box.label(text="色", icon='COLOR')
        for n in ("leaf_color", "underside_color", "stem_base_color",
                  "stem_top_color", "flower_color"):
            box.prop(self, n)

    def execute(self, context):
        builder = build_yomogi(self)
        me = builder.to_mesh("Yomogi")
        for mat in (make_leaf_material(self), make_stem_material(self),
                    make_flower_material(self)):
            me.materials.append(mat)

        obj = bpy.data.objects.new("Yomogi", me)
        obj.location = context.scene.cursor.location.copy()
        context.collection.objects.link(obj)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        self.report({'INFO'}, "ヨモギ: %d 頂点 / %d 面" % (len(me.vertices), len(me.polygons)))
        return {'FINISHED'}


class VIEW3D_PT_yomogi(bpy.types.Panel):
    bl_label = "ヨモギ生成"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "ヨモギ"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        for stage, label, icon in (('SPRING', "春 (若芽)", 'OUTLINER_OB_LIGHTPROBE'),
                                   ('SUMMER', "夏 (成長)", 'OUTLINER_OB_MESH'),
                                   ('AUTUMN', "秋 (開花)", 'OUTLINER_OB_POINTCLOUD')):
            op = col.operator(MESH_OT_yomogi_add.bl_idname, text="ヨモギ: " + label, icon=icon)
            op.stage = stage
            op.seed = random.randint(0, 99999)
        layout.label(text="生成後、左下の「調整」パネルで")
        layout.label(text="形・色を変更できます")


def menu_func(self, context):
    self.layout.operator(MESH_OT_yomogi_add.bl_idname, text="ヨモギ (Yomogi)",
                         icon='OUTLINER_OB_MESH')


classes = (MESH_OT_yomogi_add, VIEW3D_PT_yomogi)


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

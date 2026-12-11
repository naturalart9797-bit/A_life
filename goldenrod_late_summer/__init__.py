# SPDX-License-Identifier: GPL-3.0-or-later
"""
セイタカアワダチソウ（Solidago altissima）晩夏ジェネレーター

晩夏（8月下旬〜9月）の姿だけを生成する:
  - 背の高い一本立ちの茎（根元は赤褐色、上部は緑）
  - 披針形の葉が密に互生し、下の方の葉は枯れ始め・一部落葉
  - 茎頂に円錐状〜羽毛状の花序。枝は斜め上向きで先がわずかにしなる。
    頭花は枝元・下の枝から黄金色に咲き進み、穂先や一部の株には黄緑のつぼみが残る。
"""

bl_info = {
    "name": "セイタカアワダチソウ（晩夏）Goldenrod Late Summer",
    "author": "A_life",
    "version": (1, 1, 0),
    "blender": (3, 6, 0),
    "location": "View3D > 追加 > メッシュ > セイタカアワダチソウ（晩夏） / サイドバー > Goldenrod",
    "description": "晩夏のセイタカアワダチソウの群落を手続き的に生成します",
    "category": "Add Mesh",
}

import math
import random

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))
GOLDEN_ANGLE = math.radians(137.508)

# 色（リニア値）。頂点カラー属性 "Col" に書き込み、マテリアルで参照する。
C_STEM_BASE = (0.155, 0.061, 0.026)   # 根元の赤褐色
C_STEM_TOP = (0.115, 0.188, 0.032)    # 上部の緑
C_LEAF = (0.045, 0.105, 0.022)        # 葉の濃い緑
C_LEAF_UPPER = (0.095, 0.165, 0.020)  # 上部の若い葉（やや黄緑）
C_WITHER = (0.188, 0.115, 0.038)      # 枯れかけた下葉
C_WITHER_2 = (0.120, 0.110, 0.030)    # 黄変途中の下葉
C_BUD = (0.223, 0.305, 0.032)         # 若いつぼみ
C_BUD_RIPE = (0.52, 0.46, 0.022)    # 色づき始めたつぼみ
C_FLOWER = (0.86, 0.50, 0.004)       # 開いた頭花の黄金色
C_FLOWER_2 = (1.00, 0.70, 0.012)     # 明るい黄色（色ムラ用）
C_INVOLUCRE = (0.300, 0.330, 0.040)   # 総苞

MAT_STEM, MAT_LEAF, MAT_HEAD = 0, 1, 2


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_col(a, b, t):
    return tuple(lerp(x, y, t) for x, y in zip(a, b))


def jitter_col(c, rng, amount):
    k = 1.0 + rng.uniform(-amount, amount)
    return tuple(max(0.0, x * k * (1.0 + rng.uniform(-amount, amount) * 0.5)) for x in c)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def side_of(d):
    """方向 d に直交する水平寄りの軸。"""
    s = d.cross(UP)
    if s.length < 1e-6:
        s = Vector((1.0, 0.0, 0.0))
    return s.normalized()


class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.mats = []
        self.cols = []

    def v(self, co):
        self.verts.append((co[0], co[1], co[2]))
        return len(self.verts) - 1

    def f(self, idx, mat, col):
        self.faces.append(idx)
        self.mats.append(mat)
        self.cols.append(col)

    def build(self, name, materials):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)
        me.polygons.foreach_set("material_index", self.mats)

        loop_cols = []
        for face, c in zip(self.faces, self.cols):
            rgba = (c[0], c[1], c[2], 1.0)
            for _ in face:
                loop_cols.extend(rgba)
        attr = me.color_attributes.new("Col", 'FLOAT_COLOR', 'CORNER')
        attr.data.foreach_set("color", loop_cols)
        if hasattr(me.color_attributes, "active_color"):
            me.color_attributes.active_color = attr
        if hasattr(me.color_attributes, "render_color_index"):
            me.color_attributes.render_color_index = 0

        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()

        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        for m in materials:
            me.materials.append(m)
        me.update()
        return me


# ---------------------------------------------------------------------------
# 形状プリミティブ
# ---------------------------------------------------------------------------

def tube(b, pts, radii, cols, sides, mat, cap=True):
    rings = []
    prev_n = None
    angles = [2.0 * math.pi * k / sides for k in range(sides)]
    for i, p in enumerate(pts):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == len(pts) - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        t.normalize()
        if prev_n is None:
            ref = UP if abs(t.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            n = t.cross(ref).normalized()
        else:
            n = prev_n - t * prev_n.dot(t)
            n = n.normalized() if n.length > 1e-8 else side_of(t)
        prev_n = n
        bn = t.cross(n)
        rings.append([b.v(p + (n * math.cos(a) + bn * math.sin(a)) * radii[i]) for a in angles])
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        for k in range(sides):
            k2 = (k + 1) % sides
            b.f([r0[k], r0[k2], r1[k2], r1[k]], mat, cols[i])
    if cap:
        tip = b.v(pts[-1] + (pts[-1] - pts[-2]).normalized() * radii[-1])
        r = rings[-1]
        for k in range(sides):
            b.f([r[k], r[(k + 1) % sides], tip], mat, cols[-1])


def leaf(b, base, direction, length, width, droop, fold, twist, col, segs=8):
    """披針形・無柄の葉。先へ行くほど垂れ下がり、中肋で軽く V 字に折れる。"""
    f = direction.normalized()
    s0 = side_of(f)
    s0 = Matrix.Rotation(twist, 3, f) @ s0
    step = length / segs
    pos = base.copy()
    rows = []
    norm_max = 0.347  # u^0.6*(1-u) の最大値
    for i in range(segs + 1):
        u = i / segs
        rot = Matrix.Rotation(-droop * u, 3, s0)
        d = rot @ f
        if i > 0:
            pos = pos + d * step
        n = s0.cross(d).normalized()
        w = width * (u ** 0.6) * (1.0 - u) / norm_max
        if i == 0 or i == segs:
            rows.append([b.v(pos)])
        else:
            # 鋸歯の雰囲気を出すため縁をわずかに波打たせる
            wv = w * (1.0 + 0.06 * (1 if i % 2 else -1))
            lft = pos - s0 * wv + n * (fold * wv)
            rgt = pos + s0 * wv + n * (fold * wv)
            rows.append([b.v(lft), b.v(pos), b.v(rgt)])
    for i in range(segs):
        a, c = rows[i], rows[i + 1]
        if len(a) == 1:
            b.f([a[0], c[0], c[1]], MAT_LEAF, col)
            b.f([a[0], c[1], c[2]], MAT_LEAF, col)
        elif len(c) == 1:
            b.f([a[0], a[1], c[0]], MAT_LEAF, col)
            b.f([a[1], a[2], c[0]], MAT_LEAF, col)
        else:
            b.f([a[0], a[1], c[1], c[0]], MAT_LEAF, col)
            b.f([a[1], a[2], c[2], c[1]], MAT_LEAF, col)


def flower_head(b, p, axis, size, opened, col_body, rng, col_ray=C_FLOWER):
    """頭花。つぼみは細長い五角両錐、開花したものは総苞＋黄色い舌状花の星形。"""
    a = axis.normalized()
    s = side_of(a)
    t = a.cross(s)
    ph = rng.uniform(0.0, 2.0 * math.pi)
    sides = 5
    bottom = b.v(p)
    if not opened:
        rc = p + a * (size * 0.55)
        ring = []
        for k in range(sides):
            ang = ph + 2.0 * math.pi * k / sides
            ring.append(b.v(rc + (s * math.cos(ang) + t * math.sin(ang)) * size * 0.27))
        top = b.v(p + a * size)
        for k in range(sides):
            k2 = (k + 1) % sides
            b.f([bottom, ring[k2], ring[k]], MAT_HEAD, col_body)
            b.f([ring[k], ring[k2], top], MAT_HEAD, col_body)
    else:
        rc = p + a * (size * 0.6)
        ring = []
        for k in range(sides):
            ang = ph + 2.0 * math.pi * k / sides
            ring.append(b.v(rc + (s * math.cos(ang) + t * math.sin(ang)) * size * 0.3))
        for k in range(sides):
            b.f([bottom, ring[(k + 1) % sides], ring[k]], MAT_HEAD, C_INVOLUCRE)
        center = b.v(p + a * (size * 0.78))
        for k in range(sides):
            k2 = (k + 1) % sides
            ang = ph + 2.0 * math.pi * (k + 0.5) / sides
            tip = b.v(p + a * (size * 0.72) + (s * math.cos(ang) + t * math.sin(ang)) * size * 0.75)
            b.f([ring[k], ring[k2], tip], MAT_HEAD, col_ray)
            b.f([ring[k], ring[k2], center], MAT_HEAD, col_body)


# ---------------------------------------------------------------------------
# 1 株の生成
# ---------------------------------------------------------------------------

class Spine:
    def __init__(self, pts):
        self.pts = pts
        self.n = len(pts) - 1

    def at(self, t):
        x = clamp(t) * self.n
        i = min(int(x), self.n - 1)
        f = x - i
        return self.pts[i].lerp(self.pts[i + 1], f)

    def tangent(self, t):
        x = clamp(t) * self.n
        i = min(int(x), self.n - 1)
        return (self.pts[i + 1] - self.pts[i]).normalized()


def path_points(origin, d0, length, arch, segs):
    """d0 方向へ伸び、先端ほど下へ弧を描く枝の中心線。"""
    s = side_of(d0)
    pts = [origin.copy()]
    dirs = []
    pos = origin.copy()
    step = length / segs
    for i in range(segs):
        u = (i + 0.5) / segs
        d = Matrix.Rotation(-arch * u, 3, s) @ d0
        pos = pos + d * step
        pts.append(pos.copy())
        dirs.append(d)
    dirs.append(dirs[-1])
    return pts, dirs


def heads_along(b, pts, dirs, u0, count, size, bloom_base, rng, secund=True, radial=0.0028):
    segs = len(pts) - 1
    if count <= 0:
        return
    for j in range(count):
        u = u0 + (1.0 - u0) * (j + rng.uniform(0.0, 0.8)) / count
        x = clamp(u) * segs
        i = min(int(x), segs - 1)
        f = x - i
        p = pts[i].lerp(pts[i + 1], f)
        d = dirs[i]
        s = side_of(d)
        n_up = s.cross(d).normalized()
        # 頭花は 2〜4 個ずつ小さな房になって付く
        for _ in range(rng.randint(3, 5)):
            if secund:
                spread = rng.uniform(-1.6, 1.6)  # 枝の上側に偏って並ぶ（片側性）
            else:
                spread = rng.uniform(-math.pi, math.pi)
            off = Matrix.Rotation(spread, 3, d) @ n_up
            sz = size * rng.uniform(0.85, 1.15) * (1.0 - 0.3 * u)
            pos = p + off * (radial + rng.uniform(0.0, 1.1) * sz) + d * rng.uniform(-0.7, 0.7) * sz
            axis = (off * 0.75 + d * 0.35 + UP * 0.45).normalized()
            # 枝の元から先へ咲き進む。先端ほどつぼみが残る
            prob = clamp(bloom_base * (1.6 - 0.8 * u) + (bloom_base - 0.5) * 0.8)
            opened = rng.random() < prob
            ripe = clamp(bloom_base * 1.6 * (1.25 - 0.5 * u) + rng.uniform(-0.25, 0.25))
            col = lerp_col(C_BUD, C_BUD_RIPE, ripe)
            if opened:
                col = lerp_col(C_FLOWER, (0.55, 0.36, 0.008), rng.uniform(0.0, 0.6))
            col = jitter_col(col, rng, 0.08)
            ray = jitter_col(lerp_col(C_FLOWER, C_FLOWER_2, rng.random()), rng, 0.06)
            flower_head(b, pos, axis, sz * (1.25 if opened else 1.0), opened, col, rng, ray)


def build_plant(rng, p):
    b = MeshBuilder()
    H = p.height * (1.0 + rng.uniform(-p.height_var, p.height_var))
    pan_frac = 0.34  # 花序が占める割合
    bloom = clamp(p.bloom * rng.uniform(0.55, 1.15)) if p.bloom_var else p.bloom

    # --- 茎の中心線（傾き・わずかな S 字・先端のうなだれ） ---
    lean_dir = Vector((math.cos(rng.uniform(0, 6.283)), math.sin(rng.uniform(0, 6.283)), 0.0)).normalized()
    tilt = math.tan(math.radians(p.lean) * rng.uniform(0.2, 1.0))
    wob_dir = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 0.0))
    wob_dir = wob_dir.normalized() if wob_dir.length > 1e-6 else lean_dir
    nod = rng.uniform(0.02, 0.07) * H  # 晩夏の花序の先はまだ少しうなだれる
    N = 28
    pts = []
    for i in range(N + 1):
        t = i / N
        off = lean_dir * (tilt * H * t) + wob_dir * (0.015 * H * math.sin(t * math.pi * 1.5))
        top = max(0.0, (t - 0.88) / 0.12)
        off += lean_dir * (nod * top * top)
        z = H * t - nod * 0.5 * top * top
        pts.append(Vector((off.x, off.y, z)))
    spine = Spine(pts)

    r_base = 0.0065 * (H / 1.8) ** 0.6
    radii = [lerp(r_base, 0.0012, (i / N) ** 0.8) for i in range(N + 1)]
    stem_cols = []
    for i in range(N + 1):
        t = i / N
        stem_cols.append(lerp_col(C_STEM_BASE, C_STEM_TOP, clamp((t - 0.05) / 0.45)))
    tube(b, pts, radii, stem_cols, p.stem_sides, MAT_STEM)

    plant_tint = rng.uniform(-0.08, 0.08)

    def tint(c):
        return (c[0] * (1 + plant_tint), c[1] * (1 + plant_tint * 0.5), c[2])

    # --- 葉（互生・密生） ---
    leaf_start, leaf_end = 0.06, 1.0 - pan_frac * 0.55
    zone = (leaf_end - leaf_start) * H
    n_leaves = max(4, int(zone / 0.015 * p.leaf_density))
    phi = rng.uniform(0, 6.283)
    for i in range(n_leaves):
        tl = i / max(1, n_leaves - 1)
        t = lerp(leaf_start, leaf_end, tl) + rng.uniform(-0.004, 0.004)
        phi += GOLDEN_ANGLE + rng.uniform(-0.25, 0.25)
        withered = tl < p.withered
        if withered and rng.random() < 0.45:
            continue  # 下葉はすでに落ちている
        base = spine.at(t)
        T = spine.tangent(t)
        out = Vector((math.cos(phi), math.sin(phi), 0.0))
        out = (out - T * out.dot(T)).normalized()
        size_t = math.sin(math.pi * clamp(0.25 + 0.75 * tl)) * 0.55 + 0.45
        size_t *= 1.0 - 0.45 * tl * tl
        L = p.leaf_length * size_t * rng.uniform(0.85, 1.15) * (H / 1.8) ** 0.3
        W = L * rng.uniform(0.085, 0.11)
        ang = math.radians(lerp(58, 38, tl) + rng.uniform(-8, 8))
        d = (T * math.cos(ang) + out * math.sin(ang)).normalized()
        droop = lerp(0.55, 0.2, tl) * rng.uniform(0.7, 1.2)
        fold = rng.uniform(0.15, 0.4)
        if withered:
            droop += rng.uniform(0.6, 1.4)
            fold += 0.3
            col = lerp_col(C_WITHER_2, C_WITHER, rng.random())
        else:
            col = tint(lerp_col(C_LEAF, C_LEAF_UPPER, tl ** 2))
        col = jitter_col(col, rng, 0.07)
        base = base + out * radii[int(t * N)] * 0.8
        leaf(b, base, d, L, W, droop, fold, rng.uniform(-0.3, 0.3), col)

    # --- 花序（円錐状。晩夏なので枝は斜め上向き、まだ広がり切らない） ---
    t0 = 1.0 - pan_frac
    n_br = max(8, int(46 * p.head_density ** 0.5))
    br_max = H * 0.13 * rng.uniform(0.85, 1.15)
    head_size = 0.0058
    phi = rng.uniform(0, 6.283)
    for i in range(n_br):
        tb = i / n_br  # 0=花序の下端, 1=先端
        t = lerp(t0, 0.985, tb)
        phi += GOLDEN_ANGLE + rng.uniform(-0.2, 0.2)
        origin = spine.at(t)
        T = spine.tangent(t)
        out = Vector((math.cos(phi), math.sin(phi), 0.0))
        out = (out - T * out.dot(T)).normalized()
        Lb = br_max * ((1.0 - tb) ** 0.85 * 0.9 + 0.1) * rng.uniform(0.8, 1.1)
        ang = math.radians(lerp(46, 18, tb) + rng.uniform(-6, 6))
        d0 = (T * math.cos(ang) + out * math.sin(ang)).normalized()
        arch = p.arch * rng.uniform(0.6, 1.2) * (1.0 - 0.5 * tb)
        segs = 6
        bpts, bdirs = path_points(origin, d0, Lb, arch, segs)
        brad = [lerp(0.0013, 0.0005, k / segs) for k in range(segs + 1)]
        bcol = [C_STEM_TOP] * (segs + 1)
        tube(b, bpts, brad, bcol, 4, MAT_STEM, cap=False)

        # 枝元の小さな苞葉
        if rng.random() < 0.8:
            bl = Lb * rng.uniform(0.25, 0.5) + 0.01
            bd = (T * math.cos(ang * 0.8) + out * math.sin(ang * 0.8)).normalized()
            bd = Matrix.Rotation(rng.uniform(-0.5, 0.5), 3, T) @ bd
            leaf(b, origin, bd, bl, bl * 0.13, 0.4, 0.2, 0.0, jitter_col(tint(C_LEAF_UPPER), rng, 0.08), segs=5)

        bloom_here = clamp(bloom * (1.3 - 0.6 * tb))  # 下の枝ほど咲き進んでいる
        count = int(Lb * 240 * p.head_density)
        heads_along(b, bpts, bdirs, 0.08, count, head_size, bloom_here, rng)

        # 下部の長い枝には短い小枝を付けて房を厚くする
        if Lb > br_max * 0.4 and p.head_density > 0.3:
            for k in (1, 3, 5):
                sp = bpts[k]
                sd = bdirs[k]
                so = side_of(sd) * (1 if (k + i) % 2 else -1)
                sd2 = (sd * 0.8 + so * 0.5 + UP * 0.2).normalized()
                sL = Lb * rng.uniform(0.25, 0.4)
                spts, sdirs = path_points(sp, sd2, sL, arch * 0.6, 3)
                tube(b, spts, [0.0007, 0.0006, 0.0005, 0.0004], [C_STEM_TOP] * 4, 3, MAT_STEM, cap=False)
                heads_along(b, spts, sdirs, 0.1, int(sL * 220 * p.head_density), head_size * 0.95, bloom_here, rng)

    # 主軸の先端にも頭花
    apts = [spine.at(lerp(t0, 1.0, k / 8)) for k in range(9)]
    adirs = [spine.tangent(lerp(t0, 1.0, k / 8)) for k in range(9)]
    heads_along(b, apts, adirs, 0.55, int(pan_frac * H * 120 * p.head_density), head_size, bloom * 0.8, rng,
                secund=False, radial=0.002)

    return b


# ---------------------------------------------------------------------------
# マテリアル
# ---------------------------------------------------------------------------

def get_material(name, roughness, sheen=0.0):
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = False
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.get("Material Output") or nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs[0], out.inputs[0])
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    attr.location = (bsdf.location.x - 300, bsdf.location.y)
    nt.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = roughness
    for key in ("Sheen Weight", "Sheen"):
        if sheen and key in bsdf.inputs:
            bsdf.inputs[key].default_value = sheen
            break
    mat.diffuse_color = (0.15, 0.25, 0.05, 1.0)
    return mat


def materials():
    return [
        get_material("Goldenrod_Stem", 0.6, 0.1),
        get_material("Goldenrod_Leaf", 0.55, 0.15),   # 葉や茎には細かい毛 → シーン
        get_material("Goldenrod_Head", 0.7, 0.05),
    ]


# ---------------------------------------------------------------------------
# オペレーター / UI
# ---------------------------------------------------------------------------

def scatter(rng, count, radius):
    """地下茎で広がる群落らしく、密集しつつ重ならない配置。"""
    pts = []
    min_d = max(0.04, radius * 1.6 / math.sqrt(max(count, 1)) * 0.55)
    tries = 0
    while len(pts) < count and tries < count * 200:
        tries += 1
        r = radius * math.sqrt(rng.random())
        a = rng.uniform(0, 2 * math.pi)
        q = Vector((r * math.cos(a), r * math.sin(a), 0.0))
        if all((q - o).length >= min_d for o in pts):
            pts.append(q)
    return pts


class GOLDENROD_OT_add(bpy.types.Operator):
    bl_idname = "mesh.goldenrod_late_summer_add"
    bl_label = "セイタカアワダチソウ（晩夏）"
    bl_description = "晩夏のセイタカアワダチソウの群落を生成"
    bl_options = {'REGISTER', 'UNDO'}

    seed: IntProperty(name="シード", default=1, min=0)
    count: IntProperty(name="本数", default=9, min=1, max=300)
    radius: FloatProperty(name="群落の半径", default=0.6, min=0.0, max=20.0, unit='LENGTH')
    height: FloatProperty(name="草丈", default=1.8, min=0.4, max=3.5, unit='LENGTH')
    height_var: FloatProperty(name="草丈のばらつき", default=0.15, min=0.0, max=0.5, subtype='FACTOR')
    lean: FloatProperty(name="傾き（度）", default=7.0, min=0.0, max=30.0)
    leaf_density: FloatProperty(name="葉の密度", default=1.0, min=0.2, max=2.5)
    leaf_length: FloatProperty(name="葉の長さ", default=0.13, min=0.03, max=0.25, unit='LENGTH')
    withered: FloatProperty(name="枯れた下葉の割合", default=0.15, min=0.0, max=0.4, subtype='FACTOR')
    head_density: FloatProperty(name="頭花の密度", default=1.0, min=0.1, max=2.0)
    bloom: FloatProperty(
        name="開花度", default=0.75, min=0.0, max=1.0, subtype='FACTOR',
        description="0=黄緑のつぼみ、1=穂全体が黄金色。下の枝・枝元から咲き進む",
    )
    bloom_var: BoolProperty(name="株ごとに開花度をばらつかせる", default=True)
    arch: FloatProperty(name="枝のしなり", default=0.35, min=0.0, max=1.5,
                        description="晩夏は控えめ（満開の秋ほど弓なりにならない）")
    stem_sides: IntProperty(name="茎の分割数", default=6, min=3, max=12)
    join: BoolProperty(name="1つのオブジェクトに結合", default=False)

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="季節：晩夏（固定）", icon='INFO')
        for name in ("seed", "count", "radius", "height", "height_var", "lean"):
            col.prop(self, name)
        col.separator()
        for name in ("leaf_density", "leaf_length", "withered"):
            col.prop(self, name)
        col.separator()
        for name in ("head_density", "bloom", "bloom_var", "arch"):
            col.prop(self, name)
        col.separator()
        col.prop(self, "stem_sides")
        col.prop(self, "join")

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        rng = random.Random(self.seed)
        mats = materials()
        cursor = context.scene.cursor.location.copy()

        coll = bpy.data.collections.new("Goldenrod_LateSummer")
        context.scene.collection.children.link(coll)

        objs = []
        positions = scatter(rng, self.count, self.radius) if self.count > 1 else [Vector()]
        for idx, pos in enumerate(positions):
            prng = random.Random(rng.randrange(1 << 30))
            builder = build_plant(prng, self)
            me = builder.build("Goldenrod_%03d" % idx, mats)
            ob = bpy.data.objects.new("Goldenrod_%03d" % idx, me)
            ob.location = cursor + pos
            ob.rotation_euler.z = prng.uniform(0, 2 * math.pi)
            coll.objects.link(ob)
            objs.append(ob)

        for o in context.selected_objects:
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        context.view_layer.objects.active = objs[0]

        if self.join and len(objs) > 1:
            with context.temp_override(active_object=objs[0], selected_editable_objects=objs,
                                       selected_objects=objs):
                bpy.ops.object.join()
            objs[0].name = "Goldenrod_LateSummer"

        n_faces = sum(len(o.data.polygons) for o in context.selected_objects)
        self.report({'INFO'}, "セイタカアワダチソウ（晩夏）を %d 本生成（%d 面）" % (len(objs), n_faces))
        return {'FINISHED'}


class GOLDENROD_PT_panel(bpy.types.Panel):
    bl_label = "セイタカアワダチソウ（晩夏）"
    bl_idname = "GOLDENROD_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"

    def draw(self, context):
        layout = self.layout
        layout.label(text="晩夏：黄金色の穂・一部つぼみ")
        layout.operator(GOLDENROD_OT_add.bl_idname, icon='OUTLINER_OB_MESH')
        layout.label(text="生成後、左下の調整パネルで変更", icon='INFO')


def menu_func(self, context):
    self.layout.operator(GOLDENROD_OT_add.bl_idname, icon='OUTLINER_OB_MESH')


classes = (GOLDENROD_OT_add, GOLDENROD_PT_panel)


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

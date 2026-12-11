# SPDX-License-Identifier: GPL-3.0-or-later
"""
セイタカアワダチソウ（Solidago altissima）晩夏ジェネレーター

晩夏（8月下旬〜9月）の姿だけを生成する:
  - 背の高い一本立ちの茎（根元は赤褐色、上部は緑）
  - 細い披針形の葉が密に互生し、下の方の葉は枯れ始め・一部落葉
  - 茎頂に円錐状〜羽毛状の花序。枝は斜め上向きで先がわずかにしなる。
    頭花は枝元・下の枝から黄金色に咲き進み、穂先や一部の株には黄緑のつぼみが残る。

色はすべて部位ごとの普通のマテリアル（Principled BSDF の Base Color）で決まる。
サイドバー > Goldenrod タブから、各部位の色をそのまま変えられる。
"""

bl_info = {
    "name": "セイタカアワダチソウ（晩夏）Goldenrod Late Summer",
    "author": "A_life",
    "version": (1, 2, 0),
    "blender": (3, 6, 0),
    "location": "View3D > サイドバー > Goldenrod / 追加 > メッシュ",
    "description": "晩夏のセイタカアワダチソウの群落を手続き的に生成します",
    "category": "Add Mesh",
}

import math
import random

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))
GOLDEN_ANGLE = math.radians(137.508)
COLLECTION_NAME = "Goldenrod_LateSummer"

# ---------------------------------------------------------------------------
# マテリアル（部位ごと。色はここが初期値で、あとは Blender 上で自由に変更可）
#   (キー, マテリアル名, 色 sRGB 0-255, ラフネス)
# ---------------------------------------------------------------------------
MATERIAL_DEFS = [
    ("STEM",        "GR_茎",              (96, 122, 52),  0.6),
    ("STEM_BASE",   "GR_茎の根元",         (112, 72, 48),  0.6),
    ("LEAF",        "GR_葉",              (58, 92, 40),   0.55),
    ("LEAF_UPPER",  "GR_葉（上の若い葉）",  (84, 112, 42),  0.55),
    ("LEAF_DRY",    "GR_枯れ葉",           (122, 96, 54),  0.7),
    ("BUD",         "GR_つぼみ",           (132, 150, 50), 0.65),
    ("BUD_RIPE",    "GR_つぼみ（色づき）",   (190, 180, 42), 0.65),
    ("FLOWER",      "GR_花",              (238, 188, 18), 0.7),
    ("FLOWER_LIGHT", "GR_花（明るい）",      (255, 218, 40), 0.7),
    ("INVOLUCRE",   "GR_総苞",             (150, 155, 52), 0.65),
]
M = {key: i for i, (key, *_rest) in enumerate(MATERIAL_DEFS)}


def srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def get_material(name, rgb, roughness):
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    col = tuple(srgb_to_linear(x) for x in rgb) + (1.0,)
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
    bsdf.inputs["Base Color"].default_value = col
    bsdf.inputs["Roughness"].default_value = roughness
    mat.diffuse_color = col       # ソリッド表示でも同じ色に見える
    mat.roughness = roughness
    return mat


def all_materials():
    return [get_material(name, rgb, r) for _key, name, rgb, r in MATERIAL_DEFS]


def principled_of(mat):
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None
    for n in mat.node_tree.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return n
    return None


# ---------------------------------------------------------------------------
# 小道具
# ---------------------------------------------------------------------------

def lerp(a, b, t):
    return a + (b - a) * t


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def side_of(d):
    """方向 d に直交する水平寄りの軸。"""
    s = d.cross(UP)
    if s.length < 1e-6:
        s = Vector((1.0, 0.0, 0.0))
    return s.normalized()


def horiz(angle):
    return Vector((math.cos(angle), math.sin(angle), 0.0))


class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.mats = []

    def v(self, co):
        self.verts.append((co[0], co[1], co[2]))
        return len(self.verts) - 1

    def f(self, idx, mat):
        self.faces.append(idx)
        self.mats.append(mat)

    def build(self, name, materials):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)
        me.polygons.foreach_set("material_index", self.mats)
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

def tube(b, pts, radii, mats, sides, cap=True):
    """mats: 区間ごとのマテリアル番号（len(pts)-1 個、足りなければ最後を流用）。"""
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
        m = mats[min(i, len(mats) - 1)]
        for k in range(sides):
            k2 = (k + 1) % sides
            b.f([r0[k], r0[k2], r1[k2], r1[k]], m)
    if cap:
        tip = b.v(pts[-1] + (pts[-1] - pts[-2]).normalized() * radii[-1])
        r = rings[-1]
        for k in range(sides):
            b.f([r[k], r[(k + 1) % sides], tip], mats[-1])


def leaf(b, base, direction, length, width, droop, fold, twist, curl_side, mat, rng, segs=8):
    """披針形・無柄の葉。先へ行くほど垂れ、横へも少し曲がり、ねじれ、中肋で V 字に折れる。"""
    f = direction.normalized()
    s0 = Matrix.Rotation(rng.uniform(-0.15, 0.15), 3, f) @ side_of(f)
    step = length / segs
    pos = base.copy()
    rows = []
    norm_max = 0.347  # u^0.6*(1-u) の最大値
    asym = rng.uniform(0.85, 1.15)  # 左右非対称
    wave_ph = rng.uniform(0, 6.283)
    for i in range(segs + 1):
        u = i / segs
        d = Matrix.Rotation(-droop * u * u ** 0.3, 3, s0) @ f
        n0 = s0.cross(d).normalized()
        d = Matrix.Rotation(curl_side * u, 3, n0) @ d          # 横方向のカーブ
        s = Matrix.Rotation(twist * u, 3, d) @ s0              # 先へ行くほどねじれる
        if i > 0:
            pos = pos + d * step
        n = s.cross(d).normalized()
        w = width * (u ** 0.6) * (1.0 - u) / norm_max
        if i == 0 or i == segs:
            rows.append([b.v(pos)])
        else:
            wave = 1.0 + 0.07 * math.sin(i * 2.6 + wave_ph)   # 縁のわずかな波打ち
            wl, wr = w * wave * asym, w * wave / asym
            lft = pos - s * wl + n * (fold * wl)
            rgt = pos + s * wr + n * (fold * wr)
            rows.append([b.v(lft), b.v(pos), b.v(rgt)])
    for i in range(segs):
        a, c = rows[i], rows[i + 1]
        if len(a) == 1:
            b.f([a[0], c[0], c[1]], mat)
            b.f([a[0], c[1], c[2]], mat)
        elif len(c) == 1:
            b.f([a[0], a[1], c[0]], mat)
            b.f([a[1], a[2], c[0]], mat)
        else:
            b.f([a[0], a[1], c[1], c[0]], mat)
            b.f([a[1], a[2], c[2], c[1]], mat)


def flower_head(b, p, axis, size, opened, body_mat, ray_mat, rng):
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
            b.f([bottom, ring[k2], ring[k]], body_mat)
            b.f([ring[k], ring[k2], top], body_mat)
    else:
        rc = p + a * (size * 0.6)
        ring = []
        for k in range(sides):
            ang = ph + 2.0 * math.pi * k / sides
            ring.append(b.v(rc + (s * math.cos(ang) + t * math.sin(ang)) * size * 0.3))
        for k in range(sides):
            b.f([bottom, ring[(k + 1) % sides], ring[k]], M["INVOLUCRE"])
        center = b.v(p + a * (size * 0.78))
        for k in range(sides):
            k2 = (k + 1) % sides
            ang = ph + 2.0 * math.pi * (k + 0.5) / sides
            ray = size * rng.uniform(0.6, 0.85)
            tip = b.v(p + a * (size * rng.uniform(0.6, 0.8)) + (s * math.cos(ang) + t * math.sin(ang)) * ray)
            b.f([ring[k], ring[k2], tip], ray_mat)
            b.f([ring[k], ring[k2], center], body_mat)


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
        return self.pts[i].lerp(self.pts[i + 1], x - i)

    def tangent(self, t):
        x = clamp(t) * self.n
        i = min(int(x), self.n - 1)
        return (self.pts[i + 1] - self.pts[i]).normalized()


def path_points(origin, d0, length, arch, side_bend, segs):
    """d0 方向へ伸びる枝の中心線。arch で先が下へ、side_bend で横へ曲がる。"""
    s = side_of(d0)
    pts = [origin.copy()]
    dirs = []
    pos = origin.copy()
    step = length / segs
    for i in range(segs):
        u = (i + 0.5) / segs
        d = Matrix.Rotation(-arch * u, 3, s) @ d0
        d = Matrix.Rotation(side_bend * u, 3, UP) @ d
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
        p = pts[i].lerp(pts[i + 1], x - i)
        d = dirs[i]
        n_up = side_of(d).cross(d).normalized()
        # 頭花は数個ずつ小さな房になって付く
        for _ in range(rng.randint(3, 5)):
            spread = rng.uniform(-1.6, 1.6) if secund else rng.uniform(-math.pi, math.pi)
            off = Matrix.Rotation(spread, 3, d) @ n_up
            sz = size * rng.uniform(0.8, 1.2) * (1.0 - 0.3 * u)
            pos = p + off * (radial + rng.uniform(0.0, 1.1) * sz) + d * rng.uniform(-0.7, 0.7) * sz
            axis = (off * 0.75 + d * 0.35 + UP * 0.45).normalized()
            # 枝の元から先へ咲き進む。先端ほどつぼみが残る
            prob = clamp(bloom_base * (1.6 - 0.8 * u) + (bloom_base - 0.5) * 0.8)
            opened = rng.random() < prob
            if opened:
                body = M["FLOWER"]
                ray = M["FLOWER_LIGHT"] if rng.random() < 0.35 else M["FLOWER"]
                flower_head(b, pos, axis, sz * 1.25, True, body, ray, rng)
            else:
                ripe = clamp(bloom_base * 1.6 * (1.25 - 0.5 * u) + rng.uniform(-0.3, 0.3))
                body = M["BUD_RIPE"] if rng.random() < ripe else M["BUD"]
                flower_head(b, pos, axis, sz, False, body, body, rng)


def panicle(b, rng, p, spine, t0, t1, H, scale, bloom, var, lean_dir, head_size):
    """円錐状の花序。枝の長さ・角度・曲がりに株ごと・枝ごとのゆらぎを入れる。"""
    n_br = max(5, int(46 * scale * p.head_density ** 0.5))
    br_max = H * 0.13 * scale ** 0.5 * rng.uniform(0.8, 1.2)
    ang_bias = rng.uniform(-8, 8) * var          # 株ごとに枝の開き具合が違う
    lop_dir = rng.uniform(0, 6.283)              # 花序が片側に偏る方向
    lop = rng.uniform(0.0, 0.45) * var
    phi = rng.uniform(0, 6.283)
    for i in range(n_br):
        tb = i / n_br  # 0=花序の下端, 1=先端
        t = lerp(t0, t1 - 0.012, tb) + rng.uniform(-0.004, 0.004) * var
        phi += GOLDEN_ANGLE + rng.uniform(-0.35, 0.35) * var
        if rng.random() < 0.07 * var:
            continue  # ところどころ枝が欠ける
        origin = spine.at(t)
        T = spine.tangent(t)
        out = horiz(phi)
        out = (out - T * out.dot(T)).normalized()
        side_k = 1.0 + lop * math.cos(phi - lop_dir)
        Lb = br_max * ((1.0 - tb) ** 0.85 * 0.9 + 0.1) * side_k
        Lb *= lerp(1.0, rng.uniform(0.6, 1.2), var)
        ang = math.radians(lerp(46, 18, tb) + ang_bias + rng.uniform(-9, 9) * var)
        d0 = (T * math.cos(ang) + out * math.sin(ang)).normalized()
        arch = p.arch * lerp(1.0, rng.uniform(0.4, 1.5), var) * (1.0 - 0.5 * tb)
        side_bend = rng.uniform(-0.35, 0.35) * var + 0.15 * var * lean_dir.cross(out).z
        segs = 6
        bpts, bdirs = path_points(origin, d0, Lb, arch, side_bend, segs)
        brad = [lerp(0.0013, 0.0005, k / segs) for k in range(segs + 1)]
        tube(b, bpts, brad, [M["STEM"]], 4, cap=False)

        # 枝元の小さな苞葉
        if rng.random() < 0.8:
            bl = Lb * rng.uniform(0.25, 0.5) + 0.01
            bd = (T * math.cos(ang * 0.8) + out * math.sin(ang * 0.8)).normalized()
            bd = Matrix.Rotation(rng.uniform(-0.5, 0.5), 3, T) @ bd
            leaf(b, origin, bd, bl, bl * 0.13, 0.4, 0.2, rng.uniform(-0.4, 0.4), rng.uniform(-0.3, 0.3),
                 M["LEAF_UPPER"], rng, segs=5)

        bloom_here = clamp(bloom * (1.3 - 0.6 * tb) + rng.uniform(-0.1, 0.1) * var)
        heads_along(b, bpts, bdirs, 0.08, int(Lb * 240 * p.head_density), head_size, bloom_here, rng)

        # 長い枝には小枝を付けて房を厚くする（数・位置もばらつかせる）
        if Lb > br_max * 0.4 and p.head_density > 0.3:
            for k in (1, 3, 5):
                if rng.random() < 0.2 * var:
                    continue
                sd = bdirs[k]
                so = side_of(sd) * (1 if rng.random() < 0.5 else -1)
                sd2 = (sd * 0.8 + so * rng.uniform(0.3, 0.7) + UP * 0.2).normalized()
                sL = Lb * rng.uniform(0.2, 0.45)
                spts, sdirs = path_points(bpts[k], sd2, sL, arch * 0.6, rng.uniform(-0.3, 0.3) * var, 3)
                tube(b, spts, [0.0007, 0.0006, 0.0005, 0.0004], [M["STEM"]], 3, cap=False)
                heads_along(b, spts, sdirs, 0.1, int(sL * 220 * p.head_density), head_size * 0.95,
                            bloom_here, rng)

    # 主軸の先端にも頭花
    apts = [spine.at(lerp(t0, t1, k / 8)) for k in range(9)]
    adirs = [spine.tangent(lerp(t0, t1, k / 8)) for k in range(9)]
    heads_along(b, apts, adirs, 0.55, int((t1 - t0) * H * 120 * p.head_density), head_size, bloom * 0.8,
                rng, secund=False, radial=0.002)


def build_plant(rng, p):
    b = MeshBuilder()
    var = p.variation
    H = p.height * (1.0 + rng.uniform(-p.height_var, p.height_var))
    pan_frac = 0.34 * lerp(1.0, rng.uniform(0.8, 1.2), var)  # 花序が占める割合も株ごとに違う
    bloom = clamp(p.bloom * rng.uniform(0.55, 1.15)) if p.bloom_var else p.bloom
    head_size = 0.0058

    # --- 茎の中心線：傾き＋ゆるい複数の曲がり＋先端のうなだれ ---
    lean_dir = horiz(rng.uniform(0, 6.283))
    tilt = math.tan(math.radians(p.lean) * rng.uniform(0.2, 1.0))
    bends = []
    for _ in range(3):
        bends.append((horiz(rng.uniform(0, 6.283)), rng.uniform(0.004, 0.02) * var * H,
                      rng.uniform(0.6, 2.6), rng.uniform(0, 6.283)))
    nod_dir = (lean_dir + horiz(rng.uniform(0, 6.283)) * 0.6 * var).normalized()
    nod = rng.uniform(0.02, 0.07 + 0.05 * var) * H
    N = 28
    pts = []
    for i in range(N + 1):
        t = i / N
        off = lean_dir * (tilt * H * t * t ** 0.3)
        for bd, amp, freq, ph in bends:
            off += bd * (amp * math.sin(t * math.pi * freq + ph) - amp * math.sin(ph)) * t
        top = max(0.0, (t - 0.86) / 0.14)
        off += nod_dir * (nod * top * top)
        z = H * t - nod * 0.5 * top * top
        pts.append(Vector((off.x, off.y, z)))
    spine = Spine(pts)

    r_base = 0.0065 * (H / 1.8) ** 0.6 * lerp(1.0, rng.uniform(0.85, 1.15), var)
    radii = [lerp(r_base, 0.0012, (i / N) ** 0.8) for i in range(N + 1)]
    base_frac = rng.uniform(0.12, 0.28)  # 根元の赤褐色の範囲
    stem_mats = [M["STEM_BASE"] if i / N < base_frac else M["STEM"] for i in range(N)]
    tube(b, pts, radii, stem_mats, p.stem_sides)

    # --- 葉（互生・密生） ---
    leaf_start, leaf_end = 0.06, 1.0 - pan_frac * 0.55
    zone = (leaf_end - leaf_start) * H
    n_leaves = max(4, int(zone / 0.015 * p.leaf_density))
    phi = rng.uniform(0, 6.283)
    for i in range(n_leaves):
        tl = i / max(1, n_leaves - 1)
        t = lerp(leaf_start, leaf_end, tl) + rng.uniform(-0.006, 0.006) * (0.5 + var)
        phi += GOLDEN_ANGLE + rng.uniform(-0.45, 0.45) * (0.4 + var)
        withered = tl < p.withered * rng.uniform(0.7, 1.3)
        if withered and rng.random() < 0.45:
            continue  # 下葉はすでに落ちている
        base = spine.at(t)
        T = spine.tangent(t)
        out = horiz(phi)
        out = (out - T * out.dot(T)).normalized()
        size_t = math.sin(math.pi * clamp(0.25 + 0.75 * tl)) * 0.55 + 0.45
        size_t *= 1.0 - 0.45 * tl * tl
        L = p.leaf_length * size_t * lerp(1.0, rng.uniform(0.7, 1.25), var) * (H / 1.8) ** 0.3
        if rng.random() < 0.06 * var:
            L *= rng.uniform(0.4, 0.7)  # 虫食い・生育不良の短い葉
        W = L * rng.uniform(0.08, 0.115)
        ang = math.radians(lerp(58, 38, tl) + rng.uniform(-14, 14) * (0.4 + var))
        d = (T * math.cos(ang) + out * math.sin(ang)).normalized()
        droop = lerp(0.55, 0.2, tl) * lerp(1.0, rng.uniform(0.4, 1.7), var)
        fold = rng.uniform(0.15, 0.45)
        twist = rng.uniform(-0.7, 0.7) * var
        curl = rng.uniform(-0.35, 0.35) * var
        if withered:
            droop += rng.uniform(0.6, 1.6)
            fold += 0.3
            twist *= 2.0
            mat = M["LEAF_DRY"]
        else:
            mat = M["LEAF_UPPER"] if rng.random() < tl ** 2 * 0.9 else M["LEAF"]
        base = base + out * radii[min(int(t * N), N)] * 0.8
        leaf(b, base, d, L, W, droop, fold, twist, curl, mat, rng)

    # --- 花序 ---
    t0 = 1.0 - pan_frac
    panicle(b, rng, p, spine, t0, 1.0, H, 1.0, bloom, var, lean_dir, head_size)

    # --- 上部の葉腋から出る小さな花穂（株によって有無が違う） ---
    if rng.random() < p.side_shoots:
        for _ in range(rng.randint(1, 3)):
            ts = rng.uniform(t0 - 0.12, t0 - 0.02)
            o = spine.at(ts)
            T = spine.tangent(ts)
            out = horiz(rng.uniform(0, 6.283))
            out = (out - T * out.dot(T)).normalized()
            Ls = H * rng.uniform(0.12, 0.22)
            ang = math.radians(rng.uniform(20, 35))
            d0 = (T * math.cos(ang) + out * math.sin(ang)).normalized()
            sp, sdirs = path_points(o, d0, Ls, -0.25, rng.uniform(-0.2, 0.2), 6)
            tube(b, sp, [lerp(0.0022, 0.0009, k / 6) for k in range(7)], [M["STEM"]], 4)
            sub = Spine(sp)
            panicle(b, rng, p, sub, 0.45, 1.0, Ls * 1.6, 0.35, clamp(bloom * 0.8), var, lean_dir,
                    head_size * 0.95)

    return b


# ---------------------------------------------------------------------------
# 設定（シーンに保存。サイドバーで操作）
# ---------------------------------------------------------------------------

class GoldenrodSettings(bpy.types.PropertyGroup):
    seed: IntProperty(name="シード", default=1, min=0, description="変えると別の群落になる")
    count: IntProperty(name="本数", default=9, min=1, max=300)
    radius: FloatProperty(name="群落の半径", default=0.6, min=0.0, max=20.0, unit='LENGTH')
    height: FloatProperty(name="草丈", default=1.8, min=0.4, max=3.5, unit='LENGTH')
    height_var: FloatProperty(name="草丈のばらつき", default=0.15, min=0.0, max=0.5, subtype='FACTOR')
    lean: FloatProperty(name="傾き（度）", default=7.0, min=0.0, max=30.0)
    variation: FloatProperty(
        name="自然なゆらぎ", default=0.6, min=0.0, max=1.0, subtype='FACTOR',
        description="茎の曲がり・枝や葉の長さ・角度・ねじれ・花序の偏りなど、形の不揃いさ",
    )
    leaf_density: FloatProperty(name="葉の密度", default=1.0, min=0.2, max=2.5)
    leaf_length: FloatProperty(name="葉の長さ", default=0.13, min=0.03, max=0.25, unit='LENGTH')
    withered: FloatProperty(name="枯れた下葉の割合", default=0.15, min=0.0, max=0.4, subtype='FACTOR')
    head_density: FloatProperty(name="頭花の密度", default=1.0, min=0.1, max=2.0,
                                description="重いときは下げる")
    bloom: FloatProperty(
        name="開花度", default=0.75, min=0.0, max=1.0, subtype='FACTOR',
        description="0=黄緑のつぼみ、1=穂全体が黄金色。下の枝・枝元から咲き進む",
    )
    bloom_var: BoolProperty(name="株ごとに開花度をばらつかせる", default=True)
    arch: FloatProperty(name="枝のしなり", default=0.35, min=0.0, max=1.5)
    side_shoots: FloatProperty(name="脇から出る花穂", default=0.35, min=0.0, max=1.0, subtype='FACTOR',
                               description="上部の葉の付け根から小さな花穂が出る株の割合")
    stem_sides: IntProperty(name="茎の分割数", default=6, min=3, max=12)
    replace: BoolProperty(name="前回の生成物を置き換える", default=True,
                          description="オンなら、前回このアドオンで作った群落を消してから作り直す")
    join: BoolProperty(name="1つのオブジェクトに結合", default=False)


# ---------------------------------------------------------------------------
# オペレーター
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


def remove_previous():
    coll = bpy.data.collections.get(COLLECTION_NAME)
    if coll is None:
        return
    for ob in list(coll.objects):
        me = ob.data if ob.type == 'MESH' else None
        bpy.data.objects.remove(ob, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


class GOLDENROD_OT_add(bpy.types.Operator):
    bl_idname = "mesh.goldenrod_late_summer_add"
    bl_label = "セイタカアワダチソウを生成"
    bl_description = "サイドバー（Goldenrod タブ）の設定で、晩夏のセイタカアワダチソウの群落を生成"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        p = context.scene.goldenrod
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        if p.replace:
            remove_previous()
        rng = random.Random(p.seed)
        mats = all_materials()
        cursor = context.scene.cursor.location.copy()

        coll = bpy.data.collections.get(COLLECTION_NAME)
        if coll is None:
            coll = bpy.data.collections.new(COLLECTION_NAME)
        if coll.name not in context.scene.collection.children:
            context.scene.collection.children.link(coll)

        objs = []
        positions = scatter(rng, p.count, p.radius) if p.count > 1 else [Vector()]
        for idx, pos in enumerate(positions):
            prng = random.Random(rng.randrange(1 << 30))
            me = build_plant(prng, p).build("Goldenrod_%03d" % idx, mats)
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

        if p.join and len(objs) > 1:
            with context.temp_override(active_object=objs[0], selected_editable_objects=objs,
                                       selected_objects=objs):
                bpy.ops.object.join()
            objs[0].name = "Goldenrod_LateSummer"

        n_faces = sum(len(o.data.polygons) for o in context.selected_objects)
        self.report({'INFO'}, "セイタカアワダチソウ（晩夏）を %d 本生成（%d 面）" % (len(objs), n_faces))
        return {'FINISHED'}


class GOLDENROD_OT_reset_colors(bpy.types.Operator):
    bl_idname = "material.goldenrod_reset_colors"
    bl_label = "色を初期値に戻す"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for _key, name, rgb, r in MATERIAL_DEFS:
            mat = bpy.data.materials.get(name)
            if mat is None:
                continue
            col = tuple(srgb_to_linear(x) for x in rgb) + (1.0,)
            bsdf = principled_of(mat)
            if bsdf is not None:
                bsdf.inputs["Base Color"].default_value = col
                bsdf.inputs["Roughness"].default_value = r
            mat.diffuse_color = col
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI（サイドバー > Goldenrod）
# ---------------------------------------------------------------------------

class GOLDENROD_PT_main(bpy.types.Panel):
    bl_label = "セイタカアワダチソウ（晩夏）"
    bl_idname = "GOLDENROD_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"

    def draw(self, context):
        p = context.scene.goldenrod
        layout = self.layout
        row = layout.row()
        row.scale_y = 1.6
        row.operator(GOLDENROD_OT_add.bl_idname, icon='OUTLINER_OB_MESH')
        layout.prop(p, "replace")

        box = layout.box()
        box.label(text="群落", icon='OUTLINER_COLLECTION')
        col = box.column(align=True)
        for name in ("seed", "count", "radius"):
            col.prop(p, name)

        box = layout.box()
        box.label(text="形", icon='MOD_SIMPLEDEFORM')
        col = box.column(align=True)
        for name in ("height", "height_var", "lean", "variation"):
            col.prop(p, name)


class GOLDENROD_PT_leaf(bpy.types.Panel):
    bl_label = "葉"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"
    bl_parent_id = "GOLDENROD_PT_main"

    def draw(self, context):
        p = context.scene.goldenrod
        col = self.layout.column(align=True)
        for name in ("leaf_density", "leaf_length", "withered"):
            col.prop(p, name)


class GOLDENROD_PT_flower(bpy.types.Panel):
    bl_label = "花穂"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"
    bl_parent_id = "GOLDENROD_PT_main"

    def draw(self, context):
        p = context.scene.goldenrod
        col = self.layout.column(align=True)
        for name in ("bloom", "head_density", "arch", "side_shoots"):
            col.prop(p, name)
        col.prop(p, "bloom_var")


class GOLDENROD_PT_colors(bpy.types.Panel):
    bl_label = "色（マテリアル）"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"
    bl_parent_id = "GOLDENROD_PT_main"

    def draw(self, context):
        layout = self.layout
        found = False
        col = layout.column(align=True)
        for _key, name, _rgb, _r in MATERIAL_DEFS:
            mat = bpy.data.materials.get(name)
            bsdf = principled_of(mat)
            if bsdf is None:
                continue
            found = True
            row = col.row(align=True)
            row.label(text=name.replace("GR_", ""))
            row.prop(bsdf.inputs["Base Color"], "default_value", text="")
        if not found:
            layout.label(text="生成すると、ここで色を変えられます", icon='INFO')
        else:
            layout.label(text="すぐ反映・再生成しても色はそのまま", icon='INFO')
            layout.operator(GOLDENROD_OT_reset_colors.bl_idname, icon='LOOP_BACK')


class GOLDENROD_PT_other(bpy.types.Panel):
    bl_label = "その他"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Goldenrod"
    bl_parent_id = "GOLDENROD_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.goldenrod
        col = self.layout.column(align=True)
        col.prop(p, "stem_sides")
        col.prop(p, "join")


def menu_func(self, context):
    self.layout.operator(GOLDENROD_OT_add.bl_idname, text="セイタカアワダチソウ（晩夏）",
                         icon='OUTLINER_OB_MESH')


classes = (
    GoldenrodSettings,
    GOLDENROD_OT_add,
    GOLDENROD_OT_reset_colors,
    GOLDENROD_PT_main,
    GOLDENROD_PT_leaf,
    GOLDENROD_PT_flower,
    GOLDENROD_PT_colors,
    GOLDENROD_PT_other,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.goldenrod = PointerProperty(type=GoldenrodSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    del bpy.types.Scene.goldenrod
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

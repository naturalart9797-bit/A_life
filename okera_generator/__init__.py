# SPDX-License-Identifier: GPL-2.0-or-later
"""
オケラ (Atractylodes japonica) Generator for Blender

キク科オケラ属の多年草オケラを手続き的に生成するアドオン。
  * 硬い茎と、上部で分かれる枝
  * 下部の葉は3〜5裂する羽状複葉、上部の葉は単葉（互生）
  * 葉縁には刺状の細かい鋸歯
  * 頭花は筒状花のみ（白〜淡紅色）、瓦状に重なる総苞
  * 頭花を魚の骨のように羽状に裂けた苞葉が包む
"""

bl_info = {
    "name": "Okera Generator (オケラ生成)",
    "author": "Claude",
    "version": (1, 0, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Add > Mesh > オケラ / サイドバー(N) > オケラ",
    "description": "キク科の多年草オケラ (Atractylodes japonica) を手続き的に生成します",
    "category": "Add Mesh",
}

import math
import random

import bpy
import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))
GOLDEN = math.radians(137.507764)

# マテリアルスロットの並び
MAT_STEM, MAT_LEAF, MAT_BRACT, MAT_INVOL, MAT_WHITE, MAT_PINK = range(6)
MATERIALS = (
    ("Okera_Stem", (0.20, 0.17, 0.08, 1.0), 0.6),
    ("Okera_Leaf", (0.06, 0.17, 0.04, 1.0), 0.35),
    ("Okera_Bract", (0.10, 0.22, 0.06, 1.0), 0.45),
    ("Okera_Involucre", (0.22, 0.13, 0.10, 1.0), 0.5),
    ("Okera_Floret_White", (0.88, 0.88, 0.82, 1.0), 0.55),
    ("Okera_Floret_Pink", (0.88, 0.62, 0.70, 1.0), 0.55),
)


# ---------------------------------------------------------------------------
# 数学ヘルパー
# ---------------------------------------------------------------------------

def frame_x(origin, x_axis, z_hint):
    """x軸を x_axis に、z軸をできるだけ z_hint に向けた 4x4 行列。"""
    x = Vector(x_axis).normalized()
    y = Vector(z_hint).cross(x)
    if y.length < 1e-8:
        y = Vector((0.0, 1.0, 0.0)).cross(x)
        if y.length < 1e-8:
            y = Vector((1.0, 0.0, 0.0)).cross(x)
    y.normalize()
    z = x.cross(y)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = origin
    return m


def frame_z(origin, z_axis):
    """z軸を z_axis に向けた 4x4 行列。"""
    z = Vector(z_axis).normalized()
    ref = Vector((1.0, 0.0, 0.0)) if abs(z.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    x = (ref - z * ref.dot(z)).normalized()
    y = z.cross(x)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = origin
    return m


def shape_width(s, peak, power=0.8):
    """0..1 の位置 s における葉幅 (0..1)。peak で最大幅になる。"""
    s = min(max(s, 0.0), 1.0)
    a = math.log(0.5) / math.log(peak)
    return math.sin(math.pi * (s ** a)) ** power


# ---------------------------------------------------------------------------
# ジオメトリ部品
# ---------------------------------------------------------------------------

def new_face(bm, verts, mat):
    f = bm.faces.new(verts)
    f.material_index = mat
    f.smooth = True
    return f


def add_tube(bm, pts, radii, mat, sides=8, cap_start=True, cap_end=True):
    """点列に沿ったチューブ（平行移動フレーム）。"""
    n = len(pts)
    if n < 2:
        return
    tans = []
    for i in range(n):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == n - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        tans.append(t.normalized() if t.length > 1e-9 else UP.copy())

    t0 = tans[0]
    ref = UP if abs(t0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    nrm = (ref - t0 * ref.dot(t0)).normalized()

    rings = []
    for i in range(n):
        t = tans[i]
        nrm = nrm - t * nrm.dot(t)
        if nrm.length < 1e-8:
            ref = UP if abs(t.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            nrm = ref - t * ref.dot(t)
        nrm.normalize()
        b = t.cross(nrm)
        ring = []
        for k in range(sides):
            a = 2.0 * math.pi * k / sides
            ring.append(bm.verts.new(pts[i] + (nrm * math.cos(a) + b * math.sin(a)) * radii[i]))
        rings.append(ring)

    for i in range(n - 1):
        r0, r1 = rings[i], rings[i + 1]
        for k in range(sides):
            k2 = (k + 1) % sides
            new_face(bm, (r0[k], r0[k2], r1[k2], r1[k]), mat)
    if cap_start:
        new_face(bm, list(reversed(rings[0])), mat)
    if cap_end:
        new_face(bm, rings[-1], mat)


def add_blade(bm, M, L, W, mat, peak=0.45, power=0.8, teeth=0, spine=0.0,
              notch=0.0, fold=0.15, droop=0.0, rows=8, cols=2, base_w=0.05,
              tooth_start=0.08, tooth_end=0.95):
    """
    ローカル座標 (x=葉の長さ方向, y=幅, z=表面法線) で葉身を作り M で配置する。
    teeth > 0 のとき、葉縁に前向きの刺状鋸歯を作る（spine = 刺の長さ[m]）。
    """
    srows = []
    if teeth > 0:
        for k in range(3):
            srows.append((tooth_start * k / 3.0, "n"))
        kinds = ("notch", "mid", "tip")
        for t in range(teeth):
            for j, kind in enumerate(kinds):
                s = tooth_start + (tooth_end - tooth_start) * (t + j / 3.0) / teeth
                srows.append((s, kind))
        srows.append((tooth_end, "notch"))
        srows.append((tooth_end + (1.0 - tooth_end) * 0.5, "n"))
    else:
        srows = [(k / rows, "n") for k in range(rows)]

    def place(x, y, z):
        z += fold * abs(y)
        z -= droop * L * (x / L) ** 2
        return M @ Vector((x, y, z))

    vrows = []
    for s, kind in srows:
        w = W * max(shape_width(s, peak, power), base_w if s < 0.5 else 0.0)
        out = fwd = 0.0
        if kind == "tip":
            out = spine
            fwd = spine * 0.9
        elif kind == "notch":
            w *= (1.0 - notch)
        elif kind == "mid":
            w *= (1.0 - notch * 0.4)
        row = []
        for c in range(-cols, cols + 1):
            u = c / cols
            au3 = abs(u) ** 3
            y = u * w + math.copysign(out * au3, u)
            x = s * L + fwd * au3
            row.append(bm.verts.new(place(x, y, 0.0)))
        vrows.append(row)
    tip = bm.verts.new(place(L, 0.0, 0.0))

    for r in range(len(vrows) - 1):
        a, b = vrows[r], vrows[r + 1]
        for c in range(2 * cols):
            new_face(bm, (a[c], b[c], b[c + 1], a[c + 1]), mat)
    last = vrows[-1]
    for c in range(2 * cols):
        new_face(bm, (last[c], tip, last[c + 1]), mat)


# ---------------------------------------------------------------------------
# 植物の器官
# ---------------------------------------------------------------------------

def add_leaf(bm, M, size, n_lobes, p, rng):
    """M: 葉の付け根の座標系 (x=外向き, z=上向き)。n_lobes=1 なら単葉。"""
    compound = n_lobes > 1
    lp = size * (rng.uniform(0.28, 0.40) if compound else rng.uniform(0.04, 0.10))
    rise = lp * 0.08
    pts = [M @ Vector((lp * f, 0.0, rise * math.sin(math.pi * f * 0.8))) for f in (0.0, 0.33, 0.66, 1.0)]
    r = size * 0.020
    add_tube(bm, pts, [r * 1.3, r, r * 0.9, r * 0.8], MAT_STEM, sides=5)

    end = Matrix.Translation(Vector((lp, 0.0, rise * math.sin(math.pi * 0.8))))
    tilt = Matrix.Rotation(p.leaf_droop * 0.6 + rng.uniform(-0.08, 0.08), 4, "Y")
    roll = Matrix.Rotation(rng.uniform(-0.15, 0.15), 4, "X")
    M2 = M @ end @ tilt @ roll

    def teeth_for(length):
        return max(3, int(round(p.teeth * length / (size * 0.75))))

    def blade(Mb, length, width, peak):
        add_blade(bm, Mb, length, width, MAT_LEAF, peak=peak, teeth=teeth_for(length),
                  spine=p.spine_length, notch=0.07, fold=0.28,
                  droop=p.leaf_droop * 0.35, cols=2)

    if compound:
        blade(M2, size * 0.75 * rng.uniform(0.9, 1.1), size * 0.20, 0.42)
        pairs = (n_lobes - 1) // 2
        for i in range(pairs):
            for side in (-1.0, 1.0):
                ang = math.radians(48.0 + 24.0 * i + rng.uniform(-6, 6)) * side
                Mi = (M2 @ Matrix.Translation(Vector((-size * 0.05 * i, 0.0, 0.0)))
                      @ Matrix.Rotation(ang, 4, "Z")
                      @ Matrix.Rotation(0.18 * side, 4, "X"))
                k = 0.80 ** (i + 1)
                blade(Mi, size * 0.70 * k * rng.uniform(0.9, 1.08), size * 0.18 * k, 0.45)
    else:
        blade(M2, size * 0.85 * rng.uniform(0.9, 1.1), size * 0.30, 0.38)


def add_head(bm, M, p, rng, floret_mat):
    """M: 頭花の座標系 (z=頭花の軸)。"""
    hs = p.head_size * rng.uniform(0.9, 1.1)
    R = hs * 0.45
    bud = p.stage == "BUD"
    top_k = 0.72 if bud else 1.0

    def P(x, y, z):
        return M @ Vector((x, y, z))

    # --- 総苞（つぼ型の回転体） ---
    seg, nrow = 14, 7

    def prof(f):
        r = R * (0.35 + 0.65 * math.sin(math.pi / 2 * min(1.0, f / 0.65)))
        if f > 0.65:
            r *= 1.0 - (1.0 - top_k) * (f - 0.65) / 0.35
        return r

    rings = []
    for k in range(nrow + 1):
        f = k / nrow
        r, h = prof(f), hs * f
        rings.append([bm.verts.new(P(r * math.cos(2 * math.pi * j / seg),
                                     r * math.sin(2 * math.pi * j / seg), h)) for j in range(seg)])
    for k in range(nrow):
        a, b = rings[k], rings[k + 1]
        for j in range(seg):
            j2 = (j + 1) % seg
            new_face(bm, (a[j], a[j2], b[j2], b[j]), MAT_INVOL)
    new_face(bm, list(reversed(rings[0])), MAT_INVOL)
    new_face(bm, rings[-1], MAT_INVOL)

    # --- 瓦状に重なる総苞片 ---
    scale_rows = 5
    for rrow in range(scale_rows):
        f = 0.05 + 0.75 * rrow / (scale_rows - 1)
        n = 10
        for j in range(n):
            th = 2 * math.pi * (j + 0.5 * (rrow % 2)) / n + rng.uniform(-0.08, 0.08)
            radial = Vector((math.cos(th), math.sin(th), 0.0))
            r0, r1 = prof(f), prof(min(1.0, f + 0.08))
            tang = Vector((radial.x * (r1 - r0), radial.y * (r1 - r0), hs * 0.08))
            org = P(*(radial * (r0 + hs * 0.02) + Vector((0, 0, hs * f)))[:])
            xw = (M.to_3x3() @ tang).normalized()
            zw = M.to_3x3() @ radial
            Ms = frame_x(org, xw, zw)
            ln = hs * (0.28 + 0.06 * rrow) * rng.uniform(0.9, 1.1)
            add_blade(bm, Ms, ln, hs * 0.20, MAT_INVOL, peak=0.5, power=0.6,
                      fold=0.05, droop=0.15, rows=4, cols=1)

    # --- 筒状花 ---
    n = p.floret_count
    rt = prof(1.0) * 0.85
    for i in range(n):
        rr = rt * math.sqrt((i + 0.5) / n)
        th = i * GOLDEN
        radial = Vector((math.cos(th), math.sin(th), 0.0))
        base = radial * rr + Vector((0.0, 0.0, hs * 0.93))
        axis = (UP + radial * (rr / max(rt, 1e-6)) * (0.25 if bud else 0.6)).normalized()
        fl = hs * (0.15 if bud else 0.55) * rng.uniform(0.85, 1.1)
        tube = [base, base + axis * fl * 0.6, base + axis * fl]
        rad = hs * 0.045
        add_tube(bm, [M @ v for v in tube], [rad, rad * 0.85, rad * 1.25],
                 floret_mat, sides=5, cap_start=False, cap_end=bud)
        if bud:
            continue
        tip = M @ tube[-1]
        ax_w = (M.to_3x3() @ axis).normalized()
        perp0 = (M.to_3x3() @ radial)
        perp0 = (perp0 - ax_w * perp0.dot(ax_w)).normalized()
        perp1 = ax_w.cross(perp0)
        spread = math.radians(rng.uniform(45, 65))
        for k in range(5):
            a = 2 * math.pi * k / 5 + th
            pk = perp0 * math.cos(a) + perp1 * math.sin(a)
            d = ax_w * math.cos(spread) + pk * math.sin(spread)
            Ml = frame_x(tip, d, ax_w)
            add_blade(bm, Ml, hs * 0.17, hs * 0.07, floret_mat, peak=0.4,
                      fold=0.0, droop=-0.3, rows=3, cols=1)

    # --- 魚の骨状に羽裂した苞葉 ---
    nb = p.bract_count
    for i in range(nb):
        inner = i % 2 == 0
        th = 2 * math.pi * i / nb + rng.uniform(-0.15, 0.15)
        radial = Vector((math.cos(th), math.sin(th), 0.0))
        tilt = math.radians((14.0 if inner else 26.0) + rng.uniform(-5, 5))
        d = UP * math.cos(tilt) + radial * math.sin(tilt)
        org = P(*(radial * R * (0.55 if inner else 0.7) + Vector((0.0, 0.0, hs * 0.02)))[:])
        Mb = frame_x(org, M.to_3x3() @ d, M.to_3x3() @ radial)
        ln = hs * p.bract_length * (1.0 if inner else 0.88) * rng.uniform(0.9, 1.1)
        add_blade(bm, Mb, ln, hs * 0.05, MAT_BRACT, peak=0.25, power=0.5,
                  teeth=rng.randint(6, 8), spine=hs * 0.30, notch=0.0,
                  fold=0.2, droop=-0.06, cols=2, tooth_start=0.15, tooth_end=0.9)


# ---------------------------------------------------------------------------
# 全体
# ---------------------------------------------------------------------------

def build_okera(p):
    rng = random.Random(p.seed)
    bm = bmesh.new()
    H = p.height
    sc = H / 0.6

    # --- 主茎 ---
    N = 28
    lean_az = rng.uniform(0, 2 * math.pi)
    lean_dir = Vector((math.cos(lean_az), math.sin(lean_az), 0.0))
    ph = [rng.uniform(0, 2 * math.pi) for _ in range(4)]
    stem = []
    for i in range(N):
        t = i / (N - 1)
        wob = Vector((math.sin(t * 5.0 + ph[0]) + 0.5 * math.sin(t * 11.0 + ph[1]),
                      math.sin(t * 4.0 + ph[2]) + 0.5 * math.sin(t * 9.0 + ph[3]), 0.0))
        off = lean_dir * math.sin(p.stem_lean) * H * t * t + wob * H * 0.012 * t
        stem.append(Vector((0.0, 0.0, H * t)) + off)
    r0 = 0.0045 * sc * p.stem_thickness
    stem_r = [r0 * (1.0 - 0.6 * (i / (N - 1))) for i in range(N)]
    add_tube(bm, stem, stem_r, MAT_STEM, sides=8)

    def sample(t):
        f = min(max(t, 0.0), 1.0) * (N - 1)
        i = min(int(f), N - 2)
        u = f - i
        pos = stem[i].lerp(stem[i + 1], u)
        tan = (stem[i + 1] - stem[i]).normalized()
        rad = stem_r[i] * (1 - u) + stem_r[i + 1] * u
        return pos, tan, rad

    def floret_mat():
        if p.flower_color == "WHITE":
            return MAT_WHITE
        if p.flower_color == "PINK":
            return MAT_PINK
        return MAT_PINK if rng.random() < 0.4 else MAT_WHITE

    bs = p.branch_start
    az = rng.uniform(0, 2 * math.pi)

    # --- 茎の葉（互生） ---
    nl = p.leaf_count
    for i in range(nl):
        t = 0.05 + (bs + 0.02 - 0.05) * (i / max(nl - 1, 1))
        az += GOLDEN + rng.uniform(-0.2, 0.2)
        pos, tan, rad = sample(t)
        h = Vector((math.cos(az), math.sin(az), 0.0))
        rel = t / max(bs, 1e-3)
        elev = math.radians(68.0 - 25.0 * rel + rng.uniform(-6, 6))
        d = h * math.sin(elev) + UP * math.cos(elev)
        M = frame_x(pos + h * rad * 0.8, d, UP)
        size = p.leaf_size * sc * (1.0 - 0.45 * rel) * (0.75 + 0.25 * min(1.0, rel / 0.25))
        size *= rng.uniform(0.88, 1.08)
        if rel <= p.compound_ratio:
            n_lobes = 5 if (p.max_lobes >= 5 and rng.random() < 0.55) else 3
        else:
            n_lobes = 1
        add_leaf(bm, M, size, n_lobes, p, rng)

    # --- 枝と頭花 ---
    tips = []
    top_pos, top_tan, _ = sample(1.0)
    tips.append((top_pos, (top_tan + UP).normalized()))

    nbr = p.branch_count
    for j in range(nbr):
        t = bs + (0.93 - bs) * (j / max(nbr - 1, 1)) if nbr > 1 else (bs + 0.93) / 2
        az += GOLDEN + rng.uniform(-0.25, 0.25)
        pos, tan, rad = sample(t)
        h = Vector((math.cos(az), math.sin(az), 0.0))
        ang = math.radians(p.branch_angle + rng.uniform(-8, 8))
        d0 = h * math.sin(ang) + UP * math.cos(ang)
        blen = H * (0.34 - 0.20 * (j / max(nbr, 1))) * rng.uniform(0.85, 1.1)
        K = 10
        pts = [pos.copy()]
        cur = pos.copy()
        for k in range(1, K + 1):
            f = k / K
            dk = (d0 * (1.0 - 0.75 * f) + UP * 0.75 * f).normalized()
            cur = cur + dk * blen / K
            pts.append(cur.copy())
        br = rad * 0.65
        add_tube(bm, pts, [br * (1.0 - 0.45 * k / K) for k in range(K + 1)], MAT_STEM, sides=6)
        tips.append((pts[-1], (pts[-1] - pts[-2]).normalized().lerp(UP, 0.4).normalized()))

        # 枝を抱く小さな葉
        Ml = frame_x(pos + h * rad, h * math.sin(ang + 0.35) + UP * math.cos(ang + 0.35), UP)
        add_leaf(bm, Ml, p.leaf_size * sc * rng.uniform(0.35, 0.5), 1, p, rng)
        # 枝の途中の葉
        if rng.random() < 0.6:
            mid = pts[K // 2]
            az2 = az + rng.uniform(1.5, 2.5)
            h2 = Vector((math.cos(az2), math.sin(az2), 0.0))
            Mm = frame_x(mid, h2 * 0.8 + UP * 0.6, UP)
            add_leaf(bm, Mm, p.leaf_size * sc * rng.uniform(0.25, 0.35), 1, p, rng)

    for pos, axis in tips:
        add_head(bm, frame_z(pos, axis), p, rng, floret_mat())

    return bm


def ensure_materials():
    mats = []
    for name, col, rough in MATERIALS:
        m = bpy.data.materials.get(name)
        if m is None:
            m = bpy.data.materials.new(name)
            m.use_nodes = True
            bsdf = m.node_tree.nodes.get("Principled BSDF")
            if bsdf is not None:
                bsdf.inputs["Base Color"].default_value = col
                bsdf.inputs["Roughness"].default_value = rough
            m.diffuse_color = col
            m.roughness = rough
        mats.append(m)
    return mats


# ---------------------------------------------------------------------------
# オペレーター / UI
# ---------------------------------------------------------------------------

class OKERA_OT_generate(bpy.types.Operator):
    """オケラ（キク科の多年草）を生成"""
    bl_idname = "mesh.okera_generate"
    bl_label = "オケラを生成"
    bl_options = {"REGISTER", "UNDO"}

    seed: IntProperty(name="シード", default=1, min=0)
    height: FloatProperty(name="草丈", default=0.6, min=0.15, max=2.0, unit="LENGTH")
    stem_thickness: FloatProperty(name="茎の太さ", default=1.0, min=0.3, max=3.0)
    stem_lean: FloatProperty(name="茎の傾き", default=0.12, min=0.0, max=0.6, subtype="ANGLE")

    leaf_count: IntProperty(name="葉の数", default=14, min=0, max=40)
    leaf_size: FloatProperty(name="葉の大きさ", default=0.12, min=0.02, max=0.4, unit="LENGTH")
    compound_ratio: FloatProperty(name="裂ける葉の割合", description="下から何割の葉を3〜5裂させるか",
                                  default=0.6, min=0.0, max=1.0, subtype="FACTOR")
    max_lobes: IntProperty(name="最大裂片数", default=5, min=3, max=5, step=2)
    teeth: IntProperty(name="鋸歯の数", default=22, min=0, max=40)
    spine_length: FloatProperty(name="刺の長さ", default=0.0012, min=0.0, max=0.01, unit="LENGTH",
                                precision=4)
    leaf_droop: FloatProperty(name="葉の垂れ", default=0.3, min=-0.5, max=1.5)

    branch_count: IntProperty(name="枝の数", default=4, min=0, max=12)
    branch_start: FloatProperty(name="分枝開始高さ", default=0.62, min=0.2, max=0.9, subtype="FACTOR")
    branch_angle: FloatProperty(name="枝の角度(度)", default=40.0, min=5.0, max=80.0)

    stage: EnumProperty(name="状態", items=(("BLOOM", "開花", "筒状花が開いた状態"),
                                            ("BUD", "つぼみ", "総苞が閉じた状態")), default="BLOOM")
    flower_color: EnumProperty(name="花色", items=(("WHITE", "白", ""), ("PINK", "淡紅色", ""),
                                                  ("MIXED", "混在", "")), default="WHITE")
    head_size: FloatProperty(name="頭花の大きさ", default=0.015, min=0.005, max=0.06, unit="LENGTH",
                             precision=4)
    floret_count: IntProperty(name="筒状花の数", default=36, min=5, max=150)
    bract_count: IntProperty(name="苞葉の数", default=8, min=0, max=20)
    bract_length: FloatProperty(name="苞葉の長さ", default=1.25, min=0.5, max=2.5)

    shade_smooth: BoolProperty(name="スムーズシェード", default=True)

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        col = lay.column(align=True)
        col.prop(self, "seed")
        box = lay.box(); box.label(text="茎・枝")
        for k in ("height", "stem_thickness", "stem_lean", "branch_count", "branch_start", "branch_angle"):
            box.prop(self, k)
        box = lay.box(); box.label(text="葉")
        for k in ("leaf_count", "leaf_size", "compound_ratio", "max_lobes", "teeth", "spine_length", "leaf_droop"):
            box.prop(self, k)
        box = lay.box(); box.label(text="頭花")
        for k in ("stage", "flower_color", "head_size", "floret_count", "bract_count", "bract_length"):
            box.prop(self, k)
        lay.prop(self, "shade_smooth")

    def execute(self, context):
        bm = build_okera(self)
        if not self.shade_smooth:
            for f in bm.faces:
                f.smooth = False
        me = bpy.data.meshes.new("Okera")
        bm.to_mesh(me)
        bm.free()
        for m in ensure_materials():
            me.materials.append(m)

        obj = bpy.data.objects.new("Okera", me)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class OKERA_PT_panel(bpy.types.Panel):
    bl_label = "オケラ生成"
    bl_idname = "OKERA_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "オケラ"

    def draw(self, context):
        lay = self.layout
        lay.operator(OKERA_OT_generate.bl_idname, icon="OUTLINER_OB_MESH")
        lay.label(text="生成後、左下の「最後の操作を調整」")
        lay.label(text="パネルで各パラメータを変更できます")


def menu_func(self, context):
    self.layout.operator(OKERA_OT_generate.bl_idname, text="オケラ", icon="OUTLINER_OB_MESH")


classes = (OKERA_OT_generate, OKERA_PT_panel)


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

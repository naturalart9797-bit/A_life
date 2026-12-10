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
    "version": (2, 0, 0),
    "blender": (3, 4, 0),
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
(MAT_STEM, MAT_LEAF, MAT_BRACT, MAT_INVOL,
 MAT_MAGENTA, MAT_WHITE, MAT_PINK, MAT_STYLE_TIP) = range(8)
MAT_NAMES = ("Okera_Stem", "Okera_Leaf", "Okera_Bract", "Okera_Involucre",
             "Okera_Floret_Magenta", "Okera_Floret_White", "Okera_Floret_Pink",
             "Okera_Style_Tip")
MAT_VERSION = 2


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


def _raw_width(s, peak, power, acum):
    s = min(max(s, 0.0), 1.0)
    a = math.log(0.5) / math.log(peak)
    return (math.sin(math.pi * (s ** a)) ** power) * ((1.0 - s) ** acum if acum else 1.0)


_norm_cache = {}


def shape_width(s, peak, power=0.8, acum=0.0):
    """0..1 の位置 s における葉幅 (0..1)。acum>0 で先端が尾状に尖る。"""
    key = (peak, power, acum)
    m = _norm_cache.get(key)
    if m is None:
        m = max(_raw_width(i / 200.0, peak, power, acum) for i in range(201)) or 1.0
        _norm_cache[key] = m
    return _raw_width(s, peak, power, acum) / m


# ---------------------------------------------------------------------------
# ジオメトリ部品
# ---------------------------------------------------------------------------

def new_face(bm, verts, mat, uvs=None):
    f = bm.faces.new(verts)
    f.material_index = mat
    f.smooth = True
    if uvs is not None:
        lay = bm.loops.layers.uv.active
        if lay is not None:
            for loop, uv in zip(f.loops, uvs):
                loop[lay].uv = uv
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
            u0, u1 = k / sides, (k + 1) / sides
            v0, v1 = i / (n - 1), (i + 1) / (n - 1)
            new_face(bm, (r0[k], r0[k2], r1[k2], r1[k]), mat,
                     ((u0, v0), (u1, v0), (u1, v1), (u0, v1)))
    if cap_start:
        new_face(bm, list(reversed(rings[0])), mat)
    if cap_end:
        new_face(bm, rings[-1], mat)


def add_blade(bm, M, L, W, mat, peak=0.45, power=0.8, teeth=0, spine=0.0,
              notch=0.0, fold=0.15, droop=0.0, rows=8, cols=2, base_w=0.05,
              tooth_start=0.08, tooth_end=0.95, acum=0.0, wave=0.0, wave_freq=3.0,
              wave_phase=0.0, curl=0.0):
    """
    ローカル座標 (x=葉の長さ方向, y=幅, z=表面法線) で葉身を作り M で配置する。
    teeth > 0 のとき、葉縁に前向きの刺状鋸歯を作る（spine = 刺の長さ[m]）。
    UV: u = 基部→先端 (0..1), v = 左縁→右縁 (0..1, 0.5 が中肋)。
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

    def place(x, y, s):
        au = min(1.0, abs(y) / max(W, 1e-9))
        z = fold * abs(y)
        z += wave * W * au * au * math.sin(2 * math.pi * wave_freq * s + wave_phase + (1.3 if y > 0 else 0.0))
        z -= droop * L * s * s
        z -= curl * W * au ** 3
        return M @ Vector((x, y, z))

    vrows = []
    uvrows = []
    for s, kind in srows:
        w = W * max(shape_width(s, peak, power, acum), base_w if s < 0.5 else 0.0)
        out = fwd = 0.0
        if kind == "tip":
            out = spine
            fwd = spine * 0.9
        elif kind == "notch":
            w *= (1.0 - notch)
        elif kind == "mid":
            w *= (1.0 - notch * 0.4)
        row, uvr = [], []
        for c in range(-cols, cols + 1):
            u = c / cols
            au3 = abs(u) ** 3
            y = u * w + math.copysign(out * au3, u)
            x = s * L + fwd * au3
            row.append(bm.verts.new(place(x, y, s)))
            uvr.append((min(1.0, x / L), 0.5 + 0.5 * u))
        vrows.append(row)
        uvrows.append(uvr)
    tip = bm.verts.new(place(L, 0.0, 1.0))

    for r in range(len(vrows) - 1):
        a, b = vrows[r], vrows[r + 1]
        ua, ub = uvrows[r], uvrows[r + 1]
        for c in range(2 * cols):
            new_face(bm, (a[c], b[c], b[c + 1], a[c + 1]), mat,
                     (ua[c], ub[c], ub[c + 1], ua[c + 1]))
    last, ul = vrows[-1], uvrows[-1]
    for c in range(2 * cols):
        new_face(bm, (last[c], tip, last[c + 1]), mat, (ul[c], (1.0, 0.5), ul[c + 1]))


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
        add_blade(bm, Mb, length, width, MAT_LEAF, peak=peak, power=0.75,
                  teeth=teeth_for(length), spine=p.spine_length, notch=0.03,
                  fold=0.22, droop=p.leaf_droop * 0.35, cols=3, acum=0.55,
                  wave=0.07, wave_freq=rng.uniform(2.5, 4.0), wave_phase=rng.uniform(0, 6.3),
                  curl=0.05)

    if compound:
        blade(M2, size * 0.75 * rng.uniform(0.9, 1.1), size * 0.24, 0.40)
        pairs = (n_lobes - 1) // 2
        for i in range(pairs):
            for side in (-1.0, 1.0):
                ang = math.radians(48.0 + 24.0 * i + rng.uniform(-6, 6)) * side
                Mi = (M2 @ Matrix.Translation(Vector((-size * 0.05 * i, 0.0, 0.0)))
                      @ Matrix.Rotation(ang, 4, "Z")
                      @ Matrix.Rotation(0.18 * side, 4, "X"))
                k = 0.80 ** (i + 1)
                blade(Mi, size * 0.70 * k * rng.uniform(0.9, 1.08), size * 0.21 * k, 0.42)
    else:
        blade(M2, size * 0.85 * rng.uniform(0.9, 1.1), size * 0.36, 0.36)


def add_head(bm, M, p, rng, floret_mat):
    """M: 頭花の座標系 (z=頭花の軸)。hs = 総苞の高さ。"""
    hs = p.head_size * rng.uniform(0.9, 1.1)
    R = hs * 0.42
    bud = p.stage == "BUD"
    R3 = M.to_3x3()

    def P(v):
        return M @ v

    # --- 総苞（卵形の回転体） ---
    seg, nrow = 16, 8

    def prof(f):
        return R * (0.45 + 0.55 * math.sin(math.pi * (0.1 + 0.8 * min(max(f, 0.0), 1.0))))

    rings = []
    for k in range(nrow + 1):
        f = k / nrow
        r, h = prof(f), hs * f
        rings.append([bm.verts.new(P(Vector((r * math.cos(2 * math.pi * j / seg),
                                             r * math.sin(2 * math.pi * j / seg), h))))
                      for j in range(seg)])
    for k in range(nrow):
        a, b = rings[k], rings[k + 1]
        for j in range(seg):
            j2 = (j + 1) % seg
            new_face(bm, (a[j], a[j2], b[j2], b[j]), MAT_INVOL,
                     ((0.5, 0.3), (0.5, 0.3), (0.5, 0.3), (0.5, 0.3)))
    new_face(bm, list(reversed(rings[0])), MAT_INVOL)
    new_face(bm, rings[-1], MAT_INVOL)

    # --- 瓦状に重なる総苞片（先端が紫褐色） ---
    scale_rows = 6
    for rrow in range(scale_rows):
        f = 0.02 + 0.80 * rrow / (scale_rows - 1)
        n = 12
        for j in range(n):
            th = 2 * math.pi * (j + 0.5 * (rrow % 2)) / n + rng.uniform(-0.1, 0.1)
            radial = Vector((math.cos(th), math.sin(th), 0.0))
            r0, r1 = prof(f), prof(f + 0.08)
            tang = Vector((radial.x * (r1 - r0), radial.y * (r1 - r0), hs * 0.08))
            org = P(radial * (r0 + hs * 0.015) + Vector((0, 0, hs * f)))
            Ms = frame_x(org, R3 @ tang, R3 @ radial)
            ln = hs * (0.26 + 0.05 * rrow) * rng.uniform(0.9, 1.1)
            add_blade(bm, Ms, ln, hs * 0.22, MAT_INVOL, peak=0.45, power=0.6,
                      fold=-0.25, droop=0.12, rows=5, cols=2, acum=0.3)

    # --- 筒状花（球状に放射） ---
    n = p.floret_count
    C = Vector((0.0, 0.0, hs * 0.72))
    rb = prof(0.9) * 0.95
    th_max = math.radians(35.0 if bud else 82.0)
    cmin = math.cos(th_max)
    for i in range(n):
        c = 1.0 - (1.0 - cmin) * (i + 0.5) / n
        sn = math.sqrt(max(0.0, 1.0 - c * c))
        ph = i * GOLDEN
        d = Vector((sn * math.cos(ph), sn * math.sin(ph), c))
        d = (d + Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))) * 0.08).normalized()
        base = C + d * rb
        dw = (R3 @ d).normalized()
        lc = hs * (0.18 if bud else 0.40) * rng.uniform(0.9, 1.1)
        r_t = hs * 0.05
        throat = base + d * lc
        add_tube(bm, [P(base), P(base + d * lc * 0.7), P(throat)],
                 [r_t, r_t * 0.95, r_t * 1.45], floret_mat, sides=6, cap_start=False, cap_end=bud)
        if bud:
            continue
        # 細い5裂片
        perp0 = dw.orthogonal().normalized()
        perp1 = dw.cross(perp0)
        tipw = P(throat)
        for k in range(5):
            a = 2 * math.pi * k / 5 + rng.uniform(0, 1.2)
            pk = perp0 * math.cos(a) + perp1 * math.sin(a)
            sp = math.radians(rng.uniform(18, 32))
            dl = dw * math.cos(sp) + pk * math.sin(sp)
            add_blade(bm, frame_x(tipw - pk * r_t * 0.0, dl, pk), hs * 0.14, hs * 0.05,
                      floret_mat, peak=0.3, power=0.6, fold=0.0, droop=0.0, rows=3, cols=1)
        # 長く突き出す花柱（基部は花冠色、先端は淡色）
        bend = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))) * 0.12
        ls = hs * p.style_length * rng.uniform(0.75, 1.2)
        s0 = throat - d * lc * 0.3
        sd = (d + bend).normalized()
        s1 = throat + sd * ls * 0.70
        s2 = throat + sd * ls
        rs = hs * 0.014
        add_tube(bm, [P(s0), P(throat), P(s1)], [rs, rs, rs * 0.95], floret_mat,
                 sides=4, cap_start=False, cap_end=False)
        add_tube(bm, [P(s1), P(s1 + sd * ls * 0.15), P(s2)], [rs * 0.95, rs * 1.15, rs * 0.6],
                 MAT_STYLE_TIP, sides=4, cap_start=False, cap_end=True)

    # --- 魚の骨状に羽裂した苞葉（星形に開く） ---
    nb = p.bract_count
    for i in range(nb):
        inner = i % 2 == 0
        th = 2 * math.pi * i / nb + rng.uniform(-0.2, 0.2)
        radial = Vector((math.cos(th), math.sin(th), 0.0))
        tilt = math.radians((p.bract_spread * 0.6 if inner else p.bract_spread) + rng.uniform(-8, 8))
        d = UP * math.cos(tilt) + radial * math.sin(tilt)
        org = P(radial * R * 0.55 + Vector((0.0, 0.0, hs * 0.08)))
        dw = R3 @ d
        upw = R3 @ (UP - d * UP.dot(d))
        zh = upw.normalized().lerp((R3 @ radial), rng.uniform(0.0, 0.35))
        Mb = frame_x(org, dw, zh)
        ln = hs * p.bract_length * (0.85 if inner else 1.0) * rng.uniform(0.85, 1.1)
        add_blade(bm, Mb, ln, hs * 0.06, MAT_BRACT, peak=0.2, power=0.5,
                  teeth=rng.randint(9, 12), spine=hs * 0.34, notch=0.0,
                  fold=0.25, droop=rng.uniform(-0.06, 0.08), cols=2,
                  tooth_start=0.12, tooth_end=0.9)


# ---------------------------------------------------------------------------
# 全体
# ---------------------------------------------------------------------------

def build_okera(p):
    rng = random.Random(p.seed)
    bm = bmesh.new()
    bm.loops.layers.uv.new("UVMap")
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
        fixed = {"MAGENTA": MAT_MAGENTA, "WHITE": MAT_WHITE, "PINK": MAT_PINK}
        if p.flower_color in fixed:
            return fixed[p.flower_color]
        return rng.choice((MAT_MAGENTA, MAT_WHITE, MAT_PINK))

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
        blen = H * (0.24 - 0.13 * (j / max(nbr, 1))) * rng.uniform(0.85, 1.1)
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
        if rng.random() < 0.85:
            mid = pts[int(K * 0.7)]
            az2 = az + rng.uniform(1.5, 2.5)
            h2 = Vector((math.cos(az2), math.sin(az2), 0.0))
            Mm = frame_x(mid, h2 * 0.8 + UP * 0.6, UP)
            add_leaf(bm, Mm, p.leaf_size * sc * rng.uniform(0.35, 0.5), 1, p, rng)

    for pos, axis in tips:
        add_head(bm, frame_z(pos, axis), p, rng, floret_mat())

    return bm


def _mix_rgb(nt, fac, a, b):
    """色のミックス (ShaderNodeMix / 旧 MixRGB 両対応)。a, b は出力ソケットか RGBA。"""
    try:
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        ins = (n.inputs[0], n.inputs[6], n.inputs[7])
        out = n.outputs[2]
    except Exception:
        n = nt.nodes.new("ShaderNodeMixRGB")
        ins = (n.inputs[0], n.inputs[1], n.inputs[2])
        out = n.outputs[0]
    for sock, val in zip(ins, (fac, a, b)):
        if isinstance(val, bpy.types.NodeSocket):
            nt.links.new(val, sock)
        else:
            sock.default_value = val
    return out


def _math(nt, op, a, b=None, c=None):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    for sock, val in zip(n.inputs, (a, b, c)):
        if val is None:
            continue
        if isinstance(val, bpy.types.NodeSocket):
            nt.links.new(val, sock)
        else:
            sock.default_value = val
    return n.outputs[0]


def _maprange(nt, val, f0, f1, t0, t1):
    n = nt.nodes.new("ShaderNodeMapRange")
    n.clamp = True
    nt.links.new(val, n.inputs[0])
    n.inputs[1].default_value = f0
    n.inputs[2].default_value = f1
    n.inputs[3].default_value = t0
    n.inputs[4].default_value = t1
    return n.outputs[0]


def _finish(nt, color, rough, translucency, normal=None):
    """Principled + Translucent をミックスして出力に接続。"""
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    for sock in (bsdf.inputs["Base Color"], tr.inputs["Color"]):
        if isinstance(color, bpy.types.NodeSocket):
            nt.links.new(color, sock)
        else:
            sock.default_value = color
    bsdf.inputs["Roughness"].default_value = rough
    if normal is not None:
        nt.links.new(normal, bsdf.inputs["Normal"])
        nt.links.new(normal, tr.inputs["Normal"])
    mix.inputs[0].default_value = translucency
    nt.links.new(bsdf.outputs[0], mix.inputs[1])
    nt.links.new(tr.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def _uv_sep(nt):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["UV"], sep.inputs[0])
    return sep.outputs[0], sep.outputs[1], tc


def _noise(nt, tc, scale, detail=4.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    return n.outputs[0]


def _build_leaf(nt, dark, light, vein_freq, translucency):
    """UV から中肋・側脈を作り、色と凹凸に使う。"""
    s, v, tc = _uv_sep(nt)
    d = _math(nt, "ABSOLUTE", _math(nt, "MULTIPLY", _math(nt, "SUBTRACT", v, 0.5), 2.0))
    midrib = _maprange(nt, d, 0.0, 0.06, 1.0, 0.0)
    phase = _math(nt, "SUBTRACT", _math(nt, "MULTIPLY", s, vein_freq), _math(nt, "MULTIPLY", d, 1.1))
    lat = _math(nt, "SINE", _math(nt, "MULTIPLY", phase, 2 * math.pi))
    lat = _math(nt, "POWER", _math(nt, "MULTIPLY_ADD", lat, 0.5, 0.5), 18.0)
    lat = _math(nt, "MULTIPLY", lat, _maprange(nt, d, 0.05, 0.95, 0.45, 0.0))
    vein = _math(nt, "MAXIMUM", midrib, lat)
    noise = _noise(nt, tc, 60.0)
    base = _mix_rgb(nt, _maprange(nt, noise, 0.35, 0.65, 0.0, 0.35), dark,
                    tuple(dark[i] * 0.7 + light[i] * 0.3 for i in range(3)) + (1.0,))
    col = _mix_rgb(nt, _math(nt, "MULTIPLY", vein, 0.45), base, light)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.invert = True
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.0008
    nt.links.new(vein, bump.inputs["Height"])
    _finish(nt, col, 0.32, translucency, bump.outputs[0])


def _build_involucre(nt):
    s, v, tc = _uv_sep(nt)
    tipmask = _maprange(nt, s, 0.55, 1.0, 0.0, 1.0)
    col = _mix_rgb(nt, tipmask, (0.10, 0.20, 0.05, 1.0), (0.22, 0.08, 0.12, 1.0))
    _finish(nt, col, 0.45, 0.15)


def _build_stem(nt):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = _noise(nt, tc, 40.0)
    col = _mix_rgb(nt, noise, (0.10, 0.16, 0.05, 1.0), (0.22, 0.14, 0.10, 1.0))
    _finish(nt, col, 0.5, 0.05)


def _build_flat(color, rough, trans):
    def f(nt):
        _finish(nt, color, rough, trans)
    return f


MAT_BUILDERS = (
    (_build_stem, (0.14, 0.16, 0.06, 1.0)),
    (lambda nt: _build_leaf(nt, (0.035, 0.11, 0.02, 1.0), (0.16, 0.30, 0.06, 1.0), 9.0, 0.25),
     (0.05, 0.14, 0.03, 1.0)),
    (lambda nt: _build_leaf(nt, (0.06, 0.18, 0.03, 1.0), (0.18, 0.34, 0.08, 1.0), 4.0, 0.3),
     (0.08, 0.2, 0.04, 1.0)),
    (_build_involucre, (0.12, 0.18, 0.05, 1.0)),
    (_build_flat((0.42, 0.02, 0.20, 1.0), 0.5, 0.35), (0.42, 0.02, 0.20, 1.0)),
    (_build_flat((0.85, 0.85, 0.80, 1.0), 0.55, 0.35), (0.85, 0.85, 0.80, 1.0)),
    (_build_flat((0.85, 0.50, 0.62, 1.0), 0.55, 0.35), (0.85, 0.50, 0.62, 1.0)),
    (_build_flat((0.90, 0.78, 0.86, 1.0), 0.5, 0.3), (0.90, 0.78, 0.86, 1.0)),
)


def ensure_materials():
    mats = []
    for name, (builder, viewport) in zip(MAT_NAMES, MAT_BUILDERS):
        m = bpy.data.materials.get(name)
        if m is None:
            m = bpy.data.materials.new(name)
        if m.get("okera_ver") != MAT_VERSION:
            m.use_nodes = True
            nt = m.node_tree
            nt.nodes.clear()
            builder(nt)
            m.diffuse_color = viewport
            m["okera_ver"] = MAT_VERSION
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
    teeth: IntProperty(name="鋸歯の数", default=34, min=0, max=40)
    spine_length: FloatProperty(name="刺の長さ", default=0.0009, min=0.0, max=0.01, unit="LENGTH",
                                precision=4)
    leaf_droop: FloatProperty(name="葉の垂れ", default=0.3, min=-0.5, max=1.5)

    branch_count: IntProperty(name="枝の数", default=4, min=0, max=12)
    branch_start: FloatProperty(name="分枝開始高さ", default=0.62, min=0.2, max=0.9, subtype="FACTOR")
    branch_angle: FloatProperty(name="枝の角度(度)", default=40.0, min=5.0, max=80.0)

    stage: EnumProperty(name="状態", items=(("BLOOM", "開花", "筒状花が開いた状態"),
                                            ("BUD", "つぼみ", "総苞が閉じた状態")), default="BLOOM")
    flower_color: EnumProperty(name="花色", items=(("MAGENTA", "紅紫", ""), ("WHITE", "白", ""),
                                                  ("PINK", "淡紅色", ""), ("MIXED", "混在", "")),
                               default="MAGENTA")
    head_size: FloatProperty(name="頭花の大きさ", description="総苞の高さ", default=0.016,
                             min=0.005, max=0.06, unit="LENGTH", precision=4)
    floret_count: IntProperty(name="筒状花の数", default=110, min=5, max=200)
    style_length: FloatProperty(name="花柱の長さ", default=0.5, min=0.0, max=1.5)
    bract_count: IntProperty(name="苞葉の数", default=12, min=0, max=24)
    bract_length: FloatProperty(name="苞葉の長さ", default=1.9, min=0.5, max=3.5)
    bract_spread: FloatProperty(name="苞葉の開き(度)", default=62.0, min=5.0, max=95.0)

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
        for k in ("stage", "flower_color", "head_size", "floret_count", "style_length",
                  "bract_count", "bract_length", "bract_spread"):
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

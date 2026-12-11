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
    "version": (3, 12, 1),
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

# 部位の番号（構築中は face.material_index に入れ、最後に 0=緑 / 1=花 にまとめる）
(MAT_STEM, MAT_LEAF, MAT_BRACT, MAT_INVOL,
 MAT_MAGENTA, MAT_WHITE, MAT_PINK, MAT_STYLE_TIP) = range(8)
MAT_VERSION = 10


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


def add_tube(bm, pts, radii, mat, sides=8, cap_start=True, cap_end=True, v_range=(0.0, 1.0),
             swap_uv=False):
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
            va, vb = v_range
            v0 = va + (vb - va) * i / (n - 1)
            v1 = va + (vb - va) * (i + 1) / (n - 1)
            uvs = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
            if swap_uv:
                uvs = tuple((b, a) for a, b in uvs)
            new_face(bm, (r0[k], r0[k2], r1[k2], r1[k]), mat, uvs)
    if cap_start:
        new_face(bm, list(reversed(rings[0])), mat)
    if cap_end:
        new_face(bm, rings[-1], mat)


def add_blade(bm, M, L, W, mat, peak=0.45, power=0.8, teeth=0, spine=0.0,
              notch=0.0, fold=0.15, droop=0.0, rows=8, cols=2, base_w=0.05,
              tooth_start=0.08, tooth_end=0.95, acum=0.0, wave=0.0, wave_freq=3.0,
              wave_phase=0.0, curl=0.0, spine_base=0.3, spine_fwd=0.9, spine_out=1.0,
              spine_lift=0.0, spine_bell=False, veins=0.0, vein_freq=9.0,
              rng=None, uv_fn=None, irregular=0.0, cuneate=0.0, base_half=0.0):
    """
    ローカル座標 (x=葉の長さ方向, y=幅, z=表面法線) で葉身を作り M で配置する。
    teeth > 0 のとき、葉縁に前向きの刺を作る（spine = 刺の長さ[m]）。
      spine_base : 刺の付け根の幅（鋸歯1つの間隔に対する割合）。小さいほど毛のように細い
      spine_fwd / spine_out : 刺の前向き / 外向き成分
      spine_bell : True なら中ほどの刺を長く、基部と先端を短く（羽状の苞葉向け）
    veins > 0 で側脈を凹ませた起伏を付ける。
    cuneate (0..1): 基部を楔形に細め、base_half（基部の半幅[m]）で葉柄の太さにつなぐ。
    irregular (0..1) で左右非対称・輪郭のゆらぎ・中肋の曲がり・ねじれ・面の凹凸・
    側脈と鋸歯の不揃いさを加える（自然な葉の崩れ）。
    UV: u = 基部→先端 (0..1), v = 左縁→右縁 (0..1)。uv_fn で差し替え可能。
    """
    rng = rng or random.Random(0)
    uvf = uv_fn or (lambda u, v: (u, v))
    spine_base = min(max(spine_base, 0.04), 0.5)
    irr = irregular
    ph = [rng.uniform(0.0, 2 * math.pi) for _ in range(12)]
    side_w = {1: 1.0 + irr * rng.uniform(-0.10, 0.10), -1: 1.0 + irr * rng.uniform(-0.10, 0.10)}
    side_v = {1: 0.0, -1: irr * rng.uniform(0.2, 0.5)}  # 側脈を左右で互い違いに
    bend = irr * rng.uniform(-0.10, 0.10)                 # 中肋の左右への曲がり
    twist = irr * rng.uniform(-0.22, 0.22)                # 長さ方向のねじれ

    def wnoise(s, side):
        i = 0 if side > 0 else 3
        return 1.0 + irr * (0.07 * math.sin(s * 5.3 + ph[i]) + 0.04 * math.sin(s * 12.1 + ph[i + 1])
                            + 0.02 * math.sin(s * 23.0 + ph[i + 2]))

    srows = []
    if teeth > 0:
        for k in range(3):
            srows.append((tooth_start * k / 3.0, "n"))
        step = (tooth_end - tooth_start) / teeth
        for t in range(teeth):
            j0 = tooth_start + step * t
            jit = rng.uniform(-0.12 - 0.10 * irr, 0.12 + 0.10 * irr) * step
            tip_f = 0.62
            for f, kind in ((0.0, "notch"), (0.32, "mid"), (tip_f, "tip"), (tip_f + spine_base * 0.6, "post")):
                srows.append((j0 + step * f + (jit if kind in ("tip", "post") else 0.0), kind))
        srows.append((tooth_end, "notch"))
        srows.append((tooth_end + (1.0 - tooth_end) * 0.5, "n"))
    else:
        # 先端ほど行を細かく（先がなめらかに尖るように）
        srows = [(1.0 - (1.0 - k / rows) ** 1.4, "n") for k in range(rows)]

    def place(x, y, s, extra_z=0.0):
        side = 1 if y >= 0 else -1
        au = min(1.0, abs(y) / max(W, 1e-9))
        z = fold * abs(y)
        z += wave * W * au * au * math.sin(2 * math.pi * wave_freq * s + wave_phase + (1.3 if y > 0 else 0.0))
        z -= droop * L * s * s
        z -= curl * W * au ** 3
        if veins > 0.0:
            vp = (s * vein_freq + side_v[side]
                  + irr * 0.3 * math.sin(s * 3.1 + ph[6])
                  - au * (0.9 + irr * 0.25 * math.sin(s * 4.7 + ph[7] + side)))
            v = max(0.0, math.cos(2 * math.pi * vp)) ** 6
            z -= veins * W * v * (1.0 - au) * min(1.0, s * 6.0)
        if irr > 0.0:
            y += bend * L * s * s
            a = twist * s
            y, z = y * math.cos(a) - z * math.sin(a), y * math.sin(a) + z * math.cos(a)
        return M @ Vector((x, y, z + extra_z))

    # 本体の格子: x は単調増加、頂点を前後にずらさない（面の重なり防止）
    vrows, uvrows, wrows, kinds = [], [], [], []
    for s, kind in srows:
        if cuneate > 0.0:
            g = min(1.0, s / cuneate)
            g = g * g * (3.0 - 2.0 * g)          # なめらかな楔形
            w = base_half + (W * shape_width(s, peak, power, acum) - base_half) * g
            w = max(w, base_half * (1.0 - s))
        else:
            w = W * max(shape_width(s, peak, power, acum), base_w if s < 0.5 else 0.0)
        if kind == "notch":
            w *= (1.0 - notch)
        elif kind in ("mid", "post"):
            w *= (1.0 - notch * 0.4)
        row, uvr = [], []
        for c in range(-cols, cols + 1):
            u = c / cols
            sd = 1 if u >= 0 else -1
            row.append(bm.verts.new(place(s * L, u * w * side_w[sd] * wnoise(s, sd), s)))
            uvr.append(uvf(s, 0.5 + 0.5 * u))
        vrows.append(row)
        uvrows.append(uvr)
        wrows.append((s, w, w * side_w[1] * wnoise(s, 1), w * side_w[-1] * wnoise(s, -1)))
        kinds.append(kind)
    tip = bm.verts.new(place(L, 0.0, 1.0))

    for r in range(len(vrows) - 1):
        a, b = vrows[r], vrows[r + 1]
        ua, ub = uvrows[r], uvrows[r + 1]
        for c in range(2 * cols):
            new_face(bm, (a[c], b[c], b[c + 1], a[c + 1]), mat,
                     (ua[c], ub[c], ub[c + 1], ua[c + 1]))
    last, ul = vrows[-1], uvrows[-1]
    for c in range(2 * cols):
        new_face(bm, (last[c], tip, last[c + 1]), mat, (ul[c], uvf(1.0, 0.5), ul[c + 1]))

    # 刺: 縁の辺 (tip 行 → post 行) に三角形を付け足す
    if spine > 0.0:
        R = 2 * cols
        for r in range(len(vrows) - 1):
            if kinds[r] != "tip":
                continue
            s0, _, r0, l0 = wrows[r]
            s1, _, r1, l1 = wrows[r + 1]
            sx = 0.5 * (s0 + s1)
            a, b = vrows[r], vrows[r + 1]
            for side in (1.0, -1.0):
                if irr > 0.0 and rng.random() < 0.08 * irr:
                    continue  # ところどころ刺が欠ける
                w0, w1 = (r0, r1) if side > 0 else (l0, l1)
                ln = spine * rng.uniform(0.75 - 0.25 * irr, 1.2 + 0.2 * irr)
                if spine_bell:
                    ln *= 0.35 + 0.65 * math.sin(math.pi * min(1.0, max(0.0, (sx - 0.05) / 0.9)))
                ax = min(sx * L + ln * spine_fwd, L)
                aw = 0.5 * (w0 + w1) + ln * spine_out
                apex = bm.verts.new(place(ax, side * aw, sx, ln * spine_lift))
                au = ax / L
                if side > 0:   # 右縁: 本体側は b→a なので a→b で辿る
                    new_face(bm, (a[R], b[R], apex), mat,
                             (uvf(s0, 1.0), uvf(s1, 1.0), uvf(min(1.0, au + 0.15), 1.0)))
                else:          # 左縁: 本体側は a→b なので b→a で辿る
                    new_face(bm, (b[0], a[0], apex), mat,
                             (uvf(s1, 0.0), uvf(s0, 0.0), uvf(min(1.0, au + 0.15), 0.0)))


def add_ribbon(bm, centers, sides, widths, mat, us, lifts=None):
    """
    曲線に沿った細長い帯（先端は1点に閉じる）。
    centers[i] の両側に sides[i] * widths[i] だけ広げる。lifts[i] は中央を持ち上げるベクトル（V字の溝）。
    """
    n = len(centers)
    rows = []
    for i in range(n - 1):
        c, sd, w = centers[i], sides[i], widths[i]
        mid = c + (lifts[i] if lifts else Vector((0.0, 0.0, 0.0)))
        rows.append((bm.verts.new(c - sd * w), bm.verts.new(mid), bm.verts.new(c + sd * w)))
    tip = bm.verts.new(centers[-1])
    for i in range(n - 2):
        a, b = rows[i], rows[i + 1]
        ua, ub = us[i], us[i + 1]
        for k in range(2):
            new_face(bm, (a[k], b[k], b[k + 1], a[k + 1]), mat,
                     ((ua, k / 2), (ub, k / 2), (ub, (k + 1) / 2), (ua, (k + 1) / 2)))
    last = rows[-1]
    for k in range(2):
        new_face(bm, (last[k], tip, last[k + 1]), mat,
                 ((us[-2], k / 2), (us[-1], 0.5), (us[-2], (k + 1) / 2)))


def add_bract(bm, M, length, hs, rng, irr=1.0):
    """
    羽状に裂けた苞葉。M: 付け根の座標系 (x=伸びる方向, z=表側の法線)。
    中軸はゆるく弧を描いて曲がり、左右の裂片は根元から外へ出て先へ向かって反り、
    上へ持ち上がりながら細く尖る。裂片の数・長さ・角度・間隔はすべて不揃い。
    """
    R3 = M.to_3x3()
    nseg = 18
    pitch_c = rng.uniform(-1.4, -0.35)          # 弧（負で外へ垂れる）
    yaw_c = rng.uniform(-0.5, 0.5) * (0.5 + irr * 0.5)
    roll_c = rng.uniform(-0.4, 0.4) * irr
    wr0 = hs * rng.uniform(0.035, 0.05)

    # 中軸の曲線とフレーム
    P, T, N = [], [], []
    pos = Vector((0.0, 0.0, 0.0))
    nrm = Vector((0.0, 0.0, 1.0))
    for i in range(nseg + 1):
        t = i / nseg
        pitch = pitch_c * t ** 1.3 + 0.15 * irr * math.sin(t * 5.0 + yaw_c * 9)
        yaw = yaw_c * t
        d = Vector((math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)))
        if i > 0:
            pos = pos + d * (length / nseg)
        nrm = (nrm - d * nrm.dot(d)).normalized()
        nr = Matrix.Rotation(roll_c * t, 3, d) @ nrm
        P.append(pos.copy()); T.append(d); N.append(nr)
    S = [N[i].cross(T[i]).normalized() for i in range(nseg + 1)]

    def W(v):
        return M @ v

    widths = [wr0 * (1.0 - i / nseg) ** 0.7 + hs * 0.004 for i in range(nseg + 1)]
    widths[-1] = 0.0
    add_ribbon(bm, [W(p) for p in P], [R3 @ s for s in S], widths, MAT_BRACT,
               [i / nseg for i in range(nseg + 1)],
               lifts=[R3 @ (N[i] * widths[i] * 0.35) for i in range(nseg + 1)])

    def frame_at(t):
        f = t * nseg
        i = min(int(f), nseg - 1)
        u = f - i
        p = P[i].lerp(P[i + 1], u)
        tt = T[i].lerp(T[i + 1], u).normalized()
        nn = N[i].lerp(N[i + 1], u).normalized()
        ss = nn.cross(tt).normalized()
        w = widths[i] * (1 - u) + widths[i + 1] * u
        return p, tt, nn, ss, w

    # 裂片
    for side in (1.0, -1.0):
        nl = rng.randint(7, 10)
        t = rng.uniform(0.06, 0.12) + (0.04 if side < 0 else 0.0)
        span = 0.86 - t
        for j in range(nl):
            if t > 0.9:
                break
            p, tt, nn, ss, w = frame_at(t)
            prof = 0.35 + 0.65 * math.sin(math.pi * min(1.0, (t - 0.03) / 0.92))
            ll = hs * 0.33 * prof * rng.uniform(0.7, 1.25)
            th0 = math.radians(rng.uniform(70, 95))
            th1 = math.radians(rng.uniform(0, 15))
            lift = math.radians(rng.uniform(20, 60))
            bend = rng.uniform(-0.3, 0.3) * irr
            wb = ll * rng.uniform(0.12, 0.18)
            m = 7
            cs, sds, ws, us = [], [], [], []
            q = p + ss * side * w * 0.6
            for k in range(m + 1):
                f = k / m
                th = th0 + (th1 - th0) * f ** 0.6 + bend * math.sin(math.pi * f)
                el = lift * f ** 1.5
                d = (tt * math.cos(th) + ss * side * math.sin(th)) * math.cos(el) + nn * math.sin(el)
                if k > 0:
                    q = q + d * (ll / m)
                perp = nn.cross(d).normalized()
                cs.append(W(q))
                sds.append(R3 @ perp)
                ws.append(wb * (1.0 - f) ** 0.9 * 0.5)
                us.append(min(0.95, t * 0.4 + 0.3 + 0.55 * f))
            ws[-1] = 0.0
            add_ribbon(bm, cs, sds, ws, MAT_BRACT, us,
                       lifts=[R3 @ (nn * ws[k] * 0.3) for k in range(m + 1)])
            t += span / nl * rng.uniform(0.75, 1.25)


# ---------------------------------------------------------------------------
# 植物の器官
# ---------------------------------------------------------------------------

def add_leaf(bm, M, size, n_lobes, p, rng, host_r=0.0):
    """
    葉柄から葉身までを1枚の面で作り、茎に差し込む（ヨモギと同じ作り）。
    M: 葉の付け根の座標系 (x=外向き, z=上向き)。原点は茎の中心、host_r は茎の半径。
    n_lobes=1 なら単葉、3/5 なら葉柄の先から手のひら状に深く裂ける（裂片は分かれず1枚の面）。

    葉身は葉柄の先を中心にした極座標の格子で作る。角度 θ ごとの外形の半径 R(θ) は、
    各裂片（楕円〜卵状楕円形、先が尖る）の輪郭から計算する。
    """
    compound = n_lobes > 1
    lp = size * (rng.uniform(0.30, 0.42) if compound else rng.uniform(0.06, 0.12)) + host_r
    pw = size * 0.022                         # 葉柄の半幅
    arch = 0.10                               # 葉柄のゆるい反り上がり
    dr = p.leaf_droop * 0.35
    irr = p.leaf_irregularity
    fold = 0.16

    # --- 裂片: (向き α, 長さ L, 半幅 W, 最大幅の位置)
    lobes = []
    if compound:
        lobes.append((rng.uniform(-0.1, 0.1) * (0.5 + irr), size * 0.75 * rng.uniform(0.88, 1.1),
                      size * 0.15 * rng.uniform(0.85, 1.15), rng.uniform(0.42, 0.55)))
        for i in range((n_lobes - 1) // 2):
            for side in (-1.0, 1.0):
                k = 0.80 ** (i + 1)
                lobes.append((math.radians(55.0 + 32.0 * i + rng.uniform(-10, 10) * irr) * side,
                              size * 0.64 * k * rng.uniform(1.0 - 0.2 * irr, 1.0 + 0.12 * irr),
                              size * 0.125 * k * rng.uniform(1.0 - 0.18 * irr, 1.0 + 0.15 * irr),
                              rng.uniform(0.42, 0.58)))
    else:
        lobes.append((rng.uniform(-0.1, 0.1) * (0.5 + irr), size * 0.85 * rng.uniform(0.88, 1.1),
                      size * 0.19 * rng.uniform(0.85, 1.15), rng.uniform(0.36, 0.5)))

    # 裂片ごとの崩れ: 中肋の曲がり・左右の幅の違い・ねじれ（傾き）
    bends = [rng.uniform(-0.22, 0.22) * irr for _ in lobes]
    asym = [(1.0 + rng.uniform(-0.15, 0.15) * irr, 1.0 + rng.uniform(-0.15, 0.15) * irr) for _ in lobes]
    tilts = [rng.uniform(-0.28, 0.28) * irr for _ in lobes]

    def half_width(s, W, peak):
        g = min(1.0, s / 0.28)
        g = g * g * (3.0 - 2.0 * g)
        w = pw + (W * shape_width(s, peak, 0.9, 0.18) - pw) * g
        return max(w, pw * (1.0 - s))

    # 各裂片の (ρ, 角度方向の半幅 atan(h/ρ)) の表
    NS = 120
    tables = []
    for li, (alpha, L, W, peak) in enumerate(lobes):
        rows = []
        for i in range(1, NS + 1):
            rho = L * i / NS
            s = rho / L
            h = half_width(s, W, peak)
            mid = alpha + bends[li] * s * s          # 曲がった中肋の向き
            rows.append((rho, mid, math.atan2(h * asym[li][0], rho), math.atan2(h * asym[li][1], rho)))
        tables.append(rows)

    def lobe_mid(li, rho):
        alpha, L = lobes[li][0], lobes[li][1]
        s = min(1.0, rho / L)
        return alpha + bends[li] * s * s

    def lobe_radius(li, theta):
        """裂片 li の輪郭の、角度 theta における半径（外側優先）。"""
        for rho, mid, a_left, a_right in reversed(tables[li]):
            d = theta - mid
            if (d >= 0.0 and a_left >= d) or (d < 0.0 and a_right >= -d):
                return rho
        return 0.0

    ph = [rng.uniform(0, 2 * math.pi) for _ in range(4)]

    def outline(theta):
        best, bi = pw, 0
        for li, (alpha, L, W, peak) in enumerate(lobes):
            r = lobe_radius(li, theta)
            if r > best:
                best, bi = r, li
        best *= 1.0 + irr * (0.035 * math.sin(theta * 5.0 + ph[0]) + 0.015 * math.sin(theta * 11.0 + ph[1]))
        return max(best, pw), bi

    def nearest(theta):
        return min(range(len(lobes)), key=lambda li: abs(theta - lobes[li][0] - bends[li] * 0.5))

    # 角度の範囲と分割（裂片の先端の角度は必ず含める）
    th_max = max(abs(a) + abs(bends[i]) + max(tables[i][int(NS * 0.3)][2:]) for i, (a, *_r) in enumerate(lobes)) + 0.05
    th_max = min(th_max, math.radians(170))
    J = 190
    tips = [l[0] + bends[i] for i, l in enumerate(lobes)]
    thetas = sorted(set([-th_max + 2 * th_max * j / J for j in range(J + 1)] + tips))
    K = 26

    # 葉柄の先の座標系（葉柄の接線方向）
    end = Vector((lp, 0.0, arch * lp))
    tdir = Vector((1.0, 0.0, 2.0 * arch)).normalized()
    Me = M @ frame_x(end, tdir, UP)

    # 裂片ごとの立体的な崩れ（どれも大きくなめらかな変形だけで、細かいしわは作らない）
    #   lift: 裂片全体の持ち上がり/垂れ下がり、arch: 中ほどの反り上がり、curl: 先端の垂れ、
    #   roll: 縁の巻き（+で上、-で下）、wave: 縁のゆるい波打ち（1〜1.5 波）
    shape3d = []
    for _ in lobes:
        shape3d.append(dict(
            lift=rng.uniform(-0.18, 0.14) * (0.4 + irr),
            arch=rng.uniform(0.05, 0.22),
            curl=rng.uniform(0.05, 0.22) * (0.5 + irr),
            roll=rng.uniform(-0.25, 0.3) * (0.4 + irr),
            wav=rng.uniform(0.05, 0.12) * irr,
            wf=rng.uniform(1.0, 1.6),
            wph=(rng.uniform(0, 2 * math.pi), rng.uniform(0, 2 * math.pi)),
        ))

    def blade_pt(theta, rho, li):
        # 各裂片の変形を、角度の近さで重み付けしてなめらかに混ぜる
        # （裂片の境目で切り替えると折れ目＝しわになるため）
        zs, ws = 0.0, 0.0
        for k, (alpha, L, W, peak) in enumerate(lobes):
            mid = lobe_mid(k, rho)
            d = theta - mid
            wgt = math.exp(-(d / 0.35) ** 2) + 1e-9
            lat = rho * math.sin(d)
            sl = min(1.2, rho / L)
            q = min(1.5, abs(lat) / W)
            g = shape3d[k]
            e = W * 0.35
            zk = fold * (math.sqrt(lat * lat + e * e) - e)            # 中肋に沿った浅い谷
            zk += tilts[k] * lat * min(1.0, sl)                       # ねじれ
            zk += g["lift"] * rho                                     # 裂片ごとの角度の違い
            zk += g["arch"] * L * sl * (1.0 - sl) * 0.5               # 中ほどの反り上がり
            zk -= g["curl"] * L * sl ** 3                             # 先端の垂れ
            zk += g["roll"] * W * q * q * sl                           # 縁の巻き
            ph = g["wph"][0] if lat >= 0.0 else g["wph"][1]
            zk += g["wav"] * W * q * q * math.sin(2 * math.pi * g["wf"] * sl + ph)  # 縁のゆるい波打ち
            zs += zk * wgt
            ws += wgt
        # 葉柄の先のごく近くだけ平らに寄せる
        c = min(1.0, rho / (lmax * 0.15))
        z = zs / ws * (c * c * (3.0 - 2.0 * c))
        z -= dr * rho * rho / lmax
        return Me @ Vector((rho * math.cos(theta), rho * math.sin(theta), z))

    lmax = max(l[1] for l in lobes)
    def vein_uv(theta, rho):
        """
        UV は葉脈の位置を表す。いちばん近い裂片の（曲がった）中肋を基準に、
        U = 中肋に沿った距離、V = 0.5 + 中肋からの横の距離（どちらも lmax で割る）。
        マテリアルは V=0.5 を中肋、U と |V-0.5| から側脈を描くので、葉脈が形とずれない。
        """
        k = min(range(len(lobes)), key=lambda i: abs(theta - lobe_mid(i, rho)))
        d = theta - lobe_mid(k, rho)
        return (max(0.0, rho * math.cos(d)) / lmax, 0.5 + rho * math.sin(d) / lmax)

    outl = [outline(t) for t in thetas]
    grid, uvs = [], []
    for k in range(K + 1):
        f = k / K
        row, urow = [], []
        for t, (R, li) in zip(thetas, outl):
            rho = pw + (R - pw) * f
            row.append(bm.verts.new(blade_pt(t, rho, nearest(t))))
            urow.append(vein_uv(t, rho))
        grid.append(row)
        uvs.append(urow)
    for k in range(K):
        a, b = grid[k], grid[k + 1]
        for j in range(len(thetas) - 1):
            new_face(bm, (a[j], b[j], b[j + 1], a[j + 1]), MAT_LEAF,
                     (uvs[k][j], uvs[k + 1][j], uvs[k + 1][j + 1], uvs[k][j + 1]))
    # 中心の小さな扇形をふさぐ
    new_face(bm, grid[0], MAT_LEAF, uvs[0])

    # --- 葉柄: 茎の中心から、葉身の内側の弧の両端へ続く帯（頂点を共有して1枚につなぐ）
    left_end, right_end = grid[0][0], grid[0][-1]
    n = 8
    prev = None
    for i in range(n + 1):
        f = i / n
        if i == n:
            row = (left_end, right_end)
        else:
            x = lp * f
            z = arch * x * x / lp
            yl = math.sin(thetas[0]) * pw
            yr = math.sin(thetas[-1]) * pw
            row = (bm.verts.new(M @ Vector((x, yl, z + fold * abs(yl)))),
                   bm.verts.new(M @ Vector((x, yr, z + fold * abs(yr)))))
        if prev is not None:
            u0, u1 = 0.0, 0.0
            vl, vr = uvs[0][0][1], uvs[0][-1][1]
            new_face(bm, (prev[0], row[0], row[1], prev[1]), MAT_LEAF,
                     ((u0, vl), (u1, vl), (u1, vr), (u0, vr)))
        prev = row


def add_head(bm, M, p, rng, floret_mat, ped_r=0.001):
    """M: 頭花の座標系 (z=頭花の軸)。hs = 総苞の高さ。"""
    hs = p.head_size * rng.uniform(0.9, 1.1)
    R = hs * 0.42
    bud = p.stage == "BUD"
    R3 = M.to_3x3()

    def P(v):
        return M @ v

    # --- 総苞（卵形の回転体） ---
    seg, nrow = 20, 14
    F0 = -0.28   # 総苞の下に、花柄から丸くふくらむ「首」を作る

    def body(f):
        return R * (0.45 + 0.55 * math.sin(math.pi * (0.1 + 0.8 * min(max(f, 0.0), 1.0))))

    def prof(f):
        # F0 で花柄の太さ → 0.1 付近で総苞の太さへ、凸に丸くつなぐ
        g = min(1.0, max(0.0, (f - F0) / (0.12 - F0)))
        g = math.sin(0.5 * math.pi * g) ** 0.8
        return ped_r * 1.05 + (body(f) - ped_r * 1.05) * g

    rings = []
    for k in range(nrow + 1):
        f = F0 + (1.0 - F0) * k / nrow
        r, h = prof(f), hs * f
        rings.append([bm.verts.new(P(Vector((r * math.cos(2 * math.pi * j / seg),
                                             r * math.sin(2 * math.pi * j / seg), h))))
                      for j in range(seg)])
    for k in range(nrow):
        a, b = rings[k], rings[k + 1]
        for j in range(seg):
            j2 = (j + 1) % seg
            fa, fb = 0.40 * k / nrow, 0.40 * (k + 1) / nrow
            new_face(bm, (a[j], a[j2], b[j2], b[j]), MAT_INVOL,
                     ((fa, 0.5), (fa, 0.5), (fb, 0.5), (fb, 0.5)))
    new_face(bm, rings[-1], MAT_INVOL)

    # --- 瓦状に重なる総苞片（先端が紫褐色） ---
    scale_rows = 6
    for rrow in range(scale_rows):
        f = -0.05 + 0.85 * rrow / (scale_rows - 1)
        n = 12
        for j in range(n):
            th = 2 * math.pi * (j + 0.5 * (rrow % 2)) / n + rng.uniform(-0.1, 0.1)
            radial = Vector((math.cos(th), math.sin(th), 0.0))
            r0, r1 = prof(f), prof(f + 0.08)
            tang = Vector((radial.x * (r1 - r0), radial.y * (r1 - r0), hs * 0.08))
            org = P(radial * (r0 + hs * 0.015) + Vector((0, 0, hs * f)))
            Ms = frame_x(org, R3 @ tang, R3 @ radial)
            ln = hs * (0.26 + 0.05 * rrow) * rng.uniform(0.9, 1.1)
            add_blade(bm, Ms, ln, hs * 0.16, MAT_INVOL, peak=0.4, power=0.7,
                      fold=-0.35, droop=0.10 + 0.05 * rrow, cols=2, acum=0.35,
                      teeth=4, spine=hs * 0.025, spine_base=0.15, spine_fwd=1.0,
                      spine_out=0.6, rng=rng)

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
                 [r_t, r_t * 0.95, r_t * 1.45], floret_mat, sides=6, cap_start=False, cap_end=bud,
                 v_range=(0.0, 0.55))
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
                      floret_mat, peak=0.3, power=0.6, fold=0.0, droop=0.0, rows=3, cols=1,
                      uv_fn=lambda u, v: (0.5, 0.55 + 0.1 * u))
        # 長く突き出す花柱（基部は花冠色、先端は淡色）
        bend = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))) * 0.12
        ls = hs * p.style_length * rng.uniform(0.75, 1.2)
        s0 = throat - d * lc * 0.3
        sd = (d + bend).normalized()
        s1 = throat + sd * ls * 0.70
        s2 = throat + sd * ls
        rs = hs * 0.014
        add_tube(bm, [P(s0), P(throat), P(s1)], [rs, rs, rs * 0.95], floret_mat,
                 sides=4, cap_start=False, cap_end=False, v_range=(0.66, 0.84))
        add_tube(bm, [P(s1), P(s1 + sd * ls * 0.15), P(s2)], [rs * 0.95, rs * 1.15, rs * 0.6],
                 floret_mat, sides=4, cap_start=False, cap_end=True, v_range=(0.9, 1.0))

    # --- 魚の骨状に羽裂した苞葉（星形に開く） ---
    nb = p.bract_count
    for i in range(nb):
        inner = i % 2 == 0
        th = 2 * math.pi * i / nb + rng.uniform(-0.2, 0.2)
        radial = Vector((math.cos(th), math.sin(th), 0.0))
        tilt = math.radians((p.bract_spread * 0.6 if inner else p.bract_spread) + rng.uniform(-8, 8))
        d = UP * math.cos(tilt) + radial * math.sin(tilt)
        fo = rng.uniform(-0.12, 0.02)
        org = P(radial * prof(fo) * 0.9 + Vector((0.0, 0.0, hs * fo)))
        dw = R3 @ d
        upw = R3 @ (UP - d * UP.dot(d))
        zh = upw.normalized().lerp((R3 @ radial), rng.uniform(0.0, 0.35))
        Mb = frame_x(org, dw, zh)
        ln = hs * p.bract_length * (0.85 if inner else 1.0) * rng.uniform(0.85, 1.1)
        add_bract(bm, Mb, ln, hs, rng, irr=max(0.3, p.leaf_irregularity))


def add_head_leaves(bm, M, ped_r, p, rng, sc):
    """頭花のすぐ下に付く葉（花柄の付け根を包んで隠す）。"""
    n = p.head_leaves
    if n <= 0:
        return
    R3 = M.to_3x3()
    az0 = rng.uniform(0, 2 * math.pi)
    for i in range(n):
        az = az0 + 2 * math.pi * i / n + rng.uniform(-0.4, 0.4)
        radial = Vector((math.cos(az), math.sin(az), 0.0))
        h = -p.head_size * rng.uniform(0.3, 0.9)
        org = M @ Vector((0.0, 0.0, h))
        elev = math.radians(rng.uniform(35, 60))
        d = R3 @ (radial * math.sin(elev) + UP * math.cos(elev))
        Ml = frame_x(org, d, R3 @ UP)
        size = p.leaf_size * sc * rng.uniform(0.32, 0.48)
        add_leaf(bm, Ml, size, 1, p, rng, host_r=ped_r)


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
    r0 = 0.0026 * sc * p.stem_thickness
    stem_r = [r0 * (1.0 - 0.62 * (i / (N - 1)) ** 0.8) for i in range(N)]
    add_tube(bm, stem, stem_r, MAT_STEM, sides=12)

    def sample(t):
        f = min(max(t, 0.0), 1.0) * (N - 1)
        i = min(int(f), N - 2)
        u = f - i
        pos = stem[i].lerp(stem[i + 1], u)
        tan = (stem[i + 1] - stem[i]).normalized()
        rad = stem_r[i] * (1 - u) + stem_r[i + 1] * u
        return pos, tan, rad

    def floret_mat():
        return MAT_MAGENTA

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
        M = frame_x(pos, d, UP)
        size = p.leaf_size * sc * (1.0 - 0.45 * rel) * (0.75 + 0.25 * min(1.0, rel / 0.25))
        size *= rng.uniform(0.88, 1.08)
        if rel <= p.compound_ratio:
            n_lobes = 5 if (p.max_lobes >= 5 and rng.random() < 0.55) else 3
        else:
            n_lobes = 1
        add_leaf(bm, M, size, n_lobes, p, rng, host_r=rad)

    # --- 枝と頭花 ---
    tips = []
    top_pos, top_tan, top_r = sample(1.0)
    tips.append((top_pos, (top_tan + UP).normalized(), top_r))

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
        br = rad * 0.7
        fl = [0.0, rad * 0.5 / blen, rad / blen, (rad + br) / blen, (rad + br * 2.5) / blen,
              (rad + br * 5.0) / blen]
        fl = sorted(set([f for f in fl if f < 0.1] + [k / K for k in range(1, K + 1)]))
        pts, radii = [], []
        cur = pos.copy()
        prev = 0.0
        for f in fl:
            dk = (d0 * (1.0 - 0.75 * f) + UP * 0.75 * f).normalized()
            cur = cur + dk * blen * (f - prev)
            prev = f
            pts.append(cur.copy())
            x = f * blen
            radii.append(br * (1.0 - 0.3 * f) + br * 0.9 * math.exp(-max(0.0, x - rad) / (br * 2.0)))
        add_tube(bm, pts, radii, MAT_STEM, sides=8, cap_start=False, v_range=(0.55, 1.0))
        tips.append((pts[-1], (pts[-1] - pts[-2]).normalized().lerp(UP, 0.4).normalized(), br * 0.7))

        # 枝を抱く小さな葉
        Ml = frame_x(pos, h * math.sin(ang + 0.35) + UP * math.cos(ang + 0.35), UP)
        add_leaf(bm, Ml, p.leaf_size * sc * rng.uniform(0.35, 0.5), 1, p, rng, host_r=rad)
        # 枝の途中の葉
        if rng.random() < 0.85:
            mid = pts[len(pts) * 7 // 10]
            az2 = az + rng.uniform(1.5, 2.5)
            h2 = Vector((math.cos(az2), math.sin(az2), 0.0))
            Mm = frame_x(mid, h2 * 0.8 + UP * 0.6, UP)
            add_leaf(bm, Mm, p.leaf_size * sc * rng.uniform(0.35, 0.5), 1, p, rng, host_r=br * 0.8)

    for pos, axis, ped_r in tips:
        Mh = frame_z(pos, axis)
        add_head(bm, Mh, p, rng, floret_mat(), ped_r)
        add_head_leaves(bm, Mh, ped_r, p, rng, sc)

    return bm


FLOWER_RAMPS = {
    # (位置, 色) 位置は花の UV.y: 0=花筒の基部, 0.55〜0.65=裂片, 0.66〜0.84=花柱, 0.9〜1=花柱の先
    "MAGENTA": ((0.0, (0.80, 0.70, 0.72)), (0.25, (0.50, 0.04, 0.24)), (0.62, (0.36, 0.01, 0.17)),
                (0.86, (0.30, 0.01, 0.15)), (0.93, (0.62, 0.30, 0.50)), (1.0, (0.85, 0.66, 0.80))),
    "WHITE": ((0.0, (0.55, 0.62, 0.45)), (0.3, (0.90, 0.90, 0.85)), (0.86, (0.92, 0.92, 0.88)),
              (0.92, (0.95, 0.93, 0.80)), (1.0, (0.98, 0.98, 0.95))),
    "PINK": ((0.0, (0.85, 0.80, 0.78)), (0.3, (0.88, 0.52, 0.64)), (0.86, (0.80, 0.42, 0.56)),
             (0.92, (0.95, 0.85, 0.90)), (1.0, (0.98, 0.95, 0.97))),
}


def _set_input(node, names, value):
    for n in names:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return


def _ramp_material(name, axis, stops, rough, sss=0.0, noise=0.0, viewport=None):
    """
    UV の1軸 → カラーランプ →（任意で）ノイズで濃淡 → Principled BSDF。
    axis: 0=UV.x, 1=UV.y
    """
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
    if m.get("okera_ver") == MAT_VERSION:
        return m
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    L = nt.links
    tc = nt.nodes.new("ShaderNodeTexCoord"); tc.location = (-1000, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ"); sep.location = (-800, 0)
    ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.location = (-600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled"); bsdf.location = (-50, 0)
    out = nt.nodes.new("ShaderNodeOutputMaterial"); out.location = (300, 0)
    L.new(tc.outputs["UV"], sep.inputs[0])
    L.new(sep.outputs[axis], ramp.inputs[0])

    els = ramp.color_ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    els[0].position, els[0].color = stops[0][0], tuple(stops[0][1]) + (1.0,)
    for pos, col in stops[1:]:
        e = els.new(pos)
        e.color = tuple(col) + (1.0,)

    color_out = ramp.outputs["Color"]
    if noise > 0.0:
        nz = nt.nodes.new("ShaderNodeTexNoise"); nz.location = (-600, -280)
        nz.inputs["Scale"].default_value = 120.0
        nz.inputs["Detail"].default_value = 3.0
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        hsv = nt.nodes.new("ShaderNodeHueSaturation"); hsv.location = (-300, 0)
        L.new(color_out, hsv.inputs["Color"])
        mr = nt.nodes.new("ShaderNodeMapRange"); mr.location = (-450, -280)
        L.new(nz.outputs[0], mr.inputs[0])
        mr.inputs[3].default_value = 1.0 - noise
        mr.inputs[4].default_value = 1.0 + noise
        L.new(mr.outputs[0], hsv.inputs["Value"])
        color_out = hsv.outputs["Color"]

    L.new(color_out, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    if sss > 0.0:
        _set_input(bsdf, ("Subsurface Weight", "Subsurface"), sss)
        _set_input(bsdf, ("Subsurface Radius",), (0.002, 0.004, 0.001))
    L.new(bsdf.outputs[0], out.inputs["Surface"])
    m.diffuse_color = viewport or (tuple(stops[len(stops) // 2][1]) + (1.0,))
    m.roughness = rough
    m["okera_ver"] = MAT_VERSION
    return m


def _leaf_material(name):
    """
    葉のマテリアル。色は均一にせず、次を重ねる（カラーアトリビュートは使わない）。
      - UV.x（基部→先端）のカラーランプ: 基部は黄緑、先へ濃い緑
      - 中肋: UV.y=0.5 付近を淡い黄緑の筋に
      - 大きなノイズ（オブジェクト座標）: 葉ごと・場所ごとに色相・彩度・明るさがずれる
      - 細かいノイズ: 葉面のまだら
      - 下のほうの葉ほど、ところどころ黄ばむ（オブジェクト座標の高さ）
      - ところどころ先端が褐色に枯れる
      - 裏面は白っぽく淡い緑（Backfacing）
    """
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
    if m.get("okera_ver") == MAT_VERSION:
        return m
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N, L = nt.nodes, nt.links
    x0 = [-1600]

    def node(kind, x, y, **vals):
        n = N.new(kind)
        n.location = (x, y)
        for k, v in vals.items():
            n.inputs[k].default_value = v
        return n

    def maprange(src, a, b, c, d, x, y):
        n = node("ShaderNodeMapRange", x, y)
        n.clamp = True
        L.new(src, n.inputs[0])
        for i, v in zip((1, 2, 3, 4), (a, b, c, d)):
            n.inputs[i].default_value = v
        return n.outputs[0]

    def mix(fac, a, b, x, y):
        n = N.new("ShaderNodeMix")
        n.location = (x, y)
        n.data_type = "RGBA"
        if isinstance(fac, float):
            n.inputs[0].default_value = fac
        else:
            L.new(fac, n.inputs[0])
        for idx, v in ((6, a), (7, b)):
            if isinstance(v, tuple):
                n.inputs[idx].default_value = v + (1.0,)
            else:
                L.new(v, n.inputs[idx])
        return n.outputs[2]

    def mul(a, b, x, y):
        n = node("ShaderNodeMath", x, y)
        n.operation = "MULTIPLY"
        L.new(a, n.inputs[0])
        L.new(b, n.inputs[1])
        return n.outputs[0]

    def noise(scale, detail, x, y, rough=0.5):
        n = node("ShaderNodeTexNoise", x, y)
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        L.new(tc.outputs["Object"], n.inputs["Vector"])
        return n.outputs[0]

    tc = node("ShaderNodeTexCoord", -1800, 0)
    uv = node("ShaderNodeSeparateXYZ", -1600, 200)
    L.new(tc.outputs["UV"], uv.inputs[0])
    obj = node("ShaderNodeSeparateXYZ", -1600, -600)
    L.new(tc.outputs["Object"], obj.inputs[0])

    # 基部→先端のランプ
    ramp = node("ShaderNodeValToRGB", -1350, 300)
    L.new(uv.outputs[0], ramp.inputs[0])
    els = ramp.color_ramp.elements
    stops = ((0.0, (0.17, 0.25, 0.05)), (0.15, (0.065, 0.16, 0.025)), (0.7, (0.045, 0.125, 0.02)),
             (1.0, (0.06, 0.13, 0.025)))
    els[0].position, els[0].color = stops[0][0], stops[0][1] + (1.0,)
    els[1].position, els[1].color = stops[-1][0], stops[-1][1] + (1.0,)
    for pos, col in stops[1:-1]:
        els.new(pos).color = col + (1.0,)
    col = ramp.outputs["Color"]

    # 葉脈。UV は中肋基準（U=中肋に沿った距離、V-0.5=中肋からの横の距離）なので形とずれない
    sub = node("ShaderNodeMath", -1500, 0)
    sub.operation = "SUBTRACT"
    L.new(uv.outputs[1], sub.inputs[0])
    sub.inputs[1].default_value = 0.5
    lat = node("ShaderNodeMath", -1400, 0)
    lat.operation = "ABSOLUTE"
    L.new(sub.outputs[0], lat.inputs[0])
    lat = lat.outputs[0]
    # 中肋: 基部は太く、先へ細く消える
    wid = maprange(uv.outputs[0], 0.0, 0.9, 0.014, 0.002, -1350, 150)
    rdiv = node("ShaderNodeMath", -1200, 100)
    rdiv.operation = "DIVIDE"
    L.new(lat, rdiv.inputs[0])
    L.new(wid, rdiv.inputs[1])
    rib = maprange(rdiv.outputs[0], 0.4, 1.0, 0.6, 0.0, -1050, 100)
    ribfade = maprange(uv.outputs[0], 0.6, 0.95, 1.0, 0.0, -1050, -50)
    rib = mul(rib, ribfade, -900, 50)
    # 側脈: 中肋から先端側へ斜めに出てゆるく弧を描く（羽状脈）。ノイズで間隔を不揃いに
    lp_ = node("ShaderNodeMath", -1350, -100)
    lp_.operation = "POWER"
    L.new(lat, lp_.inputs[0])
    lp_.inputs[1].default_value = 0.8
    ph = node("ShaderNodeMath", -1200, -100)
    ph.operation = "MULTIPLY_ADD"
    L.new(lp_.outputs[0], ph.inputs[0])
    ph.inputs[1].default_value = -0.75
    L.new(uv.outputs[0], ph.inputs[2])
    jit = noise(30.0, 2.0, -1350, -250)
    ph2 = node("ShaderNodeMath", -1050, -150)
    ph2.operation = "MULTIPLY_ADD"
    L.new(jit, ph2.inputs[0])
    ph2.inputs[1].default_value = 0.05
    L.new(ph.outputs[0], ph2.inputs[2])
    fr = node("ShaderNodeMath", -900, -150)
    fr.operation = "PINGPONG"          # 0..0.5..0 の三角波 → 0 付近が脈
    sc = node("ShaderNodeMath", -950, -250)
    sc.operation = "MULTIPLY"
    L.new(ph2.outputs[0], sc.inputs[0])
    sc.inputs[1].default_value = 9.0
    L.new(sc.outputs[0], fr.inputs[0])
    fr.inputs[1].default_value = 0.5
    sec = maprange(fr.outputs[0], 0.02, 0.06, 0.28, 0.0, -800, -150)
    secfade = maprange(uv.outputs[0], 0.08, 0.2, 0.0, 1.0, -800, -300)
    sec = mul(sec, secfade, -650, -200)
    sec = mul(sec, maprange(uv.outputs[0], 0.7, 0.92, 1.0, 0.0, -800, -400), -600, -300)
    sec = mul(sec, maprange(lat, 0.006, 0.012, 0.0, 1.0, -800, -500), -550, -400)
    vmax = node("ShaderNodeMath", -500, -100)
    vmax.operation = "MAXIMUM"
    L.new(rib, vmax.inputs[0])
    L.new(sec, vmax.inputs[1])
    col = mix(vmax.outputs[0], col, (0.17, 0.27, 0.07), -400, 200)

    # 大きなノイズ: 葉ごとの色相・彩度・明るさのずれ
    big = noise(9.0, 2.0, -1350, -350)
    hsv = node("ShaderNodeHueSaturation", -700, 200)
    L.new(col, hsv.inputs["Color"])
    L.new(maprange(big, 0.3, 0.7, 0.475, 0.53, -1050, -300), hsv.inputs["Hue"])
    L.new(maprange(big, 0.3, 0.7, 1.2, 0.8, -1050, -450), hsv.inputs["Saturation"])
    fine = noise(90.0, 4.0, -1350, -750, 0.6)
    val = node("ShaderNodeMath", -900, -500)
    val.operation = "MULTIPLY"
    L.new(maprange(big, 0.25, 0.75, 0.75, 1.25, -1050, -600), val.inputs[0])
    L.new(maprange(fine, 0.3, 0.7, 0.85, 1.12, -1050, -750), val.inputs[1])
    L.new(val.outputs[0], hsv.inputs["Value"])
    col = hsv.outputs["Color"]

    # 下葉の黄ばみ（高さが低いほど、ノイズでまだらに）
    blot = noise(25.0, 3.0, -1350, -1000)
    low = maprange(obj.outputs[2], 0.03, 0.22, 1.0, 0.0, -1050, -900)
    yfac = mul(low, maprange(blot, 0.45, 0.65, 0.0, 0.75, -1050, -1050), -900, -950)
    col = mix(yfac, col, (0.30, 0.27, 0.05), -550, 100)

    # 先端の枯れ（一部の葉だけ）
    tip = maprange(uv.outputs[0], 0.8, 1.0, 0.0, 1.0, -1050, -1200)
    tfac = mul(tip, maprange(big, 0.55, 0.68, 0.0, 0.8, -1050, -1350), -900, -1250)
    col = mix(tfac, col, (0.16, 0.10, 0.035), -400, 0)

    # 裏面は淡く白っぽい
    geo = node("ShaderNodeNewGeometry", -700, -300)
    back = node("ShaderNodeMath", -550, -300)
    back.operation = "MULTIPLY"
    L.new(geo.outputs["Backfacing"], back.inputs[0])
    back.inputs[1].default_value = 0.55
    col = mix(back.outputs[0], col, (0.20, 0.27, 0.13), -250, 0)

    bsdf = node("ShaderNodeBsdfPrincipled", 0, 0)
    L.new(col, bsdf.inputs["Base Color"])
    L.new(maprange(fine, 0.3, 0.7, 0.4, 0.6, -250, -400), bsdf.inputs["Roughness"])
    _set_input(bsdf, ("Subsurface Weight", "Subsurface"), 0.08)
    _set_input(bsdf, ("Subsurface Radius",), (0.002, 0.004, 0.001))
    out = node("ShaderNodeOutputMaterial", 300, 0)
    L.new(bsdf.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (0.06, 0.15, 0.03, 1.0)
    m.roughness = 0.5
    m["okera_ver"] = MAT_VERSION
    return m


def make_materials(flower_color):
    stem = _ramp_material(   # 茎: UV.y（基部→先）赤褐色 → 緑
        "Okera_Stem", 1,
        ((0.0, (0.20, 0.09, 0.06)), (0.10, (0.12, 0.15, 0.05)), (0.30, (0.09, 0.17, 0.04)),
         (1.0, (0.11, 0.20, 0.05))), rough=0.55, noise=0.1)
    leaf = _leaf_material("Okera_Leaf")
    bract = _ramp_material(  # 苞葉・総苞: 基部は淡緑、先端の刺は紫褐色
        "Okera_Bract", 0,
        ((0.0, (0.22, 0.30, 0.09)), (0.35, (0.08, 0.20, 0.04)), (0.75, (0.07, 0.17, 0.035)),
         (1.0, (0.25, 0.10, 0.10))), rough=0.45, sss=0.05, noise=0.15)
    flower = _ramp_material(  # 花: UV.y で花筒→裂片→花柱→先端
        "Okera_Flower_" + flower_color.title(), 1, FLOWER_RAMPS[flower_color],
        rough=0.5, sss=0.25)
    return [stem, leaf, bract, flower]


SLOT = {MAT_STEM: 0, MAT_LEAF: 1, MAT_BRACT: 2, MAT_INVOL: 2}


def assign_slots(bm):
    """部位番号を 0=茎 / 1=葉 / 2=苞葉・総苞 / 3=花 にまとめる。"""
    for f in bm.faces:
        f.material_index = SLOT.get(f.material_index, 3)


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
    leaf_droop: FloatProperty(name="葉の垂れ", default=0.3, min=-0.5, max=1.5)
    leaf_irregularity: FloatProperty(name="葉の不揃いさ",
                                     description="左右非対称・輪郭のゆらぎ・中肋の曲がり・ねじれ",
                                     default=1.0, min=0.0, max=2.0)

    branch_count: IntProperty(name="枝の数", default=4, min=0, max=12)
    branch_start: FloatProperty(name="分枝開始高さ", default=0.62, min=0.2, max=0.9, subtype="FACTOR")
    branch_angle: FloatProperty(name="枝の角度(度)", default=40.0, min=5.0, max=80.0)

    stage: EnumProperty(name="状態", items=(("BLOOM", "開花", "筒状花が開いた状態"),
                                            ("BUD", "つぼみ", "総苞が閉じた状態")), default="BLOOM")
    flower_color: EnumProperty(name="花色", items=(("MAGENTA", "紅紫", ""), ("WHITE", "白", ""),
                                                  ("PINK", "淡紅色", "")),
                               default="MAGENTA")
    head_size: FloatProperty(name="頭花の大きさ", description="総苞の高さ", default=0.016,
                             min=0.005, max=0.06, unit="LENGTH", precision=4)
    floret_count: IntProperty(name="筒状花の数", default=110, min=5, max=200)
    style_length: FloatProperty(name="花柱の長さ", default=0.4, min=0.0, max=1.5)
    bract_count: IntProperty(name="苞葉の数", default=12, min=0, max=24)
    bract_length: FloatProperty(name="苞葉の長さ", default=1.9, min=0.5, max=3.5)
    bract_spread: FloatProperty(name="苞葉の開き(度)", default=62.0, min=5.0, max=95.0)
    head_leaves: IntProperty(name="頭花の下の葉", description="頭花のすぐ下に付き、付け根を包む葉の数",
                             default=2, min=0, max=5)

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
        for k in ("leaf_count", "leaf_size", "compound_ratio", "max_lobes", "leaf_droop",
                  "leaf_irregularity"):
            box.prop(self, k)
        box = lay.box(); box.label(text="頭花")
        for k in ("stage", "flower_color", "head_size", "floret_count", "style_length",
                  "bract_count", "bract_length", "bract_spread", "head_leaves"):
            box.prop(self, k)
        lay.prop(self, "shade_smooth")

    def execute(self, context):
        bm = build_okera(self)
        if not self.shade_smooth:
            for f in bm.faces:
                f.smooth = False
        me = bpy.data.meshes.new("Okera")
        assign_slots(bm)
        bm.to_mesh(me)
        bm.free()
        for m in make_materials(self.flower_color):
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

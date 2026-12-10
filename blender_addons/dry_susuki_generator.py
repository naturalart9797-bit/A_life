# SPDX-License-Identifier: GPL-3.0-or-later
"""
枯れススキ生成アドオン (Dry Susuki Generator) v2

晩秋〜冬の枯れたススキの株を、茎・葉・穂(綿毛)まで手続き的に生成します。

使い方:
  3Dビュー > サイドバー(N) > 「ススキ」タブ
  - プリセットを選んで「生成」 (3Dカーソル位置に作られます)
  - 生成済みの株を選択して「再生成」で現在の設定を反映
  - 「ライブ更新」をONにすると、パラメータ変更が選択中の株に即反映
  - 「設定を読み込み」で選択中の株のパラメータをパネルに戻せます
"""

bl_info = {
    "name": "枯れススキ生成 (Dry Susuki Generator)",
    "author": "A_life",
    "version": (2, 4, 0),
    "blender": (3, 6, 0),
    "location": "3Dビュー > サイドバー(N) > ススキ",
    "description": "枯れたススキの株(茎・葉・綿毛の穂)を手続き生成",
    "category": "Add Mesh",
}

import json
import math
import random

import bpy
import numpy as np
from bpy.props import (BoolProperty, EnumProperty, FloatProperty,
                       IntProperty, PointerProperty)
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))
DOWN = Vector((0.0, 0.0, -1.0))
TAU = math.tau

ROOT_KEY = "susuki_root"
PART_KEY = "susuki_part"
SETTINGS_KEY = "susuki_settings"
DATA_ATTR = "susuki_shade"  # 内部用: (枯れ度, 穂, 明暗, 透け)
FLEX_GROUP = "susuki_flex"


# ---------------------------------------------------------------------------
# 小さな数学ヘルパー
# ---------------------------------------------------------------------------

def clamp(x, a, b):
    return a if x < a else b if x > b else x


def lerp(a, b, t):
    return a + (b - a) * t


def lerp3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def scale3(c, f):
    return (c[0] * f, c[1] * f, c[2] * f)


def var_factor(rng, hv, sigma=0.5, lo=0.15, hi=3.0):
    """ばらつき係数: hv=0 で常に1、hv=1 で対数正規分布に従う"""
    f = clamp(rng.lognormvariate(0.0, sigma), lo, hi)
    return lerp(1.0, f, hv)


def rot_z(v, ang):
    return Matrix.Rotation(ang, 3, 'Z') @ v


def any_perp(v):
    a = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(a).normalized()


def rand_perp(v, rng):
    r = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)))
    p = v.cross(r)
    if p.length < 1e-6:
        return any_perp(v)
    return p.normalized()


def random_in_cone(axis, angle, rng):
    cos_t = 1.0 - rng.random() * (1.0 - math.cos(angle))
    sin_t = math.sqrt(max(0.0, 1.0 - cos_t * cos_t))
    phi = rng.uniform(0.0, TAU)
    a = any_perp(axis)
    b = axis.cross(a)
    return (axis * cos_t + (a * math.cos(phi) + b * math.sin(phi)) * sin_t).normalized()


def grow(start, d0, length, n, forces, rng=None, wiggle=0.0):
    """方向ベクトルに「力」を少しずつ加えながら伸びる曲線を作る。
    forces: [(ベクトル, f(t)->強さ)] 強さ1でおおよそ45°曲がる。"""
    pts = [start.copy()]
    d = d0.normalized()
    p = start.copy()
    dl = length / n
    dt = 1.0 / n
    for i in range(n):
        t = (i + 0.5) / n
        for vec, fn in forces:
            d = d + vec * (fn(t) * dt)
        if wiggle and rng is not None:
            d = d + Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1))) * (wiggle * dt)
        d.normalize()
        p = p + d * dl
        pts.append(p.copy())
    return pts


def tangents(pts):
    n = len(pts)
    out = []
    for i in range(n):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, n - 1)]
        t = b - a
        if t.length < 1e-9:
            t = out[-1].copy() if out else UP.copy()
        out.append(t.normalized())
    return out


def transport_frames(pts, n0=None):
    """平行移動フレーム (接線, 法線, 従法線)"""
    T = tangents(pts)
    if n0 is None or abs(n0.dot(T[0])) > 0.999:
        N = any_perp(T[0])
    else:
        N = (n0 - T[0] * n0.dot(T[0])).normalized()
    Ns, Bs = [], []
    for i, t in enumerate(T):
        if i > 0:
            q = T[i - 1].rotation_difference(t)
            N = q @ N
            N = (N - t * N.dot(t))
            if N.length < 1e-9:
                N = any_perp(t)
            N.normalize()
        Ns.append(N.copy())
        Bs.append(t.cross(N))
    return T, Ns, Bs


def sample(pts, t):
    """ほぼ等間隔のポリライン上の位置と接線"""
    n = len(pts) - 1
    x = clamp(t, 0.0, 1.0) * n
    i = min(int(x), n - 1)
    f = x - i
    p = pts[i].lerp(pts[i + 1], f)
    tan = pts[i + 1] - pts[i]
    if tan.length < 1e-9:
        tan = UP.copy()
    return p, tan.normalized(), i, f


# ---------------------------------------------------------------------------
# メッシュビルダー
# ---------------------------------------------------------------------------

class Builder:
    def __init__(self, mat_index=0):
        self.v = []    # 頂点
        self.f = []    # 面 (頂点インデックスのタプル)
        self.uv = []   # 頂点ごとのUV
        self.c = []    # 頂点カラー (sRGB 0-1)
        self.a = []    # 頂点アルファ (綿毛の先端を透かす用)
        self.mi = []   # 面ごとのマテリアル番号
        self.mat_index = mat_index

    def _vert(self, co, uv, col, a=1.0):
        self.v.append(co)
        self.uv.append(uv)
        self.c.append(col)
        self.a.append(a)
        return len(self.v) - 1

    def tube(self, pts, radii, sides, cols, cap=True):
        T, N, B = transport_frames(pts)
        base = len(self.v)
        n = len(pts)
        mi = self.mat_index
        for i in range(n):
            p, r, col = pts[i], radii[i], cols[i]
            v = i / (n - 1)
            for k in range(sides):
                a = TAU * k / sides
                off = (N[i] * math.cos(a) + B[i] * math.sin(a)) * r
                self._vert(p + off, (k / sides, v), col)
        for i in range(n - 1):
            row = base + i * sides
            for k in range(sides):
                a = row + k
                b = row + (k + 1) % sides
                self.f.append((a, b, b + sides, a + sides))
                self.mi.append(mi)
        if cap:
            tip = self._vert(pts[-1] + T[-1] * radii[-1], (0.5, 1.0), cols[-1])
            row = base + (n - 1) * sides
            for k in range(sides):
                self.f.append((row + k, row + (k + 1) % sides, tip))
                self.mi.append(mi)

    def ribbon(self, pts, sides, norms, widths, rolls, cols, across=5,
               midrib_col=None, midrib_t=0.0):
        """横方向に across 頂点の帯。roll で縁が法線側に巻き込む(乾燥による葉巻き)。"""
        base = len(self.v)
        n = len(pts)
        mi = self.mat_index
        mid = across // 2
        for i in range(n):
            p, s, nm, w, roll, col = pts[i], sides[i], norms[i], widths[i], rolls[i], cols[i]
            v = i / (n - 1)
            for j in range(across):
                u = -1.0 + 2.0 * j / (across - 1)
                if abs(roll) < 1e-4:
                    x, y = u * w, 0.0
                else:
                    R = w / roll
                    x = R * math.sin(u * roll)
                    y = R * (1.0 - math.cos(u * roll))
                c = col
                if midrib_col is not None and j == mid:
                    c = lerp3(col, midrib_col, midrib_t)
                self._vert(p + s * x + nm * y, (j / (across - 1), v), c)
        for i in range(n - 1):
            row = base + i * across
            for j in range(across - 1):
                a = row + j
                self.f.append((a, a + 1, a + 1 + across, a + across))
                self.mi.append(mi)

    def strand(self, pts, side, width, col_a, col_b, fade=0.0):
        """細い先細りの帯(綿毛の毛・小穂)。最後は三角形で尖らせる。"""
        n = len(pts)
        base = len(self.v)
        mi = self.mat_index
        for i in range(n - 1):
            t = i / (n - 1)
            w = width * (1.0 - t)
            col = lerp3(col_a, col_b, t)
            a = 1.0 - fade * t
            self._vert(pts[i] - side * w, (0.0, t), col, a)
            self._vert(pts[i] + side * w, (1.0, t), col, a)
        tip = self._vert(pts[-1], (0.5, 1.0), col_b, 1.0 - fade)
        for i in range(n - 2):
            a = base + i * 2
            self.f.append((a, a + 1, a + 3, a + 2))
            self.mi.append(mi)
        a = base + (n - 2) * 2
        self.f.append((a, a + 1, tip))
        self.mi.append(mi)

    def extend(self, other):
        off = len(self.v)
        self.v += other.v
        self.uv += other.uv
        self.c += other.c
        self.a += other.a
        self.f += [tuple(i + off for i in face) for face in other.f]
        self.mi += other.mi


# ---------------------------------------------------------------------------
# 色
# ---------------------------------------------------------------------------

# 頂点には「色」ではなく陰影データだけを持たせる:
#   (枯れ度 0-1, 穂(綿毛)かどうか 0/1, 明暗 1=標準)
# 実際の色はマテリアルのカラーピッカー3つで決まる。
TONES = {
    "stem":      (0.10, 0.0, 1.00),
    "stem_base": (0.85, 0.0, 0.75),
    "node":      (1.00, 0.0, 0.60),
    "leaf":      (0.15, 0.0, 0.95),
    "leaf_dead": (1.00, 0.0, 0.80),
    "leaf_tip":  (0.00, 0.0, 1.15),
    "midrib":    (0.00, 0.0, 1.30),
    "rachis":    (0.45, 0.0, 0.95),
    "spikelet":  (0.30, 0.0, 1.00),
    "fluff":     (0.00, 1.0, 0.95),
    "fluff_tip": (0.00, 1.0, 1.10),
}


def vary(tone, rng, amount):
    """枯れ度と明暗を少し揺らす(個体差)"""
    return (clamp(tone[0] + rng.uniform(-amount, amount) * 1.2, 0.0, 1.0),
            tone[1],
            max(0.0, tone[2] * (1.0 + rng.uniform(-amount, amount))))


# プリセットごとの色 (sRGB): 葉・茎 / 枯れた部分 / 穂
PRESET_COLORS = {
    "AUTUMN": ((0.72, 0.60, 0.40), (0.42, 0.30, 0.19), (0.92, 0.85, 0.70)),
    "WINTER": ((0.60, 0.56, 0.48), (0.34, 0.30, 0.26), (0.84, 0.82, 0.77)),
    "WIND":   ((0.70, 0.59, 0.41), (0.40, 0.30, 0.20), (0.90, 0.84, 0.72)),
    "SINGLE": ((0.74, 0.62, 0.42), (0.44, 0.32, 0.20), (0.94, 0.88, 0.74)),
    "FIELD":  ((0.66, 0.57, 0.43), (0.38, 0.31, 0.23), (0.88, 0.84, 0.75)),
}
DEFAULT_COLORS = PRESET_COLORS["AUTUMN"]


def srgb_to_linear_1(x):
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


# ---------------------------------------------------------------------------
# 生成本体
# ---------------------------------------------------------------------------

class Ctx:
    """生成中に使う派生値"""

    def __init__(self, s):
        self.s = s
        wa = math.radians(s.wind_direction)
        self.wind_dir = Vector((math.cos(wa), math.sin(wa), 0.0))
        self.wind = self.wind_dir * s.wind_strength
        self.pal = TONES
        self.cv = s.color_variation


def build_leaf(ctx, b, rng, pts_sheath, sheath_r, blade_start_dir, length,
               width, droop, broken, deadness, normal0, z_scale=1.0):
    """葉: 鞘(茎を包む部分)→葉身。乾燥で巻き・ねじれ・折れ。"""
    s = ctx.s
    pal = ctx.pal
    seg = max(4, s.leaf_segments)

    start = pts_sheath[-1] if pts_sheath else None
    forces = [
        (DOWN, lambda t: droop * (0.15 + 1.3 * t * t)),
        (ctx.wind, lambda t: 1.2 * t),
    ]
    if broken and rng.random() < s.break_chance:
        tb = rng.uniform(0.25, 0.7)
        n1 = max(2, int(seg * tb))
        p1 = grow(start, blade_start_dir, length * tb, n1, forces, rng, 0.6)
        d1 = (p1[-1] - p1[-2]).normalized()
        # 折れて垂れ下がる
        hang = (DOWN * 1.0 + d1 * rng.uniform(-0.4, 0.3)
                + Vector((rng.gauss(0, .3), rng.gauss(0, .3), 0))).normalized()
        L2 = length * (1 - tb) * rng.uniform(0.5, 1.0)
        n2 = max(2, seg - n1)
        p2 = grow(p1[-1], hang, L2, n2, [(DOWN, lambda t: 0.8), (ctx.wind, lambda t: 0.8)],
                  rng, 0.8)
        blade = p1 + p2[1:]
    else:
        blade = grow(start, blade_start_dir, length, seg, forces, rng, 0.6)

    pts = pts_sheath[:-1] + blade
    ns = len(pts_sheath) - 1
    nb = len(blade)
    n = len(pts)

    T, Nn, Bn = transport_frames(pts, normal0)
    twist_total = s.leaf_twist * TAU * rng.uniform(0.5, 1.3) * rng.choice((-1, 1))
    roll_amt = s.leaf_roll * rng.uniform(0.6, 1.3)

    base_leaf = lerp3(pal["leaf"], pal["leaf_dead"], deadness)
    base_leaf = vary(base_leaf, rng, ctx.cv)
    dead_base = vary(pal["leaf_dead"], rng, ctx.cv * 0.5)
    tip_col = vary(lerp3(pal["leaf_tip"], pal["leaf_dead"], deadness * 0.6), rng, ctx.cv)

    sides, norms, widths, rolls, cols = [], [], [], [], []
    sheath_w = sheath_r * 2.6
    sheath_roll = sheath_w / (sheath_r * 1.25)
    for i in range(n):
        if i < ns:
            t = i / max(ns, 1)
            w = sheath_w
            roll = sheath_roll
            ang = 0.0
            col = lerp3(dead_base, base_leaf, 0.3 * t)
        else:
            t = (i - ns) / max(nb - 1, 1)
            # 幅: 付け根で絞られ、1/4付近で最大、先端で0
            prof = math.sin(math.pi * clamp(0.18 + t * 0.82, 0, 1)) ** 0.7
            if t < 0.08:
                prof = lerp(sheath_w / width, prof, t / 0.08) if width > 0 else prof
            w = width * prof * (1.0 - t ** 4)
            roll_b = roll_amt * (0.15 + 1.0 * t * t)
            roll = lerp(sheath_roll, roll_b, clamp(t / 0.08, 0, 1))
            ang = twist_total * t * t
            if t < 0.5:
                col = lerp3(base_leaf, lerp3(base_leaf, tip_col, 0.3), t * 2)
            else:
                col = lerp3(lerp3(base_leaf, tip_col, 0.3), tip_col, (t - 0.5) * 2)
        ca, sa = math.cos(ang), math.sin(ang)
        nrm = Nn[i] * ca + Bn[i] * sa
        sd = Bn[i] * ca - Nn[i] * sa
        sides.append(sd)
        norms.append(nrm)
        widths.append(w)
        rolls.append(roll)
        cols.append(col)

    b.ribbon(pts, sides, norms, widths, rolls, cols, across=5,
             midrib_col=pal["midrib"], midrib_t=0.45 * (1 - deadness))


def build_stem(ctx, parts, i, base, outward, rel):
    s = ctx.s
    pal = ctx.pal
    rng = random.Random(s.seed * 7919 + i * 104729 + 17)

    H = s.height * (1 + rng.uniform(-1, 1) * s.height_var) * (1 - 0.18 * rel)
    lean = math.radians(s.spread) * (0.25 + rel) + rng.gauss(0, 0.06)
    lat = rand_perp(UP, rng) * rng.gauss(0, 0.05)
    d0 = (UP * math.cos(lean) + outward * math.sin(lean) + lat).normalized()

    head_len = s.head_length * rng.uniform(0.8, 1.15)
    stem_len = max(0.05, H - head_len * 0.75)
    nseg = max(4, s.stem_segments)
    hv = s.head_variation
    bend = s.stem_bend * rng.uniform(0.6, 1.4) * var_factor(rng, hv, 0.6)
    # 穂がなびく方向: 株の外向き と 共通の向き(風向き) を「向きの揃い」で混ぜる
    al = s.head_align
    bend_dir = outward * (1.0 - al) + ctx.wind_dir * al
    bend_dir.z = 0.0
    bend_dir = bend_dir.normalized() if bend_dir.length > 1e-6 else outward.copy()
    # 穂ごとに向きをずらす (ばらつき)
    bend_dir = rot_z(bend_dir, rng.gauss(0.0, math.radians(10 + 45 * hv)))
    forces = [
        (DOWN, lambda t: bend * 1.4 * t * t),
        (bend_dir, lambda t: bend * 0.9 * t),
        (ctx.wind, lambda t: 1.6 * t * t),
    ]
    pts = grow(base, d0, stem_len, nseg, forces, rng, 0.25)

    r0 = s.stem_radius * rng.uniform(0.8, 1.2)
    radii = [r0 * (1.0 - 0.5 * (k / nseg)) for k in range(nseg + 1)]

    # 節の位置 (上ほど節間が長い)
    nc = max(0, s.node_count)
    node_ts = [0.04 + 0.66 * ((k + 1) / (nc + 1)) ** 1.35 for k in range(nc)]
    stem_col = vary(pal["stem"], rng, ctx.cv)
    base_col = vary(pal["stem_base"], rng, ctx.cv)
    cols = []
    for k in range(nseg + 1):
        t = k / nseg
        c = lerp3(base_col, stem_col, clamp(t * 2.5, 0, 1))
        for nt in node_ts:
            if abs(t - nt) < 0.5 / nseg:
                c = lerp3(c, pal["node"], 0.7)
        cols.append(c)
    parts["stem"].tube(pts, radii, max(3, s.stem_sides), cols)

    # ---- 茎の葉 ----
    T, Nn, Bn = transport_frames(pts, outward)
    nleaf = min(s.leaf_per_stem, nc) if nc else s.leaf_per_stem
    phase = rng.uniform(0, TAU)
    for k in range(nleaf):
        tn = node_ts[k] if k < len(node_ts) else 0.05 + 0.6 * k / max(nleaf, 1)
        phi = phase + k * math.pi + rng.gauss(0, 0.45)
        # 鞘: 茎に沿って上へ
        sheath_len_t = min(0.16, (node_ts[k + 1] - tn) * 0.95) if k + 1 < len(node_ts) else 0.12
        sheath = []
        nsh = 4
        for j in range(nsh):
            tt = tn + sheath_len_t * j / (nsh - 1)
            p, tan, idx, f = sample(pts, tt)
            nrm = Nn[idx].lerp(Nn[min(idx + 1, nseg)], f)
            bnm = Bn[idx].lerp(Bn[min(idx + 1, nseg)], f)
            radial = (nrm * math.cos(phi) + bnm * math.sin(phi)).normalized()
            r = radii[idx]
            sheath.append(p + radial * r * 1.25)
        p, tan, idx, f = sample(pts, tn + sheath_len_t)
        nrm = Nn[idx]
        bnm = Bn[idx]
        radial = (nrm * math.cos(phi) + bnm * math.sin(phi)).normalized()
        diverge = math.radians(rng.uniform(30, 65))
        bdir = (tan * math.cos(diverge) + radial * math.sin(diverge)).normalized()
        low = 1.0 - k / max(nleaf, 1)  # 下の葉ほど枯れ込む
        deadness = clamp(low * 0.7 * s.weathering + rng.uniform(0, 0.3) * s.weathering, 0, 1)
        L = s.leaf_length * rng.uniform(0.6, 1.1) * (0.7 + 0.3 * (1 - low))
        L *= lerp(1.0, rng.uniform(0.35, 0.8), deadness * 0.6)  # 枯れた葉は千切れて短い
        build_leaf(ctx, parts["leaf"], rng, sheath, radii[idx] * 1.05, bdir, L,
                   s.leaf_width * rng.uniform(0.75, 1.15),
                   s.leaf_droop * rng.uniform(0.7, 1.3) * (1 + deadness),
                   True, deadness, -radial)

    # ---- 穂 ----
    tipT = (pts[-1] - pts[-2]).normalized()
    build_head(ctx, parts, rng, pts[-1], tipT, head_len, r0 * 0.5, bend_dir)


def build_head(ctx, parts, rng, start, d0, length, r_axis, bend_dir):
    """穂: 枝は主軸に沿って細くまとまり、全体が bend_dir 側へ弓なりに反る"""
    s = ctx.s
    pal = ctx.pal
    fluff = s.fluffiness
    b = parts["head"]

    hv = s.head_variation
    # 穂ごとの個性: 反り・開き・ふわふわ度・枝数・枝の長さ
    head_bend = var_factor(rng, hv, 0.6)
    spread_mul = var_factor(rng, hv, 0.55)
    len_mul = lerp(1.0, rng.uniform(0.65, 1.3), hv)
    fluff = clamp(fluff + rng.uniform(-0.35, 0.25) * hv, 0.05, 1.0)
    hd = s.head_droop * rng.uniform(0.7, 1.3) * head_bend
    axis = grow(start, d0, length, 10,
                [(bend_dir, lambda t: hd * (0.4 + 1.0 * t)),
                 (DOWN, lambda t: hd * 0.4 * t),
                 (ctx.wind, lambda t: 1.0)], rng, 0.15)
    rach_col = vary(pal["rachis"], rng, ctx.cv)
    b.tube(axis, [r_axis * (1 - 0.7 * k / 10) for k in range(11)], 4, [rach_col] * 11)

    T, Nn, Bn = transport_frames(axis, bend_dir)
    nr = max(1, int(round(s.raceme_count * lerp(1.0, rng.uniform(0.55, 1.3), hv))) + rng.randint(-1, 1))
    fl_base = vary(pal["fluff"], rng, ctx.cv * 0.6)
    fl_tip = vary(pal["fluff_tip"], rng, ctx.cv * 0.4)
    spk_col = vary(pal["spikelet"], rng, ctx.cv)
    phase = rng.uniform(0, TAU)
    hair_w = s.hair_width
    for k in range(nr):
        # 枝は主軸の下半分に集中して付く
        tpos = 0.75 * (k / nr) ** 1.4
        p, tan, idx, f = sample(axis, tpos)
        phi = phase + k * 2.39996 + rng.uniform(-0.25, 0.25)
        radial = (Nn[idx] * math.cos(phi) + Bn[idx] * math.sin(phi)).normalized()
        a = math.radians(s.raceme_spread) * (1.0 - 0.5 * tpos) * rng.uniform(0.5, 1.3) * spread_mul
        if rng.random() < 0.12 * hv:          # たまに暴れて飛び出す枝
            a *= rng.uniform(1.8, 3.0)
        rd = (tan * math.cos(a) + radial * math.sin(a)).normalized()
        Lr = s.raceme_length * (1 - 0.5 * tpos) * len_mul * lerp(rng.uniform(0.85, 1.1), rng.uniform(0.55, 1.2), hv)
        rdroop = s.raceme_droop * head_bend * lerp(rng.uniform(0.8, 1.2), rng.uniform(0.35, 1.7), hv)
        # 枝ごとに反る向きも少しずらす
        rb = bend_dir + radial * (rng.uniform(-0.6, 0.6) * hv)
        rb = rb.normalized() if rb.length > 1e-6 else bend_dir
        rac = grow(p, rd, Lr, 10,
                   [(rb, lambda t: rdroop * (0.3 + 1.4 * t)),
                    (DOWN, lambda t: rdroop * 0.35 * t),
                    (radial, lambda t: 0.15 * fluff * (1.0 - t)),
                    (ctx.wind, lambda t: 1.4)], rng, 0.35)
        b.tube(rac, [0.0007 * (1 - 0.5 * j / 10) for j in range(11)], 3, [rach_col] * 11, cap=False)

        # 小穂と綿毛 (毛は枝に沿って先端方向へ流れる)
        nsp = max(2, int(round(s.spikelet_count * Lr / max(s.raceme_length, 1e-4))))
        cone = math.radians(6 + 30 * fluff)
        for j in range(nsp):
            tj = 0.04 + 0.96 * (j + rng.uniform(0, 0.6)) / nsp
            sp, stan, _, _ = sample(rac, tj)
            sdir = random_in_cone(stan, math.radians(12), rng)
            sl = 0.005 * rng.uniform(0.8, 1.2)
            side = rand_perp(sdir, rng)
            b.strand([sp, sp + sdir * sl * 0.5, sp + sdir * sl], side, 0.0009, spk_col, spk_col)
            nh = int(round(s.hairs_per_spikelet * (0.35 + 0.65 * fluff) * rng.uniform(0.6, 1.4)))
            for _ in range(nh):
                hdir = random_in_cone(sdir, cone, rng)
                hdir = (hdir + ctx.wind * 0.3).normalized()
                L = s.hair_length * (0.6 + 0.6 * fluff) * rng.uniform(0.6, 1.25)
                p1 = sp + hdir * (L * 0.5)
                h2 = (hdir + bend_dir * 0.25 + DOWN * 0.1 + ctx.wind * 0.3).normalized()
                p2 = p1 + h2 * (L * 0.5)
                b.strand([sp, p1, p2], rand_perp(hdir, rng), hair_w, fl_base, fl_tip, fade=0.75)
            # 芒(のぎ)
            if s.awns and rng.random() < 0.7:
                adir = random_in_cone(sdir, math.radians(20), rng)
                La = s.hair_length * rng.uniform(0.9, 1.6)
                pa = [sp + adir * (La * q / 3) + bend_dir * (La * 0.2 * (q / 3) ** 2) for q in range(4)]
                b.strand(pa, rand_perp(adir, rng), hair_w * 0.6, spk_col, rach_col)


def build_basal_leaves(ctx, parts):
    s = ctx.s
    rng = random.Random(s.seed * 31337 + 5)
    for i in range(s.basal_leaf_count):
        ang = rng.uniform(0, TAU)
        rad = s.clump_radius * 0.9 * rng.random() ** 0.6
        outward = Vector((math.cos(ang), math.sin(ang), 0.0))
        base = outward * rad
        elev = math.radians(rng.uniform(45, 82))
        lat = rand_perp(UP, rng) * 0.15
        d = (UP * math.sin(elev) + outward * math.cos(elev) + lat).normalized()
        deadness = clamp(rng.uniform(0.2, 1.0) * s.weathering, 0, 1)
        L = s.leaf_length * rng.uniform(0.8, 1.5) * lerp(1.0, rng.uniform(0.4, 0.9), deadness * 0.5)
        w = s.leaf_width * rng.uniform(0.9, 1.3)
        # 短い鞘
        sheath = [base + d * (0.05 * j / 3) for j in range(4)]
        build_leaf(ctx, parts["leaf"], rng, sheath, w * 0.35, d, L, w,
                   s.leaf_droop * rng.uniform(0.9, 1.6) * (1 + 0.6 * deadness),
                   True, deadness, -outward)


def generate(s):
    ctx = Ctx(s)
    parts = {"stem": Builder(0), "leaf": Builder(1), "head": Builder(2)}
    rng = random.Random(s.seed)
    for i in range(s.stem_count):
        if s.stem_count == 1:
            rad, ang = 0.0, rng.uniform(0, TAU)
        else:
            rad = s.clump_radius * rng.random() ** 0.75
            ang = rng.uniform(0, TAU)
        outward = Vector((math.cos(ang), math.sin(ang), 0.0))
        rel = rad / s.clump_radius if s.clump_radius > 0 else 0.0
        build_stem(ctx, parts, i, outward * rad, outward, rel)
    if s.basal_leaf_count > 0:
        build_basal_leaves(ctx, parts)
    return parts


# ---------------------------------------------------------------------------
# Blender データ化
# ---------------------------------------------------------------------------

def builder_to_mesh(name, b):
    me = bpy.data.meshes.new(name)
    if not b.v:
        return me
    me.from_pydata(b.v, [], b.f)
    nv = len(b.v)

    li = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", li)
    uvl = me.uv_layers.new(name="UVMap")
    uv = np.asarray(b.uv, dtype=np.float32)[li]
    uvl.data.foreach_set("uv", uv.ravel())

    col = np.ones((nv, 4), dtype=np.float32)
    col[:, :3] = np.asarray(b.c, dtype=np.float32)
    col[:, 3] = np.asarray(b.a, dtype=np.float32)
    ca = me.attributes.new(DATA_ATTR, 'FLOAT_COLOR', 'POINT')
    ca.data.foreach_set("color", col.ravel())

    me.polygons.foreach_set("material_index", np.asarray(b.mi, dtype=np.int32))
    if hasattr(me, "shade_smooth"):
        me.shade_smooth()
    else:
        me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
    me.update()
    return me


def add_flex_group(obj, height):
    """風アニメ用の頂点グループ: 高い所ほど大きく揺れる"""
    me = obj.data
    n = len(me.vertices)
    if n == 0:
        return
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    z = co[2::3]
    w = np.clip(z / max(height, 1e-4), 0.0, 1.0) ** 1.6
    q = np.round(w * 32).astype(np.int32)
    vg = obj.vertex_groups.new(name=FLEX_GROUP)
    for level in np.unique(q):
        if level == 0:
            continue
        idx = np.nonzero(q == level)[0].tolist()
        vg.add(idx, float(level) / 32.0, 'REPLACE')


# ---- マテリアル ----

def _set_input(node, names, value):
    for n in names:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return True
    return False


def _alpha_setup(mat):
    if hasattr(mat, "surface_render_method"):
        try:
            mat.surface_render_method = 'DITHERED'
        except Exception:
            pass
    if hasattr(mat, "blend_method"):
        try:
            mat.blend_method = 'HASHED'
            mat.shadow_method = 'HASHED'
        except Exception:
            pass


MAT_NAME = "Susuki"


def _sock(node, identifier):
    for sk in node.inputs:
        if sk.identifier == identifier:
            return sk
    return None


def build_material_nodes(mat, colors=None):
    """1つのマテリアルで全パーツを塗る。
    色はカラーピッカー(RGBノード)3つ: 葉・茎 / 枯れた部分 / 穂。
    頂点の陰影データ(枯れ度・穂・明暗)で3色を混ぜるだけ。"""
    colors = colors or DEFAULT_COLORS
    mat.use_nodes = True
    mat.use_backface_culling = False
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    def rgb(name, label, c, y):
        n = nodes.new("ShaderNodeRGB")
        n.name, n.label = name, label
        n.outputs[0].default_value = tuple(srgb_to_linear_1(x) for x in c) + (1.0,)
        n.location = (-700, y)
        return n

    c_leaf = rgb("Susuki_Color_Leaf", "葉・茎の色", colors[0], 300)
    c_dead = rgb("Susuki_Color_Dead", "枯れた部分の色", colors[1], 100)
    c_head = rgb("Susuki_Color_Head", "穂の色", colors[2], -100)

    attr = nodes.new("ShaderNodeAttribute")
    attr.name = "Susuki_Data"
    attr.label = "陰影データ(触らなくてOK)"
    attr.attribute_name = DATA_ATTR
    attr.location = (-950, -350)
    sep = nodes.new("ShaderNodeSeparateColor")
    sep.location = (-700, -350)
    links.new(attr.outputs["Color"], sep.inputs[0])

    def mix_col(fac, a, b, x, y):
        m = nodes.new("ShaderNodeMix")
        m.data_type = 'RGBA'
        m.location = (x, y)
        links.new(fac, _sock(m, "Factor_Float"))
        links.new(a, _sock(m, "A_Color"))
        links.new(b, _sock(m, "B_Color"))
        return next(o for o in m.outputs if o.identifier == "Result_Color")

    leaf_dead = mix_col(sep.outputs[0], c_leaf.outputs[0], c_dead.outputs[0], -450, 200)
    base = mix_col(sep.outputs[1], leaf_dead, c_head.outputs[0], -250, 150)

    # 濃淡(陰影データの強さ) と 明るさ
    shade = nodes.new("ShaderNodeMix")
    shade.name, shade.label = "Susuki_Shade", "濃淡"
    shade.data_type = 'FLOAT'
    shade.location = (-450, -200)
    _sock(shade, "Factor_Float").default_value = 1.0
    _sock(shade, "A_Float").default_value = 1.0
    links.new(sep.outputs[2], _sock(shade, "B_Float"))
    bright = nodes.new("ShaderNodeMath")
    bright.name, bright.label = "Susuki_Bright", "明るさ"
    bright.operation = 'MULTIPLY'
    bright.location = (-250, -200)
    links.new(next(o for o in shade.outputs if o.identifier == "Result_Float"), bright.inputs[0])
    bright.inputs[1].default_value = 1.0
    scale = nodes.new("ShaderNodeVectorMath")
    scale.operation = 'SCALE'
    scale.location = (-50, 100)
    links.new(base, scale.inputs[0])
    links.new(bright.outputs[0], scale.inputs["Scale"])

    fade = nodes.new("ShaderNodeMix")
    fade.name, fade.label = "Susuki_Fade", "綿毛の透け"
    fade.data_type = 'FLOAT'
    fade.location = (-250, -450)
    _sock(fade, "Factor_Float").default_value = 1.0
    _sock(fade, "A_Float").default_value = 1.0
    links.new(attr.outputs["Alpha"], _sock(fade, "B_Float"))

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "Susuki_BSDF"
    bsdf.location = (150, 100)
    links.new(scale.outputs["Vector"], bsdf.inputs["Base Color"])
    links.new(next(o for o in fade.outputs if o.identifier == "Result_Float"), bsdf.inputs["Alpha"])
    bsdf.inputs["Roughness"].default_value = 0.6
    _set_input(bsdf, ["Specular IOR Level", "Specular"], 0.3)

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (450, 100)
    links.new(bsdf.outputs[0], out.inputs["Surface"])

    _alpha_setup(mat)
    mat.diffuse_color = tuple(colors[0]) + (1.0,)


MAT_NODE_NAMES = ("Susuki_Color_Leaf", "Susuki_Color_Dead", "Susuki_Color_Head",
                  "Susuki_Shade", "Susuki_Bright", "Susuki_Fade", "Susuki_BSDF")


def material_nodes(mat):
    """パネルから操作するノード (欠けていれば None)"""
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None
    n = mat.node_tree.nodes
    found = {k: n.get(k) for k in MAT_NODE_NAMES}
    if any(v is None for v in found.values()):
        return None
    return found


def set_material_colors(colors):
    mat = bpy.data.materials.get(MAT_NAME)
    nodes = material_nodes(mat)
    if nodes is None:
        return
    for key, c in zip(("Susuki_Color_Leaf", "Susuki_Color_Dead", "Susuki_Color_Head"), colors):
        nodes[key].outputs[0].default_value = tuple(srgb_to_linear_1(x) for x in c) + (1.0,)
    mat.diffuse_color = tuple(colors[0]) + (1.0,)


def get_material(colors=None):
    mat = bpy.data.materials.get(MAT_NAME)
    if mat is None:
        mat = bpy.data.materials.new(MAT_NAME)
        build_material_nodes(mat, colors)
    elif material_nodes(mat) is None:   # 古い版のマテリアルは作り直す
        build_material_nodes(mat, colors)
    return mat


# ---- 風アニメーション ----

def setup_wind(root, objs, s, coll):
    tex_name = "Susuki_Wind"
    tex = bpy.data.textures.get(tex_name)
    if tex is None:
        tex = bpy.data.textures.new(tex_name, type='CLOUDS')
        tex.noise_scale = 0.5
        tex.cloud_type = 'COLOR'
        tex.noise_depth = 1

    field = bpy.data.objects.new(root.name + "_WindField", None)
    field.empty_display_type = 'SPHERE'
    field.empty_display_size = 0.1
    field[PART_KEY] = "wind"
    coll.objects.link(field)
    field.parent = root
    field.hide_render = True
    wa = math.radians(s.wind_direction)
    speed = s.wind_anim_speed * 0.02
    for axis, comp in ((0, -math.cos(wa)), (1, -math.sin(wa))):
        fc = field.driver_add("location", axis)
        fc.driver.type = 'SCRIPTED'
        fc.driver.expression = "frame*%.5f" % (speed * comp)

    for obj in objs:
        mod = obj.modifiers.new("SusukiWind", 'DISPLACE')
        mod.texture = tex
        mod.texture_coords = 'OBJECT'
        mod.texture_coords_object = field
        mod.direction = 'RGB_TO_XYZ'
        mod.mid_level = 0.5
        mod.strength = s.wind_anim_strength
        mod.vertex_group = FLEX_GROUP


# ---- 株オブジェクトの組み立て ----

def find_root(obj):
    while obj is not None:
        if obj.get(ROOT_KEY):
            return obj
        obj = obj.parent
    return None


def clear_children(root):
    for ch in list(root.children):
        if ch.get(PART_KEY) is None:
            continue
        data = ch.data
        bpy.data.objects.remove(ch, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)


def build_into(root, s, coll):
    parts = generate(s)
    names = {"stem": "Stems", "leaf": "Leaves", "head": "Heads"}
    mat = get_material(PRESET_COLORS.get(s.preset))
    objs = []
    if s.join_parts:
        allb = Builder()
        for k in ("stem", "leaf", "head"):
            allb.extend(parts[k])
        allb.mi = [0] * len(allb.f)
        me = builder_to_mesh(root.name + "_Mesh", allb)
        me.materials.append(mat)
        ob = bpy.data.objects.new(root.name + "_Mesh", me)
        ob[PART_KEY] = "all"
        objs.append(ob)
    else:
        for k in ("stem", "leaf", "head"):
            b = parts[k]
            b.mi = [0] * len(b.f)
            me = builder_to_mesh(root.name + "_" + names[k], b)
            me.materials.append(mat)
            ob = bpy.data.objects.new(root.name + "_" + names[k], me)
            ob[PART_KEY] = k
            objs.append(ob)
    for ob in objs:
        coll.objects.link(ob)
        ob.parent = root
        if s.wind_anim:
            add_flex_group(ob, s.height)
    if s.wind_anim:
        setup_wind(root, objs, s, coll)
    root[SETTINGS_KEY] = json.dumps(settings_to_dict(s))
    return sum(len(o.data.vertices) for o in objs)


def rebuild(root, s):
    coll = root.users_collection[0] if root.users_collection else bpy.context.scene.collection
    clear_children(root)
    return build_into(root, s, coll)


# ---------------------------------------------------------------------------
# 設定 (プロパティ)
# ---------------------------------------------------------------------------

_LOCK = [False]


def _on_change(self, context):
    if _LOCK[0] or not self.live_update:
        return
    root = find_root(context.active_object) if context else None
    if root is not None:
        rebuild(root, self)


PRESETS = {
    "AUTUMN": dict(  # 晩秋: 金色でふわふわ
        stem_count=18, clump_radius=0.22, height=1.6, height_var=0.18, spread=14,
        stem_bend=0.35, wind_strength=0.15, leaf_per_stem=3, leaf_length=0.55,
        leaf_droop=1.4, leaf_roll=0.8, leaf_twist=0.6, break_chance=0.3,
        basal_leaf_count=30, head_length=0.24, raceme_count=16, raceme_length=0.19,
        raceme_spread=12, raceme_droop=0.9, head_droop=0.7, fluffiness=0.85,
        spikelet_count=28, hairs_per_spikelet=9, hair_length=0.022,
        weathering=0.35, head_align=0.8, head_variation=0.6),
    "WINTER": dict(  # 冬枯れ: 灰色、葉は折れて垂れ、穂は痩せる
        stem_count=16, clump_radius=0.25, height=1.5, height_var=0.25, spread=18,
        stem_bend=0.5, wind_strength=0.1, leaf_per_stem=3, leaf_length=0.5,
        leaf_droop=2.2, leaf_roll=1.4, leaf_twist=1.0, break_chance=0.7,
        basal_leaf_count=40, head_length=0.22, raceme_count=12, raceme_length=0.16,
        raceme_spread=18, raceme_droop=1.2, head_droop=0.9, fluffiness=0.6,
        spikelet_count=18, hairs_per_spikelet=7, hair_length=0.018,
        weathering=0.9, head_align=0.6, head_variation=0.8),
    "WIND": dict(  # 風になびく
        stem_count=22, clump_radius=0.22, height=1.7, height_var=0.15, spread=10,
        stem_bend=0.3, wind_strength=0.9, leaf_per_stem=3, leaf_length=0.6,
        leaf_droop=1.0, leaf_roll=0.7, leaf_twist=0.7, break_chance=0.25,
        basal_leaf_count=30, head_length=0.25, raceme_count=16, raceme_length=0.2,
        raceme_spread=8, raceme_droop=1.1, head_droop=0.8, fluffiness=0.8,
        spikelet_count=26, hairs_per_spikelet=8, hair_length=0.022,
        weathering=0.4, head_align=1.0, head_variation=0.45),
    "SINGLE": dict(  # 一輪挿し/月見用の一本
        stem_count=1, clump_radius=0.0, height=1.1, height_var=0.0, spread=0,
        stem_bend=0.25, wind_strength=0.0, leaf_per_stem=2, leaf_length=0.45,
        leaf_droop=1.2, leaf_roll=0.7, leaf_twist=0.5, break_chance=0.2,
        basal_leaf_count=0, head_length=0.26, raceme_count=18, raceme_length=0.2,
        raceme_spread=12, raceme_droop=0.9, head_droop=0.7, fluffiness=0.9,
        spikelet_count=32, hairs_per_spikelet=10, hair_length=0.022,
        weathering=0.2, head_align=1.0, head_variation=0.3),
    "FIELD": dict(  # 大株(群生)
        stem_count=60, clump_radius=0.55, height=1.8, height_var=0.25, spread=16,
        stem_bend=0.4, wind_strength=0.25, leaf_per_stem=2, leaf_length=0.6,
        leaf_droop=1.6, leaf_roll=0.9, leaf_twist=0.7, break_chance=0.45,
        basal_leaf_count=80, head_length=0.24, raceme_count=12, raceme_length=0.18,
        raceme_spread=12, raceme_droop=0.9, head_droop=0.7, fluffiness=0.7,
        spikelet_count=18, hairs_per_spikelet=6, hair_length=0.02,
        weathering=0.6, head_align=0.85, head_variation=0.7),
}


def _on_preset(self, context):
    p = PRESETS.get(self.preset)
    if not p:
        return
    _LOCK[0] = True
    try:
        for k, v in p.items():
            setattr(self, k, v)
    finally:
        _LOCK[0] = False
    if self.preset in PRESET_COLORS:
        set_material_colors(PRESET_COLORS[self.preset])
    _on_change(self, context)


def _f(name, default, mn, mx, desc="", unit='NONE', subtype='NONE', step=None):
    kw = dict(name=name, default=default, min=mn, max=mx, description=desc,
              update=_on_change, unit=unit, subtype=subtype)
    if step is not None:
        kw["step"] = step
    return FloatProperty(**kw)


def _i(name, default, mn, mx, desc=""):
    return IntProperty(name=name, default=default, min=mn, max=mx, description=desc,
                       update=_on_change)


class SusukiSettings(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="プリセット",
        items=[
            ("CUSTOM", "カスタム", "現在の値を使用"),
            ("AUTUMN", "晩秋(金色・ふわふわ)", ""),
            ("WINTER", "冬枯れ(灰色・折れ葉)", ""),
            ("WIND", "風になびく", ""),
            ("SINGLE", "一本(一輪挿し)", ""),
            ("FIELD", "大株(群生)", ""),
        ],
        default="CUSTOM", update=_on_preset)
    live_update: BoolProperty(name="ライブ更新", default=False,
                              description="値を変えると選択中の株を即再生成")

    seed: _i("シード", 1, 0, 1000000)
    stem_count: _i("茎の本数", 18, 1, 400)
    clump_radius: _f("株の半径", 0.22, 0.0, 5.0, unit='LENGTH')
    height: _f("高さ", 1.6, 0.1, 5.0, unit='LENGTH')
    height_var: _f("高さのばらつき", 0.18, 0.0, 0.8, subtype='FACTOR')
    spread: _f("外への開き(度)", 14.0, 0.0, 60.0)

    stem_radius: _f("茎の太さ(半径)", 0.0035, 0.0005, 0.03, unit='LENGTH', step=0.01)
    stem_bend: _f("茎のしなり", 0.35, 0.0, 3.0)
    stem_segments: _i("茎の分割数", 18, 4, 64)
    stem_sides: _i("茎の断面頂点数", 5, 3, 12)
    node_count: _i("節の数", 4, 0, 8)

    wind_direction: _f("風向き・なびく方向(度)", 0.0, -180.0, 180.0)
    wind_strength: _f("風の強さ", 0.15, 0.0, 3.0)

    leaf_per_stem: _i("茎ごとの葉数", 3, 0, 8)
    basal_leaf_count: _i("根元の葉数", 30, 0, 500)
    leaf_length: _f("葉の長さ", 0.55, 0.05, 2.0, unit='LENGTH')
    leaf_width: _f("葉の幅", 0.009, 0.001, 0.05, unit='LENGTH', step=0.01)
    leaf_segments: _i("葉の分割数", 16, 4, 48)
    leaf_droop: _f("葉の垂れ", 1.4, 0.0, 5.0)
    leaf_roll: _f("葉の巻き(乾燥)", 0.8, 0.0, 3.0, "乾燥して葉が筒状に巻き込む度合い")
    leaf_twist: _f("葉のねじれ(回転数)", 0.6, 0.0, 3.0)
    break_chance: _f("葉の折れ確率", 0.3, 0.0, 1.0, subtype='FACTOR')

    head_length: _f("穂の長さ", 0.24, 0.03, 0.8, unit='LENGTH')
    head_droop: _f("穂の垂れ", 0.6, 0.0, 4.0)
    raceme_count: _i("穂の枝数", 16, 1, 60)
    raceme_length: _f("枝の長さ", 0.19, 0.02, 0.6, unit='LENGTH')
    raceme_spread: _f("枝の開き(度)", 12.0, 0.0, 90.0, "主軸からの枝の角度。小さいほど細くまとまる")
    head_variation: _f("穂のばらつき", 0.6, 0.0, 1.0,
                       "穂ごとの向き・反り・開き・枝数・ふわふわ度の個体差", subtype='FACTOR')
    head_align: _f("なびく向きの揃い", 0.8, 0.0, 1.0,
                   "0: 株の外側へ放射状 / 1: 全部の穂が風向きの方向へ揃って反る", subtype='FACTOR')
    raceme_droop: _f("枝の反り", 0.9, 0.0, 5.0, "枝がなびく方向へ弓なりに反る強さ")

    fluffiness: _f("ふわふわ度", 0.85, 0.0, 1.0, "綿毛の量・長さ・広がり", subtype='FACTOR')
    spikelet_count: _i("枝あたりの小穂数", 28, 2, 60)
    hairs_per_spikelet: _i("小穂あたりの毛数", 9, 0, 30)
    hair_length: _f("綿毛の長さ", 0.022, 0.002, 0.06, unit='LENGTH', step=0.01)
    hair_width: _f("綿毛の太さ", 0.0005, 0.00005, 0.003, unit='LENGTH', step=0.001)
    awns: BoolProperty(name="芒(のぎ)を付ける", default=True, update=_on_change)

    weathering: _f("葉の枯れ込み", 0.35, 0.0, 1.0,
                   "葉が「枯れた部分の色」になり千切れる割合 (再生成で反映)", subtype='FACTOR')
    color_variation: _f("色の個体差", 0.12, 0.0, 0.5,
                        "茎・葉・穂ごとの濃淡のばらつき (再生成で反映)", subtype='FACTOR')

    join_parts: BoolProperty(name="1つのオブジェクトに結合", default=False, update=_on_change)
    wind_anim: BoolProperty(name="風アニメーション", default=False, update=_on_change,
                            description="Displaceモディファイアで揺らす(再生で動く)")
    wind_anim_strength: _f("揺れの強さ", 0.06, 0.0, 1.0, unit='LENGTH')
    wind_anim_speed: _f("揺れの速さ", 1.0, 0.0, 10.0)


_SKIP = {"rna_type", "name", "preset", "live_update"}


def settings_to_dict(s):
    return {p.identifier: getattr(s, p.identifier)
            for p in s.bl_rna.properties if p.identifier not in _SKIP}


def dict_to_settings(s, d):
    _LOCK[0] = True
    try:
        for k, v in d.items():
            if hasattr(s, k) and k not in _SKIP:
                try:
                    setattr(s, k, v)
                except Exception:
                    pass
        s.preset = "CUSTOM"
    finally:
        _LOCK[0] = False


# ---------------------------------------------------------------------------
# オペレーター
# ---------------------------------------------------------------------------

class SUSUKI_OT_generate(bpy.types.Operator):
    bl_idname = "mesh.susuki_generate"
    bl_label = "枯れススキを生成"
    bl_description = "3Dカーソル位置に枯れススキの株を生成"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.susuki
        coll = context.collection or context.scene.collection
        root = bpy.data.objects.new("Susuki", None)
        root.empty_display_type = 'PLAIN_AXES'
        root.empty_display_size = 0.2
        root[ROOT_KEY] = True
        root.location = context.scene.cursor.location
        coll.objects.link(root)
        nv = build_into(root, s, coll)
        for o in context.selected_objects:
            o.select_set(False)
        root.select_set(True)
        context.view_layer.objects.active = root
        self.report({'INFO'}, "ススキを生成しました (%d 頂点)" % nv)
        return {'FINISHED'}


class SUSUKI_OT_regenerate(bpy.types.Operator):
    bl_idname = "mesh.susuki_regenerate"
    bl_label = "再生成"
    bl_description = "選択中のススキ株を現在の設定で作り直す"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return find_root(context.active_object) is not None

    def execute(self, context):
        s = context.scene.susuki
        roots = {find_root(o) for o in context.selected_objects} | {find_root(context.active_object)}
        roots.discard(None)
        nv = 0
        for r in roots:
            nv += rebuild(r, s)
        self.report({'INFO'}, "%d 株を再生成 (%d 頂点)" % (len(roots), nv))
        return {'FINISHED'}


class SUSUKI_OT_new_seed(bpy.types.Operator):
    bl_idname = "mesh.susuki_new_seed"
    bl_label = "ランダム"
    bl_description = "シードを変えて選択中の株を作り直す(なければ値だけ変更)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.susuki
        _LOCK[0] = True
        s.seed = random.randint(0, 999999)
        _LOCK[0] = False
        root = find_root(context.active_object)
        if root is not None:
            rebuild(root, s)
        return {'FINISHED'}


class SUSUKI_OT_load_settings(bpy.types.Operator):
    bl_idname = "mesh.susuki_load_settings"
    bl_label = "設定を読み込み"
    bl_description = "選択中の株の生成パラメータをパネルに読み込む"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        r = find_root(context.active_object)
        return r is not None and SETTINGS_KEY in r

    def execute(self, context):
        r = find_root(context.active_object)
        dict_to_settings(context.scene.susuki, json.loads(r[SETTINGS_KEY]))
        return {'FINISHED'}


class SUSUKI_OT_reset_material(bpy.types.Operator):
    bl_idname = "material.susuki_reset"
    bl_label = "マテリアルを初期化"
    bl_description = "ススキのマテリアルを初期状態に作り直す(割り当てはそのまま)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        mat = bpy.data.materials.get(MAT_NAME) or bpy.data.materials.new(MAT_NAME)
        build_material_nodes(mat, PRESET_COLORS.get(context.scene.susuki.preset))
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def _icon(*names):
    """Blenderのバージョンによって存在しないアイコンがあるので、使える物を選ぶ"""
    try:
        items = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys()
    except Exception:
        return 'NONE'
    for n in names:
        if n in items:
            return n
    return 'NONE'


GEN_ICON_CANDIDATES = ("OUTLINER_OB_CURVES", "OUTLINER_OB_HAIR", "OUTLINER_OB_FORCE_FIELD", "ADD")


class _PanelBase:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "ススキ"


class SUSUKI_PT_main(_PanelBase, bpy.types.Panel):
    bl_label = "枯れススキ生成"

    def draw(self, context):
        s = context.scene.susuki
        L = self.layout
        L.prop(s, "preset")
        col = L.column(align=True)
        col.scale_y = 1.4
        col.operator("mesh.susuki_generate", icon=_icon(*GEN_ICON_CANDIDATES))
        row = L.row(align=True)
        row.operator("mesh.susuki_regenerate", icon='FILE_REFRESH')
        row.operator("mesh.susuki_new_seed", icon='MOD_NOISE')
        row = L.row(align=True)
        row.prop(s, "live_update", toggle=True, icon='REC')
        row.operator("mesh.susuki_load_settings", icon='IMPORT')
        L.prop(s, "seed")
        root = find_root(context.active_object)
        if root is not None:
            L.label(text="選択中: " + root.name, icon='CHECKMARK')


def _sub(label, idname, props, closed=True):
    def draw(self, context):
        s = context.scene.susuki
        col = self.layout.column(align=True)
        for p in props:
            if p is None:
                col.separator()
            else:
                col.prop(s, p)
    opts = {'DEFAULT_CLOSED'} if closed else set()
    return type(idname, (_PanelBase, bpy.types.Panel), dict(
        bl_label=label, bl_idname=idname, bl_parent_id="SUSUKI_PT_main",
        bl_options=opts, draw=draw))


class SUSUKI_PT_color(_PanelBase, bpy.types.Panel):
    bl_label = "色"
    bl_parent_id = "SUSUKI_PT_main"

    def draw(self, context):
        L = self.layout
        mat = bpy.data.materials.get(MAT_NAME)
        nodes = material_nodes(mat)
        if nodes is None:
            L.label(text="ススキのマテリアルがありません", icon='INFO')
            L.operator("material.susuki_reset", icon='MATERIAL')
        else:
            L.label(text="すぐ反映 (全部の株に共通)")
            col = L.column(align=True)
            col.prop(nodes["Susuki_Color_Leaf"].outputs[0], "default_value", text="葉・茎の色")
            col.prop(nodes["Susuki_Color_Dead"].outputs[0], "default_value", text="枯れた部分の色")
            col.prop(nodes["Susuki_Color_Head"].outputs[0], "default_value", text="穂の色")
            col = L.column(align=True)
            col.prop(nodes["Susuki_Bright"].inputs[1], "default_value", text="明るさ")
            col.prop(_sock(nodes["Susuki_Shade"], "Factor_Float"), "default_value", text="濃淡")
            col.prop(nodes["Susuki_BSDF"].inputs["Roughness"], "default_value", text="ざらつき")
            col.prop(_sock(nodes["Susuki_Fade"], "Factor_Float"), "default_value", text="綿毛の透け")
            L.operator("material.susuki_reset", icon='FILE_REFRESH')
        s = context.scene.susuki
        L.separator()
        L.label(text="生成時 (再生成で反映)")
        col = L.column(align=True)
        col.prop(s, "weathering")
        col.prop(s, "color_variation")


SUB_PANELS = [
    _sub("株", "SUSUKI_PT_clump",
         ["stem_count", "clump_radius", "height", "height_var", "spread"], closed=False),
    _sub("茎", "SUSUKI_PT_stem",
         ["stem_radius", "stem_bend", "node_count", None, "stem_segments", "stem_sides"]),
    _sub("葉", "SUSUKI_PT_leaf",
         ["leaf_per_stem", "basal_leaf_count", "leaf_length", "leaf_width", None,
          "leaf_droop", "leaf_roll", "leaf_twist", "break_chance", None, "leaf_segments"]),
    _sub("穂", "SUSUKI_PT_head",
         ["head_length", "head_droop", "raceme_count", "raceme_length",
          "raceme_spread", "raceme_droop", "head_align", "head_variation"]),
    _sub("綿毛", "SUSUKI_PT_fluff",
         ["fluffiness", "spikelet_count", "hairs_per_spikelet", "hair_length",
          "hair_width", "awns"]),
    _sub("風", "SUSUKI_PT_wind",
         ["wind_direction", "wind_strength", None, "wind_anim",
          "wind_anim_strength", "wind_anim_speed"]),
    SUSUKI_PT_color,
    _sub("出力", "SUSUKI_PT_output", ["join_parts"]),
]


def menu_func(self, context):
    self.layout.operator(SUSUKI_OT_generate.bl_idname, icon=_icon(*GEN_ICON_CANDIDATES))


CLASSES = [SusukiSettings, SUSUKI_OT_generate, SUSUKI_OT_regenerate,
           SUSUKI_OT_new_seed, SUSUKI_OT_load_settings, SUSUKI_OT_reset_material, SUSUKI_PT_main] + SUB_PANELS


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.susuki = PointerProperty(type=SusukiSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    del bpy.types.Scene.susuki
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

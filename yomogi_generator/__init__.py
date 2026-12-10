# SPDX-License-Identifier: GPL-3.0-or-later
"""
Yomogi Generator  -  ヨモギ (Artemisia indica var. maximowiczii) をプロシージャル生成する Blender アドオン

v1.2: 秋 (開花期) 専用。茎・枝・花穂をタートル方式で曲げながら伸ばし、
      花穂の重みで先端がうなだれる。葉はねじれ・中肋の流れ・鎌状に曲がる裂片を追加.

v1.1 での主な変更
  * 葉の輪郭を「裂片ごと」に組み立てる方式に刷新
      - 披針形の側裂片 + 二次的な切れ込み (二回羽状中裂) + 前向きの鋸歯
      - 3 裂する頂裂片、葉柄基部の仮托葉 (ヨモギの識別点)
      - 左右の裂片は少しずれた亜対生
  * 葉の立体形状: 葉柄で立ち上がり弓なりに反る / 裂片ごとの上下のうねり / 細かな皺
  * 葉腋から出る短い腋芽 (小さな葉の束)、先端の若い葉は白っぽい綿毛色
  * マテリアル: 表 (濃緑・半マット) と裏 (白い綿毛) を別 BSDF で切替、中肋の溝と皺のバンプ
"""

bl_info = {
    "name": "Yomogi Generator (ヨモギ生成)",
    "author": "A_life",
    "version": (1, 5, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > ヨモギ / サイドバー > ヨモギ",
    "description": "秋 (開花期) のヨモギ (Japanese mugwort) をプロシージャルに生成します",
    "category": "Add Mesh",
}

import math
import random

import bpy
from bpy.props import (
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
)
from mathutils import Matrix, Vector

TAU = math.tau
GOLDEN_ANGLE = math.radians(137.5)
WITHER = 0.25          # 下葉の枯れ具合 (メッシュ属性 yomogi_dry に書き込む)
WORLD_Z = Vector((0.0, 0.0, 1.0))

MAT_LEAF, MAT_STEM, MAT_FLOWER = 0, 1, 2   # 部位 (頂点カラーの塗り分けに使う)


# ---------------------------------------------------------------------------
# Geometry accumulator
# ---------------------------------------------------------------------------

class MeshBuilder:
    """Collects verts / faces / per-vertex data and writes them to one mesh."""

    ATTRS = ("yomogi_h", "yomogi_var", "yomogi_dry", "yomogi_age")

    DRY_COLOR = (0.30, 0.22, 0.10)

    def __init__(self, colors=None, underside=(0.5, 0.55, 0.47)):
        # colors: {MAT_LEAF: rgb, MAT_STEM: rgb, MAT_FLOWER: rgb}
        self.colors = colors or {MAT_LEAF: (0.05, 0.11, 0.03), MAT_STEM: (0.17, 0.12, 0.08),
                                 MAT_FLOWER: (0.32, 0.22, 0.12)}
        self.underside = underside
        self.verts = []
        self.faces = []
        self.uv = []
        self.col = []       # 頂点カラー (部位ごとの色をここに焼き込む → マテリアルは 1 つ)
        # yomogi_h:   0 = 根元, 1 = 先端 (茎の色グラデーション)
        # yomogi_var: 葉ごとの乱数 (色ゆらぎ)
        # yomogi_dry: 枯れ具合
        # yomogi_age: 1 = 若い葉 (白っぽい綿毛)
        self.attrs = {k: [] for k in self.ATTRS}

    def add(self, verts, faces, mat, uvs, h, var=0.0, dry=0.0, age=0.0):
        off = len(self.verts)
        n = len(verts)
        self.verts.extend((v[0], v[1], v[2]) for v in verts)
        self.uv.extend(uvs)
        if isinstance(h, (int, float)):
            self.attrs["yomogi_h"].extend([float(h)] * n)
        else:
            self.attrs["yomogi_h"].extend(h)
        self.attrs["yomogi_var"].extend([float(var)] * n)
        self.attrs["yomogi_dry"].extend([float(dry)] * n)
        self.attrs["yomogi_age"].extend([float(age)] * n)
        base = self.colors[mat]
        if mat == MAT_LEAF:
            # 葉ごとの色ゆらぎ → 若い葉は白っぽく → 下葉は枯れ色
            c = _lerp3(base, (base[0] * 0.8 + 0.025, base[1] * 0.9 + 0.02, base[2] * 0.55), var)
            c = _lerp3(c, self.underside, age * 0.4)
            c = _lerp3(c, self.DRY_COLOR, dry)
            self.col.extend([(c[0], c[1], c[2], 1.0)] * n)
        elif mat == MAT_STEM:
            hs = [float(h)] * n if isinstance(h, (int, float)) else h
            for hv in hs:                       # 根元ほど少し暗く赤紫がかる
                k = 0.7 + 0.3 * hv
                self.col.append((base[0] * (k + 0.1 * (1 - hv)), base[1] * k, base[2] * k, 1.0))
        else:
            self.col.extend([(base[0], base[1], base[2], 1.0)] * n)
        for f in faces:
            self.faces.append(tuple(i + off for i in f))

    def to_mesh(self, name):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)

        me.polygons.foreach_set("use_smooth", [True] * len(self.faces))

        uv_layer = me.uv_layers.new(name="UVMap")
        loop_vi = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", loop_vi)
        flat = []
        uv = self.uv
        for vi in loop_vi:
            flat.extend(uv[vi])
        uv_layer.data.foreach_set("uv", flat)

        for aname, data in self.attrs.items():
            a = me.attributes.new(aname, 'FLOAT', 'POINT')
            a.data.foreach_set("value", data)

        ca = me.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT')
        ca.data.foreach_set("color", [c for rgba in self.col for c in rgba])
        try:
            me.color_attributes.active_color = ca
            me.color_attributes.render_color_index = me.color_attributes.active_color_index
        except (AttributeError, TypeError):
            pass

        me.update()
        return me


def _lerp3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


# ---------------------------------------------------------------------------
# Leaf outline
# ---------------------------------------------------------------------------

def _frac(x):
    return x - math.floor(x)


def _smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3.0 - 2.0 * t)


def _teeth_add(s, w, teeth):
    """明示的な小裂片・粗い鋸歯の張り出し量.

    teeth: [(位置 st, 大きさ a, 幅 wl)]. 緩やかに張り出して先端で尖り、
    その直後で鋭く切れ込む → 葉先の方向を向いた尖った小裂片になる.
    """
    add = 0.0
    for st, a, wl in teeth:
        d = s - st
        if -wl < d <= 0.0:
            add = max(add, a * w * (1.0 + d / wl) ** 1.6)
        elif 0.0 < d < wl * 0.3:
            add = max(add, a * w * (1.0 - d / (wl * 0.3)) ** 0.8)
    return add


def _lobe_core(s, w):
    """披針形の裂片の芯の半幅 (先は鋭尖)."""
    s = min(1.0, max(0.0, s))
    return w * (1.0 - s ** 2.4) ** 0.7 * (0.8 + 0.2 * math.sin(math.pi * s))


def _make_teeth(rng, count, s0, s1, size, wl):
    if count <= 0:
        return []
    out = []
    for i in range(count):
        t = (i + 0.5) / count
        st = s0 + (s1 - s0) * t + rng.uniform(-0.04, 0.04)
        out.append((st, size * (1.0 - 0.35 * t) * rng.uniform(0.75, 1.2), wl))
    return out


def _lobe_points(out, origin_x, origin_y, th, lk, w, base_hw, teeth_lo, teeth_hi,
                 ns, anchor, tilt, curve):
    """1 枚の側裂片の輪郭 (下縁を外へ → 上縁を戻る).

    放射の起点は裂片の中心線上 (基部では中肋上) に置く. 同じ s の下縁・上縁の点は
    同じ起点を共有するので、裂片がどんな形でもメッシュが折り返さない.
    """
    ax_x, ax_y = math.sin(th), math.cos(th)
    nx, ny = -math.cos(th), math.sin(th)        # 軸に垂直 (葉先側)
    inv = 1.0 / max(math.sin(th), 0.2)

    def pt(s, side, teeth):
        core = _lobe_core(s, w)
        hw = base_hw + (core - base_hw) * _smooth(s / 0.25)
        t_add = _teeth_add(s, w, teeth)
        hw += t_add
        k = _smooth(s / 0.25)                   # 基部は縦方向、外側は軸に垂直にずらす
        ox = side * hw * nx * k
        oy = side * hw * (ny * k + inv * (1.0 - k))
        cx = origin_x + ax_x * s * lk           # 中心線
        cy = origin_y + ax_y * s * lk + curve * s * s
        tz = tilt * s ** 1.5
        a_x = cx - origin_x * (1.0 - _smooth(s / 0.12))  # 起点: 基部では中肋へ寄せる
        return (cx + ox, cy + oy, a_x, cy, tz, tz)

    for i in range(ns + 1):
        out.append(pt(i / ns, -1.0, teeth_lo))
    for i in range(ns - 1, -1, -1):
        out.append(pt(i / ns, 1.0, teeth_hi))


def _half_outline(L, W, lobes, depth, slant, teeth, petiole, stipules, rng, detail,
                  lobe_curve=0.0):
    """葉の片側 (x >= 0) の輪郭点列.

    ヨモギの葉: 羽状に深裂し、披針形の側裂片がはっきり離れて並ぶ.
    各裂片の縁 (特に葉先側) に 1〜3 個の尖った小裂片があり、頂裂片は 3 裂する.

    各要素 (x, y, ax, ay, az, tilt): (ax, ay, az) は放射の起点,
    tilt は輪郭点の上下のうねり (z オフセット).
    点は中肋の起点から見て反時計回りに並ぶ.
    """
    out = []
    ns = max(8, int(14 * detail))           # 裂片 1 枚あたりのサンプル数 (片縁)
    y0 = L * petiole
    blade = L - y0
    pw = L * 0.011                          # 葉柄の半幅
    rach = L * 0.012 + W * (1.0 - depth) * 0.55  # 湾入の底 (中肋からの距離)

    # ---- 葉柄 + 仮托葉 ----
    out.append((pw, 0.0, 0.0, 0.0, 0.0, 0.0))
    if stipules > 0.0 and y0 > L * 0.06:
        ys = L * 0.035
        sl = L * 0.08 * stipules
        sw = L * 0.012
        _lobe_points(out, pw, ys, math.radians(60), sl, sw, sw * 0.6,
                     [], [(0.45, 0.8, 0.3)], max(6, ns // 2), ys, 0.0, 0.0)
    npet = max(2, int(4 * detail))
    for i in range(1, npet + 1):
        y = y0 * i / npet
        out.append((pw * (1.0 + 0.5 * i / npet), y, 0.0, y, 0.0, 0.0))

    # ---- 側裂片 ----
    tf = {0: 1.0, 1: 0.48, 2: 0.38}.get(lobes, 0.32)
    t0 = 0.02
    y_lobe0 = y0 + t0 * blade
    y_term = y0 + (1.0 - tf) * blade if lobes > 0 else y0
    if lobes > 0:
        out.append((rach, y_lobe0, 0.0, y_lobe0, 0.0, 0.0))
        sp = (y_term - y_lobe0) / lobes
        shift = rng.uniform(-0.12, 0.12) * sp     # 左右でずれる (亜対生)
        for k in range(lobes):
            yk = y_lobe0 + (k + 0.5) * sp + shift
            rel = k / max(lobes - 1, 1)
            th = math.radians(80.0 - 35.0 * slant - 15.0 * rel + rng.uniform(-6, 6))
            th = max(math.radians(30), min(math.radians(88), th))
            # 葉全体は卵形: 中ほどの裂片が最も長く、最下の裂片は短い
            env = 0.4 + 0.6 * math.sin(math.pi * (k + 0.7) / (lobes + 0.9))
            env *= rng.uniform(0.9, 1.08)
            reach = max(W * env - rach, W * 0.2)
            lk = reach / math.sin(th)
            w = min(0.36 * sp, 0.36 * lk)           # 長楕円形の裂片、間ははっきり空く
            base_hw = min(0.95 * w, 0.42 * sp * math.sin(th))   # 湾入が潰れないように
            tilt = rng.uniform(-0.12, 0.12) * lk
            big = lk / max(L, 1e-6)                 # 大きな裂片ほど小裂片が多い
            n_hi = int(round(teeth * (1.2 + 3.0 * big))) + (1 if teeth > 0.2 else 0)
            n_lo = max(0, n_hi - 1)
            amp = 0.35 + 0.65 * teeth
            t_hi = _make_teeth(rng, min(n_hi, 3), 0.28, 0.78, amp, 0.2)
            t_lo = _make_teeth(rng, min(n_lo, 2), 0.38, 0.75, amp * 0.8, 0.18)
            lc = lobe_curve * lk * rng.uniform(0.7, 1.3)     # 鎌状に葉先側へ曲がる
            _lobe_points(out, rach, yk, th, lk, w, base_hw, t_lo, t_hi, ns, yk, tilt, lc)
            ysin = y_lobe0 + (k + 1) * sp
            out.append((rach, ysin, 0.0, ysin, 0.0, 0.0))

    # ---- 頂裂片: 1 対の小さな側片 + 披針形の先端 (= 3 裂) ----
    lt = L - y_term
    nt = max(12, int(22 * detail))
    if lobes > 0:
        y_side = y_term + 0.14 * lt
        th = math.radians(42 + rng.uniform(-5, 5))
        wt = W * 0.3
        lk = wt * 1.15 / math.sin(th)
        w = 0.3 * lk
        t_side = _make_teeth(rng, 1 if teeth > 0.4 else 0, 0.45, 0.6, 0.5 * teeth, 0.2)
        _lobe_points(out, rach * 0.8, y_side, th, lk, w,
                     min(0.9 * w, 0.12 * lt * math.sin(th)), [], t_side,
                     max(8, ns * 3 // 4), y_side, rng.uniform(-0.08, 0.08) * lk,
                     lobe_curve * lk)
        y_tip = y_side + 0.2 * lt
        out.append((rach * 0.7, y_tip, 0.0, y_tip, 0.0, 0.0))
        tip_len = L - y_tip
        tip_w = min(wt * 1.05, tip_len * 0.38)
        t_tip = _make_teeth(rng, 1 if teeth > 0.5 else 0, 0.45, 0.55, 0.45 * teeth, 0.18)
        start_w = rach * 0.7
        y_start = y_tip
        shape_p = 1.3
    else:
        tip_len = lt
        tip_w = W
        t_tip = _make_teeth(rng, int(round(1 + 2 * teeth)), 0.35, 0.8, 0.18 * teeth, 0.12)
        start_w = pw * 1.4
        y_start = y_term
        shape_p = 1.6
    for i in range(nt + 1):
        s = i / nt
        core = tip_w * (1.0 - s ** shape_p) * (0.6 + 0.4 * math.sin(math.pi * s))
        hw = start_w + (core - start_w) * _smooth(s / (0.3 if lobes > 0 else 0.45))
        t_add = _teeth_add(s, tip_w, t_tip)
        hw += t_add
        y = y_start + s * tip_len
        ya = y_start + s * tip_len               # 放射の起点は単調に
        out.append((max(hw, 0.0) if i < nt else 0.0, y if i < nt else L, 0.0, ya, 0.0, 0.0))
    return out


# ---------------------------------------------------------------------------
# Leaf mesh
# ---------------------------------------------------------------------------

def _bend_table(L, bend, steps=48):
    """中肋を弓なりに曲げるための (y, z, angle) テーブル. 葉柄〜基部でよく曲がる."""
    tab = [(0.0, 0.0, 0.0)]
    y = z = 0.0
    ds = L * 1.15 / steps
    for i in range(1, steps + 1):
        u = (i - 0.5) * ds / L
        a = bend * min(u, 1.15) ** 0.75
        y += ds * math.cos(a)
        z -= ds * math.sin(a)
        tab.append((y, z, bend * min(i * ds / L, 1.15) ** 0.75))
    return tab, ds


def _bend(tab, ds, y, z):
    f = max(0.0, y) / ds
    i = min(int(f), len(tab) - 2)
    k = min(1.0, f - i)
    by = tab[i][0] + (tab[i + 1][0] - tab[i][0]) * k
    bz = tab[i][1] + (tab[i + 1][1] - tab[i][1]) * k
    a = tab[i][2] + (tab[i + 1][2] - tab[i][2]) * k
    # 中肋上の点 + 法線方向 (sin a, cos a) に z
    return by + z * math.sin(a), bz + z * math.cos(a)


def leaf_geometry(length, width_ratio, lobes, depth, slant, teeth, petiole,
                  fold, bend, curl, wrinkle=0.5, stipules=1.0, detail=1.0, rng=None,
                  twist=0.0, sweep=0.0, lobe_curve=0.0):
    """ヨモギの葉を局所座標で生成する.

    局所座標: +Y = 葉の先端方向, +X = 横, +Z = 葉の表 (向軸面).
    Returns (verts, faces, uvs).
    """
    rng = rng or random.Random(0)
    L = length
    W = length * width_ratio * 0.5
    cols = max(2, int(round(3 * detail)))
    wph = (rng.uniform(0, TAU), rng.uniform(0, TAU))
    wfreq = 9.0 / max(L, 1e-6)

    verts, uvs, faces = [], [], []
    tab, ds = _bend_table(L, bend)

    def make_vert(x, y, z):
        uvs.append((0.5 + x / (2.0 * max(W, 1e-6)), y / L))
        ax = abs(x)
        nx = ax / max(W, 1e-6)
        z += fold * ax + curl * W * nx * nx
        if wrinkle > 0.0:
            z += wrinkle * L * 0.012 * nx * (math.sin(x * wfreq * 1.7 + wph[0])
                                             * math.sin(y * wfreq + wph[1]))
        t = max(0.0, y) / L
        if sweep:                                # 中肋が左右どちらかへ流れる
            x += sweep * L * t * t
        if twist:                                # 先へ行くほどねじれる
            a = twist * t
            x, z = x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)
        by, bz = _bend(tab, ds, y, z)
        verts.append((x, by, bz))
        return len(verts) - 1

    for side in (1.0, -1.0):
        srng = random.Random(rng.random())
        outline = _half_outline(L, W, lobes, depth, slant, teeth, petiole,
                                stipules, srng, detail, lobe_curve)
        anchor_cache = {}
        rays = []
        for (x, y, ax, ay, az, tilt) in outline:
            x *= side
            ax *= side
            key = (round(ax, 9), round(ay, 9))
            if key not in anchor_cache:
                anchor_cache[key] = make_vert(ax, ay, az)
            a_idx = anchor_cache[key]
            if abs(x - ax) < 1e-9 and abs(y - ay) < 1e-9:
                rays.append([a_idx] * (cols + 1))
                continue
            ray = [a_idx]
            for j in range(1, cols + 1):
                f = j / cols
                ray.append(make_vert(ax + (x - ax) * f, ay + (y - ay) * f,
                                     az + (tilt - az) * f))
            rays.append(ray)

        for i in range(len(rays) - 1):
            r0, r1 = rays[i], rays[i + 1]
            for j in range(cols):
                quad = [r0[j], r0[j + 1], r1[j + 1], r1[j]]
                if side < 0:
                    quad.reverse()
                f = []
                for v in quad:
                    if v not in f:
                        f.append(v)
                if len(f) >= 3:
                    faces.append(tuple(f))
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


def add_leaf(builder, origin, direction, roll, params, h, var, dry, age=0.0,
             ground=None):
    verts, faces, uvs = leaf_geometry(**params)
    rot = leaf_frame(direction, roll)
    world = []
    for v in verts:
        w = origin + rot @ Vector(v)
        if ground is not None and w[2] < ground:     # 地面にのった葉先は地面に沿わせる
            w = Vector((w[0], w[1], ground + (w[2] - ground) * 0.05))
        world.append(w)
    builder.add(world, faces, MAT_LEAF, uvs, h, var, dry, age)


def direction_from(az, elev):
    return Vector((math.cos(az) * math.cos(elev),
                   math.sin(az) * math.cos(elev),
                   math.sin(elev)))


# ---------------------------------------------------------------------------
# Stems / tubes / flower heads
# ---------------------------------------------------------------------------

def add_tube(builder, pts, radii, hs, sides, mat, cap=True, ridges=0, ridge_amp=0.0):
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
            r = radii[i]
            if ridges:
                r *= 1.0 + ridge_amp * math.cos(a * ridges)
            verts.append(p + (nrm * math.cos(a) + bn * math.sin(a)) * r)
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
    f = max(0.0, min(1.0, s)) * (len(pts) - 1)
    i = min(int(f), len(pts) - 2)
    k = f - i
    p = pts[i].lerp(pts[i + 1], k)
    t = (pts[i + 1] - pts[i]).normalized()
    return p, t


def grow_path(start, direction, length, nseg, rng, rise=0.0, droop=0.0, wander=0.2,
              heading=None):
    """少しずつ向きを変えながら伸びる軸 (タートル). 直線にならない茎・枝を作る.

    rise:   上へ起き上がる曲がり (rad, 全長で合計, 基部ほど強い). 負なら外へ倒れる
    droop:  先端がうなだれる曲がり (rad, 全長で合計, 先端ほど強い)
    wander: 前後左右のゆらぎ (rad, 曲率の振幅)
    """
    d = direction.normalized()
    if heading is None or heading.length < 1e-6:
        heading = Vector((d.x, d.y, 0.0))
        if heading.length < 1e-6:
            heading = Vector((1.0, 0.0, 0.0))
    heading = heading.normalized()
    step = length / nseg
    ph = [rng.uniform(0, TAU) for _ in range(4)]
    fr = [rng.uniform(1.5, 3.5), rng.uniform(1.5, 3.5),
          rng.uniform(5.0, 8.0), rng.uniform(5.0, 8.0)]
    pos = start.copy()
    pts = [pos.copy()]
    for i in range(nseg):
        u = (i + 0.5) / nseg
        ax = d.cross(WORLD_Z)
        if ax.length < 1e-3:
            ax = heading.cross(WORLD_Z)
        ax.normalize()
        up = (rise * 2.0 * (1.0 - u) - droop * 3.0 * u * u) / nseg
        to_z = math.acos(max(-1.0, min(1.0, d.z)))
        up = min(up, to_z * 0.8)                    # 真上を越えて反り返らない
        # ゆらぎ: ゆっくりした大きな曲がり + 節ごとの細かな折れ
        w_pitch = wander * (math.sin(u * fr[0] * math.pi + ph[0])
                            + 0.35 * math.sin(u * fr[2] * math.pi + ph[2])) * 3.0 / nseg
        w_yaw = wander * (math.sin(u * fr[1] * math.pi + ph[1])
                          + 0.35 * math.sin(u * fr[3] * math.pi + ph[3])) * 3.0 / nseg
        d = Matrix.Rotation(up + w_pitch, 3, ax) @ d
        side = ax.cross(d)
        if side.length > 1e-6:
            d = Matrix.Rotation(w_yaw, 3, side.normalized()) @ d
        d.normalize()
        hz = Vector((d.x, d.y, 0.0))
        if hz.length > 1e-3:
            heading = hz.normalized()
        pos = pos + d * step
        pts.append(pos.copy())
    return pts


# ---------------------------------------------------------------------------
# Plant assembly
# ---------------------------------------------------------------------------

def build_yomogi(p):
    rng = random.Random(p.seed)
    b = MeshBuilder(colors={MAT_LEAF: tuple(p.leaf_color), MAT_STEM: tuple(p.stem_color),
                            MAT_FLOWER: tuple(p.flower_color)},
                    underside=tuple(p.underside_color))
    size_mul = 0.92
    flowering = p.flower_density > 0.0
    curvy = p.curviness
    detail = p.detail

    def leaf_params(length, lobes, depth, width_ratio, bend, local_rng, petiole=None,
                    stipules=1.0, det=None):
        if petiole is None:
            petiole = 0.14 + 0.05 * (lobes >= 2)
        return dict(
            length=length,
            width_ratio=width_ratio,
            lobes=lobes,
            depth=depth,
            slant=p.lobe_slant,
            teeth=p.teeth,
            petiole=petiole,
            fold=p.fold * local_rng.uniform(0.6, 1.3),
            twist=local_rng.uniform(-0.4, 0.4) * curvy,
            sweep=local_rng.uniform(-0.14, 0.14) * curvy,
            lobe_curve=0.22 * curvy * local_rng.uniform(0.6, 1.3),
            bend=bend,
            curl=p.curl * local_rng.uniform(0.5, 1.4),
            wrinkle=p.wrinkle,
            stipules=stipules,
            detail=detail if det is None else det,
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
        height = p.height * max(0.2, 1.0 + srng.uniform(-1, 1) * p.height_var)
        lean_a = srng.uniform(0, TAU)
        if base.length > 1e-6:  # 外側の茎は外へ傾く
            lean_a = math.atan2(base.y, base.x) + srng.uniform(-0.6, 0.6)
        lean_dir = Vector((math.cos(lean_a), math.sin(lean_a), 0.0))
        lean = p.lean * srng.uniform(0.4, 1.2)

        # 基部はやや斜めに立ち上がり、ゆらぎながら伸び、花穂の重みで先端がうなだれる
        segs = max(12, int(36 * detail))
        init_dir = (WORLD_Z + lean_dir * (lean * 0.9 + 0.05)).normalized()
        pts = grow_path(base, init_dir, height * 1.05, segs, srng,
                        rise=lean * 0.5,
                        droop=p.nod * srng.uniform(0.6, 1.25),
                        wander=0.32 * curvy, heading=lean_dir)
        r0 = p.stem_radius * (0.55 + 0.45 * height / max(p.height, 1e-6))
        radii = [r0 * (1.0 - 0.72 * (i / segs) ** 0.9) for i in range(segs + 1)]
        hs = [i / segs for i in range(segs + 1)]
        add_tube(b, pts, radii, hs, p.stem_sides, MAT_STEM,
                 ridges=p.stem_sides // 2 if p.stem_sides >= 8 else 0, ridge_amp=0.07)

        # ---- 茎の葉 (螺旋葉序) ----
        n_leaves = max(4, int(round(p.leaves_per_stem * srng.uniform(0.85, 1.15))))
        az0 = srng.uniform(0, TAU)
        upper_leaves = []
        for k in range(n_leaves):
            s = 0.05 + 0.93 * (k / max(n_leaves - 1, 1)) ** 0.8
            pos, tan = sample_path(pts, s)
            az = az0 + k * GOLDEN_ANGLE + srng.uniform(-0.18, 0.18)
            outward = Vector((math.cos(az), math.sin(az), 0.0))
            r_here = r0 * (1.0 - 0.72 * s ** 0.9)
            origin = pos + outward * r_here * 0.7

            # 若さ: 茎の先端ほど若い
            age = _smooth((s - 0.72) / 0.28)
            # 葉柄は斜めに立ち上がり、葉身は弓なりに外へ反る
            elev = math.radians(48 + 28 * s) + srng.uniform(-0.12, 0.12)
            bend = elev * srng.uniform(0.8, 1.05) + p.droop * (1.0 - 0.8 * s) * 1.2
            bend *= 1.0 - 0.45 * age
            d = direction_from(az, elev)

            # 葉の大きさ: 茎の中下部 (s≈0.25) が最大、上へ行くほど小さい
            if s < 0.25:
                fsize = 0.82 + 0.18 * s / 0.25
            else:
                fsize = 1.0 - 0.6 * ((s - 0.25) / 0.75) ** 1.6
            size = p.leaf_length * size_mul * fsize * srng.uniform(0.85, 1.1)
            lobes_k = int(round(p.lobes * (1.12 - s) + srng.uniform(-0.35, 0.35)))
            lobes_k = max(0, min(p.lobes, lobes_k))
            depth_k = p.lobe_depth * (1.0 - 0.45 * s)
            width_k = p.leaf_width * (1.0 - 0.45 * s ** 1.4)
            if lobes_k == 0:
                width_k *= 0.45
            dry = WITHER * max(0.0, 1.0 - s / 0.3) * srng.uniform(0.5, 1.0)

            lrng = random.Random(srng.random())
            add_leaf(b, origin, d, srng.uniform(-0.25, 0.25),
                     leaf_params(size, lobes_k, depth_k, width_k, bend, lrng,
                                 stipules=1.0 if s < 0.7 else 0.0),
                     h=s, var=srng.random(), dry=dry, age=age, ground=0.002)

            in_panicle = flowering and s > p.flower_start
            # ---- 葉の付いた側枝 (上半分) ----
            if 0.35 < s < 0.92 and not in_panicle and srng.random() < p.branching:
                blen = height * (0.08 + 0.28 * (1.0 - s)) * srng.uniform(0.6, 1.2)
                add_leafy_branch(b, origin, az, blen, size, s, p, srng, leaf_params)
            # ---- 腋芽 (葉腋の小さな葉の束) ----
            elif 0.25 < s < 0.9 and srng.random() < p.axillary:
                n_ax = srng.randint(2, 4)
                for m in range(n_ax):
                    a2 = az + srng.uniform(-0.5, 0.5)
                    e2 = math.radians(srng.uniform(55, 80))
                    sz = size * srng.uniform(0.22, 0.38)
                    l2 = srng.choice((0, 1, 1, 2))
                    arng = random.Random(srng.random())
                    add_leaf(b, origin + outward * r_here * 0.5, direction_from(a2, e2),
                             srng.uniform(-0.4, 0.4),
                             leaf_params(sz, l2, p.lobe_depth * 0.8,
                                         p.leaf_width * (0.8 if l2 else 0.4),
                                         e2 * srng.uniform(0.3, 0.7), arng,
                                         stipules=0.0, det=min(detail, 0.7)),
                             h=s, var=srng.random(), dry=0.0, age=0.75)

            if s > p.flower_start:
                upper_leaves.append((s, az, origin))

        # ---- 茎頂の若い芽 ----
        tip_p, tip_t = sample_path(pts, 1.0)
        for m in range(3):
            a2 = az0 + m * 2.1
            e2 = math.radians(72 + 8 * m)
            sz = p.leaf_length * size_mul * 0.18 * (1.0 - 0.2 * m)
            arng = random.Random(srng.random())
            add_leaf(b, tip_p, direction_from(a2, e2), 0.0,
                     leaf_params(sz, 1 if m == 0 else 0, p.lobe_depth * 0.7,
                                 p.leaf_width * 0.6, 0.15, arng, stipules=0.0,
                                 det=min(detail, 0.7)),
                     h=1.0, var=srng.random(), dry=0.0, age=1.0)

        # ---- 花序 (秋) ----
        if flowering:
            fs = p.flower_start
            for (s, az, origin) in upper_leaves:
                rel = (s - fs) / max(1.0 - fs, 1e-6)
                blen = height * (0.16 * (1.0 - rel) + 0.035) * srng.uniform(0.8, 1.15)
                elev = math.radians(42 + 20 * rel + srng.uniform(-6, 6))
                add_panicle_branch(b, origin, direction_from(az, elev), blen, p, srng)
            add_heads_on_axis(b, pts, 0.86, 1.0, p, srng)

    # ---- ロゼット葉 (根生葉) ----
    n_ros = p.rosette_leaves
    if n_ros > 0:
        for ci, base in enumerate(bases):
            crng = random.Random(p.seed * 31 + ci * 977)
            count = n_ros if ci == 0 else max(0, int(n_ros * crng.uniform(0.3, 0.8)))
            az0 = crng.uniform(0, TAU)
            for k in range(count):
                az = az0 + k * GOLDEN_ANGLE + crng.uniform(-0.2, 0.2)
                elev = math.radians(crng.uniform(25, 45))
                bend = elev * crng.uniform(1.2, 1.8)
                size = p.leaf_length * size_mul * crng.uniform(0.95, 1.3)
                dry = WITHER * crng.uniform(0.7, 1.0)
                lrng = random.Random(crng.random())
                params = leaf_params(size, p.lobes, p.lobe_depth, p.leaf_width,
                                     bend, lrng, petiole=0.28)
                add_leaf(b, base + Vector((0, 0, 0.003)), direction_from(az, elev),
                         crng.uniform(-0.25, 0.25), params, h=0.0, var=crng.random(),
                         dry=dry, age=0.0, ground=0.002)
    return b


def add_leafy_branch(b, origin, az, blen, size, s_parent, p, rng, leaf_params):
    """葉腋から斜上する側枝. 小さめの葉を互生し、先端は若い葉."""
    elev = math.radians(rng.uniform(38, 58))
    d = direction_from(az, elev)
    nseg = 10
    pts = grow_path(origin, d, blen, nseg, rng, rise=0.55, droop=0.3,
                    wander=0.3 * p.curviness)
    r0 = p.stem_radius * 0.38
    add_tube(b, pts, [r0 * (1.0 - 0.7 * i / nseg) for i in range(nseg + 1)],
             [min(1.0, s_parent + 0.3 * i / nseg) for i in range(nseg + 1)], 5, MAT_STEM)
    n = max(4, int(blen / 0.014))
    az0 = rng.uniform(0, TAU)
    for k in range(n):
        u = 0.12 + 0.86 * k / max(n - 1, 1)
        pos, tan = sample_path(pts, u)
        a2 = az0 + k * GOLDEN_ANGLE
        # 枝の向きに寄せて外側へ
        dirv = (direction_from(a2, math.radians(40)) * 0.6 + tan * 0.6).normalized()
        e = math.asin(max(-1.0, min(1.0, dirv.z)))
        sz = size * 0.7 * (1.0 - 0.55 * u) * rng.uniform(0.8, 1.1)
        lob = max(0, min(p.lobes, int(round(p.lobes * (0.75 - 0.7 * u) + rng.uniform(-0.4, 0.4)))))
        age = _smooth((u - 0.55) / 0.45)
        lrng = random.Random(rng.random())
        add_leaf(b, pos, dirv, rng.uniform(-0.3, 0.3),
                 leaf_params(sz, lob, p.lobe_depth * 0.85,
                             p.leaf_width * (0.85 if lob else 0.42),
                             e * rng.uniform(0.85, 1.1) + 0.1, lrng, stipules=0.0,
                             det=min(p.detail, 0.8)),
                 h=s_parent, var=rng.random(), dry=0.0, age=age)


def _bract(b, pos, d, length, p, rng, width=0.2):
    lrng = random.Random(rng.random())
    params = dict(length=length, width_ratio=width, lobes=0, depth=0.0, slant=0.0,
                  teeth=0.0, petiole=0.05, fold=0.15, bend=0.5, curl=0.0, wrinkle=0.0,
                  stipules=0.0, detail=min(p.detail, 0.5), rng=lrng)
    add_leaf(b, pos, d, rng.uniform(-0.3, 0.3), params, h=1.0, var=rng.random(),
             dry=0.0, age=0.5)


def add_panicle_branch(b, origin, d, blen, p, rng, depth=0):
    """葉腋から出る花序の枝. 頭花を密につけ、線形の苞葉をはさむ."""
    nseg = 10 if depth == 0 else 6
    side = d.cross(WORLD_Z)
    if side.length < 1e-4:
        side = Vector((1, 0, 0))
    side.normalize()
    # 基部で起き上がり、頭花の重みで先が垂れる弓なりの穂
    pts = grow_path(origin, d, blen, nseg, rng,
                    rise=0.55 if depth == 0 else 0.25,
                    droop=p.nod * (1.1 if depth == 0 else 0.8) * rng.uniform(0.7, 1.3),
                    wander=0.35 * p.curviness)
    r0 = p.stem_radius * (0.28 if depth == 0 else 0.16)
    add_tube(b, pts, [r0 * (1.0 - 0.6 * i / nseg) for i in range(nseg + 1)],
             [1.0] * (nseg + 1), 4, MAT_STEM)

    # 線形の苞葉 (花序の中の小さな葉)
    nb = max(1, int(blen / 0.018))
    for k in range(nb):
        u = 0.1 + 0.8 * (k + rng.uniform(0, 0.5)) / nb
        pos, tan = sample_path(pts, u)
        sd = (Matrix.Rotation(k * 2.4, 3, tan) @ side).normalized()
        bd = (tan * 0.6 + sd * 0.6 + WORLD_Z * 0.15).normalized()
        _bract(b, pos, bd, p.leaf_length * (0.22 - 0.1 * u) * rng.uniform(0.7, 1.2), p, rng)

    # 二次の短い穂
    if depth == 0 and blen > 0.05:
        for k in range(int(blen / 0.035)):
            u = 0.2 + 0.6 * rng.random()
            pos, tan = sample_path(pts, u)
            sd = (Matrix.Rotation(rng.uniform(0, TAU), 3, tan) @ side).normalized()
            d2 = (tan * 0.75 + sd * 0.55).normalized()
            add_panicle_branch(b, pos, d2, blen * rng.uniform(0.2, 0.35), p, rng, depth + 1)

    add_heads_on_axis(b, pts, 0.15, 1.0, p, rng, side_hint=side)


def add_heads_on_axis(b, pts, s0, s1, p, rng, side_hint=None):
    """軸に沿って頭花 (小さな楕円体) を互生させる."""
    total = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)) * (s1 - s0)
    spacing = 0.0042 / max(p.flower_density, 0.05)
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


def _link_or_set(nt, sock, val):
    if isinstance(val, bpy.types.NodeSocket):
        nt.links.new(val, sock)
    else:
        sock.default_value = val


def _mix_color(nt, a, b, fac, loc):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.location = loc
    _link_or_set(nt, _socket(m.inputs, "Factor_Float"), fac)
    _link_or_set(nt, _socket(m.inputs, "A_Color"), a)
    _link_or_set(nt, _socket(m.inputs, "B_Color"), b)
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


def make_material(p):
    """マテリアルは 1 つだけ.

    頂点カラー "Col" (葉・茎・頭花の色を焼き込み済み) → 裏面だけ白っぽい綿毛色 → Principled BSDF
    """
    mat, nt = _new_material("Yomogi")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    attr.location = (-550, 100)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-550, -150)
    col = _mix_color(nt, attr.outputs["Color"], tuple(p.underside_color) + (1.0,),
                     geo.outputs["Backfacing"], (-250, 0))
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(col, bsdf.inputs["Base Color"])
    _set_input(bsdf, ["Roughness"], 0.6)
    _set_input(bsdf, ["Sheen Weight", "Sheen"], 0.5)      # 綿毛のつや
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (350, 0)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = tuple(p.leaf_color) + (1.0,)
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = False
    return mat


# ---------------------------------------------------------------------------
# Operator / UI
# ---------------------------------------------------------------------------

class MESH_OT_yomogi_add(bpy.types.Operator):
    """ヨモギを生成して 3D カーソル位置に追加"""
    bl_idname = "mesh.yomogi_add"
    bl_label = "ヨモギを追加"
    bl_options = {'REGISTER', 'UNDO'}

    seed: IntProperty(name="シード", default=1, min=0)
    curviness: FloatProperty(name="曲がり・ゆらぎ", default=1.0, min=0.0, max=3.0)
    nod: FloatProperty(name="穂のうなだれ", default=0.7, min=0.0, max=2.5,
                       subtype='ANGLE')

    # 株
    stem_count: IntProperty(name="茎の本数", default=5, min=1, max=60)
    spread: FloatProperty(name="広がり半径", default=0.15, min=0.0, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height: FloatProperty(name="草丈", default=0.65, min=0.05, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height_var: FloatProperty(name="草丈のばらつき", default=0.25, min=0.0, max=0.9)
    lean: FloatProperty(name="傾き", default=0.22, min=0.0, max=1.0)
    stem_radius: FloatProperty(name="茎の太さ", default=0.004, min=0.0005, max=0.05,
                               unit='LENGTH', subtype='DISTANCE')
    stem_sides: IntProperty(name="茎の分割数", default=8, min=3, max=16)

    # 葉
    leaves_per_stem: IntProperty(name="茎あたりの葉数", default=34, min=3, max=120)
    rosette_leaves: IntProperty(name="根生葉の数", default=5, min=0, max=40)
    branching: FloatProperty(name="側枝の量", default=0.45, min=0.0, max=1.0,
                             subtype='FACTOR')
    axillary: FloatProperty(name="腋芽の量", default=0.6, min=0.0, max=1.0,
                            subtype='FACTOR')
    leaf_length: FloatProperty(name="葉の長さ", default=0.10, min=0.005, max=0.5,
                               unit='LENGTH', subtype='DISTANCE')
    leaf_width: FloatProperty(name="葉の幅 (比率)", default=0.8, min=0.1, max=1.5)
    lobes: IntProperty(name="裂片数 (片側)", default=3, min=0, max=6)
    lobe_depth: FloatProperty(name="切れ込みの深さ", default=0.8, min=0.0, max=0.97,
                              subtype='FACTOR')
    lobe_slant: FloatProperty(name="裂片の前傾", default=0.45, min=0.0, max=1.0,
                              subtype='FACTOR')
    teeth: FloatProperty(name="二次裂片・鋸歯", default=0.55, min=0.0, max=1.0,
                         subtype='FACTOR')
    fold: FloatProperty(name="中肋の折れ", default=0.18, min=-1.0, max=1.0)
    curl: FloatProperty(name="縁の反り", default=-0.1, min=-1.0, max=1.0)
    wrinkle: FloatProperty(name="皺・うねり", default=0.6, min=0.0, max=2.0)
    droop: FloatProperty(name="下葉の垂れ", default=0.35, min=0.0, max=1.5)

    # 花
    flower_start: FloatProperty(name="花序の開始位置", default=0.55, min=0.1, max=0.95,
                                subtype='FACTOR')
    flower_density: FloatProperty(name="頭花の密度", default=1.0, min=0.0, max=4.0)
    head_size: FloatProperty(name="頭花のサイズ", default=0.0035, min=0.0005, max=0.03,
                             unit='LENGTH', subtype='DISTANCE')

    # 品質・色
    detail: FloatProperty(name="ディテール", default=1.0, min=0.3, max=3.0)
    leaf_color: FloatVectorProperty(name="葉 (表)", subtype='COLOR', size=3,
                                    default=(0.045, 0.11, 0.028), min=0.0, max=1.0)
    underside_color: FloatVectorProperty(name="葉 (裏・綿毛)", subtype='COLOR', size=3,
                                         default=(0.50, 0.55, 0.47), min=0.0, max=1.0)
    stem_color: FloatVectorProperty(name="茎", subtype='COLOR', size=3,
                                    default=(0.17, 0.12, 0.08), min=0.0, max=1.0)
    flower_color: FloatVectorProperty(name="頭花", subtype='COLOR', size=3,
                                      default=(0.32, 0.22, 0.12), min=0.0, max=1.0)

    def draw(self, context):
        col = self.layout.column()
        col.use_property_split = True
        col.use_property_decorate = False

        box = col.box()
        box.label(text="基本", icon='OUTLINER_OB_MESH')
        box.prop(self, "seed")
        box.prop(self, "curviness")
        box.prop(self, "nod")
        box.prop(self, "detail")

        box = col.box()
        box.label(text="株・茎", icon='CURVE_PATH')
        for n in ("stem_count", "spread", "height", "height_var", "lean",
                  "stem_radius", "stem_sides"):
            box.prop(self, n)

        box = col.box()
        box.label(text="葉の付き方", icon='OUTLINER_DATA_LIGHTPROBE')
        for n in ("leaves_per_stem", "rosette_leaves", "branching", "axillary", "droop"):
            box.prop(self, n)

        box = col.box()
        box.label(text="葉の形", icon='MOD_SMOOTH')
        for n in ("leaf_length", "leaf_width", "lobes", "lobe_depth", "lobe_slant",
                  "teeth", "fold", "curl", "wrinkle"):
            box.prop(self, n)

        box = col.box()
        box.label(text="花穂", icon='OUTLINER_OB_POINTCLOUD')
        for n in ("flower_start", "flower_density", "head_size"):
            box.prop(self, n)

        box = col.box()
        box.label(text="色", icon='COLOR')
        for n in ("leaf_color", "underside_color", "stem_color", "flower_color"):
            box.prop(self, n)

    def execute(self, context):
        builder = build_yomogi(self)
        me = builder.to_mesh("Yomogi")
        me.materials.append(make_material(self))

        obj = bpy.data.objects.new("Yomogi", me)
        obj.location = context.scene.cursor.location.copy()
        context.collection.objects.link(obj)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        # ソリッド表示はマテリアル単色 (= 全部緑) になるので、頂点カラー表示に切り替える
        screen = getattr(context, "screen", None)
        if screen is not None:
            for area in screen.areas:
                if area.type == 'VIEW_3D':
                    for space in area.spaces:
                        if space.type == 'VIEW_3D':
                            try:
                                space.shading.color_type = 'VERTEX'
                            except (AttributeError, TypeError):
                                pass

        self.report({'INFO'}, "ヨモギ: %d 頂点 / %d 面" % (len(me.vertices), len(me.polygons)))
        return {'FINISHED'}


class VIEW3D_PT_yomogi(bpy.types.Panel):
    bl_label = "ヨモギ生成"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "ヨモギ"

    def draw(self, context):
        layout = self.layout
        op = layout.operator(MESH_OT_yomogi_add.bl_idname, text="ヨモギを追加 (秋・開花)",
                             icon='OUTLINER_OB_POINTCLOUD')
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

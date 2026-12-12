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
    "version": (1, 11, 0),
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
WORLD_Z = Vector((0.0, 0.0, 1.0))

MAT_LEAF, MAT_STEM, MAT_FLOWER = 0, 1, 2   # 部位 (頭花だけ別マテリアル)


# ---------------------------------------------------------------------------
# Geometry accumulator
# ---------------------------------------------------------------------------

class MeshBuilder:
    """頂点・面・UV を集めて 1 つのメッシュにする.

    マテリアルスロット: 0 = 葉 (茎も同じ), 1 = 頭花.
    """

    def __init__(self):
        self.verts = []
        self.faces = []
        self.face_slot = []
        self.uv = []

    def add(self, verts, faces, mat, uvs, h=0.0, var=0.0, dry=0.0, age=0.0):
        off = len(self.verts)
        self.verts.extend((v[0], v[1], v[2]) for v in verts)
        self.uv.extend(uvs)
        slot = 1 if mat == MAT_FLOWER else 0
        for f in faces:
            self.faces.append(tuple(i + off for i in f))
            self.face_slot.append(slot)

    def to_mesh(self, name):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)
        me.polygons.foreach_set("material_index", self.face_slot)
        me.polygons.foreach_set("use_smooth", [True] * len(self.faces))

        uv_layer = me.uv_layers.new(name="UVMap")
        loop_vi = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", loop_vi)
        flat = []
        uv = self.uv
        for vi in loop_vi:
            flat.extend(uv[vi])
        uv_layer.data.foreach_set("uv", flat)

        me.update()
        return me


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


def _make_wobble(rng, amp):
    """縁のゆるやかな不規則なうねり (sin 2〜3 本の和) の係数."""
    return [(amp * rng.uniform(0.5, 1.0), rng.uniform(1.2, 2.6), rng.uniform(0, TAU)),
            (amp * rng.uniform(0.2, 0.5), rng.uniform(3.5, 6.0), rng.uniform(0, TAU)),
            (amp * rng.uniform(0.1, 0.3), rng.uniform(7.0, 11.0), rng.uniform(0, TAU))]


def _wobble(s, wob):
    return sum(a * math.sin(TAU * f * s + ph) for a, f, ph in wob)


def _make_teeth(rng, count, s0, s1, size, wl):
    if count <= 0:
        return []
    out = []
    for i in range(count):
        t = (i + 0.5) / count
        st = s0 + (s1 - s0) * t + rng.uniform(-0.07, 0.07)
        out.append((st, size * (1.0 - 0.35 * t) * rng.uniform(0.55, 1.3),
                    wl * rng.uniform(0.75, 1.3)))
    return out


def _lobe_points(out, origin_x, origin_y, th, lk, w, base_hw, teeth_lo, teeth_hi,
                 ns, anchor, tilt, curve, wob_lo=(), wob_hi=(), asym=0.0):
    """1 枚の側裂片の輪郭 (下縁を外へ → 上縁を戻る).

    放射の起点は裂片の中心線上 (基部では中肋上) に置く. 同じ s の下縁・上縁の点は
    同じ起点を共有するので、裂片がどんな形でもメッシュが折り返さない.
    """
    # 中心線 (= 側脈) は弧を描き、先へ行くほど葉先の方へ曲がる.
    # 角度 a(s) = th - bend_k * s (+ ゆるいうねり). 積分して座標を求める.
    bend_k = max(0.0, curve)                    # 全長での曲がり (rad)
    inv = 1.0 / max(math.sin(th), 0.2)
    nsub = 64
    cl = [(0.0, 0.0, th)]
    x = y = 0.0
    for i in range(1, nsub + 1):
        sm = (i - 0.5) / nsub
        a = th - bend_k * sm ** 1.3
        x += math.sin(a) * lk / nsub
        y += math.cos(a) * lk / nsub
        cl.append((x, y, th - bend_k * (i / nsub) ** 1.3))

    def center(s):
        f = min(max(s, 0.0), 1.0) * nsub
        i = min(int(f), nsub - 1)
        t = f - i
        x0, y0, a0 = cl[i]
        x1, y1, a1 = cl[i + 1]
        return x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, a0 + (a1 - a0) * t

    def pt(s, side, teeth):
        # 上縁 (葉先側) はやや幅広く、下縁はまっすぐ気味 (左右非対称)
        core = _lobe_core(s, w) * (1.0 + asym if side > 0 else 1.0 - 0.6 * asym)
        core *= 1.0 + _wobble(s, wob_hi if side > 0 else wob_lo) * _smooth(s / 0.3)
        hw = base_hw + (core - base_hw) * _smooth(s / 0.25)
        hw += _teeth_add(s, w, teeth)
        lx, ly, a = center(s)
        nx, ny = -math.cos(a), math.sin(a)      # 中心線に垂直 (葉先側)
        k = _smooth(s / 0.25)                   # 基部は縦方向、外側は中心線に垂直にずらす
        ox = side * hw * nx * k
        oy = side * hw * (ny * k + inv * (1.0 - k))
        cx = origin_x + lx
        cy = origin_y + ly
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

    ヨモギ (キク科) の葉: 羽状に深裂し、長楕円形の側裂片が中肋近くまでの
    細い V 字の切れ込みで隔てられて並ぶ. 各裂片の縁 (特に葉先側) に尖った
    小裂片・粗い鋸歯があり、先端部は「側片 1 対 + 中央の裂片」で 3 裂する.

    隣り合う裂片は湾入の底 (中肋の翼の縁) の 1 点で接する.

    各要素 (x, y, ax, ay, az, tilt): (ax, ay, az) は放射の起点,
    tilt は輪郭点の上下のうねり (z オフセット).
    点は中肋の起点から見て反時計回りに並ぶ.
    """
    out = []
    ns = max(8, int(14 * detail))           # 裂片 1 枚あたりのサンプル数 (片縁)
    y0 = L * petiole
    blade = L - y0
    pw = L * 0.010                          # 葉柄の半幅
    rach = L * 0.010 + W * (1.0 - depth) * 0.7   # 湾入の底 = 中肋沿いに残る葉身の幅

    # ---- 葉柄 + 仮托葉 (小さく 2〜3 裂) ----
    out.append((pw, 0.0, 0.0, 0.0, 0.0, 0.0))
    if stipules > 0.0 and y0 > L * 0.06:
        ys = L * 0.03
        sl = L * 0.05 * stipules
        sw = L * 0.008
        _lobe_points(out, pw, ys, math.radians(55), sl, sw, sw * 0.6,
                     [], [(0.5, 0.7, 0.3)], max(6, ns // 2), ys, 0.0, 0.0)
    npet = max(2, int(4 * detail))
    for i in range(1, npet + 1):
        y = y0 * i / npet
        out.append((pw * (1.0 + 0.4 * i / npet), y, 0.0, y, 0.0, 0.0))

    def lateral(y_lo, y_hi, th, reach, w_ratio, n_hi, n_lo, amp, tilt_amp):
        """湾入 y_lo〜y_hi の間に側裂片を 1 枚. 両端の湾入で隣と接する."""
        h = 0.5 * (y_hi - y_lo)
        yk = y_lo + h
        lk = max(reach, W * 0.12) / math.sin(th)
        w = min(w_ratio * h, 0.4 * lk) * rng.uniform(0.82, 1.12)
        # 基部の縦の半幅: 普通は h (湾入の 1 点で隣と接する) だが、
        # 裂片が少なく間隔が広いときは細い柄状に絞り、間は丸い湾入になる
        base_hw = min(h * math.sin(th), 1.25 * w)
        t_hi = _make_teeth(rng, n_hi, 0.3, 0.8, amp, 0.2)
        t_lo = _make_teeth(rng, n_lo, 0.35, 0.78, amp * 0.8, 0.18)
        _lobe_points(out, rach, yk, th, lk, w, base_hw, t_lo, t_hi, ns, yk,
                     rng.uniform(-tilt_amp, tilt_amp) * lk,
                     (0.2 + lobe_curve * 1.3) * rng.uniform(0.6, 1.3),
                     _make_wobble(rng, 0.10), _make_wobble(rng, 0.12),
                     rng.uniform(0.0, 0.22))

    tf = {0: 1.0, 1: 0.58, 2: 0.48}.get(lobes, 0.42)
    y_lobe0 = y0 + 0.02 * blade
    y_term = y0 + (1.0 - tf) * blade if lobes > 0 else y0

    # ---- 側裂片 ----
    if lobes > 0:
        out.append((rach, y_lobe0, 0.0, y_lobe0, 0.0, 0.0))
        sp = (y_term - y_lobe0) / lobes
        shift = rng.uniform(-0.12, 0.12) * sp     # 左右でずれる (亜対生)
        sins = ([y_lobe0]
                + [y_lobe0 + k * sp + shift + rng.uniform(-0.14, 0.14) * sp
                   for k in range(1, lobes)]
                + [y_term])
        for k in range(lobes):
            rel = k / max(lobes - 1, 1)
            th = math.radians(78.0 - 32.0 * slant - 14.0 * rel + rng.uniform(-10, 10))
            th = max(math.radians(30), min(math.radians(88), th))
            # 葉全体は卵形: 中ほどの裂片が最も長く、最下の裂片は短い
            env = 0.42 + 0.58 * math.sin(math.pi * (k + 0.7) / (lobes + 0.9))
            env *= rng.uniform(0.8, 1.12)
            reach = W * env - rach
            big = reach / max(L, 1e-6)              # 大きな裂片ほど小裂片が多い
            n_hi = min(3, int(round(teeth * (1.0 + 4.0 * big))) + (1 if teeth > 0.2 else 0))
            n_lo = max(0, n_hi - 1)
            lateral(sins[k], sins[k + 1], th, reach, 0.9, n_hi, n_lo,
                    0.3 + 0.6 * teeth, 0.12)

    # ---- 先端部: 側片 1 対 + 中央の裂片 (3 裂) ----
    lt = L - y_term
    nt = max(12, int(22 * detail))
    if lobes > 0:
        y_tip = y_term + 0.26 * lt
        th = math.radians(40 + rng.uniform(-9, 9))
        n_hi = 1 if teeth > 0.35 else 0
        lateral(y_term, y_tip, th, W * 0.38 * rng.uniform(0.8, 1.15) - rach, 0.9, n_hi, 0, 0.3 + 0.5 * teeth, 0.08)
        tip_len = L - y_tip
        tip_w = max(min(W * 0.34, tip_len * 0.3), rach * 1.3) * rng.uniform(0.85, 1.15)
        t_tip = _make_teeth(rng, 1 if teeth > 0.5 else 0, 0.42, 0.55, 0.4 * teeth, 0.18)
        start_w = rach * 0.75                   # 中央裂片の基部は湾入の底よりやや細い
        y_start = y_tip
        grow = 0.0
        shape_p = 1.4
    else:
        tip_len = lt
        tip_w = W
        t_tip = _make_teeth(rng, int(round(1 + 2 * teeth)), 0.35, 0.8, 0.18 * teeth, 0.12)
        start_w = pw * 1.4
        y_start = y_term
        grow = 0.45
        shape_p = 1.6
    t_wob = _make_wobble(rng, 0.09)
    for i in range(nt + 1):
        s = i / nt
        if lobes > 0:   # 中央の裂片
            # 披針形: 基部は細く、下 4 割付近で最も広く、先は鋭頭
            core = tip_w * (1.0 - s) * s ** 0.6 / 0.347
        else:
            core = tip_w * (1.0 - s ** shape_p) * (0.65 + 0.35 * math.sin(math.pi * s))
        core *= 1.0 + _wobble(s, t_wob)
        if grow > 0.0:
            hw = start_w + (max(core, start_w * (1.0 - s)) - start_w) * _smooth(s / grow)
        else:
            hw = max(core, start_w * (1.0 - s))
        hw += _teeth_add(s, tip_w, t_tip)
        y = y_start + s * tip_len
        out.append((max(hw, 0.0) if i < nt else 0.0, y if i < nt else L, 0.0, y, 0.0, 0.0))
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

    UV: U = 葉脈 (中肋・側脈) からの距離 (0 = 葉脈, 1 = 葉の縁), V = 基部 0 → 先端 1.
    メッシュは葉脈上の点から縁へ向かう放射状なので、放射の割合がそのまま U になる.
    シェーダーはこれで葉脈を描く.
    """
    rng = rng or random.Random(0)
    L = length
    W = length * width_ratio * 0.5
    cols = max(2, int(round(3 * detail)))
    # しわ・縁の波打ち: 周期のそろわない sin の重ね合わせ
    wav = [(rng.uniform(0.6, 1.0), rng.uniform(-1, 1) * 14.0, rng.uniform(6.0, 12.0),
            rng.uniform(0, TAU)),
           (rng.uniform(0.3, 0.6), rng.uniform(-1, 1) * 26.0, rng.uniform(14.0, 22.0),
            rng.uniform(0, TAU)),
           (rng.uniform(0.15, 0.3), rng.uniform(-1, 1) * 45.0, rng.uniform(30.0, 45.0),
            rng.uniform(0, TAU))]
    edge_f = rng.uniform(14.0, 22.0)
    edge_ph = rng.uniform(0, TAU)
    warp = (rng.uniform(-0.05, 0.05), rng.uniform(1.0, 2.5), rng.uniform(0, TAU),
            rng.uniform(-0.07, 0.07))            # 中肋のゆるい弧

    verts, uvs, faces = [], [], []
    tab, ds = _bend_table(L, bend)

    def make_vert(x, y, z, vein_u):
        uvs.append((vein_u, max(0.0, y) / L))
        ax = abs(x)
        nx = ax / max(W, 1e-6)
        z += fold * ax + curl * W * nx * nx
        t = max(0.0, y) / L
        if wrinkle > 0.0:
            u, v = x / L, t
            wz = sum(a * math.sin(fx * u + fy * v + ph) for a, fx, fy, ph in wav)
            z += wrinkle * L * 0.009 * min(1.0, nx * 1.5) * wz
            z += wrinkle * L * 0.016 * nx ** 3 * math.sin(edge_f * v + edge_ph)  # 縁の波打ち
        # 葉身全体のゆるい左右の歪み
        x += warp[0] * L * math.sin(math.pi * warp[1] * t + warp[2]) * t
        x += warp[3] * L * t * t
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
                anchor_cache[key] = make_vert(ax, ay, az, 0.0)
            a_idx = anchor_cache[key]
            if abs(x - ax) < 1e-9 and abs(y - ay) < 1e-9:
                rays.append([a_idx] * (cols + 1))
                continue
            ray = [a_idx]
            for j in range(1, cols + 1):
                f = j / cols
                ray.append(make_vert(ax + (x - ax) * f, ay + (y - ay) * f,
                                     az + (tilt - az) * f, f))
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
            uvs.append((2.0 + k / sides, i / (n - 1)))   # U >= 2: 茎 (シェーダーで判別)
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
              heading=None, upright=0.0):
    """少しずつ向きを変えながら伸びる軸 (タートル). 直線にならない茎・枝を作る.

    rise:   上へ起き上がる曲がり (rad, 全長で合計, 基部ほど強い). 負なら外へ倒れる
    droop:  先端がうなだれる曲がり (rad, 全長で合計, 先端ほど強い)
    wander: 前後左右のゆらぎ (rad, 曲率の振幅)
    upright: 重力に逆らってまっすぐ立とうとする強さ (傾きを毎節この割合で戻す. 先端付近は除く)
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
        to_z = math.acos(max(-1.0, min(1.0, d.z)))
        up = (rise * 2.0 * (1.0 - u) - droop * 3.0 * u * u) / nseg
        up += upright * to_z * 4.0 / nseg * (1.0 - _smooth((u - 0.6) / 0.35))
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
    b = MeshBuilder()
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
        lean = p.lean * srng.uniform(0.4, 1.0) * (0.4 if si == 0 else 1.0)

        # 基部はやや斜めに立ち上がり、ゆらぎながら伸び、花穂の重みで先端がうなだれる
        segs = max(12, int(36 * detail))
        init_dir = (WORLD_Z + lean_dir * (lean * 0.9 + 0.05)).normalized()
        pts = grow_path(base, init_dir, height * 1.05, segs, srng,
                        rise=lean * 0.5,
                        droop=p.nod * srng.uniform(0.6, 1.25),
                        wander=0.2 * curvy, heading=lean_dir, upright=0.5)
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
            az = az0 + k * GOLDEN_ANGLE + srng.uniform(-0.38, 0.38)
            outward = Vector((math.cos(az), math.sin(az), 0.0))
            r_here = r0 * (1.0 - 0.72 * s ** 0.9)
            origin = pos + outward * r_here * 0.7

            # 若さ: 茎の先端ほど若い
            age = _smooth((s - 0.72) / 0.28)
            # 葉柄は斜めに立ち上がり、葉身は弓なりに外へ反る
            elev = math.radians(48 + 28 * s) + srng.uniform(-0.22, 0.22)
            bend = elev * srng.uniform(0.8, 1.05) + p.droop * (1.0 - 0.8 * s) * 1.2
            bend *= 1.0 - 0.45 * age
            d = direction_from(az, elev)

            # 葉の大きさ: 茎の中下部 (s≈0.25) が最大、上へ行くほど小さい
            if s < 0.25:
                fsize = 0.82 + 0.18 * s / 0.25
            else:
                fsize = 1.0 - 0.6 * ((s - 0.25) / 0.75) ** 1.6
            size = p.leaf_length * size_mul * fsize * srng.uniform(0.72, 1.15)
            lobes_k = int(round(p.lobes * (1.12 - s) + srng.uniform(-0.35, 0.35)))
            lobes_k = max(0, min(p.lobes, lobes_k))
            depth_k = p.lobe_depth * (1.0 - 0.45 * s)
            width_k = p.leaf_width * (1.0 - 0.45 * s ** 1.4)
            if lobes_k == 0:
                width_k *= 0.45
            dry = 0.0

            lrng = random.Random(srng.random())
            if s < 0.3 and srng.random() < 0.3:    # 下葉は垂れ下がりがち
                bend += srng.uniform(0.3, 0.8)
            add_leaf(b, origin, d, srng.uniform(-0.45, 0.45),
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
                dry = 0.0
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
        a2 = az0 + k * GOLDEN_ANGLE + rng.uniform(-0.4, 0.4)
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


def _new_material(name):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except AttributeError:
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    return mat, nt


def _mix(nt, a, b, fac, loc, label):
    """Mix ノード (カラー). a / b は色の値かソケット, fac は値かソケット."""
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.label = label
    m.location = loc
    ins = {sk.identifier: sk for sk in m.inputs}
    if isinstance(fac, bpy.types.NodeSocket):
        nt.links.new(fac, ins["Factor_Float"])
    else:
        ins["Factor_Float"].default_value = fac
    for key, val in (("A_Color", a), ("B_Color", b)):
        if isinstance(val, bpy.types.NodeSocket):
            nt.links.new(val, ins[key])
        else:
            ins[key].default_value = tuple(val) + (1.0,)
    return {sk.identifier: sk for sk in m.outputs}["Result_Color"]


def _node(nt, kind, loc, label=None):
    n = nt.nodes.new(kind)
    n.location = loc
    if label:
        n.label = label
    return n


def _link(nt, src, node, key):
    """src (ソケット or 値) を node の入力 key (名前 or 番号) へ."""
    sock = node.inputs[key]
    if isinstance(src, bpy.types.NodeSocket):
        nt.links.new(src, sock)
    else:
        sock.default_value = src
    return sock


def _math(nt, op, a, b=0.0, c=None, loc=(0, 0), label=None, clamp=False):
    """Math ノード. MULTIPLY_ADD は a * b + c."""
    m = _node(nt, "ShaderNodeMath", loc, label)
    m.operation = op
    m.use_clamp = clamp
    _link(nt, a, m, 0)
    _link(nt, b, m, 1)
    if c is not None:
        _link(nt, c, m, 2)
    return m.outputs[0]


def _ramp(nt, value, lo, hi, loc, label, out_lo=0.0, out_hi=1.0):
    """Map Range (smoothstep): value が lo→hi で out_lo→out_hi へなめらかに変わる."""
    m = _node(nt, "ShaderNodeMapRange", loc, label)
    try:
        m.interpolation_type = 'SMOOTHSTEP'
    except (AttributeError, TypeError):
        pass
    m.clamp = True
    _link(nt, value, m, "Value")
    _link(nt, lo, m, "From Min")
    _link(nt, hi, m, "From Max")
    _link(nt, out_lo, m, "To Min")
    _link(nt, out_hi, m, "To Max")
    return m.outputs["Result"]


def _noise(nt, scale, loc, label="色ムラ", vector=None, detail=2.0):
    n = _node(nt, "ShaderNodeTexNoise", loc, label)
    if vector is not None:
        nt.links.new(vector, n.inputs["Vector"])
    _set_input(n, ["Scale"], scale)
    _set_input(n, ["Detail"], detail)
    return n.outputs["Fac"]


def _hsv(nt, color, value, loc, label, sat=1.0):
    n = _node(nt, "ShaderNodeHueSaturation", loc, label)
    _link(nt, color, n, "Color")
    _link(nt, value, n, "Value")
    _link(nt, sat, n, "Saturation")
    return n.outputs["Color"]


def _bsdf(nt, color_socket, roughness, sheen, normal=None, loc=(600, 0)):
    bsdf = _node(nt, "ShaderNodeBsdfPrincipled", loc)
    nt.links.new(color_socket, bsdf.inputs["Base Color"])
    _set_input(bsdf, ["Roughness"], roughness)
    _set_input(bsdf, ["Sheen Weight", "Sheen"], sheen)
    if normal is not None:
        nt.links.new(normal, bsdf.inputs["Normal"])
    out = _node(nt, "ShaderNodeOutputMaterial", (loc[0] + 350, loc[1]))
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    return bsdf


def _finish(mat, color):
    mat.diffuse_color = tuple(color) + (1.0,)     # ソリッド表示の色
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = False
    return mat


def make_leaf_material(p):
    """葉と茎 (1 マテリアル). カラーアトリビュートは使わず、UV・座標・ノイズだけで色を作る.

    実物のヨモギ:
    - 表は緑 (細かな毛でややくすむ). 葉脈 (中肋と各裂片へ伸びる側脈) は表でくぼみ、やや淡い黄緑
    - 裏は白い綿毛が密生して灰白色
    - 花の頃 (秋) は下の葉から黄ばみ、こげ茶色に枯れていく
    - 茎は縦に筋があり、下部は紫褐色、上部は緑. 灰白色の毛がある
    UV: 葉は U = 葉脈からの距離 (0 = 葉脈), V = 基部→先端. 茎は U >= 2.
    """
    mat, nt = _new_material("Yomogi_Leaf")
    tc = _node(nt, "ShaderNodeTexCoord", (-1900, 0))
    obj = tc.outputs["Object"]
    sep_uv = _node(nt, "ShaderNodeSeparateXYZ", (-1700, 250), "UV")
    nt.links.new(tc.outputs["UV"], sep_uv.inputs[0])
    sep_gen = _node(nt, "ShaderNodeSeparateXYZ", (-1700, -250), "高さ (Generated)")
    nt.links.new(tc.outputs["Generated"], sep_gen.inputs[0])
    u, hz = sep_uv.outputs["X"], sep_gen.outputs["Z"]

    # --- 表の色: 2 色の色ムラ + 葉ごとのわずかな明るさの違い ---
    fine = _noise(nt, p.leaf_noise_scale, (-1200, 900))
    top = _mix(nt, p.leaf_color, p.leaf_color2, fine, (-950, 900), "表の色 1 / 2")
    patch = _noise(nt, 14.0, (-1200, 650), "葉ごとのばらつき", obj, 1.0)
    bright = _ramp(nt, patch, 0.3, 0.7, (-950, 650), "明るさ", 0.85, 1.15)
    top = _hsv(nt, top, bright, (-700, 850), "明るさのばらつき")

    # --- 葉脈: U が 0 に近いところ. 中肋は基部ほど太く、側脈は裂片の先へ細くなる ---
    vein = _ramp(nt, u, 0.05, 0.0, (-950, 400), "葉脈")
    vfac = _math(nt, 'MULTIPLY', vein, 0.65, loc=(-750, 400))
    top = _mix(nt, top, p.vein_color, vfac, (-500, 800), "葉脈の色")

    # --- 裏: 白い綿毛 (葉脈も綿毛に覆われるので色は変えない) ---
    geo = _node(nt, "ShaderNodeNewGeometry", (-300, 400))
    col = _mix(nt, top, p.underside_color, geo.outputs["Backfacing"], (-100, 700), "表 / 裏")

    # --- 下葉の枯れ: 下の葉ほど 黄ばむ → こげ茶色に枯れる (場所でムラ) ---
    big = _noise(nt, 6.0, (-1200, -50), "枯れのムラ", obj, 2.0)
    w = _math(nt, 'MULTIPLY_ADD', hz, -1.0, 1.0, loc=(-950, -200))     # 下ほど 1
    w = _math(nt, 'ADD', w, big, loc=(-800, -200))
    thr = 1.75 - p.autumn_amount * 1.0
    yel = _ramp(nt, w, thr, thr + 0.12, (-600, -150), "黄ばみ")
    dead = _ramp(nt, w, thr + 0.1, thr + 0.25, (-600, -350), "枯れ")
    col = _mix(nt, col, p.autumn_color, _math(nt, 'MULTIPLY', yel, 0.85, loc=(-400, -150)),
               (100, 600), "黄ばみ")
    col = _mix(nt, col, p.dry_color, dead, (300, 500), "枯れ葉")

    # --- 茎: 下部は紫褐色、上部は緑. 灰白色の毛で少し白っぽい ---
    stem_n = _noise(nt, 40.0, (-500, -850), "茎の色ムラ", obj, 2.0)
    sfac = _math(nt, 'MULTIPLY_ADD', hz, -1.6, 1.3, loc=(-300, -850))
    sfac = _math(nt, 'ADD', sfac, _math(nt, 'MULTIPLY', stem_n, 0.4, loc=(-300, -1000)),
                 loc=(-150, -850), clamp=True)
    stem = _mix(nt, p.leaf_color2, p.stem_color, sfac, (0, -800), "茎の色 (上 / 下)")
    stem = _mix(nt, stem, p.underside_color, 0.08, (200, -800), "茎の毛")
    is_stem = _math(nt, 'GREATER_THAN', u, 1.5, loc=(-100, -600), label="茎か?")
    col = _mix(nt, col, stem, is_stem, (500, 300), "葉 / 茎")

    # --- 凹凸: 葉脈は表でくぼむ + 細かなしわ ---
    bump_n = _noise(nt, 600.0, (0, -400), "しわ", obj, 4.0)
    hgt = _math(nt, 'MULTIPLY_ADD', vein, -1.0, _math(nt, 'MULTIPLY', bump_n, 0.4,
                                                       loc=(0, -550)), loc=(150, -400))
    bump = _node(nt, "ShaderNodeBump", (350, -300), "凹凸")
    _set_input(bump, ["Strength"], 0.4)
    _set_input(bump, ["Distance"], 0.0004)
    nt.links.new(hgt, bump.inputs["Height"])

    _bsdf(nt, col, p.leaf_roughness, p.leaf_sheen, bump.outputs["Normal"], loc=(750, 0))
    return _finish(mat, p.leaf_color)


def make_flower_material(p):
    """頭花. 下向きの小さな壺形で、総苞は灰白色の綿毛、先から淡褐色の小花がのぞく.
    頭花ごとに色が少し違い、一部は咲き終わってこげ茶色."""
    mat, nt = _new_material("Yomogi_Flower")
    tc = _node(nt, "ShaderNodeTexCoord", (-1500, 0))
    obj = tc.outputs["Object"]
    sep_uv = _node(nt, "ShaderNodeSeparateXYZ", (-1300, -300), "UV")
    nt.links.new(tc.outputs["UV"], sep_uv.inputs[0])

    head = _noise(nt, 260.0, (-1100, 300), "頭花ごとの色", obj, 1.0)
    hfac = _ramp(nt, head, 0.35, 0.65, (-900, 300), "花の色 1 / 2 の割合")
    col = _mix(nt, p.flower_color, p.flower_color2, hfac, (-650, 300), "花の色 1 / 2")
    speck = _noise(nt, 3000.0, (-1100, 0), "小花のつぶつぶ", obj, 2.0)
    bright = _ramp(nt, speck, 0.3, 0.7, (-900, 0), "明るさ", 0.8, 1.15)
    col = _hsv(nt, col, bright, (-450, 250), "つぶつぶ")
    # 付け根側 (UV の V が小さい) は総苞: 灰白色の綿毛
    inv = _ramp(nt, sep_uv.outputs["Y"], 0.7, 0.4, (-900, -300), "総苞")
    inv = _math(nt, 'MULTIPLY', inv, 0.45, loc=(-700, -300))
    col = _mix(nt, col, p.underside_color, inv, (-250, 50), "総苞の色")
    # 咲き終わってこげ茶色になった頭花
    old = _noise(nt, 30.0, (-1100, -600), "咲き終わり", obj, 2.0)
    old = _ramp(nt, old, 0.6, 0.68, (-900, -600), "咲き終わりの割合")
    old = _math(nt, 'MULTIPLY', old, 0.7, loc=(-700, -600))
    col = _mix(nt, col, p.dry_color, old, (-50, 150), "咲き終わり")
    _bsdf(nt, col, 0.8, 0.4, loc=(200, 0))
    return _finish(mat, p.flower_color)


def make_materials(p):
    """スロット順: 葉 (茎も共通) / 頭花."""
    return make_leaf_material(p), make_flower_material(p)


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
    nod: FloatProperty(name="穂のうなだれ", default=0.35, min=0.0, max=2.5,
                       subtype='ANGLE')

    # 株
    stem_count: IntProperty(name="茎の本数", default=5, min=1, max=60)
    spread: FloatProperty(name="広がり半径", default=0.15, min=0.0, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height: FloatProperty(name="草丈", default=0.65, min=0.05, max=3.0,
                          unit='LENGTH', subtype='DISTANCE')
    height_var: FloatProperty(name="草丈のばらつき", default=0.25, min=0.0, max=0.9)
    lean: FloatProperty(name="傾き", default=0.15, min=0.0, max=1.0)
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
    leaf_color: FloatVectorProperty(name="葉 (表) 色 1", subtype='COLOR', size=3,
                                    default=(0.050, 0.100, 0.030), min=0.0, max=1.0)
    leaf_color2: FloatVectorProperty(name="葉 (表) 色 2", subtype='COLOR', size=3,
                                     default=(0.075, 0.125, 0.040), min=0.0, max=1.0,
                                     description="色 1 とノイズで混ぜて色ムラを作る. 茎の上部の色にも使う")
    leaf_noise_scale: FloatProperty(name="色ムラの細かさ", default=25.0, min=0.0, max=500.0)
    vein_color: FloatVectorProperty(name="葉脈 (表)", subtype='COLOR', size=3,
                                    default=(0.120, 0.170, 0.055), min=0.0, max=1.0,
                                    description="中肋と側脈. 表ではくぼんでやや淡い黄緑")
    underside_color: FloatVectorProperty(name="葉の裏 (白い綿毛)", subtype='COLOR', size=3,
                                         default=(0.42, 0.44, 0.39), min=0.0, max=1.0,
                                         description="頭花の総苞、茎の毛にも使う")
    autumn_amount: FloatProperty(name="下葉の枯れ具合", default=0.3, min=0.0, max=1.0,
                                 subtype='FACTOR',
                                 description="花の頃は下の葉から黄ばみ、こげ茶色に枯れる")
    autumn_color: FloatVectorProperty(name="黄ばんだ葉", subtype='COLOR', size=3,
                                      default=(0.13, 0.13, 0.04), min=0.0, max=1.0)
    dry_color: FloatVectorProperty(name="枯れ葉・咲き終わり", subtype='COLOR', size=3,
                                   default=(0.045, 0.032, 0.020), min=0.0, max=1.0)
    stem_color: FloatVectorProperty(name="茎 (下部・紫褐色)", subtype='COLOR', size=3,
                                    default=(0.075, 0.040, 0.045), min=0.0, max=1.0,
                                    description="茎は下ほどこの色、上は葉の色 2")
    leaf_roughness: FloatProperty(name="葉の粗さ", default=0.6, min=0.0, max=1.0,
                                  subtype='FACTOR')
    leaf_sheen: FloatProperty(name="綿毛のつや (Sheen)", default=0.5, min=0.0, max=1.0,
                              subtype='FACTOR')
    flower_color: FloatVectorProperty(name="花 色 1", subtype='COLOR', size=3,
                                      default=(0.20, 0.13, 0.065), min=0.0, max=1.0)
    flower_color2: FloatVectorProperty(name="花 色 2", subtype='COLOR', size=3,
                                       default=(0.26, 0.20, 0.09), min=0.0, max=1.0,
                                       description="色 1 とノイズで混ぜて色ムラを作る")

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
        for n in ("leaf_color", "leaf_color2", "leaf_noise_scale", "vein_color",
                  "underside_color", "autumn_amount", "autumn_color", "dry_color",
                  "stem_color", "leaf_roughness", "leaf_sheen",
                  "flower_color", "flower_color2"):
            box.prop(self, n)

    def execute(self, context):
        builder = build_yomogi(self)
        me = builder.to_mesh("Yomogi")
        for mat in make_materials(self):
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

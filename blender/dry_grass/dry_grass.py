# SPDX-License-Identifier: MIT
"""
乾燥地の草ジェネレーター (Dry Grass Generator) for Blender

乾燥地帯・半砂漠・ステップに生える草 (バンチグラス / スピニフェックス / ハネガヤ) を
1 株ずつ、軽いメッシュとして生成する Blender アドオン。
株は 3D カーソルの位置に、根元を原点にした 1 つのオブジェクトとして置かれるので、
そのままコピーして好きな場所に配置できる。

使い方:
  * ドラッグ&ドロップ: 拡張機能の zip を Blender のウィンドウにドロップ (Blender 4.2 以降)
  * スクリプトとして: テキストエディタで開いて「スクリプト実行」
  * ヘッドレス: blender -b -P dry_grass.py -- --seed 7 --save grass.blend
    (引数は `blender -b -P dry_grass.py -- --help` を参照)

3D ビューのサイドバー (N キー) に「乾燥草」タブが追加される。
"""

bl_info = {
    "name": "Dry Grass Generator (乾燥地の草)",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > 乾燥草",
    "description": "乾燥地帯の草 (バンチグラス・スピニフェックス・ハネガヤ) を 1 株ずつ軽いメッシュで生成する",
    "category": "Add Mesh",
}

import math
import random
import sys

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty
from mathutils import Quaternion, Vector

UP = Vector((0.0, 0.0, 1.0))
GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))

FORMS = (
    ("RANDOM", "ランダム", "3 つの草形から乱数で選ぶ"),
    ("TUSSOCK", "バンチグラス", "細い葉が根元から噴水のように弓なりに広がる株 (ウシノケグサ・グラマ類など)"),
    ("HUMMOCK", "スピニフェックス", "硬い針状の葉がドーム状に放射する、トゲトゲした塊"),
    ("FEATHER", "ハネガヤ", "糸のように細く長い葉と、羽毛状の長い芒 (のぎ) をもつ穂 (Stipa 類)"),
)
HEADS = (
    ("AUTO", "草形に合わせる", "バンチグラス=円錐花序、スピニフェックス=穂状、ハネガヤ=羽毛状の芒"),
    ("NONE", "なし", "穂を付けない"),
    ("PANICLE", "円錐花序", "細い枝が何段にも分かれ、先に小穂が付く軽い穂"),
    ("SPIKE", "穂状", "茎の先に小穂がびっしり付いた細長い穂"),
    ("PLUME", "羽毛状の芒", "小穂から長い羽毛状の芒が弧を描いて垂れる"),
)


# ---------------------------------------------------------------------------
# 設定値 (PropertyGroup とスクリプト用デフォルトで共有)
# ---------------------------------------------------------------------------

# name: (type, default, min, max, label, description)。enum は min の位置に選択肢を置く
SETTINGS = {
    "seed": ("int", 1, 0, 1_000_000, "シード", "乱数シード。同じ値なら同じ形になる"),
    "random_seed": ("bool", True, None, None, "毎回ちがう形", "生成するたびにシードを変える (使ったシードは上の欄に残る)"),
    # 形
    "form": ("enum", "RANDOM", FORMS, None, "草形", "どのタイプの草を作るか"),
    "height": ("float", 0.5, 0.05, 5.0, "高さ", "葉の茂みのおおよその高さ (m)。穂はこれより高く出る"),
    "base_radius": ("float", 0.05, 0.005, 1.0, "株元の半径", "葉が生え出る株元の半径 (m)"),
    "spread": ("float", 45.0, 0.0, 90.0, "広がり", "外側の葉が垂直から開く角度 (度)"),
    # 葉
    "blade_count": ("int", 220, 5, 3000, "葉の数", "立っている葉の数 (スピニフェックスは自動で 2 倍)"),
    "blade_width": ("float", 0.004, 0.0005, 0.05, "葉の幅", "葉の最大幅 (m)"),
    "length_variation": ("float", 0.4, 0.0, 1.0, "長さのばらつき", "葉ごとの長さのばらつき"),
    "arch": ("float", 1.0, 0.0, 3.0, "弓なり", "葉が先に行くほど外へ垂れる強さ (0 でまっすぐ)"),
    "sweep": ("float", 0.3, 0.0, 2.0, "よじれ", "葉が横方向へ流れる・ねじれる量"),
    "fold": ("float", 0.4, 0.0, 1.5, "葉の折れ (V字)", "葉が中央の脈で V 字に折れる深さ。乾燥地の草は葉を巻いて水分を守る"),
    "segments": ("int", 7, 3, 24, "葉の分割数", "1 枚の葉の長さ方向の分割数。小さいほど軽い"),
    # 乾き
    "green": ("float", 0.3, 0.0, 1.0, "緑の残り", "生きた葉の緑の濃さ (0 で休眠期の麦わら色、1 で雨季の緑)"),
    "tip_dry": ("float", 0.35, 0.0, 1.0, "葉先の枯れ", "葉先から枯れて色が抜けている長さの割合"),
    "dead_ratio": ("float", 0.3, 0.0, 1.0, "枯れ葉の割合", "立ったまま灰色に枯れた葉の割合"),
    "broken_ratio": ("float", 0.2, 0.0, 1.0, "折れた葉の割合", "途中で折れて先が無くなった葉の割合"),
    "thatch": ("float", 0.4, 0.0, 2.0, "敷き藁", "株元に倒れて積もった古い枯れ葉と刈り株の量"),
    "dieback": ("float", 0.0, 0.0, 0.9, "中心の枯れ込み", "古い株で中心が枯れてリング状になる割合 (株元の半径に対して)"),
    # 穂
    "head_type": ("enum", "AUTO", HEADS, None, "穂の形", "茎の先に付く穂の形"),
    "head_count": ("int", 12, 0, 200, "穂の数", "穂を付けた茎の数"),
    "head_height": ("float", 1.5, 0.3, 4.0, "穂の高さ", "葉の高さに対する穂の高さの比"),
    "head_size": ("float", 1.0, 0.2, 4.0, "穂の大きさ", "小穂・芒・穂の枝の大きさの倍率"),
    # 風
    "wind": ("float", 0.0, 0.0, 3.0, "風", "葉と穂が風下へなびく強さ"),
    "wind_dir": ("float", 0.0, -180.0, 180.0, "風向き", "風が吹いていく方向 (度、+X が 0)"),
}


def default_settings(**overrides):
    """スクリプト/CLI 用: デフォルト値の設定オブジェクトを作る。"""
    unknown = set(overrides) - set(SETTINGS)
    if unknown:
        raise TypeError(f"unknown setting(s): {', '.join(sorted(unknown))}")
    ns = type("DryGrassSettingsNS", (), {})()
    for name, spec in SETTINGS.items():
        setattr(ns, name, overrides.get(name, spec[1]))
    return ns


# ---------------------------------------------------------------------------
# 色 (リニア RGB)。頂点カラー属性 GrassColor に書き、マテリアルがそれを読む
# ---------------------------------------------------------------------------

COL_GREEN = Vector((0.085, 0.12, 0.045))   # 乾燥地らしい灰色がかったオリーブ緑
COL_SAGE = Vector((0.16, 0.17, 0.10))      # 灰緑
COL_STRAW = Vector((0.46, 0.36, 0.18))     # 麦わら
COL_TIP = Vector((0.60, 0.50, 0.32))       # 色の抜けた葉先
COL_DEAD = Vector((0.30, 0.28, 0.24))      # 古い枯れ葉の灰色
COL_DEAD_DARK = Vector((0.16, 0.14, 0.11))  # 地面近くで朽ちた枯れ葉
COL_AWN = Vector((0.68, 0.65, 0.56))       # 羽毛状の芒 (銀白色)
COL_AWN_COLUMN = Vector((0.24, 0.16, 0.08))  # 芒の根元のねじれた部分 (褐色)


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def jitter_color(rng, c, amount=0.12):
    """明るさと色味を少しずつばらつかせる。"""
    v = rng.uniform(1.0 - amount, 1.0 + amount)
    return Vector((c.x * v * rng.uniform(0.95, 1.05), c.y * v, c.z * v * rng.uniform(0.9, 1.1)))


# ---------------------------------------------------------------------------
# 幾何ユーティリティ
# ---------------------------------------------------------------------------

def any_perpendicular(v):
    other = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(other).normalized()


def rotate_z(v, a):
    c, s = math.cos(a), math.sin(a)
    return Vector((v.x * c - v.y * s, v.x * s + v.y * c, v.z))


def tangents_of(pts):
    n = len(pts)
    out = []
    for i in range(n):
        d = pts[min(n - 1, i + 1)] - pts[max(0, i - 1)]
        out.append(d.normalized() if d.length > 1e-9 else UP.copy())
    return out


def bend_curve(start, out, elev0, bend, length, n, wind_vec, flex, sweep, power=1.5, ground=0.0):
    """垂直から elev0 だけ外へ傾いて出て、先へ行くほど bend だけ余計に外へ倒れる曲線。

    out は外向きの水平単位ベクトル。sweep で先へ行くほど水平に回り込み、
    wind_vec は先ほど強く (柔らかさ flex に比例して) 効く。地面 (z=ground) より下には行かない。
    """
    pts = [start.copy()]
    p = start.copy()
    seg = length / n
    for k in range(n):
        t = (k + 0.5) / n
        a = min(elev0 + bend * t ** power, math.radians(175.0))
        o = rotate_z(out, sweep * t)
        d = UP * math.cos(a) + o * math.sin(a) + wind_vec * (flex * t * t)
        d.normalize()
        p = p + d * seg
        if p.z < ground:
            p.z = ground  # 地面に着いたら横たわる
        pts.append(p.copy())
    return pts


# ---------------------------------------------------------------------------
# メッシュ化
# ---------------------------------------------------------------------------

MAT_BLADE, MAT_SEED = 0, 1


class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.cols = []
        self.faces = []
        self.mats = []

    def add(self, verts, cols, faces, mat):
        o = len(self.verts)
        self.verts.extend(verts)
        self.cols.extend(cols)
        self.faces.extend(tuple(i + o for i in f) for f in faces)
        self.mats.extend([mat] * len(faces))


def add_ribbon(mb, pts, widths, side0, twist, fold, cols, mat):
    """中央の脈で V 字に折れた葉 (3 頂点 × 行)。先端の幅が 0 なら 1 点にすぼめる。"""
    n = len(pts)
    tans = tangents_of(pts)
    verts, vcols, faces = [], [], []
    pointed = widths[-1] <= 1e-7
    rows = n - 1 if pointed else n
    for i in range(rows):
        t = i / max(1, n - 1)
        tan = tans[i]
        side = side0 - tan * side0.dot(tan)
        side = side.normalized() if side.length > 1e-6 else any_perpendicular(tan)
        if twist:
            side = Quaternion(tan, twist * t) @ side
        nrm = tan.cross(side)
        hw = widths[i] * 0.5
        lift = nrm * (widths[i] * fold * 0.5)
        p = pts[i]
        for q in (p - side * hw + lift, p, p + side * hw + lift):
            q.z = max(q.z, 0.0)
            verts.append(q)
            vcols.append(cols[i])
    for i in range(rows - 1):
        a, b = i * 3, (i + 1) * 3
        faces.append((a, a + 1, b + 1, b))
        faces.append((a + 1, a + 2, b + 2, b + 1))
    if pointed:
        verts.append(pts[-1].copy())
        vcols.append(cols[-1])
        tip = len(verts) - 1
        a = (rows - 1) * 3
        faces.append((a, a + 1, tip))
        faces.append((a + 1, a + 2, tip))
    mb.add(verts, vcols, faces, mat)


def add_tube(mb, pts, radii, sides, cols, mat):
    """折れ線に沿った先細りの管 (巻いた針状の葉・茎)。先端の半径が 0 なら 1 点にすぼめる。"""
    n = len(pts)
    tans = tangents_of(pts)
    normal = any_perpendicular(tans[0])
    prev = tans[0]
    verts, vcols, faces = [], [], []
    pointed = radii[-1] <= 1e-7
    rings = n - 1 if pointed else n
    for i in range(rings):
        t = tans[i]
        normal = prev.rotation_difference(t) @ normal  # ねじれの少ないフレームを受け渡す
        normal = (normal - t * normal.dot(t)).normalized()
        binormal = t.cross(normal)
        prev = t
        for k in range(sides):
            a = math.tau * k / sides
            verts.append(pts[i] + (normal * math.cos(a) + binormal * math.sin(a)) * radii[i])
            vcols.append(cols[i])
    for i in range(rings - 1):
        for k in range(sides):
            k2 = (k + 1) % sides
            faces.append((i * sides + k, i * sides + k2, (i + 1) * sides + k2, (i + 1) * sides + k))
    if pointed:
        verts.append(pts[-1].copy())
        vcols.append(cols[-1])
        tip = len(verts) - 1
        last = (rings - 1) * sides
        for k in range(sides):
            faces.append((last + k, last + (k + 1) % sides, tip))
    mb.add(verts, vcols, faces, mat)


def add_spikelet(mb, base, axis, length, radius, col, col_tip):
    """小穂: 両端がとがった紡錘形 (三角断面、5 頂点)。"""
    a = any_perpendicular(axis)
    b = axis.cross(a)
    c = base + axis * (length * 0.4)
    verts = [base.copy()]
    for k in range(3):
        ang = math.tau * k / 3
        verts.append(c + (a * math.cos(ang) + b * math.sin(ang)) * radius)
    verts.append(base + axis * length)
    faces = []
    for k in range(3):
        k1, k2 = 1 + k, 1 + (k + 1) % 3
        faces.append((0, k2, k1))
        faces.append((k1, k2, 4))
    mb.add(verts, [col, col, col, col, col_tip], faces, MAT_SEED)


# ---------------------------------------------------------------------------
# 草形ごとの性格
# ---------------------------------------------------------------------------

FORM_TRAITS = {
    # count: 葉の数の倍率, width: 幅の倍率, arch: 弓なりの倍率, rolled: 針状に巻いた葉,
    # length: 高さに対する葉の長さ, flex: 風での曲がりやすさ, head: AUTO のときの穂
    "TUSSOCK": dict(count=1.0, width=1.0, arch=1.0, rolled=False, length=1.15, flex=1.0, head="PANICLE"),
    "HUMMOCK": dict(count=2.5, width=0.7, arch=0.18, rolled=True, length=1.0, flex=0.2, head="SPIKE"),
    "FEATHER": dict(count=0.8, width=0.45, arch=1.5, rolled=False, length=1.35, flex=1.6, head="PLUME"),
}


class Ctx:
    """1 株の生成中に共有する値。"""

    def __init__(self, s, rng, form):
        self.s = s
        self.rng = rng
        self.form = form
        self.tr = FORM_TRAITS[form]
        a = math.radians(s.wind_dir)
        self.wind = Vector((math.cos(a), math.sin(a), 0.0)) * s.wind


def blade_color(c, t, alive_col, dead, dry_from, base_dark):
    """葉の付け根からの位置 t (0..1) での色。"""
    if dead:
        col = alive_col
    else:
        col = lerp(alive_col, lerp(COL_TIP, COL_STRAW, 0.3), smoothstep(dry_from, min(1.0, dry_from + 0.25), t))
    return col * lerp(base_dark, 1.0, smoothstep(0.0, 0.3, t))  # 株元は込み合って暗い


def make_blade(c, mb, base, out, elev0, bend, length, width, dead, broken, lying=False):
    s, rng, tr = c.s, c.rng, c.tr
    n = s.segments
    sweep = s.sweep * rng.uniform(-1.0, 1.0)
    flex = tr["flex"] * (0.4 if dead else 1.0)
    if broken:
        keep = rng.uniform(0.3, 0.75)
        length *= keep
        n = max(2, round(n * keep))
    pts = bend_curve(base, out, elev0, bend, length, n, c.wind, flex, sweep, ground=0.0)
    # 色
    if dead:
        alive = jitter_color(rng, lerp(COL_DEAD, COL_DEAD_DARK, rng.uniform(0.0, 0.7 if lying else 0.3)))
    else:
        g = min(1.0, max(0.0, s.green * rng.uniform(0.6, 1.3)))
        alive = jitter_color(rng, lerp(lerp(COL_STRAW, COL_SAGE, min(1.0, g * 2.0)), COL_GREEN, max(0.0, g * 2.0 - 1.0)))
    dry_from = 1.0 - s.tip_dry * rng.uniform(0.6, 1.4)
    cols = [blade_color(c, i / n, alive, dead, dry_from, 0.35 if not lying else 0.7) for i in range(len(pts))]
    if tr["rolled"]:
        radii = [width * 0.5 * (1.0 - (i / n) ** 1.3) for i in range(len(pts))]
        if broken:
            radii[-1] = max(radii[-1], width * 0.2)
        add_tube(mb, pts, radii, 3, cols, MAT_BLADE)
    else:
        widths = []
        for i in range(len(pts)):
            t = i / n
            widths.append(width * min(1.0, 0.45 + 2.5 * t) * (1.0 - t) ** 0.8)  # 付け根の鞘は細く、先はとがる
        if broken:
            widths[-1] = max(widths[-1], width * 0.4)  # 折れた先は平らに途切れる
        side0 = UP.cross(out)
        if side0.length < 1e-6:
            side0 = any_perpendicular(out)
        twist = rng.uniform(-1.0, 1.0) * s.sweep * 2.0
        add_ribbon(mb, pts, widths, side0, twist, s.fold * (0.5 if dead else 1.0), cols, MAT_BLADE)


def crown_point(c, inner=None):
    """株元の円盤上の点と、そこから外向きの水平方向、中心からの距離比 (0..1)。"""
    s, rng = c.s, c.rng
    lo = s.dieback if inner is None else inner
    r = math.sqrt(rng.uniform(lo * lo, 1.0))
    az = rng.uniform(0.0, math.tau)
    out = Vector((math.cos(az), math.sin(az), 0.0))
    return out * (r * s.base_radius), out, r


def build_blades(c, mb):
    s, rng, tr = c.s, c.rng, c.tr
    count = max(1, round(s.blade_count * tr["count"]))
    spread = math.radians(s.spread)
    width = s.blade_width * tr["width"]
    for _ in range(count):
        base, out, r = crown_point(c)
        dead = rng.random() < s.dead_ratio
        broken = rng.random() < s.broken_ratio
        lv = rng.uniform(1.0 - s.length_variation, 1.0)
        if c.form == "HUMMOCK":
            # 半球の表面に向かって放射する。外側ほど寝る
            u = rng.random()
            elev0 = math.acos(max(0.0, 1.0 - u * (1.0 - math.cos(min(spread * 1.6, math.radians(80))))))
            bend = math.radians(30.0) * s.arch * tr["arch"] * rng.uniform(0.3, 1.2)
            dome = 1.0 / max(0.35, math.cos(elev0) * 0.75 + 0.25)  # 横向きの葉は長くして丸い輪郭に
            length = s.height * tr["length"] * lv * min(dome, 1.25)
            if s.dieback > 0:
                elev0 = max(elev0, spread * s.dieback)  # 中心の枯れた株は外へ開いたリングになる
        else:
            # 内側の葉ほど立ち、外側ほど開いて垂れる
            elev0 = spread * (0.1 + 0.9 * r ** 0.8) * rng.uniform(0.5, 1.05)
            bend = math.radians(45.0) * s.arch * tr["arch"] * rng.uniform(0.4, 1.3) * (0.5 + 0.8 * r)
            length = s.height * tr["length"] * lv * (1.1 - 0.25 * r)
            if dead:
                bend *= rng.uniform(1.0, 1.8)  # 枯れ葉は張りがなく垂れやすい
        out = rotate_z(out, rng.uniform(-0.35, 0.35))
        make_blade(c, mb, base, out, elev0, bend, length, width * rng.uniform(0.7, 1.2), dead, broken)


def build_thatch(c, mb):
    """株元に倒れた古い枯れ葉と、中心に残る刈り株状の枯れた葉の基部。"""
    s, rng, tr = c.s, c.rng, c.tr
    count = round(s.blade_count * tr["count"] * s.thatch * 0.5)
    width = s.blade_width * tr["width"]
    for _ in range(count):
        base, out, r = crown_point(c, inner=0.0)
        base = base * rng.uniform(1.0, 1.6)
        lying = rng.random() < 0.65
        if lying:
            elev0 = math.radians(rng.uniform(55.0, 85.0))
            bend = math.radians(rng.uniform(30.0, 80.0))
            length = s.height * rng.uniform(0.3, 0.9)
        else:
            elev0 = math.radians(rng.uniform(0.0, 25.0)) * (0.5 + r)
            bend = math.radians(rng.uniform(0.0, 15.0))
            length = s.height * rng.uniform(0.05, 0.25)
        out = rotate_z(out, rng.uniform(-0.6, 0.6))
        make_blade(c, mb, base, out, elev0, bend, length, width * rng.uniform(0.8, 1.3),
                   dead=True, broken=rng.random() < 0.7, lying=lying)


# ---------------------------------------------------------------------------
# 穂
# ---------------------------------------------------------------------------

def head_colors(c):
    s, rng = c.s, c.rng
    straw = jitter_color(rng, COL_STRAW, 0.15)
    base = lerp(straw, COL_SAGE, min(1.0, s.green * 1.2))
    return base, straw


def build_culm(c, mb, top_frac):
    """穂を付ける茎。点列と、穂の部分の始まりの番号を返す。"""
    s, rng = c.s, c.rng
    n = 12
    base, out, r = crown_point(c, inner=0.0)
    base *= 0.7
    elev0 = math.radians(rng.uniform(2.0, 10.0) + s.spread * 0.3 * r)
    bend = math.radians(rng.uniform(5.0, 25.0))
    length = s.height * s.head_height * rng.uniform(0.8, 1.15)
    pts = bend_curve(base, out, elev0, bend, length, n, c.wind, c.tr["flex"] * 0.5, rng.uniform(-0.2, 0.2))
    col_base, straw = head_colors(c)
    cols = [lerp(col_base, straw, smoothstep(0.0, 0.5, i / n)) * lerp(0.4, 1.0, smoothstep(0.0, 0.2, i / n))
            for i in range(n + 1)]
    r0 = 0.0011 * s.head_size * (s.height / 0.5) ** 0.3
    radii = [r0 * (1.0 - 0.55 * i / n) for i in range(n + 1)]
    radii[-1] = 0.0
    add_tube(mb, pts, radii, 3, cols, MAT_SEED)
    first = min(n - 1, round(n * (1.0 - top_frac)))
    return pts, first, straw


def build_panicle(c, mb):
    s, rng = c.s, c.rng
    pts, first, straw = build_culm(c, mb, 0.35)
    tans = tangents_of(pts)
    size = s.head_size * (s.height / 0.5) ** 0.3
    head_len = (pts[-1] - pts[first]).length
    phi = rng.uniform(0.0, math.tau)
    spk = jitter_color(rng, lerp(straw, COL_TIP, 0.4), 0.1)
    spk_tip = spk * 1.15
    for i in range(first, len(pts) - 1):
        u = (i - first) / max(1, len(pts) - 1 - first)
        tan = tans[i]
        a = any_perpendicular(tan)
        b = tan.cross(a)
        for _ in range(rng.randint(2, 3)):
            phi += GOLDEN_ANGLE + rng.uniform(-0.4, 0.4)
            side = a * math.cos(phi) + b * math.sin(phi)
            tilt = math.radians(rng.uniform(25.0, 55.0))
            d = (tan * math.cos(tilt) + side * math.sin(tilt)).normalized()
            blen = head_len * 0.45 * (1.0 - 0.7 * u) * rng.uniform(0.7, 1.2)
            mid = pts[i] + d * (blen * 0.5) - UP * (blen * 0.05)
            end = pts[i] + d * blen - UP * (blen * 0.15) + c.wind * (blen * 0.2)
            add_tube(mb, [pts[i], mid, end], [0.00035 * size, 0.0003 * size, 0.0], 3, [straw] * 3, MAT_SEED)
            for k in range(rng.randint(2, 4)):
                t = rng.uniform(0.35, 1.0)
                p = pts[i] + (end - pts[i]) * t
                ax = (d + side * rng.uniform(-0.4, 0.4) + UP * 0.2).normalized()
                add_spikelet(mb, p, ax, 0.006 * size * rng.uniform(0.8, 1.2), 0.0012 * size, spk, spk_tip)
    add_spikelet(mb, pts[-2], tans[-1], 0.007 * size, 0.0012 * size, spk, spk_tip)


def build_spike(c, mb):
    s, rng = c.s, c.rng
    pts, first, straw = build_culm(c, mb, 0.2)
    tans = tangents_of(pts)
    size = s.head_size * (s.height / 0.5) ** 0.3
    spk = jitter_color(rng, lerp(straw, COL_STRAW, 0.5), 0.1)
    spk_tip = lerp(spk, COL_TIP, 0.5)
    phi = rng.uniform(0.0, math.tau)
    count = 28
    for k in range(count):
        f = first + (len(pts) - 1 - first) * k / count
        i = min(len(pts) - 2, int(f))
        p = pts[i].lerp(pts[i + 1], f - i)
        tan = tans[i]
        a = any_perpendicular(tan)
        b = tan.cross(a)
        phi += GOLDEN_ANGLE
        side = a * math.cos(phi) + b * math.sin(phi)
        ax = (tan * math.cos(0.35) + side * math.sin(0.35)).normalized()
        add_spikelet(mb, p + side * 0.0008 * size, ax, 0.009 * size * rng.uniform(0.85, 1.15), 0.0016 * size,
                     spk, spk_tip)


def build_plume(c, mb):
    """ハネガヤの穂: 数個の小穂から、ねじれた褐色の根元と羽毛状の長い芒が弧を描いて垂れる。"""
    s, rng = c.s, c.rng
    pts, first, straw = build_culm(c, mb, 0.25)
    tans = tangents_of(pts)
    size = s.head_size * (s.height / 0.5) ** 0.3
    spk = jitter_color(rng, lerp(straw, COL_TIP, 0.3), 0.1)
    phi = rng.uniform(0.0, math.tau)
    for k in range(rng.randint(2, 5)):
        i = rng.randint(first, len(pts) - 2)
        tan = tans[i]
        a = any_perpendicular(tan)
        b = tan.cross(a)
        phi += GOLDEN_ANGLE
        side = a * math.cos(phi) + b * math.sin(phi)
        ax = (tan + side * 0.3).normalized()
        slen = 0.014 * size
        add_spikelet(mb, pts[i], ax, slen, 0.0013 * size, spk, spk)
        # 芒: 小穂の先から上へ出て、外へ大きく弧を描いて垂れる
        start = pts[i] + ax * slen
        out = Vector((side.x, side.y, 0.0))
        out = out.normalized() if out.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        length = s.height * 0.55 * size * rng.uniform(0.7, 1.2)
        n = 12
        awn = bend_curve(start, out, math.radians(rng.uniform(5.0, 30.0)), math.radians(rng.uniform(90.0, 150.0)),
                         length, n, c.wind * 1.5, 1.0, rng.uniform(-0.6, 0.6), power=1.2, ground=0.0)
        widths, cols = [], []
        for j in range(n + 1):
            t = j / n
            if t < 0.22:
                widths.append(0.0007 * size)  # ねじれた芒の柱
                cols.append(COL_AWN_COLUMN * rng.uniform(0.9, 1.1) if j == 0 else lerp(COL_AWN_COLUMN, COL_AWN, t * 2.0))
            else:
                widths.append(0.0035 * size * min(1.0, (t - 0.22) * 6.0 + 0.3) * (1.0 - t) ** 0.6)  # 羽毛の部分
                cols.append(jitter_color(rng, COL_AWN, 0.05))
        widths[-1] = 0.0
        add_ribbon(mb, awn, widths, out, rng.uniform(3.0, 7.0), 0.0, cols, MAT_SEED)


HEAD_BUILDERS = {"PANICLE": build_panicle, "SPIKE": build_spike, "PLUME": build_plume}


# ---------------------------------------------------------------------------
# 1 株
# ---------------------------------------------------------------------------

def resolve_form(s, rng):
    form = s.form
    if form == "RANDOM":
        form = rng.choice(("TUSSOCK", "TUSSOCK", "HUMMOCK", "FEATHER"))
    return form


def build_mesh(s):
    rng = random.Random(s.seed)
    form = resolve_form(s, rng)
    c = Ctx(s, rng, form)
    mb = MeshBuilder()
    build_thatch(c, mb)
    build_blades(c, mb)
    head = c.tr["head"] if s.head_type == "AUTO" else s.head_type
    if head != "NONE":
        builder = HEAD_BUILDERS[head]
        for _ in range(s.head_count):
            builder(c, mb)
    return mb, form


# ---------------------------------------------------------------------------
# Blender オブジェクト / マテリアル
# ---------------------------------------------------------------------------

COLOR_ATTR = "GrassColor"


def _clear_nodes(mat):
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    return nt


def get_material(name, roughness, translucency, streak_scale):
    """頂点カラー GrassColor を色に使い、葉脈方向の筋状のむらと透過を加えたマテリアル。
    同名のマテリアルがあればそれを使うので、生成後に自由に編集してよい。"""
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*COL_STRAW, 1.0)
    nt = _clear_nodes(mat)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (700, 0)
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = COLOR_ATTR
    attr.attribute_type = "GEOMETRY"
    attr.location = (-700, 100)
    # 細い筋: オブジェクト座標のノイズを Z 方向に引き伸ばして明るさのむらにする
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1100, -200)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (streak_scale, streak_scale, streak_scale * 0.08)
    mapping.location = (-900, -200)
    nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])
    tex = nt.nodes.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = 1.0
    tex.inputs["Detail"].default_value = 4.0
    tex.location = (-700, -200)
    nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (0.75, 0.75, 0.75, 1.0)
    ramp.color_ramp.elements[1].position = 0.65
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    ramp.location = (-500, -200)
    nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    mul.location = (-200, 0)
    nt.links.new(attr.outputs["Color"], mul.inputs["A"])
    nt.links.new(ramp.outputs["Color"], mul.inputs["B"])
    color = mul.outputs["Result"]
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 150)
    bsdf.inputs["Roughness"].default_value = roughness
    nt.links.new(color, bsdf.inputs["Base Color"])
    trans = nt.nodes.new("ShaderNodeBsdfTranslucent")
    trans.location = (100, -250)
    nt.links.new(color, trans.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (450, 0)
    mix.inputs["Fac"].default_value = translucency
    nt.links.new(bsdf.outputs["BSDF"], mix.inputs[1])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def materials():
    return (
        get_material("DryGrass_Blade", 0.55, 0.25, 400.0),
        get_material("DryGrass_Seed", 0.7, 0.4, 900.0),
    )


def create_grass(context, s):
    """1 株を 1 つのメッシュオブジェクトとして作り、3D カーソルの位置に置いて選択する。"""
    mb, form = build_mesh(s)
    me = bpy.data.meshes.new("Dry_Grass")
    me.from_pydata([tuple(v) for v in mb.verts], [], mb.faces)
    me.polygons.foreach_set("material_index", mb.mats)
    me.polygons.foreach_set("use_smooth", [True] * len(mb.faces))
    attr = me.color_attributes.new(COLOR_ATTR, "FLOAT_COLOR", "POINT")
    flat = []
    for col in mb.cols:
        flat.extend((col.x, col.y, col.z, 1.0))
    attr.data.foreach_set("color", flat)
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = me.color_attributes.active_color_index
    for mat in materials():
        me.materials.append(mat)
    me.update()
    obj = bpy.data.objects.new("Dry_Grass", me)
    obj["grass_seed"] = s.seed  # どのシードで作ったかを残しておく
    obj["grass_form"] = form
    collection = context.collection or context.scene.collection
    collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def _make_property(spec):
    kind, default, lo, hi, label, desc = spec
    if kind == "bool":
        return BoolProperty(name=label, description=desc, default=default)
    if kind == "int":
        return IntProperty(name=label, description=desc, default=default, min=lo, max=hi)
    if kind == "enum":
        return EnumProperty(name=label, description=desc, items=lo, default=default)
    return FloatProperty(name=label, description=desc, default=default, min=lo, max=hi)


DryGrassSettings = type(
    "DryGrassSettings",
    (bpy.types.PropertyGroup,),
    {"__annotations__": {name: _make_property(spec) for name, spec in SETTINGS.items()}},
)


class DRYGRASS_OT_add(bpy.types.Operator):
    bl_idname = "object.dry_grass_add"
    bl_label = "乾燥地の草を1株生成"
    bl_description = "3D カーソルの位置に乾燥地の草を 1 株生成する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        s = context.scene.dry_grass
        if s.random_seed:
            s.seed = random.randint(0, 999_999)
        obj = create_grass(context, s)
        self.report({"INFO"}, f"草を生成しました (シード {s.seed}、{obj['grass_form']}、{len(obj.data.vertices):,} 頂点)")
        return {"FINISHED"}


PANEL_LAYOUT = (
    ("形", ("form", "height", "base_radius", "spread")),
    ("葉", ("blade_count", "blade_width", "length_variation", "arch", "sweep", "fold", "segments")),
    ("乾き", ("green", "tip_dry", "dead_ratio", "broken_ratio", "thatch", "dieback")),
    ("穂", ("head_type", "head_count", "head_height", "head_size")),
    ("風", ("wind", "wind_dir")),
)


class DRYGRASS_PT_panel(bpy.types.Panel):
    bl_label = "乾燥地の草"
    bl_idname = "DRYGRASS_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "乾燥草"

    def draw(self, context):
        s = context.scene.dry_grass
        layout = self.layout
        row = layout.row(align=True)
        row.scale_y = 1.5
        row.operator(DRYGRASS_OT_add.bl_idname, icon="ADD")
        row = layout.row(align=True)
        row.prop(s, "seed")
        row.prop(s, "random_seed", text="", icon="FILE_REFRESH")
        layout.label(text="3D カーソルの位置に置かれます", icon="PIVOT_CURSOR")
        for title, names in PANEL_LAYOUT:
            box = layout.box()
            box.label(text=title)
            colm = box.column(align=True)
            for name in names:
                colm.prop(s, name)


def menu_func(self, context):
    self.layout.operator(DRYGRASS_OT_add.bl_idname, text="乾燥地の草", icon="OUTLINER_OB_MESH")


CLASSES = (DryGrassSettings, DRYGRASS_OT_add, DRYGRASS_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.dry_grass = PointerProperty(type=DryGrassSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)  # 追加 > メッシュ にも出す


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    del bpy.types.Scene.dry_grass
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)


# ---------------------------------------------------------------------------
# ヘッドレス実行: blender -b -P dry_grass.py -- [options]
# ---------------------------------------------------------------------------

def setup_preview(scene, height, spread=1.0, samples=32, resolution=1000):
    """確認用: 砂の地面・乾いた空気の光・カメラを置く。"""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.55, 0.62, 0.72, 1.0)
    bg.inputs["Strength"].default_value = 0.8
    sun = bpy.data.objects.new("Preview_Sun", bpy.data.lights.new("Preview_Sun", "SUN"))
    sun.data.energy = 5.0
    sun.data.angle = math.radians(1.0)
    sun.data.color = (1.0, 0.9, 0.78)
    sun.rotation_euler = (math.radians(50), 0.0, math.radians(-35))
    scene.collection.objects.link(sun)
    me = bpy.data.meshes.new("Preview_Ground")
    g = height * 60.0
    me.from_pydata([(-g, -g, 0), (g, -g, 0), (g, g, 0), (-g, g, 0)], [], [(0, 1, 2, 3)])
    ground = bpy.data.objects.new("Preview_Ground", me)
    gm = bpy.data.materials.new("Preview_Sand")
    if gm.node_tree is None:
        gm.use_nodes = True
    bsdf = next(n for n in gm.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.42, 0.30, 0.18, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.95
    me.materials.append(gm)
    scene.collection.objects.link(ground)
    cam = bpy.data.objects.new("Preview_Camera", bpy.data.cameras.new("Preview_Camera"))
    cam.data.lens = 50
    h = height
    cam.location = (h * 0.9 * spread, -h * 2.2 * spread, h * 0.75 * spread)
    target = Vector((0, 0, h * 0.45))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.device = "CPU"
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.view_settings.view_transform = "AgX" if "AgX" in [
        i.identifier for i in scene.view_settings.bl_rna.properties["view_transform"].enum_items] else "Filmic"


def _cli(argv):
    import argparse

    parser = argparse.ArgumentParser(prog="dry_grass.py", description="乾燥地の草を 1 株生成する")
    for name, (kind, default, lo, *_rest) in SETTINGS.items():
        flag = "--" + name.replace("_", "-")
        if kind == "bool":
            parser.add_argument(flag, type=lambda x: x.lower() in ("1", "true", "yes", "on"), default=default)
        elif kind == "enum":
            parser.add_argument(flag, choices=[item[0] for item in lo], default=default)
        else:
            parser.add_argument(flag, type=int if kind == "int" else float, default=default)
    parser.add_argument("--save", help="生成後に .blend として保存するパス")
    parser.add_argument("--render", help="確認用に砂の地面・光・カメラを置いてレンダリングする画像パス (.png)")
    parser.add_argument("--samples", type=int, default=32)
    args = parser.parse_args(argv)
    args.random_seed = False  # CLI では指定したシードをそのまま使う

    for name in ("Cube", "Light", "Camera"):
        obj = bpy.data.objects.get(name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)

    s = default_settings(**{k: getattr(args, k) for k in SETTINGS})
    obj = create_grass(bpy.context, s)
    print(f"[dry_grass] {obj.name} ({obj['grass_form']}): {len(obj.data.vertices):,} 頂点, {len(obj.data.polygons):,} 面")

    if args.render:
        setup_preview(bpy.context.scene, s.height * max(1.0, s.head_height * 0.8), samples=args.samples)
        bpy.context.scene.render.filepath = args.render
        bpy.ops.render.render(write_still=True)
    if args.save:
        bpy.ops.wm.save_as_mainfile(filepath=args.save)


if __name__ == "__main__":
    if "--" in sys.argv or bpy.app.background:
        _cli(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    else:
        register()

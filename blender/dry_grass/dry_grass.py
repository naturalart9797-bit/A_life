# SPDX-License-Identifier: MIT
"""
チガヤ ジェネレーター (Dry Grass Generator) for Blender

秋のチガヤ (Imperata cylindrica) のような草を 1 株ずつ軽いメッシュとして生成する Blender アドオン。
葉は鞘に包まれて立ち上がり、途中から開いて先だけ自重でしなる。
色はマテリアルの「根元 → 葉先」のグラデーションで決まり、サイドバーから直接編集できる。

使い方:
  * ドラッグ&ドロップ: 拡張機能の zip を Blender のウィンドウにドロップ (Blender 4.2 以降)
  * スクリプトとして: テキストエディタで開いて「スクリプト実行」
  * ヘッドレス: blender -b -P dry_grass.py -- --seed 7 --save grass.blend
    (引数は `blender -b -P dry_grass.py -- --help` を参照)

3D ビューのサイドバー (N キー) に「乾燥草」タブが追加される。
"""

bl_info = {
    "name": "Dry Grass Generator (チガヤ)",
    "author": "A_life",
    "version": (3, 4, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > 乾燥草",
    "description": "秋のチガヤのような草を 1 株ずつ軽いメッシュで生成する。色はサイドバーのグラデーションで設定",
    "category": "Add Mesh",
}

import math
import random
import sys

import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty
from mathutils import Quaternion, Vector

UP = Vector((0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
# 設定値 (形だけ。色はマテリアルで設定する)
# ---------------------------------------------------------------------------

# name: (type, default, min, max, label, description)
SETTINGS = {
    "seed": ("int", 1, 0, 1_000_000, "シード", "乱数シード。同じ値なら同じ形になる"),
    "random_seed": ("bool", True, None, None, "毎回ちがう形", "生成するたびにシードを変える (使ったシードは上の欄に残る)"),
    # 形
    "height": ("float", 0.55, 0.05, 3.0, "葉の長さ", "いちばん長い葉のおおよその長さ (m)"),
    "blade_count": ("int", 14, 1, 200, "葉の数", "1 株の葉の数"),
    "shoots": ("int", 5, 1, 30, "芽の数", "葉をまとめて出す芽の数。葉は芽ごとに鞘から左右交互に出る"),
    "base_radius": ("float", 0.1, 0.0, 1.0, "広がる範囲", "芽が散らばる範囲の半径 (m)。チガヤは地下茎で広がる"),
    "blade_width": ("float", 0.008, 0.001, 0.1, "葉の幅", "葉の最大幅 (m)"),
    "sheath": ("float", 0.07, 0.0, 0.5, "鞘の高さ", "芽の根元で葉の鞘が重なった束の高さ (葉の長さに対する割合)。葉はこの束の上から扇状に開く"),
    "sheath_width": ("float", 1.1, 0.1, 3.0, "鞘の太さ", "鞘の束の太さ (葉の幅に対する倍率)。束は葉の並ぶ向きに少し平たい"),
    "bury": ("float", 0.01, 0.0, 0.1, "埋まる深さ", "根元が地面に埋まる深さ (m)。原点は地面の位置のまま"),
    "old_sheaths": ("float", 0.5, 0.0, 3.0, "古い枯れ鞘", "根元に残る、古い枯れた鞘の切れ端の量 (芽 1 本あたりの平均枚数)"),
    "spread": ("float", 12.0, 0.0, 85.0, "葉の開き", "鞘から出た葉が垂直から開く角度 (度)"),
    "variation": ("float", 0.7, 0.0, 1.0, "ばらつき", "葉ごとの長さ・開き・しなり・曲がりのばらつき"),
    # しなり
    "droop": ("float", 0.35, 0.0, 4.0, "しなり (重力)", "葉先が自重で垂れる強さ。傾いた葉ほど、先へ行くほど垂れる"),
    "kink_ratio": ("float", 0.05, 0.0, 1.0, "折れた葉の割合", "途中でなめらかに折れ曲がって垂れた葉の割合"),
    "twist": ("float", 0.4, 0.0, 2.0, "ねじれ", "葉が長さ方向にねじれる量"),
    "fold": ("float", 0.3, 0.0, 1.0, "葉の折れ (V字)", "葉が中央の脈で V 字に折れる深さ。先へ行くほど平らになる"),
    "segments": ("int", 16, 4, 48, "葉の分割数", "1 枚の葉の長さ方向の分割数。小さいほど軽いがカクカクする"),
    "dead_ratio": ("float", 0.08, 0.0, 1.0, "枯れ葉の割合", "枯れ葉の色になる葉の割合 (色はマテリアル欄の「枯れ葉の色」)"),
    # 風
    "wind": ("float", 0.0, 0.0, 3.0, "風", "葉が風下へなびく強さ"),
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


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / max(1e-6, e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# 葉の形
# ---------------------------------------------------------------------------

def any_perpendicular(v):
    other = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(other).normalized()


def horizontal(v, fallback):
    h = Vector((v.x, v.y, 0.0))
    return h.normalized() if h.length > 1e-6 else fallback


def leaf_curve(rng, base, axis, sheath_len, ns, out, elev0, blade_len, n, droop, wind_vec, curl, kink):
    """1 枚の葉の中心線。

    1. 鞘: 芽の軸 axis に沿ってまっすぐ sheath_len だけ立ち上がる (ns 分割)
    2. 葉身: 鞘の口から elev0 だけ開いて出て、先ほど自重でしなる (n 分割)。
       kink = (位置, 角度) があれば、その付近でなめらかに折れ曲がる
    """
    pts = [base.copy()]
    p = base.copy()
    for k in range(ns):
        p = p + axis * (sheath_len / ns)
        pts.append(p.copy())
    # 鞘の口では芽の軸から急に開かず、葉身の最初の 3 割ほどをかけてなめらかに開く
    a_axis = math.acos(max(-1.0, min(1.0, axis.dot(UP))))
    ds = 1.0 / n
    bend = 0.0
    a = a_axis
    for k in range(n):
        t = (k + 0.5) / n
        bend += droop * 3.0 * (0.1 + math.sin(max(a, 0.05))) * (0.05 + t * t * 1.5) * ds  # 根元は硬く先ほどしなる
        a = lerp(a_axis, elev0, smoothstep(0.0, 0.35, t)) + bend
        if kink:
            a += kink[1] * smoothstep(kink[0] - 0.12, kink[0] + 0.12, t)  # 折れも数区間かけてなめらかに
        a = min(a, math.radians(115.0))  # 鉤状に巻き戻らないように
        o = Vector((out.x * math.cos(curl * t) - out.y * math.sin(curl * t),
                    out.x * math.sin(curl * t) + out.y * math.cos(curl * t), 0.0))  # 横へゆるく曲がる
        d = UP * math.cos(a) + o * math.sin(a) + wind_vec * (t * t)
        d.normalize()
        p = p + d * (blade_len / n)
        if p.z < 0.0:
            p.z = 0.0  # 地面に着いたら横たわる
        pts.append(p.copy())
    return pts


def tangents_of(pts):
    n = len(pts)
    out = []
    for i in range(n):
        d = pts[min(n - 1, i + 1)] - pts[max(0, i - 1)]
        out.append(d.normalized() if d.length > 1e-9 else UP.copy())
    return out


# 頂点属性 (マテリアルが読む)
ATTR_T = "grass_t"        # 葉の付け根 0 → 葉先 1
ATTR_RAND = "grass_rand"  # 葉ごとの色のずれ (-0.5..0.5、外側の古い葉ほど大きい)
ATTR_DEAD = "grass_dead"  # 枯れ葉なら 1
ATTR_MID = "grass_mid"    # 中央脈で 1、縁で 0
ATTR_SHEATH = "grass_sheath"  # 鞘の束で 1、葉の付け根の少し上までで 0 に変わる (鞘の色の混ざり具合)
ATTR_PICK = "grass_pick"  # 葉ごとの乱数 0..1 (マテリアルが「赤い葉の割合」と比べて緑の葉か赤い葉かを選ぶ)


class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.attrs = {ATTR_T: [], ATTR_RAND: [], ATTR_DEAD: [], ATTR_MID: [], ATTR_PICK: [], ATTR_SHEATH: []}
        self.pick = 0.0
        self.sheath_fade = 0.1  # 葉の付け根からこの割合までは鞘の色から葉の色へ移る

    def _vert(self, co, t, rand, dead, mid, sheath=None):
        self.verts.append(co)
        a = self.attrs
        a[ATTR_SHEATH].append(1.0 - smoothstep(0.0, self.sheath_fade, t) if sheath is None else sheath)
        a[ATTR_PICK].append(self.pick)
        a[ATTR_T].append(t)
        a[ATTR_RAND].append(rand)
        a[ATTR_DEAD].append(dead)
        a[ATTR_MID].append(mid)

    def add_leaf(self, pts, widths, folds, side0, twist, rand, dead, pointed=True, floor=0.0, sheath=None):
        """中央の脈で V 字に折れた葉 (3 頂点 × 行)。pointed なら先端は 1 点にすぼめ、そうでなければ平らに途切れる。"""
        if not pointed:
            pts = pts + [pts[-1]]  # 下のループが最後の行まで作るように番兵を足す
        o = len(self.verts)
        n = len(pts)
        tans = tangents_of(pts)
        for i in range(n - 1):
            t = i / (n - 1)
            tan = tans[i]
            side = side0 - tan * side0.dot(tan)
            side = side.normalized() if side.length > 1e-6 else any_perpendicular(tan)
            side = Quaternion(tan, twist * t) @ side
            nrm = tan.cross(side)
            hw = widths[i] * 0.5
            lift = nrm * (widths[i] * folds[i] * 0.5)
            p = pts[i]
            for j, q in enumerate((p - side * hw + lift, p, p + side * hw + lift)):
                q.z = max(q.z, floor)
                self._vert(q, t, rand, dead, 1.0 if j == 1 else 0.0, sheath)
        rows = n - 1
        for i in range(rows - 1):
            a, b = o + i * 3, o + (i + 1) * 3
            self.faces.append((a, a + 1, b + 1, b))
            self.faces.append((a + 1, a + 2, b + 2, b + 1))
        if not pointed:
            return
        self._vert(pts[-1].copy(), 1.0, rand, dead, 0.0)
        a, tip = o + (rows - 1) * 3, len(self.verts) - 1
        self.faces.append((a, a + 1, tip))
        self.faces.append((a + 1, a + 2, tip))


    def add_bundle(self, base, axis, fan, height, radius, flat, rand, sides=8, rows=4):
        """芽の根元の鞘の束: 葉の並ぶ向き fan に長く、それと直角に flat 倍だけ平たい、少し先細りの筒。上はふたをする。"""
        o = len(self.verts)
        fan = (fan - axis * fan.dot(axis)).normalized()
        other = axis.cross(fan)
        for i in range(rows + 1):
            u = i / rows
            c = base + axis * (height * u)
            r = radius * lerp(1.15, 0.8, u)  # 根元がわずかに太い
            for k in range(sides):
                ang = math.tau * k / sides
                self._vert(c + (fan * math.cos(ang) + other * (math.sin(ang) * flat)) * r, 0.0, rand, 0.0, 0.0, 1.0)
        for i in range(rows):
            for k in range(sides):
                k2 = (k + 1) % sides
                a, b = o + i * sides, o + (i + 1) * sides
                self.faces.append((a + k, a + k2, b + k2, b + k))
        self._vert(base + axis * height, 0.0, rand, 0.0, 0.0, 1.0)
        top, a = len(self.verts) - 1, o + rows * sides
        for k in range(sides):
            self.faces.append((a + k, a + (k + 1) % sides, top))


def build_mesh(s):
    """1 株を作る。地面から出る芽 (茎) ごとに [(地面での位置, MeshBuilder)] を返す。"""
    rng = random.Random(s.seed)
    wa = math.radians(s.wind_dir)
    wind = Vector((math.cos(wa), math.sin(wa), 0.0)) * s.wind
    spread = math.radians(s.spread)
    v = s.variation
    n = s.segments
    ns = 3 if s.sheath > 0 else 0
    # 株全体が少し片側に傾く (完全な放射状にしない)
    lean_az = rng.uniform(0.0, math.tau)
    lean = Vector((math.cos(lean_az), math.sin(lean_az), 0.0)) * (rng.uniform(0.0, 0.35) * v)
    # 芽: 地下茎から散らばって出る。それぞれ少し傾いた軸をもち、その中で葉が左右交互に出る
    shoots = []
    for _ in range(max(1, s.shoots)):
        r = math.sqrt(rng.random()) * s.base_radius
        az = rng.uniform(0.0, math.tau)
        pos = Vector((math.cos(az), math.sin(az), 0.0)) * r
        tilt = Vector((math.cos(az), math.sin(az), 0.0)) * rng.uniform(0.0, 0.15) + lean * 0.3 \
            + Vector((rng.gauss(0, 1), rng.gauss(0, 1), 0.0)) * 0.05 * v
        axis = (UP + tilt).normalized()
        plane = rng.uniform(0.0, math.pi)  # 葉が左右交互に並ぶ面の向き
        sheath = s.height * s.sheath * lerp(1.0, rng.uniform(0.7, 1.3), v)
        shoots.append({"pos": pos, "axis": axis, "plane": plane, "vigor": rng.uniform(0.6, 1.0),
                       "sheath": sheath, "k": 0, "mb": MeshBuilder()})
    for b in range(s.blade_count):
        sh = shoots[b % len(shoots)] if b < len(shoots) else rng.choice(shoots)
        k = sh["k"]
        sh["k"] += 1
        dead = rng.random() < s.dead_ratio
        # 芽の外側 (古い) の葉ほど長く・よく開き・垂れ、鞘の低い位置から出る。内側の若い葉は短く立つ
        age = 1.0 / (1.0 + k * 0.5)
        side = 1.0 if k % 2 == 0 else -1.0
        pdir = Vector((math.cos(sh["plane"]), math.sin(sh["plane"]), 0.0)) * side
        # 葉は鞘の束の上部から出る。外側の古い葉は束の端の少し低い位置から、内側の若い葉は中央の高い位置から
        bundle_r = s.blade_width * s.sheath_width * 0.5
        start = sh["pos"] + sh["axis"] * (sh["sheath"] * lerp(0.7, 1.0, 1.0 - age)) + pdir * (bundle_r * 0.6 * age)
        out = horizontal(sh["axis"], pdir) * 0.4 + pdir * age \
            + Vector((rng.gauss(0, 1), rng.gauss(0, 1), 0.0)) * 0.3 * v
        out = horizontal(out, pdir)
        elev0 = spread * (0.3 + 1.0 * age) * lerp(1.0, rng.uniform(0.3, 1.7), v)
        total = s.height * lerp(1.0, rng.uniform(0.4, 1.0), v) * sh["vigor"] * (0.5 + 0.5 * age)
        blade_len = max(total - sh["sheath"], total * 0.4)
        droop = s.droop * lerp(1.0, rng.uniform(0.3, 1.7), v) * (0.6 + 0.6 * age) * (1.5 if dead else 1.0)
        curl = rng.gauss(0.0, 0.4) * v
        kink = None
        if rng.random() < s.kink_ratio * (0.5 + age):
            kink = (rng.uniform(0.4, 0.75), math.radians(rng.uniform(20.0, 45.0)))
        pts = leaf_curve(rng, start, sh["axis"], 0.0, 0, out, elev0, blade_len, n, droop,
                         wind * (0.5 if dead else 1.0), curl, kink)
        # 幅と折れ: 葉身は付け根で細く (鞘につながる)、2 割ほどで最大になって長くとがる。付け根ほど深く折れる
        width = s.blade_width * lerp(1.0, rng.uniform(0.7, 1.2), v) * (0.7 + 0.3 * age)
        widths, folds = [], []
        for i in range(n + 1):
            t = i / n
            widths.append(width * min(1.0, 0.3 + 3.5 * t) * (1.0 - t) ** 0.75)
            folds.append(lerp(0.9, s.fold, smoothstep(0.0, 0.2, t)) * (1.0 - 0.75 * t))
        # 色のずれ: 外側の古い葉ほど先へずれる (= 紅葉・枯れが進んで見える)
        rand = min(0.5, max(-0.5, rng.uniform(-0.3, 0.3) + (age - 0.6) * 0.5))
        side0 = UP.cross(out)
        mb = sh["mb"]
        mb.pick = rng.random()
        mb.add_leaf(pts, widths, folds, side0, s.twist * rng.uniform(-1.0, 1.0) * 2.0, rand, 1.0 if dead else 0.0)
    # 鞘の束と、根元に残る古い枯れ鞘
    for sh in shoots:
        mb = sh["mb"]
        if not mb.faces:
            continue
        mb.pick = 0.0
        fan = Vector((math.cos(sh["plane"]), math.sin(sh["plane"]), 0.0))
        bundle_r = s.blade_width * s.sheath_width * 0.5
        base = sh["pos"] - sh["axis"] * s.bury  # 少し地面に埋める
        if sh["sheath"] > 0:
            mb.add_bundle(base, sh["axis"], fan, sh["sheath"] + s.bury, bundle_r, 0.6, rng.uniform(-0.2, 0.2))
        count = int(s.old_sheaths) + (1 if rng.random() < s.old_sheaths % 1.0 else 0)
        for _ in range(count):
            # 古い鞘: 束を外側から包む短い切れ端。深く折れて束に沿い、先は平らに途切れる。色は鞘の色
            az = rng.uniform(0.0, math.tau)
            o = Vector((math.cos(az), math.sin(az), 0.0))
            p0 = base + o * (bundle_r * 0.85)
            h = max(sh["sheath"], s.height * 0.02) * rng.uniform(0.45, 1.0) + s.bury
            d = (sh["axis"] + o * math.tan(math.radians(rng.uniform(3.0, 15.0)))).normalized()
            pts = [p0 + d * (h * j / 3) for j in range(4)]
            w = bundle_r * 2.0 * rng.uniform(0.9, 1.2)
            mb.add_leaf(pts, [w, w * 0.95, w * 0.85, w * 0.7], [1.3, 1.2, 1.0, 0.8], o.cross(UP), rng.uniform(-0.3, 0.3),
                        0.0, 0.0, pointed=False, floor=-s.bury, sheath=1.0)
    return [(sh["pos"], sh["mb"]) for sh in shoots if sh["mb"].faces]


# ---------------------------------------------------------------------------
# マテリアル: 色はここで決まり、サイドバーから直接編集する
# ---------------------------------------------------------------------------

MATERIAL_NAME = "Chigaya"

# 根元 → 葉先のグラデーション (位置, リニア RGB)
# 緑の葉 (ほとんどの葉): 暗い根元 → 緑 → わずかに黄ばんだ先
DEFAULT_RAMP_GREEN = (
    (0.00, (0.030, 0.040, 0.015)),
    (0.20, (0.085, 0.125, 0.038)),
    (0.80, (0.105, 0.145, 0.045)),
    (1.00, (0.200, 0.200, 0.080)),
)
# 赤い葉 (まれ): 暗い根元 → 緑 → 黄緑 → 紅葉 → 枯れた先
DEFAULT_RAMP_RED = (
    (0.00, (0.030, 0.040, 0.015)),
    (0.18, (0.090, 0.130, 0.040)),
    (0.45, (0.180, 0.160, 0.050)),
    (0.72, (0.320, 0.030, 0.020)),
    (0.97, (0.450, 0.340, 0.200)),
)
DEFAULT_RED_RATIO = 0.15
DEFAULT_DEAD = (0.30, 0.27, 0.22)
DEFAULT_MIDRIB = (0.70, 0.66, 0.52)
DEFAULT_SHEATH = (0.20, 0.13, 0.11)  # 鞘: 白っぽく紫褐色を帯びた色
MATERIAL_NODES = ("GrassRampGreen", "GrassRampRed", "GrassRedRatio", "GrassVariation", "GrassSheath", "GrassDead",
                  "GrassMidrib", "GrassMidribAmount", "GrassBSDF")


def _sock(sockets, identifier):
    return next(x for x in sockets if x.identifier == identifier)


def _set_ramp(ramp, stops):
    els = ramp.color_ramp.elements
    while len(els) > len(stops):
        els.remove(els[-1])
    while len(els) < len(stops):
        els.new(0.5)
    for el, (pos, col) in zip(els, stops):
        el.position = pos
        el.color = (*col[:3], 1.0)


def get_material():
    """チガヤのマテリアル。全株で共有。同名で今の形式のマテリアルがあればそれを使う。

    色 = 緑の葉のグラデーション / 赤い葉のグラデーション (葉ごとの乱数 < 赤い葉の割合 なら赤)
         → 枯れ葉の色 → 中央脈の色 → BSDF
    古い形式 (グラデーション 1 本) の Chigaya は作り直す。そのグラデーションは赤い葉に引き継ぐ。
    """
    mat = bpy.data.materials.get(MATERIAL_NAME)
    green_stops, red_stops = DEFAULT_RAMP_GREEN, DEFAULT_RAMP_RED
    if mat is not None and mat.node_tree is not None:
        nodes = mat.node_tree.nodes
        if all(nodes.get(x) is not None for x in MATERIAL_NODES):
            return mat
        # 古い形式から作り直すときは、編集済みのグラデーションを引き継ぐ
        def stops(node):
            return [(el.position, tuple(el.color)) for el in node.color_ramp.elements]
        if nodes.get("GrassRamp") is not None:
            red_stops = stops(nodes["GrassRamp"])
        if nodes.get("GrassRampRed") is not None:
            red_stops = stops(nodes["GrassRampRed"])
        if nodes.get("GrassRampGreen") is not None:
            green_stops = stops(nodes["GrassRampGreen"])
    if mat is None:
        mat = bpy.data.materials.new(MATERIAL_NAME)
    mat.diffuse_color = (*DEFAULT_RAMP_GREEN[1][1], 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    def attr(name, label, y):
        node = nt.nodes.new("ShaderNodeAttribute")
        node.attribute_name = name
        node.label = label
        node.location = (-1250, y)
        return node.outputs["Fac"]

    t = attr(ATTR_T, "付け根→葉先", 250)
    rand = attr(ATTR_RAND, "葉ごとのずれ", 100)
    pick = attr(ATTR_PICK, "葉ごとの乱数", -100)
    dead = attr(ATTR_DEAD, "枯れ葉", -300)
    mid = attr(ATTR_MID, "中央脈", -500)

    shift = nt.nodes.new("ShaderNodeMath")
    shift.name = "GrassVariation"
    shift.label = "葉ごとの色のずれ"
    shift.operation = "MULTIPLY_ADD"
    shift.use_clamp = True
    shift.inputs[1].default_value = 0.35
    shift.location = (-1000, 200)
    nt.links.new(rand, shift.inputs[0])
    nt.links.new(t, shift.inputs[2])

    ramps = []
    for name, label, stops, y in (("GrassRampGreen", "緑の葉", green_stops, 350),
                                  ("GrassRampRed", "赤い葉", red_stops, 50)):
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.name = name
        ramp.label = label
        ramp.location = (-750, y)
        _set_ramp(ramp, stops)
        nt.links.new(shift.outputs[0], ramp.inputs["Fac"])
        ramps.append(ramp)

    # 乱数 + 割合 > 1 なら赤い葉 (属性の無い古い株は乱数 0 として読まれ、緑になる)
    ratio = nt.nodes.new("ShaderNodeMath")
    ratio.name = "GrassRedRatio"
    ratio.label = "赤い葉の割合"
    ratio.operation = "ADD"
    ratio.inputs[1].default_value = DEFAULT_RED_RATIO
    ratio.location = (-750, -150)
    nt.links.new(pick, ratio.inputs[0])
    is_red = nt.nodes.new("ShaderNodeMath")
    is_red.label = "赤い葉か"
    is_red.operation = "GREATER_THAN"
    is_red.inputs[1].default_value = 1.0
    is_red.location = (-600, -150)
    nt.links.new(ratio.outputs[0], is_red.inputs[0])

    mix_red = nt.nodes.new("ShaderNodeMix")
    mix_red.name = "GrassPick"
    mix_red.label = "緑 / 赤"
    mix_red.data_type = "RGBA"
    mix_red.location = (-450, 150)
    nt.links.new(is_red.outputs[0], _sock(mix_red.inputs, "Factor_Float"))
    nt.links.new(ramps[0].outputs["Color"], _sock(mix_red.inputs, "A_Color"))
    nt.links.new(ramps[1].outputs["Color"], _sock(mix_red.inputs, "B_Color"))

    mix_dead = nt.nodes.new("ShaderNodeMix")
    mix_dead.name = "GrassDead"
    mix_dead.label = "枯れ葉の色"
    mix_dead.data_type = "RGBA"
    mix_dead.location = (-200, 100)
    _sock(mix_dead.inputs, "B_Color").default_value = (*DEFAULT_DEAD, 1.0)
    nt.links.new(dead, _sock(mix_dead.inputs, "Factor_Float"))
    sheath = attr(ATTR_SHEATH, "鞘", -700)
    mix_sheath = nt.nodes.new("ShaderNodeMix")
    mix_sheath.name = "GrassSheath"
    mix_sheath.label = "根元 (鞘) の色"
    mix_sheath.data_type = "RGBA"
    mix_sheath.location = (-450, -100)
    _sock(mix_sheath.inputs, "B_Color").default_value = (*DEFAULT_SHEATH, 1.0)
    nt.links.new(sheath, _sock(mix_sheath.inputs, "Factor_Float"))
    nt.links.new(_sock(mix_red.outputs, "Result_Color"), _sock(mix_sheath.inputs, "A_Color"))
    nt.links.new(_sock(mix_sheath.outputs, "Result_Color"), _sock(mix_dead.inputs, "A_Color"))

    mid_amt = nt.nodes.new("ShaderNodeMath")
    mid_amt.name = "GrassMidribAmount"
    mid_amt.label = "中央脈の強さ"
    mid_amt.operation = "MULTIPLY"
    mid_amt.use_clamp = True
    mid_amt.inputs[1].default_value = 0.25
    mid_amt.location = (-200, -300)
    nt.links.new(mid, mid_amt.inputs[0])

    mix_mid = nt.nodes.new("ShaderNodeMix")
    mix_mid.name = "GrassMidrib"
    mix_mid.label = "中央脈の色"
    mix_mid.data_type = "RGBA"
    mix_mid.location = (50, 0)
    _sock(mix_mid.inputs, "B_Color").default_value = (*DEFAULT_MIDRIB, 1.0)
    nt.links.new(mid_amt.outputs[0], _sock(mix_mid.inputs, "Factor_Float"))
    nt.links.new(_sock(mix_dead.outputs, "Result_Color"), _sock(mix_mid.inputs, "A_Color"))

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "GrassBSDF"
    bsdf.location = (300, 0)
    bsdf.inputs["Roughness"].default_value = 0.6
    nt.links.new(_sock(mix_mid.outputs, "Result_Color"), bsdf.inputs["Base Color"])
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def draw_material_controls(layout):
    """サイドバーに色の設定を出す。値はマテリアルそのものを編集するので全株に反映される。"""
    box = layout.box()
    box.label(text=f"色 (マテリアル {MATERIAL_NAME}、全株共通)", icon="MATERIAL")
    mat = bpy.data.materials.get(MATERIAL_NAME)
    nodes = mat.node_tree.nodes if mat and mat.node_tree else None
    if nodes is None or any(nodes.get(x) is None for x in MATERIAL_NODES):
        box.label(text="草を生成すると、ここで色を設定できます", icon="INFO")
        return
    box.label(text="根元 → 葉先の色 (色と位置をクリックで編集)")
    box.label(text="緑の葉 (ふつうの葉):")
    box.template_color_ramp(nodes["GrassRampGreen"], "color_ramp", expand=True)
    box.label(text="赤い葉 (まれに混ざる紅葉した葉):")
    box.template_color_ramp(nodes["GrassRampRed"], "color_ramp", expand=True)
    col = box.column(align=True)
    col.prop(nodes["GrassRedRatio"].inputs[1], "default_value", text="赤い葉の割合")
    col.prop(nodes["GrassVariation"].inputs[1], "default_value", text="葉ごとの色のずれ")
    col.prop(_sock(nodes["GrassSheath"].inputs, "B_Color"), "default_value", text="根元 (鞘) の色")
    col.prop(_sock(nodes["GrassDead"].inputs, "B_Color"), "default_value", text="枯れ葉の色")
    col.prop(_sock(nodes["GrassMidrib"].inputs, "B_Color"), "default_value", text="中央脈の色")
    col.prop(nodes["GrassMidribAmount"].inputs[1], "default_value", text="中央脈の強さ")
    col.prop(nodes["GrassBSDF"].inputs["Roughness"], "default_value", text="つや (粗さ)")


# ---------------------------------------------------------------------------
# Blender オブジェクト
# ---------------------------------------------------------------------------

def _stem_object(name, pos, mb):
    """芽 1 本ぶんのメッシュオブジェクト。原点はその芽が地面から出る位置。"""
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v - pos) for v in mb.verts], [], mb.faces)
    me.polygons.foreach_set("use_smooth", [True] * len(mb.faces))
    for attr_name, values in mb.attrs.items():
        me.attributes.new(attr_name, "FLOAT", "POINT").data.foreach_set("value", values)
    me.materials.append(get_material())
    me.update()
    obj = bpy.data.objects.new(name, me)
    obj.location = pos
    return obj


def create_grass(context, s):
    """1 株を作り、3D カーソルの位置に置いて選択する。

    地面から出る芽 (茎) ごとに 1 オブジェクトに分け、原点をそれぞれが地面から出る位置にする
    (風で揺らすときに茎ごとに根元を軸に回せるように)。
    全部の茎は株の位置に置いた空オブジェクト「Chigaya」の子になるので、株ごと動かせる。
    戻り値: (親の空オブジェクト, 茎オブジェクトのリスト)
    """
    stems = build_mesh(s)
    collection = context.collection or context.scene.collection
    root = bpy.data.objects.new("Chigaya", None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = max(0.02, s.height * 0.1)
    root["grass_seed"] = s.seed  # どのシードで作ったかを残しておく
    root.location = context.scene.cursor.location
    collection.objects.link(root)
    objs = []
    for i, (pos, mb) in enumerate(stems, 1):
        obj = _stem_object(f"Chigaya_Stem_{i:02d}", pos, mb)
        obj.parent = root  # 親は単位行列なので、location はそのまま株の中での位置になる
        collection.objects.link(obj)
        objs.append(obj)
    for o in context.selected_objects:
        o.select_set(False)
    root.select_set(True)
    for o in objs:
        o.select_set(True)
    context.view_layer.objects.active = root
    return root, objs


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def _make_property(spec):
    kind, default, lo, hi, label, desc = spec
    if kind == "bool":
        return BoolProperty(name=label, description=desc, default=default)
    if kind == "int":
        return IntProperty(name=label, description=desc, default=default, min=lo, max=hi)
    return FloatProperty(name=label, description=desc, default=default, min=lo, max=hi)


DryGrassSettings = type(
    "DryGrassSettings",
    (bpy.types.PropertyGroup,),
    {"__annotations__": {name: _make_property(spec) for name, spec in SETTINGS.items()}},
)


class DRYGRASS_OT_add(bpy.types.Operator):
    bl_idname = "object.dry_grass_add"
    bl_label = "チガヤを1株生成"
    bl_description = "3D カーソルの位置にチガヤを 1 株生成する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        s = context.scene.dry_grass
        if s.random_seed:
            s.seed = random.randint(0, 999_999)
        root, stems = create_grass(context, s)
        verts = sum(len(o.data.vertices) for o in stems)
        self.report({"INFO"}, f"チガヤを生成しました (シード {s.seed}、茎 {len(stems)} 本、{verts:,} 頂点)")
        return {"FINISHED"}


PANEL_LAYOUT = (
    ("形", ("height", "blade_count", "shoots", "base_radius", "blade_width", "spread", "variation")),
    ("根元", ("sheath", "sheath_width", "bury", "old_sheaths")),
    ("しなり", ("droop", "kink_ratio", "twist", "fold", "segments", "dead_ratio")),
    ("風", ("wind", "wind_dir")),
)


class DRYGRASS_PT_panel(bpy.types.Panel):
    bl_label = "チガヤ"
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
        draw_material_controls(layout)
        for title, names in PANEL_LAYOUT:
            box = layout.box()
            box.label(text=title)
            colm = box.column(align=True)
            for name in names:
                colm.prop(s, name)


def menu_func(self, context):
    self.layout.operator(DRYGRASS_OT_add.bl_idname, text="チガヤ", icon="OUTLINER_OB_MESH")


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

def setup_preview(scene, height, samples=32, resolution=1000, close=False):
    """確認用: 地面・光・カメラを置く。"""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.55, 0.62, 0.72, 1.0)
    bg.inputs["Strength"].default_value = 0.8
    sun = bpy.data.objects.new("Preview_Sun", bpy.data.lights.new("Preview_Sun", "SUN"))
    sun.data.energy = 4.0
    sun.data.angle = math.radians(1.0)
    sun.data.color = (1.0, 0.88, 0.72)
    sun.rotation_euler = (math.radians(55), 0.0, math.radians(-30))
    scene.collection.objects.link(sun)
    me = bpy.data.meshes.new("Preview_Ground")
    g = height * 60.0
    me.from_pydata([(-g, -g, 0), (g, -g, 0), (g, g, 0), (-g, g, 0)], [], [(0, 1, 2, 3)])
    ground = bpy.data.objects.new("Preview_Ground", me)
    gm = bpy.data.materials.new("Preview_Soil")
    if gm.node_tree is None:
        gm.use_nodes = True
    bsdf = next(n for n in gm.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.20, 0.15, 0.10, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.95
    me.materials.append(gm)
    scene.collection.objects.link(ground)
    cam = bpy.data.objects.new("Preview_Camera", bpy.data.cameras.new("Preview_Camera"))
    cam.data.lens = 50
    h = height
    f = 0.75 if close else 1.0
    cam.location = (h * 0.6 * f, -h * 1.5 * f, h * 0.45 * f)
    target = Vector((0, 0, h * 0.4))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.device = "CPU"
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution


def _cli(argv):
    import argparse

    parser = argparse.ArgumentParser(prog="dry_grass.py", description="チガヤを 1 株生成する")
    for name, (kind, default, *_rest) in SETTINGS.items():
        flag = "--" + name.replace("_", "-")
        if kind == "bool":
            parser.add_argument(flag, type=lambda x: x.lower() in ("1", "true", "yes", "on"), default=default)
        else:
            parser.add_argument(flag, type=int if kind == "int" else float, default=default)
    parser.add_argument("--save", help="生成後に .blend として保存するパス")
    parser.add_argument("--render", help="確認用に地面・光・カメラを置いてレンダリングする画像パス (.png)")
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--close", action="store_true", help="確認レンダリングのカメラを近づける")
    args = parser.parse_args(argv)
    args.random_seed = False  # CLI では指定したシードをそのまま使う

    for name in ("Cube", "Light", "Camera"):
        obj = bpy.data.objects.get(name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)

    s = default_settings(**{k: getattr(args, k) for k in SETTINGS})
    root, stems = create_grass(bpy.context, s)
    verts = sum(len(o.data.vertices) for o in stems)
    print(f"[dry_grass] {root.name}: 茎 {len(stems)} 本, {verts:,} 頂点")

    if args.render:
        setup_preview(bpy.context.scene, s.height, samples=args.samples, close=args.close)
        bpy.context.scene.render.filepath = args.render
        bpy.ops.render.render(write_still=True)
    if args.save:
        bpy.ops.wm.save_as_mainfile(filepath=args.save)


if __name__ == "__main__":
    if "--" in sys.argv or bpy.app.background:
        _cli(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    else:
        register()

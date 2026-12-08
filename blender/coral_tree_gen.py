# SPDX-License-Identifier: GPL-2.0-or-later
"""
Coral Tree Generator
====================
上へ上へと伸びながら、珊瑚のように何度も枝分かれしていく「縦長の木」を
カーブ（ベベル付き）として生成する Blender アドオン。

成長は簡易的な人工生命シミュレーションで行う:
  * 各「芽（tip）」が 1 ステップずつ前進する
  * 上向きの力（屈性）・ゆらぎ・枝同士の反発・円柱状の囲い込みで向きが決まる
  * 一定間隔ごとに確率で分岐する（Y 字に割れる / 横枝を出す）
  * 太さはパイプモデル（先端の数に応じて根元ほど太くなる）で後から計算

追加場所: 3D ビューポート > 追加 (Shift+A) > カーブ > Coral Tree
"""

bl_info = {
    "name": "Coral Tree Generator",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Curve > Coral Tree",
    "description": "上へ伸び、珊瑚のように枝分かれする縦長の木をカーブで生成",
    "category": "Add Curve",
}

import math
import random

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
)
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
# プリセット
# ---------------------------------------------------------------------------

PRESETS = {
    "TALL_TREE": dict(
        height=8.0, column_radius=1.6, trunk_count=1, trunk_spread=0.0,
        step_length=0.12, tropism=0.35, wiggle=0.25, smoothness=0.7,
        split_interval=6, split_chance=0.30, split_mode='FORK',
        fork_count_min=2, fork_count_max=2, split_angle=32.0, split_angle_var=8.0,
        avoid_radius=0.35, avoid_strength=0.6, death_chance=0.004,
        height_var=0.25, max_tips=300, crowd_limit=14, min_up=0.2,
        tip_radius=0.012, pipe_exponent=2.3, tip_ratio=0.4, taper_length=0.6,
        base_flare=0.6, flare_height=0.5,
    ),
    "STAGHORN": dict(
        height=3.0, column_radius=1.4, trunk_count=3, trunk_spread=0.25,
        step_length=0.07, tropism=0.18, wiggle=0.35, smoothness=0.55,
        split_interval=5, split_chance=0.35, split_mode='FORK',
        fork_count_min=2, fork_count_max=3, split_angle=38.0, split_angle_var=12.0,
        avoid_radius=0.25, avoid_strength=0.9, death_chance=0.0,
        height_var=0.35, max_tips=200, crowd_limit=8, min_up=0.25,
        tip_radius=0.022, pipe_exponent=2.6, tip_ratio=0.9, taper_length=0.3,
        base_flare=0.3, flare_height=0.25,
    ),
    "FINGER": dict(
        height=2.2, column_radius=1.0, trunk_count=5, trunk_spread=0.35,
        step_length=0.05, tropism=0.45, wiggle=0.2, smoothness=0.75,
        split_interval=7, split_chance=0.30, split_mode='FORK',
        fork_count_min=2, fork_count_max=2, split_angle=22.0, split_angle_var=6.0,
        avoid_radius=0.18, avoid_strength=1.0, death_chance=0.0,
        height_var=0.4, max_tips=80, crowd_limit=6, min_up=0.45,
        tip_radius=0.035, pipe_exponent=2.8, tip_ratio=1.6, taper_length=0.2,
        base_flare=0.2, flare_height=0.2,
    ),
    "CANDELABRA": dict(
        height=6.0, column_radius=1.2, trunk_count=1, trunk_spread=0.0,
        step_length=0.1, tropism=0.9, wiggle=0.08, smoothness=0.85,
        split_interval=8, split_chance=0.18, split_mode='LATERAL',
        fork_count_min=1, fork_count_max=1, split_angle=75.0, split_angle_var=10.0,
        avoid_radius=0.45, avoid_strength=1.2, death_chance=0.0,
        height_var=0.35, max_tips=60, crowd_limit=0, min_up=0.0,
        tip_radius=0.06, pipe_exponent=2.0, tip_ratio=0.8, taper_length=0.25,
        base_flare=0.4, flare_height=0.3,
    ),
    "SEA_FAN": dict(
        height=3.0, column_radius=2.0, trunk_count=1, trunk_spread=0.0,
        step_length=0.05, tropism=0.25, wiggle=0.3, smoothness=0.6,
        split_interval=4, split_chance=0.30, split_mode='FORK',
        fork_count_min=2, fork_count_max=2, split_angle=30.0, split_angle_var=10.0,
        avoid_radius=0.12, avoid_strength=1.0, death_chance=0.0,
        height_var=0.3, max_tips=400, crowd_limit=6, min_up=0.2,
        tip_radius=0.004, pipe_exponent=2.2, tip_ratio=0.6, taper_length=0.15,
        base_flare=0.5, flare_height=0.15, flatten=0.95,
    ),
}


# ---------------------------------------------------------------------------
# ベクトル補助
# ---------------------------------------------------------------------------

def perpendicular(v):
    a = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(a).normalized()


def rotate_away(direction, angle, azimuth):
    """direction から angle だけ傾け、軸周り azimuth の方向を向いたベクトル"""
    p = perpendicular(direction)
    p.rotate(Matrix.Rotation(azimuth, 3, direction))
    return (direction * math.cos(angle) + p * math.sin(angle)).normalized()


def random_unit(rng):
    while True:
        v = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
        l = v.length
        if 1e-4 < l <= 1.0:
            return v / l


def smoothstep(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


# ---------------------------------------------------------------------------
# 成長シミュレーション
# ---------------------------------------------------------------------------

class SpatialHash:
    def __init__(self, cell):
        self.cell = max(cell, 1e-4)
        self.grid = {}

    def _key(self, p):
        c = self.cell
        return (math.floor(p.x / c), math.floor(p.y / c), math.floor(p.z / c))

    def insert(self, idx, p):
        self.grid.setdefault(self._key(p), []).append(idx)

    def query(self, p):
        kx, ky, kz = self._key(p)
        g = self.grid
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    lst = g.get((kx + dx, ky + dy, kz + dz))
                    if lst:
                        yield from lst


class Tip:
    __slots__ = ("branch", "direction", "since_split", "level", "max_height")

    def __init__(self, branch, direction, level, max_height):
        self.branch = branch
        self.direction = direction
        self.since_split = 0
        self.level = level
        self.max_height = max_height


class CoralGrower:
    """枝ノードのグラフを成長させる。ノードの親は常に自分より小さい index。"""

    MAX_NODES = 60000

    def __init__(self, p):
        self.p = p
        self.rng = random.Random(p.seed)
        self.pos = []        # Vector
        self.parent = []     # int
        self.branch_of = []  # int
        self.branches = []   # list[list[int]]  子枝の先頭は分岐元ノード
        self.hash = SpatialHash(p.avoid_radius)
        self.tips = []

    # -- ノード / 枝 -------------------------------------------------------
    def add_node(self, co, parent, branch):
        idx = len(self.pos)
        self.pos.append(co)
        self.parent.append(parent)
        self.branch_of.append(branch)
        self.branches[branch].append(idx)
        self.hash.insert(idx, co)
        return idx

    def new_branch(self, start_node=None):
        self.branches.append([] if start_node is None else [start_node])
        return len(self.branches) - 1

    def tip_height(self):
        p = self.p
        return p.height * (1.0 - self.rng.random() * p.height_var)

    # -- 初期化 -----------------------------------------------------------
    def seed_trunks(self):
        p, rng = self.p, self.rng
        n = p.trunk_count
        for i in range(n):
            if n == 1:
                offset = Vector((0, 0, 0))
            else:
                a = 2 * math.pi * i / n + rng.uniform(-0.4, 0.4)
                r = p.trunk_spread * (0.6 + 0.4 * rng.random())
                offset = Vector((math.cos(a) * r, math.sin(a) * r, 0))
            b = self.new_branch()
            self.add_node(offset, -1, b)
            lean = math.radians(p.trunk_lean) + rng.uniform(0, math.radians(p.trunk_lean) * 0.5)
            az = math.atan2(offset.y, offset.x) if offset.length > 1e-6 else rng.uniform(0, 2 * math.pi)
            d = Matrix.Rotation(az, 3, 'Z') @ Vector((math.sin(lean), 0, math.cos(lean)))
            self.tips.append(Tip(b, d.normalized(), 0, self.tip_height()))

    # -- 力 ---------------------------------------------------------------
    def repulsion(self, tip, co):
        p = self.p
        if p.avoid_strength <= 0.0 and p.crowd_limit <= 0:
            return Vector((0, 0, 0)), 0
        own = tip.branch
        r = p.avoid_radius
        r2 = r * r
        acc = Vector((0, 0, 0))
        count = 0
        pos, branch_of = self.pos, self.branch_of
        # 自分の枝の分岐元ノードも除外
        start = self.branches[own][0]
        for j in self.hash.query(co):
            if branch_of[j] == own or j == start:
                continue
            d = co - pos[j]
            l2 = d.length_squared
            if 1e-10 < l2 < r2:
                l = math.sqrt(l2)
                acc += d / l * (1.0 - l / r)
                count += 1
        acc *= p.avoid_strength
        # 反発で下へ押し戻されないよう、下向き成分は捨てる
        if acc.z < 0.0:
            acc.z = 0.0
        return acc, count

    def containment(self, co):
        p = self.p
        if p.column_radius <= 0.0:
            return Vector((0, 0, 0))
        h = Vector((co.x, co.y, 0.0))
        r = h.length
        # 上ほど少し広がる「壺型」の囲い
        z = max(0.0, co.z) / max(p.height, 1e-4)
        limit = p.column_radius * (1.0 - p.column_taper + p.column_taper * z)
        limit = max(limit, 1e-3)
        start = 0.6 * limit
        if r <= start:
            return Vector((0, 0, 0))
        return -h.normalized() * ((r - start) / (limit - start + 1e-6)) ** 2 * 1.5

    # -- 分岐 -------------------------------------------------------------
    def split(self, tip, node):
        p, rng = self.p, self.rng
        new_tips = []
        base_angle = math.radians(p.split_angle)
        var = math.radians(p.split_angle_var)
        d = tip.direction
        if p.split_mode == 'FORK':
            n = rng.randint(p.fork_count_min, max(p.fork_count_min, p.fork_count_max))
            az0 = rng.uniform(0, 2 * math.pi)
            for k in range(n):
                az = az0 + 2 * math.pi * k / n + rng.uniform(-0.3, 0.3)
                ang = max(0.0, base_angle + rng.uniform(-var, var))
                nd = rotate_away(d, ang, az)
                b = self.new_branch(node)
                new_tips.append(Tip(b, nd, tip.level + 1, tip.max_height))
            return new_tips, True  # 親は終了
        # LATERAL: 親はそのまま伸び、横に一本出す
        az = rng.uniform(0, 2 * math.pi)
        ang = max(0.0, base_angle + rng.uniform(-var, var))
        nd = rotate_away(d, ang, az)
        b = self.new_branch(node)
        new_tips.append(Tip(b, nd, tip.level + 1, tip.max_height * (1.0 - 0.15 * rng.random())))
        # 親は反対側へわずかに逸れる
        tip.direction = rotate_away(d, ang * 0.15, az + math.pi)
        return new_tips, False

    # -- メインループ -------------------------------------------------------
    def grow(self):
        p, rng = self.p, self.rng
        self.seed_trunks()
        steps = 0
        max_steps = int(p.height / max(p.step_length, 1e-4) * 4) + 50
        while self.tips and steps < max_steps and len(self.pos) < self.MAX_NODES:
            steps += 1
            next_tips = []
            alive = len(self.tips)
            for tip in self.tips:
                last = self.branches[tip.branch][-1]
                co = self.pos[last]

                force = tip.direction * p.smoothness * 3.0
                force += UP * p.tropism
                force += random_unit(rng) * p.wiggle
                rep, crowd = self.repulsion(tip, co)
                force += rep
                force += self.containment(co)
                if p.flatten > 0.0:
                    force.y *= (1.0 - p.flatten)
                if force.length < 1e-8:
                    force = tip.direction.copy()
                nd = force.normalized()
                if p.flatten > 0.0:
                    nd.y *= (1.0 - p.flatten)
                    nd.normalize()
                # 地面より下には潜らない
                if co.z < p.step_length and nd.z < 0.2:
                    nd.z = 0.2
                    nd.normalize()
                # 必ず少しは上へ進む（迷走して絡まるのを防ぐ）
                if nd.z < p.min_up:
                    h = Vector((nd.x, nd.y, 0.0))
                    if h.length < 1e-6:
                        h = perpendicular(UP)
                    nd = h.normalized() * math.sqrt(1.0 - p.min_up ** 2) + UP * p.min_up
                tip.direction = nd

                new_co = co + nd * p.step_length
                node = self.add_node(new_co, last, tip.branch)
                tip.since_split += 1

                # 終了判定
                if new_co.z >= tip.max_height:
                    continue
                # 混み合った場所の先端は成長を止める（珊瑚の空間競争）
                if p.crowd_limit > 0 and crowd >= p.crowd_limit:
                    continue
                if (tip.level > 0 and tip.since_split > p.split_interval
                        and rng.random() < p.death_chance):
                    continue

                # 分岐判定
                if (tip.since_split >= p.split_interval
                        and tip.level < p.max_levels
                        and alive < p.max_tips
                        and (p.crowd_limit <= 0 or crowd < p.crowd_limit // 2 + 1)
                        and rng.random() < p.split_chance):
                    children, parent_ends = self.split(tip, node)
                    alive += len(children) - (1 if parent_ends else 0)
                    next_tips.extend(children)
                    if parent_ends:
                        continue
                    tip.since_split = 0
                next_tips.append(tip)
            self.tips = next_tips

    # -- 太さ（パイプモデル） ----------------------------------------------
    def radii(self):
        p = self.p
        n = len(self.pos)
        has_child = [False] * n
        for i in range(n):
            if self.parent[i] >= 0:
                has_child[self.parent[i]] = True
        weight = [0.0] * n
        dist_tip = [0.0] * n
        for i in range(n - 1, -1, -1):
            if not has_child[i]:
                weight[i] = 1.0
            par = self.parent[i]
            if par >= 0:
                weight[par] += weight[i]
                dist_tip[par] = max(dist_tip[par], dist_tip[i] + p.step_length)
        inv = 1.0 / max(p.pipe_exponent, 0.5)
        out = [0.0] * n
        for i in range(n):
            r = p.tip_radius * weight[i] ** inv
            t = smoothstep(dist_tip[i] / max(p.taper_length, 1e-4))
            r *= p.tip_ratio + (1.0 - p.tip_ratio) * t
            if p.base_flare > 0.0:
                z = max(0.0, self.pos[i].z)
                r *= 1.0 + p.base_flare * math.exp(-z / max(p.flare_height, 1e-4))
            out[i] = max(r, 1e-5)
        return out


# ---------------------------------------------------------------------------
# カーブ / オブジェクト生成
# ---------------------------------------------------------------------------

def build_curve(name, grower, radii, p):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.fill_mode = 'FULL'
    cu.bevel_mode = 'ROUND'
    cu.bevel_depth = 1.0  # 点ごとの radius がそのまま半径（m）になる
    cu.bevel_resolution = p.bevel_resolution
    cu.use_fill_caps = True
    cu.resolution_u = p.curve_resolution
    cu.twist_mode = 'MINIMUM'

    pos = grower.pos
    has_child = [False] * len(pos)
    for par in grower.parent:
        if par >= 0:
            has_child[par] = True
    for br in grower.branches:
        if len(br) < 2:
            continue
        pts = []
        for k, idx in enumerate(br):
            # 子枝の付け根は親ノードの太さではなく、その子の次ノードの太さに合わせる
            if k == 0 and grower.branch_of[idx] != grower.branch_of[br[1]]:
                r = radii[br[1]]
            else:
                r = radii[idx]
            pts.append((pos[idx], r))
        # 枝先を半球で丸く閉じる
        last = br[-1]
        if p.round_tips and not has_child[last]:
            tip_co, tip_r = pts[-1]
            d = (pos[last] - pos[br[-2]]).normalized()
            for a in (30.0, 55.0, 75.0, 88.0):
                t = math.radians(a)
                pts.append((tip_co + d * (tip_r * math.sin(t)), max(tip_r * math.cos(t), 1e-5)))
        sp = cu.splines.new(p.spline_type)
        sp.points.add(len(pts) - 1)
        for pt, (co, r) in zip(sp.points, pts):
            pt.co = (co.x, co.y, co.z, 1.0)
            pt.radius = r
        if p.spline_type == 'NURBS':
            sp.order_u = min(3, len(pts))
            sp.use_endpoint_u = True
    return cu


def make_material(color):
    mat = bpy.data.materials.new("CoralTree")
    mat.diffuse_color = color
    try:
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = color
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = 0.7
    except Exception:
        pass
    return mat


# ---------------------------------------------------------------------------
# オペレーター
# ---------------------------------------------------------------------------

class CURVE_OT_coral_tree_add(bpy.types.Operator):
    """上へ伸びながら珊瑚のように枝分かれする木を生成"""
    bl_idname = "curve.coral_tree_add"
    bl_label = "Coral Tree"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(
        name="プリセット",
        items=[
            ('CUSTOM', "カスタム", "現在の値を使う"),
            ('TALL_TREE', "高い木", "細く高く伸びる木"),
            ('STAGHORN', "ミドリイシ（枝珊瑚）", "鹿の角のように Y 字に割れる"),
            ('FINGER', "指状珊瑚", "先が膨らんだ太い指のような枝"),
            ('CANDELABRA', "燭台（サボテン型）", "横枝が出てすぐ上を向く"),
            ('SEA_FAN', "ウミウチワ", "平面に広がる扇状"),
        ],
        default='CUSTOM',
    )

    seed: IntProperty(name="シード", default=1, min=0)

    # 形
    height: FloatProperty(name="高さ", default=6.0, min=0.1, unit='LENGTH')
    height_var: FloatProperty(name="高さのばらつき", default=0.3, min=0.0, max=0.95)
    column_radius: FloatProperty(name="横の広がり限界", description="0 で無制限", default=1.5, min=0.0, unit='LENGTH')
    column_taper: FloatProperty(name="根元のすぼまり", description="下ほど囲いを狭くする", default=0.5, min=0.0, max=0.95)
    flatten: FloatProperty(name="平面化（扇）", default=0.0, min=0.0, max=1.0)

    # 幹
    trunk_count: IntProperty(name="幹の本数", default=1, min=1, max=32)
    trunk_spread: FloatProperty(name="幹の間隔", default=0.3, min=0.0, unit='LENGTH')
    trunk_lean: FloatProperty(name="幹の傾き(°)", default=5.0, min=0.0, max=80.0)

    # 成長
    step_length: FloatProperty(name="ステップ長", default=0.1, min=0.005, unit='LENGTH')
    tropism: FloatProperty(name="上向きの力", default=0.4, min=0.0, max=5.0)
    wiggle: FloatProperty(name="ゆらぎ", default=0.25, min=0.0, max=3.0)
    smoothness: FloatProperty(name="直進性", default=0.7, min=0.0, max=3.0)
    avoid_radius: FloatProperty(name="枝の反発距離", default=0.3, min=0.01, unit='LENGTH')
    avoid_strength: FloatProperty(name="枝の反発力", default=0.8, min=0.0, max=5.0)
    crowd_limit: IntProperty(name="混雑で止まる密度", description="反発距離内の他の枝の点がこの数以上で先端が止まる (0 で無効)", default=10, min=0, max=200)
    min_up: FloatProperty(name="上向き成分の下限", description="進行方向の Z 成分の最小値。大きいほど真上へ", default=0.15, min=-0.5, max=0.95)

    # 分岐
    split_mode: EnumProperty(
        name="分岐の仕方",
        items=[
            ('FORK', "Y 字に割れる", "珊瑚のように先端が二股・三股に割れる"),
            ('LATERAL', "横枝を出す", "幹はそのまま伸び、横に枝を出す"),
        ],
        default='FORK',
    )
    split_interval: IntProperty(name="分岐の最小間隔(ステップ)", default=6, min=1)
    split_chance: FloatProperty(name="分岐確率", default=0.3, min=0.0, max=1.0)
    split_angle: FloatProperty(name="分岐角(°)", default=32.0, min=0.0, max=120.0)
    split_angle_var: FloatProperty(name="分岐角のばらつき(°)", default=8.0, min=0.0, max=60.0)
    fork_count_min: IntProperty(name="分岐数 最小", default=2, min=1, max=6)
    fork_count_max: IntProperty(name="分岐数 最大", default=2, min=1, max=6)
    max_levels: IntProperty(name="最大分岐段数", default=12, min=0, max=50)
    max_tips: IntProperty(name="同時に伸びる先端の上限", default=300, min=1, max=5000)
    death_chance: FloatProperty(name="枝が止まる確率", default=0.003, min=0.0, max=0.5)

    # 太さ
    tip_radius: FloatProperty(name="先端の太さ", default=0.015, min=0.0001, unit='LENGTH')
    pipe_exponent: FloatProperty(name="太りの指数", description="小さいほど根元が太くなる (2=ダ・ヴィンチ則)", default=2.3, min=0.5, max=6.0)
    tip_ratio: FloatProperty(name="先端の形", description="<1 で尖る, >1 で先が膨らむ", default=0.5, min=0.0, max=4.0)
    taper_length: FloatProperty(name="先端の変化長", default=0.4, min=0.001, unit='LENGTH')
    base_flare: FloatProperty(name="根元の張り出し", default=0.5, min=0.0, max=5.0)
    flare_height: FloatProperty(name="張り出しの高さ", default=0.4, min=0.01, unit='LENGTH')

    # 出力
    spline_type: EnumProperty(
        name="スプライン",
        items=[('NURBS', "なめらか (NURBS)", ""), ('POLY', "折れ線 (Poly)", "")],
        default='NURBS',
    )
    bevel_resolution: IntProperty(name="断面の解像度", default=3, min=0, max=16)
    curve_resolution: IntProperty(name="カーブの解像度", default=2, min=1, max=16)
    round_tips: BoolProperty(name="枝先を丸く閉じる", default=True)
    convert_to_mesh: BoolProperty(name="メッシュに変換", default=False)
    add_material: BoolProperty(name="マテリアルを付ける", default=True)
    color: FloatVectorProperty(name="色", subtype='COLOR', size=4, min=0.0, max=1.0,
                               default=(0.85, 0.45, 0.38, 1.0))

    def apply_preset(self):
        if self.preset == 'CUSTOM':
            return
        values = dict(flatten=0.0, column_taper=0.5, trunk_lean=5.0, max_levels=12,
                      crowd_limit=10, min_up=0.15)
        values.update(PRESETS[self.preset])
        for k, v in values.items():
            setattr(self, k, v)
        self.preset = 'CUSTOM'  # 適用後は自由に調整できるように

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.use_property_decorate = False
        lay.prop(self, "preset")
        lay.prop(self, "seed")

        def box(title, props):
            b = lay.box()
            b.label(text=title)
            col = b.column(align=True)
            for pr in props:
                col.prop(self, pr)

        box("形", ["height", "height_var", "column_radius", "column_taper", "flatten"])
        box("幹", ["trunk_count", "trunk_spread", "trunk_lean"])
        box("成長", ["step_length", "tropism", "wiggle", "smoothness", "avoid_radius", "avoid_strength", "crowd_limit", "min_up"])
        box("分岐", ["split_mode", "split_interval", "split_chance", "split_angle", "split_angle_var",
                     "fork_count_min", "fork_count_max", "max_levels", "max_tips", "death_chance"])
        box("太さ", ["tip_radius", "pipe_exponent", "tip_ratio", "taper_length", "base_flare", "flare_height"])
        box("出力", ["spline_type", "curve_resolution", "bevel_resolution", "round_tips",
                     "convert_to_mesh", "add_material", "color"])

    def execute(self, context):
        self.apply_preset()
        if self.fork_count_max < self.fork_count_min:
            self.fork_count_max = self.fork_count_min

        grower = CoralGrower(self)
        grower.grow()
        radii = grower.radii()
        cu = build_curve("CoralTree", grower, radii, self)

        obj = bpy.data.objects.new("CoralTree", cu)
        obj.location = context.scene.cursor.location.copy()
        context.collection.objects.link(obj)

        if self.add_material:
            cu.materials.append(make_material(tuple(self.color)))

        if self.convert_to_mesh:
            context.view_layer.update()
            dg = context.evaluated_depsgraph_get()
            me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
            me.name = "CoralTree"
            mobj = bpy.data.objects.new("CoralTree", me)
            mobj.matrix_world = obj.matrix_world.copy()
            context.collection.objects.link(mobj)
            bpy.data.objects.remove(obj)
            bpy.data.curves.remove(cu)
            obj = mobj

        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        self.report({'INFO'}, f"Coral Tree: 枝 {len(grower.branches)} 本 / ノード {len(grower.pos)}")
        return {'FINISHED'}


def menu_func(self, context):
    self.layout.operator(CURVE_OT_coral_tree_add.bl_idname, text="Coral Tree", icon='OUTLINER_OB_CURVE')


def register():
    bpy.utils.register_class(CURVE_OT_coral_tree_add)
    bpy.types.VIEW3D_MT_curve_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_curve_add.remove(menu_func)
    bpy.utils.unregister_class(CURVE_OT_coral_tree_add)


if __name__ == "__main__":
    register()

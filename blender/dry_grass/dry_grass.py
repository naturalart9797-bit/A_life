# SPDX-License-Identifier: MIT
"""
乾燥地の草ジェネレーター (Dry Grass Generator) for Blender

乾燥地に生える、ほどよくまばらな草の株を 1 株ずつ軽いメッシュとして生成する Blender アドオン。
葉は自重でしなって弧を描く。株は 3D カーソルの位置に、根元を原点にした
1 つのオブジェクトとして置かれるので、そのままコピーして好きな場所に配置できる。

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
    "version": (2, 3, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > 乾燥草",
    "description": "自重でしなる葉をもつ、乾燥地の草を 1 株ずつ軽いメッシュで生成する",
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
# 設定値 (PropertyGroup とスクリプト用デフォルトで共有)
# ---------------------------------------------------------------------------

# name: (type, default, min, max, label, description)
SETTINGS = {
    "seed": ("int", 1, 0, 1_000_000, "シード", "乱数シード。同じ値なら同じ形になる"),
    "random_seed": ("bool", True, None, None, "毎回ちがう形", "生成するたびにシードを変える (使ったシードは上の欄に残る)"),
    # 形
    "height": ("float", 0.55, 0.05, 3.0, "葉の長さ", "いちばん長い葉のおおよその長さ (m)"),
    "blade_count": ("int", 14, 1, 200, "葉の数", "1 株の葉の数"),
    "shoots": ("int", 5, 1, 20, "芽の数", "葉をまとめて出す芽 (分げつ) の数。葉は芽ごとに左右交互に出る"),
    "blade_width": ("float", 0.007, 0.001, 0.1, "葉の幅", "葉の最大幅 (m)"),
    "spread": ("float", 9.0, 0.0, 85.0, "傾き", "芽と葉が垂直から傾く角度の目安 (度)"),
    "base_radius": ("float", 0.1, 0.0, 1.0, "株元の半径", "芽が生え出る範囲の半径 (m)。チガヤは地下茎で広がるので芽が散らばる"),
    "variation": ("float", 0.7, 0.0, 1.0, "ばらつき", "葉ごとの長さ・傾き・しなり・曲がりのばらつき"),
    # しなり
    "droop": ("float", 0.3, 0.0, 4.0, "しなり (重力)", "葉が自重で垂れる強さ。傾いた葉ほど、先へ行くほど垂れる"),
    "twist": ("float", 0.4, 0.0, 2.0, "ねじれ", "葉が長さ方向にねじれる量"),
    "fold": ("float", 0.15, 0.0, 1.0, "葉の折れ (V字)", "葉が中央の脈で V 字に折れる深さ (0 で平ら)"),
    "segments": ("int", 12, 3, 40, "葉の分割数", "1 枚の葉の長さ方向の分割数。小さいほど軽いがカクカクする"),
    # 色
    "green": ("float", 0.6, 0.0, 1.0, "緑の残り", "葉の緑の濃さ (0 で麦わら色、1 で緑)"),
    "autumn": ("float", 0.7, 0.0, 1.0, "紅葉", "葉先から赤く色づく長さの割合 (チガヤの秋の色)。外側の古い葉ほど赤い"),
    "midrib": ("float", 0.2, 0.0, 1.0, "中央脈の白さ", "葉の中央を通る白っぽい脈の強さ"),
    "tip_dry": ("float", 0.08, 0.0, 1.0, "葉先の枯れ", "葉先から枯れて色が抜けている長さの割合"),
    "dead_ratio": ("float", 0.08, 0.0, 1.0, "枯れ葉の割合", "灰色に枯れて垂れた葉の割合"),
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


# ---------------------------------------------------------------------------
# 色 (リニア RGB)。頂点カラー属性 GrassColor に書き、マテリアルがそれを読む
# ---------------------------------------------------------------------------

COL_GREEN = Vector((0.085, 0.12, 0.045))
COL_SAGE = Vector((0.16, 0.17, 0.10))
COL_STRAW = Vector((0.46, 0.36, 0.18))
COL_TIP = Vector((0.58, 0.48, 0.30))
COL_DEAD = Vector((0.30, 0.28, 0.24))
COL_RED = Vector((0.26, 0.016, 0.014))      # チガヤの紅葉
COL_MIDRIB = Vector((0.55, 0.53, 0.42))    # 白っぽい中央脈


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / max(1e-6, e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def jitter_color(rng, c, amount=0.12):
    v = rng.uniform(1.0 - amount, 1.0 + amount)
    return Vector((c.x * v * rng.uniform(0.95, 1.05), c.y * v, c.z * v * rng.uniform(0.9, 1.1)))


# ---------------------------------------------------------------------------
# 葉の形
# ---------------------------------------------------------------------------

def any_perpendicular(v):
    other = Vector((1.0, 0.0, 0.0)) if abs(v.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    return v.cross(other).normalized()


def blade_curve(start, out, elev0, length, n, droop, wind_vec, curl=0.0):
    """自重でしなる葉の中心線。

    角度 a は垂直からの傾き。重力によるしなりは、葉が水平に近いほど (sin a) 強く、
    先へ行くほど (葉が細く柔らかくなるので) 強くなる。地面より下には行かない。
    """
    pts = [start.copy()]
    p = start.copy()
    a = elev0
    ds = 1.0 / n
    for k in range(n):
        t = (k + 0.5) / n
        a += droop * 3.0 * (0.1 + math.sin(max(a, 0.05))) * (0.05 + t * t * 1.5) * ds  # 根元は硬く、先ほどしなる
        a = min(a, math.radians(170.0))
        o = Vector((out.x * math.cos(curl * t) - out.y * math.sin(curl * t),
                    out.x * math.sin(curl * t) + out.y * math.cos(curl * t), 0.0))  # 横へゆるく曲がる
        d = UP * math.cos(a) + o * math.sin(a) + wind_vec * (t * t)
        d.normalize()
        p = p + d * (length / n)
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


class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.cols = []
        self.faces = []

    def add_blade(self, pts, widths, side0, twist, fold, cols, midrib=0.0):
        """中央の脈で浅く V 字に折れた葉 (3 頂点 × 行)。先端は 1 点にすぼめる。"""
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
            lift = nrm * (widths[i] * fold * 0.5)
            p = pts[i]
            for j, q in enumerate((p - side * hw + lift, p, p + side * hw + lift)):
                q.z = max(q.z, 0.0)
                self.verts.append(q)
                self.cols.append(lerp(cols[i], COL_MIDRIB, midrib) if j == 1 else cols[i])
        self.verts.append(pts[-1].copy())
        self.cols.append(cols[-1])
        rows = n - 1
        for i in range(rows - 1):
            a, b = o + i * 3, o + (i + 1) * 3
            self.faces.append((a, a + 1, b + 1, b))
            self.faces.append((a + 1, a + 2, b + 2, b + 1))
        a, tip = o + (rows - 1) * 3, len(self.verts) - 1
        self.faces.append((a, a + 1, tip))
        self.faces.append((a + 1, a + 2, tip))


def build_mesh(s):
    rng = random.Random(s.seed)
    mb = MeshBuilder()
    wa = math.radians(s.wind_dir)
    wind = Vector((math.cos(wa), math.sin(wa), 0.0)) * s.wind
    spread = math.radians(s.spread)
    v = s.variation
    n = s.segments
    # 株全体が少し片側に傾く (完全な放射状にしない)
    lean_az = rng.uniform(0.0, math.tau)
    lean = Vector((math.cos(lean_az), math.sin(lean_az), 0.0)) * (rng.uniform(0.0, 0.35) * v)
    # 芽 (分げつ): それぞれ株元の別の場所から、別の向きへ少し傾いて立つ
    shoots = []
    for _ in range(max(1, s.shoots)):
        r = math.sqrt(rng.random()) * s.base_radius
        az = rng.uniform(0.0, math.tau)
        pos = Vector((math.cos(az), math.sin(az), 0.0)) * r
        tilt_dir = Vector((math.cos(az), math.sin(az), 0.0)) * rng.uniform(0.2, 1.0) + lean
        tilt_dir = tilt_dir.normalized() if tilt_dir.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        plane = rng.uniform(0.0, math.pi)  # 葉が左右交互に並ぶ面の向き
        shoots.append([pos, tilt_dir, plane, rng.uniform(0.6, 1.0), 0])
    for b in range(s.blade_count):
        sh = shoots[b % len(shoots)] if b < len(shoots) else rng.choice(shoots)
        pos, tilt_dir, plane, vigor, k = sh
        sh[4] += 1
        dead = rng.random() < s.dead_ratio
        # 芽の中で外側 (古い) の葉ほど長く・よく傾き・垂れる。内側の若い葉は短く立つ
        age = 1.0 / (1.0 + k * 0.6) if k else 1.0
        side = 1.0 if k % 2 == 0 else -1.0
        pdir = Vector((math.cos(plane), math.sin(plane), 0.0)) * side
        out = (tilt_dir * 0.6 + pdir * age + Vector((rng.gauss(0, 1), rng.gauss(0, 1), 0.0)) * 0.3 * v)
        out = out.normalized() if out.length > 1e-6 else tilt_dir
        elev0 = spread * (0.3 + 0.9 * age) * lerp(1.0, rng.uniform(0.2, 1.8), v)
        lf = lerp(1.0, rng.uniform(0.35, 1.0), v) * vigor * (0.55 + 0.45 * age)
        length = s.height * lf
        droop = s.droop * lerp(1.0, rng.uniform(0.2, 1.8), v) * (0.6 + 0.6 * age) * (1.6 if dead else 1.0)
        curl = rng.gauss(0.0, 0.5) * v
        base = pos + UP * (s.height * 0.04 * (1.0 - age) * rng.random())  # 若い葉は鞘の少し上から出る
        pts = blade_curve(base, out, elev0, length, n, droop, wind * (0.5 if dead else 1.0), curl)
        # 幅: 付け根で細く、3 割ほどで最大、先へ向かってとがる
        width = s.blade_width * lerp(1.0, rng.uniform(0.6, 1.25), v) * (0.75 + 0.25 * age)
        widths = [width * min(1.0, 0.4 + 2.0 * (i / n)) * (1.0 - i / n) ** 0.7 for i in range(n + 1)]
        # 色
        if dead:
            body = jitter_color(rng, COL_DEAD)
        else:
            g = min(1.0, max(0.0, s.green * rng.uniform(0.6, 1.3)))
            body = jitter_color(rng, lerp(lerp(COL_STRAW, COL_SAGE, min(1.0, g * 2.0)), COL_GREEN, max(0.0, g * 2.0 - 1.0)))
        dry_from = 1.0 - s.tip_dry * rng.uniform(0.6, 1.4)
        red_from = 1.0 - s.autumn * rng.uniform(0.5, 1.4) * (0.5 + 0.7 * age)  # 外側の古い葉ほど赤い
        red = jitter_color(rng, COL_RED, 0.25)
        cols = []
        for i in range(n + 1):
            t = i / n
            c = body
            if not dead:
                c = lerp(c, red, smoothstep(red_from, red_from + 0.3, t))  # 葉先から紅葉
                c = lerp(c, COL_TIP, smoothstep(dry_from, dry_from + 0.15, t))  # いちばん先は枯れて色が抜ける
            cols.append(c * lerp(0.45, 1.0, smoothstep(0.0, 0.25, t)))  # 株元は込み合って暗い
        side0 = UP.cross(out)
        mb.add_blade(pts, widths, side0, s.twist * rng.uniform(-1.0, 1.0) * 2.0, s.fold, cols,
                     0.0 if dead else s.midrib)
    return mb


# ---------------------------------------------------------------------------
# Blender オブジェクト / マテリアル
# ---------------------------------------------------------------------------

COLOR_ATTR = "GrassColor"
MATERIAL_NAME = "DryGrass"


def get_material():
    """シンプルなマテリアル: 頂点カラー → 色相/彩度/明度 → プリンシプル BSDF。
    全株で共有するので、色相・彩度・明るさ・粗さを変えるとすべての株に反映される。
    同名のマテリアルがあればそれを使う。"""
    mat = bpy.data.materials.get(MATERIAL_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MATERIAL_NAME)
    mat.diffuse_color = (*COL_STRAW, 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = COLOR_ATTR
    attr.location = (-500, 0)
    hsv = nt.nodes.new("ShaderNodeHueSaturation")
    hsv.name = hsv.label = "GrassHSV"
    hsv.location = (-250, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "GrassBSDF"
    bsdf.location = (0, 0)
    bsdf.inputs["Roughness"].default_value = 0.6
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    nt.links.new(attr.outputs["Color"], hsv.inputs["Color"])
    nt.links.new(hsv.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def draw_material_controls(layout):
    """サイドバーにマテリアルの調整項目を出す (まだ生成していなければ何も出さない)。"""
    mat = bpy.data.materials.get(MATERIAL_NAME)
    nt = mat.node_tree if mat else None
    hsv = nt.nodes.get("GrassHSV") if nt else None
    bsdf = nt.nodes.get("GrassBSDF") if nt else None
    box = layout.box()
    box.label(text=f"マテリアル ({MATERIAL_NAME}、全株共通)")
    if hsv is None or bsdf is None:
        box.label(text="草を生成すると表示されます", icon="INFO")
        return
    col = box.column(align=True)
    col.prop(hsv.inputs["Hue"], "default_value", text="色相")
    col.prop(hsv.inputs["Saturation"], "default_value", text="彩度")
    col.prop(hsv.inputs["Value"], "default_value", text="明るさ")
    col.prop(bsdf.inputs["Roughness"], "default_value", text="粗さ")


def create_grass(context, s):
    """1 株を 1 つのメッシュオブジェクトとして作り、3D カーソルの位置に置いて選択する。"""
    mb = build_mesh(s)
    me = bpy.data.meshes.new("Dry_Grass")
    me.from_pydata([tuple(v) for v in mb.verts], [], mb.faces)
    me.polygons.foreach_set("use_smooth", [True] * len(mb.faces))
    attr = me.color_attributes.new(COLOR_ATTR, "FLOAT_COLOR", "POINT")
    flat = []
    for col in mb.cols:
        flat.extend((col.x, col.y, col.z, 1.0))
    attr.data.foreach_set("color", flat)
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = me.color_attributes.active_color_index
    me.materials.append(get_material())
    me.update()
    obj = bpy.data.objects.new("Dry_Grass", me)
    obj["grass_seed"] = s.seed  # どのシードで作ったかを残しておく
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
    return FloatProperty(name=label, description=desc, default=default, min=lo, max=hi)


DryGrassSettings = type(
    "DryGrassSettings",
    (bpy.types.PropertyGroup,),
    {"__annotations__": {name: _make_property(spec) for name, spec in SETTINGS.items()}},
)


class DRYGRASS_OT_add(bpy.types.Operator):
    bl_idname = "object.dry_grass_add"
    bl_label = "草を1株生成"
    bl_description = "3D カーソルの位置に乾燥地の草を 1 株生成する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        s = context.scene.dry_grass
        if s.random_seed:
            s.seed = random.randint(0, 999_999)
        obj = create_grass(context, s)
        self.report({"INFO"}, f"草を生成しました (シード {s.seed}、{len(obj.data.vertices):,} 頂点)")
        return {"FINISHED"}


PANEL_LAYOUT = (
    ("形", ("height", "blade_count", "shoots", "blade_width", "spread", "base_radius", "variation")),
    ("しなり", ("droop", "twist", "fold", "segments")),
    ("色", ("green", "autumn", "midrib", "tip_dry", "dead_ratio")),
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
        draw_material_controls(layout)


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

def setup_preview(scene, height, samples=32, resolution=1000):
    """確認用: 砂の地面・光・カメラを置く。"""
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
    cam.location = (h * 0.7, -h * 1.7, h * 0.55)
    target = Vector((0, 0, h * 0.38))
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

    parser = argparse.ArgumentParser(prog="dry_grass.py", description="乾燥地の草を 1 株生成する")
    for name, (kind, default, *_rest) in SETTINGS.items():
        flag = "--" + name.replace("_", "-")
        if kind == "bool":
            parser.add_argument(flag, type=lambda x: x.lower() in ("1", "true", "yes", "on"), default=default)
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
    print(f"[dry_grass] {obj.name}: {len(obj.data.vertices):,} 頂点, {len(obj.data.polygons):,} 面")

    if args.render:
        setup_preview(bpy.context.scene, s.height, samples=args.samples)
        bpy.context.scene.render.filepath = args.render
        bpy.ops.render.render(write_still=True)
    if args.save:
        bpy.ops.wm.save_as_mainfile(filepath=args.save)


if __name__ == "__main__":
    if "--" in sys.argv or bpy.app.background:
        _cli(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    else:
        register()

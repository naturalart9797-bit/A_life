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
    "version": (2, 0, 0),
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
    "height": ("float", 0.4, 0.05, 3.0, "葉の長さ", "葉のおおよその長さ (m)"),
    "blade_count": ("int", 28, 1, 500, "葉の数", "1 株の葉の数"),
    "blade_width": ("float", 0.009, 0.001, 0.1, "葉の幅", "葉の最大幅 (m)"),
    "spread": ("float", 35.0, 0.0, 85.0, "広がり", "外側の葉が付け根で垂直から開く角度 (度)"),
    "base_radius": ("float", 0.025, 0.0, 0.5, "株元の半径", "葉が生え出る株元の半径 (m)"),
    "length_variation": ("float", 0.4, 0.0, 1.0, "長さのばらつき", "葉ごとの長さのばらつき"),
    # しなり
    "droop": ("float", 1.0, 0.0, 4.0, "しなり (重力)", "葉が自重で垂れる強さ。傾いた葉ほど、先へ行くほど垂れる"),
    "twist": ("float", 0.4, 0.0, 2.0, "ねじれ", "葉が長さ方向にねじれる量"),
    "fold": ("float", 0.25, 0.0, 1.0, "葉の折れ (V字)", "葉が中央の脈で V 字に折れる深さ (0 で平ら)"),
    "segments": ("int", 12, 3, 40, "葉の分割数", "1 枚の葉の長さ方向の分割数。小さいほど軽いがカクカクする"),
    # 色
    "green": ("float", 0.3, 0.0, 1.0, "緑の残り", "葉の緑の濃さ (0 で麦わら色、1 で緑)"),
    "tip_dry": ("float", 0.35, 0.0, 1.0, "葉先の枯れ", "葉先から枯れて色が抜けている長さの割合"),
    "dead_ratio": ("float", 0.15, 0.0, 1.0, "枯れ葉の割合", "灰色に枯れて垂れた葉の割合"),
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


def blade_curve(start, out, elev0, length, n, droop, wind_vec):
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
        a += droop * 2.2 * (0.15 + math.sin(max(a, 0.05))) * (0.25 + t) * ds
        a = min(a, math.radians(170.0))
        d = UP * math.cos(a) + out * math.sin(a) + wind_vec * (t * t)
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

    def add_blade(self, pts, widths, side0, twist, fold, cols):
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
            for q in (p - side * hw + lift, p, p + side * hw + lift):
                q.z = max(q.z, 0.0)
                self.verts.append(q)
                self.cols.append(cols[i])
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
    n = s.segments
    for _ in range(s.blade_count):
        r = math.sqrt(rng.random())
        az = rng.uniform(0.0, math.tau)
        out = Vector((math.cos(az), math.sin(az), 0.0))
        base = out * (r * s.base_radius)
        dead = rng.random() < s.dead_ratio
        # 内側の葉ほど立ち、外側ほど開く
        elev0 = spread * (0.15 + 0.85 * r) * rng.uniform(0.6, 1.15)
        length = s.height * rng.uniform(1.0 - s.length_variation, 1.0)
        droop = s.droop * rng.uniform(0.7, 1.3) * (1.6 if dead else 1.0)  # 枯れ葉は張りがなく垂れる
        pts = blade_curve(base, out, elev0, length, n, droop, wind * (0.5 if dead else 1.0))
        # 幅: 付け根で細く、3 割ほどで最大、先へ向かってとがる
        width = s.blade_width * rng.uniform(0.75, 1.2)
        widths = [width * min(1.0, 0.4 + 2.0 * (i / n)) * (1.0 - i / n) ** 0.7 for i in range(n + 1)]
        # 色
        if dead:
            body = jitter_color(rng, COL_DEAD)
        else:
            g = min(1.0, max(0.0, s.green * rng.uniform(0.6, 1.3)))
            body = jitter_color(rng, lerp(lerp(COL_STRAW, COL_SAGE, min(1.0, g * 2.0)), COL_GREEN, max(0.0, g * 2.0 - 1.0)))
        dry_from = 1.0 - s.tip_dry * rng.uniform(0.6, 1.4)
        cols = []
        for i in range(n + 1):
            t = i / n
            c = body if dead else lerp(body, COL_TIP, smoothstep(dry_from, dry_from + 0.25, t))
            cols.append(c * lerp(0.45, 1.0, smoothstep(0.0, 0.25, t)))  # 株元は込み合って暗い
        side0 = UP.cross(out)
        mb.add_blade(pts, widths, side0, s.twist * rng.uniform(-1.0, 1.0) * 2.0, s.fold, cols)
    return mb


# ---------------------------------------------------------------------------
# Blender オブジェクト / マテリアル
# ---------------------------------------------------------------------------

COLOR_ATTR = "GrassColor"
MATERIAL_NAME = "DryGrass_Blade"


def get_material():
    """頂点カラー GrassColor を色に使い、葉脈方向の筋と透過を加えたマテリアル。
    同名のマテリアルがあればそれを使うので、生成後に自由に編集してよい。"""
    mat = bpy.data.materials.get(MATERIAL_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MATERIAL_NAME)
    mat.diffuse_color = (*COL_STRAW, 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (700, 0)
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = COLOR_ATTR
    attr.attribute_type = "GEOMETRY"
    attr.location = (-700, 100)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1100, -200)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (300.0, 300.0, 24.0)  # 縦に引き伸ばした筋
    mapping.location = (-900, -200)
    nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])
    tex = nt.nodes.new("ShaderNodeTexNoise")
    tex.inputs["Detail"].default_value = 4.0
    tex.location = (-700, -200)
    nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (0.78, 0.78, 0.78, 1.0)
    ramp.color_ramp.elements[1].position = 0.65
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
    bsdf.inputs["Roughness"].default_value = 0.55
    nt.links.new(color, bsdf.inputs["Base Color"])
    trans = nt.nodes.new("ShaderNodeBsdfTranslucent")
    trans.location = (100, -250)
    nt.links.new(color, trans.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (450, 0)
    mix.inputs["Fac"].default_value = 0.25
    nt.links.new(bsdf.outputs["BSDF"], mix.inputs[1])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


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
    ("形", ("height", "blade_count", "blade_width", "spread", "base_radius", "length_variation")),
    ("しなり", ("droop", "twist", "fold", "segments")),
    ("色", ("green", "tip_dry", "dead_ratio")),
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
    cam.location = (h * 0.9, -h * 2.2, h * 0.75)
    target = Vector((0, 0, h * 0.3))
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

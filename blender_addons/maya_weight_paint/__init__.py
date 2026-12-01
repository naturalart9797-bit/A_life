# SPDX-License-Identifier: GPL-3.0-or-later
"""Maya-style Weight Paint

Maya の "Paint Skin Weights Tool" に近い操作感を Blender のウェイトペイントに持ち込むアドオン。

- インフルエンス(ボーン)リスト: 階層表示 / ロック / 検索 / デフォームボーンのみ表示
- ペイント操作: Replace / Add / Scale / Smooth (Maya と同じ 4 種)
- Value / Opacity / ブラシプロファイル (Gaussian / Soft / Solid)
- Flood (選択頂点 or 全頂点に現在の操作を適用, ロックを考慮して正規化)
- B + ドラッグでブラシサイズ, Shift+B + ドラッグで Value (Maya と同じ感覚)
- U キーでマーキングメニュー風パイメニュー
- Ctrl+Shift+クリックでカーソル下の頂点の最大インフルエンスを選択
- Maya カラーランプ表示 (1.0 は白)
- Mirror / Prune / Normalize / Hammer / Copy & Paste Vertex Weights
"""

bl_info = {
    "name": "Maya-style Weight Paint",
    "author": "A_life",
    "version": (1, 2, 0),
    "blender": (4, 0, 0),
    "location": "3D Viewport > Sidebar (N) > Maya Weights",
    "description": "Maya の Paint Skin Weights Tool 風 UI と操作をウェイトペイントに追加",
    "category": "Rigging",
}

import math
import time

import bpy
from mathutils import Euler, Quaternion, Vector
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy_extras import view3d_utils

# ---------------------------------------------------------------------------
# バージョン差分を吸収するヘルパー
# ---------------------------------------------------------------------------

BRUSH_ASSET_FILE = "brushes/essentials_brushes-mesh_weight.blend/Brush/"
USE_BRUSH_ASSETS = bpy.app.version >= (4, 3, 0)


def _wp(context):
    return context.tool_settings.weight_paint


def _brush(context):
    wp = _wp(context)
    return wp.brush if wp else None


def _ups(context):
    """Unified Paint Settings (5.0 では Paint ごと, それ以前は ToolSettings)。"""
    wp = _wp(context)
    ups = getattr(wp, "unified_paint_settings", None) if wp else None
    if ups is None:
        ups = getattr(context.tool_settings, "unified_paint_settings", None)
    return ups


def _get_param(context, name):
    """name: 'size' / 'weight' / 'strength'"""
    ups = _ups(context)
    if ups is not None and getattr(ups, "use_unified_" + name, False):
        return getattr(ups, name)
    brush = _brush(context)
    if brush is not None:
        return getattr(brush, name)
    return getattr(ups, name) if ups else 0


def _set_param(context, name, value):
    ups = _ups(context)
    brush = _brush(context)
    if ups is not None and getattr(ups, "use_unified_" + name, False):
        setattr(ups, name, value)
    if brush is not None:
        try:
            setattr(brush, name, value)
        except (AttributeError, TypeError):
            pass


def _brush_kind(brush):
    if brush is None:
        return None
    for attr in ("weight_brush_type", "weight_tool"):
        if hasattr(brush, attr):
            return getattr(brush, attr)
    return None


def _activate_brush(context, kind):
    """kind: 'DRAW' or 'BLUR'"""
    if _brush_kind(_brush(context)) == kind:
        return True
    if USE_BRUSH_ASSETS:
        names = {"DRAW": ("Paint", "Draw"), "BLUR": ("Blur",)}[kind]
        for name in names:
            try:
                bpy.ops.brush.asset_activate(
                    asset_library_type="ESSENTIALS",
                    asset_library_identifier="",
                    relative_asset_identifier=BRUSH_ASSET_FILE + name,
                )
                if _brush_kind(_brush(context)) == kind:
                    return True
            except Exception:
                continue
        # 最終手段: 現在のブラシのタイプを直接変更
        brush = _brush(context)
        if brush is not None and hasattr(brush, "weight_brush_type"):
            try:
                brush.weight_brush_type = kind
                return True
            except Exception:
                pass
        return False
    tool = {"DRAW": "builtin_brush.Draw", "BLUR": "builtin_brush.Blur"}[kind]
    try:
        bpy.ops.wm.tool_set_by_id(name=tool)
        return True
    except Exception:
        return False


def _set_falloff(brush, preset):
    for attr in ("curve_distance_falloff_preset", "curve_preset"):
        if hasattr(brush, attr):
            try:
                setattr(brush, attr, preset)
            except Exception:
                pass
            return


def _weight_ramp_owner(context):
    prefs = context.preferences
    for owner in (prefs.view, prefs.edit, prefs.system):
        if hasattr(owner, "weight_color_range"):
            return owner
    return None


def _select_bone(arm_obj, bone_name):
    """インフルエンス選択時にボーンも選択状態にする (4.x / 5.x 両対応)。"""
    bones = arm_obj.data.bones
    bone = bones.get(bone_name)
    if bone is None:
        return
    bones.active = bone
    pose = arm_obj.pose
    for b in bones:
        target = b
        if not hasattr(b, "select") and pose is not None:
            target = pose.bones.get(b.name)
        if target is not None and hasattr(target, "select"):
            try:
                target.select = (b.name == bone_name)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# メッシュ / ウェイト関連のユーティリティ
# ---------------------------------------------------------------------------

def find_armature(obj):
    if obj is None:
        return None
    for mod in obj.modifiers:
        if mod.type == "ARMATURE" and mod.object is not None:
            return mod.object
    if obj.parent is not None and obj.parent.type == "ARMATURE":
        return obj.parent
    return None


def deform_group_indices(obj):
    """デフォームボーンに対応する頂点グループのインデックス集合。アーマチュアが無ければ全グループ。"""
    arm = find_armature(obj)
    if arm is None:
        return {vg.index for vg in obj.vertex_groups}
    names = {b.name for b in arm.data.bones if b.use_deform}
    return {vg.index for vg in obj.vertex_groups if vg.name in names}


def selected_vertex_indices(obj):
    """ウェイトペイントの頂点/面マスク, もしくは編集モードの選択頂点。マスク無しなら None。"""
    me = obj.data
    if obj.mode == "EDIT":
        obj.update_from_editmode()
        return [v.index for v in me.vertices if v.select]
    if me.use_paint_mask_vertex:
        return [v.index for v in me.vertices if v.select]
    if me.use_paint_mask:
        idx = set()
        for p in me.polygons:
            if p.select:
                idx.update(p.vertices)
        return sorted(idx)
    return None


class object_data_mode:
    """編集モードの場合は一時的にオブジェクトモードに切り替えて頂点グループを書き換える。"""

    def __init__(self, obj):
        self.obj = obj
        self.was_edit = False

    def __enter__(self):
        if self.obj.mode == "EDIT":
            self.was_edit = True
            bpy.ops.object.mode_set(mode="OBJECT")
        return self

    def __exit__(self, *exc):
        if self.was_edit:
            bpy.ops.object.mode_set(mode="EDIT")
        self.obj.data.update()
        return False


def vertex_weights(v, groups):
    return {g.group: g.weight for g in v.groups if g.group in groups}


def write_weights(obj, vidx, weights, groups):
    """groups に含まれるグループについて vidx の重みを weights で上書き (0 は削除)。"""
    vgs = obj.vertex_groups
    current = vertex_weights(obj.data.vertices[vidx], groups)
    for gi in current:
        if weights.get(gi, 0.0) <= 1e-6:
            vgs[gi].remove([vidx])
    for gi, w in weights.items():
        if w > 1e-6:
            vgs[gi].add([vidx], min(w, 1.0), "REPLACE")


def set_weight_normalized(obj, vidx, gidx, new_w, deform, locked, normalize):
    """Maya と同様, アクティブの値を変えた分を他の(ロックされていない)インフルエンスへ比例配分する。"""
    v = obj.data.vertices[vidx]
    weights = vertex_weights(v, deform | {gidx})
    new_w = max(0.0, min(1.0, new_w))
    if not normalize or gidx not in deform:
        weights[gidx] = new_w
        write_weights(obj, vidx, weights, deform | {gidx})
        return
    locked_sum = sum(w for g, w in weights.items() if g in locked and g != gidx)
    avail = max(0.0, 1.0 - locked_sum)
    new_w = min(new_w, avail)
    others = {g: w for g, w in weights.items() if g != gidx and g not in locked}
    other_sum = sum(others.values())
    remain = avail - new_w
    if other_sum > 1e-8:
        scale = remain / other_sum
        for g, w in others.items():
            weights[g] = w * scale
    weights[gidx] = new_w
    write_weights(obj, vidx, weights, deform | {gidx})


def mesh_adjacency(me):
    adj = [set() for _ in range(len(me.vertices))]
    for e in me.edges:
        a, b = e.vertices
        adj[a].add(b)
        adj[b].add(a)
    return adj


# ---------------------------------------------------------------------------
# 設定 (Scene に保存)
# ---------------------------------------------------------------------------

OPERATIONS = [
    ("REPLACE", "Replace", "値で置き換え (Maya: Replace)", "BRUSH_DATA", 0),
    ("ADD", "Add", "値を加算 (Maya: Add)", "ADD", 1),
    ("SCALE", "Scale", "値で乗算 (Maya: Scale)", "FULLSCREEN_ENTER", 2),
    ("SMOOTH", "Smooth", "周囲と平均化 (Maya: Smooth)", "MOD_SMOOTH", 3),
]
OP_TO_BLEND = {"REPLACE": "MIX", "ADD": "ADD", "SCALE": "MUL"}

PROFILES = [
    ("GAUSSIAN", "Gaussian", "ガウス (なめらかな減衰)", "SMOOTHCURVE", 0),
    ("SOFT", "Soft", "ソフト", "SPHERECURVE", 1),
    ("SOLID", "Solid", "減衰なし", "NOCURVE", 2),
]
PROFILE_TO_PRESET = {"GAUSSIAN": "SMOOTH", "SOFT": "SPHERE", "SOLID": "CONSTANT"}


def apply_brush_settings(context, switch_brush=True):
    """現在の Maya 設定を Blender のブラシへ反映する。"""
    if context.mode != "PAINT_WEIGHT":
        return
    s = context.scene.maya_wp
    if switch_brush:
        _activate_brush(context, "BLUR" if s.operation == "SMOOTH" else "DRAW")
    brush = _brush(context)
    if brush is None:
        return
    if s.operation in OP_TO_BLEND:
        try:
            brush.blend = OP_TO_BLEND[s.operation]
        except Exception:
            pass
    _set_param(context, "weight", s.value)
    _set_param(context, "strength", s.opacity)
    _set_falloff(brush, PROFILE_TO_PRESET[s.profile])


# Maya 風カラーランプ: 0 = 黒 → 青 → 水色 → 緑 → 黄 → 赤, 完全な 1.0 だけ白
COLOR_RAMP_STOPS = [
    (0.0, (0.0, 0.0, 0.0, 1)),
    (0.01, (0.0, 0.0, 0.6, 1)),
    (0.25, (0.0, 0.6, 1.0, 1)),
    (0.5, (0.0, 1.0, 0.0, 1)),
    (0.75, (1.0, 1.0, 0.0, 1)),
    (0.999, (1.0, 0.0, 0.0, 1)),
    (1.0, (1.0, 1.0, 1.0, 1)),
]


def apply_color_ramp(context=None):
    """ウェイト表示を Maya 風カラーランプにする (1.0 は白)。"""
    context = context or bpy.context
    owner = _weight_ramp_owner(context)
    if owner is None:
        return
    owner.use_weight_color_range = True
    ramp = owner.weight_color_range
    ramp.interpolation = "LINEAR"
    els = ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    els[0].position, els[0].color = COLOR_RAMP_STOPS[0]
    for pos, col in COLOR_RAMP_STOPS[1:]:
        els.new(pos).color = col


def _upd_brush(self, context):
    apply_brush_settings(context, switch_brush=True)


def _upd_params(self, context):
    apply_brush_settings(context, switch_brush=False)


def _upd_zero(self, context):
    context.tool_settings.vertex_group_user = "ACTIVE" if self.show_zero else "NONE"


# ---------------------------------------------------------------------------
# Pose Test (塗りながらボーンを回して確認)
# ---------------------------------------------------------------------------

AXES = [("X", "X", "ボーンのローカル X 軸"), ("Y", "Y", "ボーンのローカル Y 軸 (ねじり)"),
        ("Z", "Z", "ボーンのローカル Z 軸")]
AXIS_VEC = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}


def active_pose_bone(context=None):
    """アクティブなインフルエンスに対応するポーズボーン -> (armature, pose_bone)"""
    context = context or bpy.context
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return None, None
    arm = find_armature(obj)
    vg = obj.vertex_groups.active
    if arm is None or vg is None or arm.pose is None:
        return arm, None
    return arm, arm.pose.bones.get(vg.name)


def get_rot_quat(pb):
    mode = pb.rotation_mode
    if mode == "QUATERNION":
        return pb.rotation_quaternion.copy()
    if mode == "AXIS_ANGLE":
        a = pb.rotation_axis_angle
        return Quaternion(Vector((a[1], a[2], a[3])), a[0])
    return pb.rotation_euler.to_quaternion()


def set_rot_quat(pb, q):
    mode = pb.rotation_mode
    if mode == "QUATERNION":
        pb.rotation_quaternion = q
    elif mode == "AXIS_ANGLE":
        axis, angle = q.to_axis_angle()
        pb.rotation_axis_angle = (angle, axis[0], axis[1], axis[2])
    else:
        pb.rotation_euler = q.to_euler(mode, pb.rotation_euler)


def _test_rot_get(i):
    _arm, pb = active_pose_bone()
    if pb is None:
        return 0.0
    if pb.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
        return get_rot_quat(pb).to_euler("XYZ")[i]
    return pb.rotation_euler[i]


def _test_rot_set(i, value):
    _arm, pb = active_pose_bone()
    if pb is None:
        return
    if pb.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
        e = get_rot_quat(pb).to_euler("XYZ")
        e[i] = value
        set_rot_quat(pb, e.to_quaternion())
    else:
        pb.rotation_euler[i] = value


def _redraw_views():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# 自動スイングの状態 (タイマーで更新)
_FLEX = {}


def _flex_bone():
    arm = bpy.data.objects.get(_FLEX.get("arm", ""))
    if arm is None or arm.pose is None:
        return None, None
    return arm, arm.pose.bones.get(_FLEX.get("bone", ""))


def _flex_restore():
    _arm, pb = _flex_bone()
    if pb is not None and "base" in _FLEX:
        set_rot_quat(pb, _FLEX["base"])


def flex_stop():
    if bpy.app.timers.is_registered(_flex_tick):
        bpy.app.timers.unregister(_flex_tick)
    if _FLEX:
        _flex_restore()
        _FLEX.clear()
        _redraw_views()


def flex_start(context):
    arm, pb = active_pose_bone(context)
    if pb is None:
        return False
    flex_stop()
    _FLEX.update(arm=arm.name, bone=pb.name, mesh=context.active_object.name,
                 scene=context.scene.name, base=get_rot_quat(pb), t0=time.monotonic())
    bpy.app.timers.register(_flex_tick, first_interval=0.0)
    return True


def _flex_tick():
    try:
        scene = bpy.data.scenes.get(_FLEX.get("scene", ""))
        mesh = bpy.data.objects.get(_FLEX.get("mesh", ""))
        arm, pb = _flex_bone()
        if scene is None or mesh is None or pb is None:
            _FLEX.clear()
            return None
        s = scene.maya_wp
        vg = mesh.vertex_groups.active
        if s.flex_follow and vg is not None and vg.name != pb.name and vg.name in arm.pose.bones:
            set_rot_quat(pb, _FLEX["base"])
            pb = arm.pose.bones[vg.name]
            _FLEX.update(bone=pb.name, base=get_rot_quat(pb))
        phase = 2.0 * math.pi * (time.monotonic() - _FLEX["t0"]) / s.flex_period
        if s.flex_mode == "ONE":
            angle = s.flex_angle * (0.5 - 0.5 * math.cos(phase))
        else:
            angle = s.flex_angle * math.sin(phase)
        set_rot_quat(pb, _FLEX["base"] @ Quaternion(AXIS_VEC[s.test_axis], angle))
        _redraw_views()
        return 1.0 / 30.0
    except Exception:
        _FLEX.clear()
        return None


class MAYAWP_Settings(bpy.types.PropertyGroup):
    operation: EnumProperty(name="Paint Operation", items=OPERATIONS, default="REPLACE", update=_upd_brush)
    value: FloatProperty(name="Value", min=0.0, max=1.0, default=1.0, precision=3, update=_upd_params)
    opacity: FloatProperty(name="Opacity", min=0.0, max=1.0, default=1.0, precision=3, update=_upd_params)
    profile: EnumProperty(name="Profile", items=PROFILES, default="GAUSSIAN", update=_upd_brush)
    show_zero: BoolProperty(name="Show Zero Weights (Black)", default=False, update=_upd_zero)
    show_all_groups: BoolProperty(name="Show Non-Deform Groups", default=False,
                                  description="デフォームボーン以外の頂点グループも表示")
    hierarchy: BoolProperty(name="Hierarchy", default=True, description="ボーン階層順でツリー表示")
    prune_threshold: FloatProperty(name="Prune Below", min=0.0, max=1.0, default=0.01, precision=3)
    max_influences: IntProperty(name="Max Influences", min=1, max=32, default=4)

    # --- Pose Test -------------------------------------------------------
    test_axis: EnumProperty(name="Axis", items=AXES, default="X",
                            description="テスト回転 / 自動スイングの軸 (ボーンのローカル軸)")
    flex_angle: FloatProperty(name="Angle", default=math.radians(90), min=0.0, max=math.radians(180),
                              subtype="ANGLE", description="自動スイングの角度")
    flex_period: FloatProperty(name="Period", default=2.0, min=0.2, max=20.0, unit="TIME_ABSOLUTE",
                               description="自動スイング 1 往復の秒数")
    flex_mode: EnumProperty(name="Swing", items=[
        ("ONE", "0 → Angle", "ヒジやヒザのように片側に曲げる"),
        ("BOTH", "± Angle", "両側に振る (肩, 首など)"),
    ], default="ONE")
    flex_follow: BoolProperty(name="Follow Active Influence", default=True,
                              description="インフルエンスを切り替えたらスイングするボーンも切り替える")
    test_rot_x: FloatProperty(name="X", subtype="ANGLE", get=lambda s: _test_rot_get(0),
                              set=lambda s, v: _test_rot_set(0, v), soft_min=-math.pi, soft_max=math.pi)
    test_rot_y: FloatProperty(name="Y", subtype="ANGLE", get=lambda s: _test_rot_get(1),
                              set=lambda s, v: _test_rot_set(1, v), soft_min=-math.pi, soft_max=math.pi)
    test_rot_z: FloatProperty(name="Z", subtype="ANGLE", get=lambda s: _test_rot_get(2),
                              set=lambda s, v: _test_rot_set(2, v), soft_min=-math.pi, soft_max=math.pi)


# インフルエンスリスト用のアクティブインデックス (選択時にボーンも同期)
def _get_active_index(self):
    return self.vertex_groups.active_index


def _set_active_index(self, value):
    if not (0 <= value < len(self.vertex_groups)):
        return
    self.vertex_groups.active_index = value
    arm = find_armature(self)
    if arm is not None:
        _select_bone(arm, self.vertex_groups[value].name)


# ---------------------------------------------------------------------------
# インフルエンスリスト
# ---------------------------------------------------------------------------

def _bone_order(arm):
    order = {}

    def walk(bone, depth):
        order[bone.name] = (len(order), depth)
        for c in bone.children:
            walk(c, depth + 1)

    for b in arm.data.bones:
        if b.parent is None:
            walk(b, 0)
    return order


class MAYAWP_UL_influences(bpy.types.UIList):
    _depth = {}

    def draw_item(self, context, layout, data, item, icon, active_data, active_prop, index):
        depth = self._depth.get(item.name, 0) if context.scene.maya_wp.hierarchy else 0
        row = layout.row(align=True)
        if depth:
            sub = row.row()
            sub.ui_units_x = min(depth, 12) * 0.6
            sub.label(text="")
        is_bone = item.name in self._depth
        row.prop(item, "name", text="", emboss=False, icon="BONE_DATA" if is_bone else "GROUP_VERTEX")
        row.prop(item, "lock_weight", text="", emboss=False,
                 icon="LOCKED" if item.lock_weight else "UNLOCKED")

    def filter_items(self, context, data, propname):
        vgroups = getattr(data, propname)
        s = context.scene.maya_wp
        helper = bpy.types.UI_UL_list
        flags = [self.bitflag_filter_item] * len(vgroups)
        if self.filter_name:
            flags = helper.filter_items_by_name(self.filter_name, self.bitflag_filter_item, vgroups, "name")
            if not flags:
                flags = [0] * len(vgroups)

        arm = find_armature(data)
        order = _bone_order(arm) if arm else {}
        deform = {b.name for b in arm.data.bones if b.use_deform} if arm else None
        MAYAWP_UL_influences._depth = {n: d for n, (_, d) in order.items()}

        if deform is not None and not s.show_all_groups:
            for i, vg in enumerate(vgroups):
                if vg.name not in deform:
                    flags[i] = 0

        neworder = []
        if self.use_filter_sort_alpha:
            neworder = helper.sort_items_by_name(vgroups, "name")
        elif s.hierarchy and order:
            big = len(order)
            keys = [(order[vg.name][0] if vg.name in order else big + i) for i, vg in enumerate(vgroups)]
            ranked = sorted(range(len(vgroups)), key=lambda i: keys[i])
            neworder = [0] * len(vgroups)
            for new_pos, i in enumerate(ranked):
                neworder[i] = new_pos
        return flags, neworder


# ---------------------------------------------------------------------------
# オペレーター
# ---------------------------------------------------------------------------

def _mesh_poll(context):
    obj = context.active_object
    return obj is not None and obj.type == "MESH"


class MAYAWP_OT_enter(bpy.types.Operator):
    """Maya の Paint Skin Weights Tool のようにウェイトペイントを開始 (アーマチュアも同時選択)"""
    bl_idname = "maya_wp.enter"
    bl_label = "Paint Skin Weights"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context)

    def execute(self, context):
        obj = context.active_object
        arm = find_armature(obj)
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if arm is not None:
            for o in context.selected_objects:
                o.select_set(False)
            arm.hide_set(False)
            arm.select_set(True)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        ts = context.tool_settings
        ts.use_auto_normalize = True
        apply_color_ramp(context)
        s = context.scene.maya_wp
        ts.vertex_group_user = "ACTIVE" if s.show_zero else "NONE"
        apply_brush_settings(context, switch_brush=True)
        if obj.vertex_groups.active is not None and arm is not None:
            _select_bone(arm, obj.vertex_groups.active.name)
        return {"FINISHED"}


class MAYAWP_OT_set_operation(bpy.types.Operator):
    """ペイント操作を切り替え"""
    bl_idname = "maya_wp.set_operation"
    bl_label = "Set Paint Operation"
    bl_options = {"REGISTER", "UNDO"}
    operation: EnumProperty(items=OPERATIONS)

    def execute(self, context):
        context.scene.maya_wp.operation = self.operation
        return {"FINISHED"}


class MAYAWP_OT_set_value(bpy.types.Operator):
    """Value を設定"""
    bl_idname = "maya_wp.set_value"
    bl_label = "Set Value"
    bl_options = {"REGISTER", "UNDO"}
    value: FloatProperty(min=0.0, max=1.0)

    def execute(self, context):
        context.scene.maya_wp.value = self.value
        return {"FINISHED"}


class MAYAWP_OT_flood(bpy.types.Operator):
    """現在の操作と値を, 選択頂点 (マスク無しなら全頂点) のアクティブインフルエンスに適用"""
    bl_idname = "maya_wp.flood"
    bl_label = "Flood"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return _mesh_poll(context) and obj.vertex_groups.active is not None

    def execute(self, context):
        obj = context.active_object
        s = context.scene.maya_wp
        vg = obj.vertex_groups.active
        if vg.lock_weight:
            self.report({"WARNING"}, f"'{vg.name}' はロックされています")
            return {"CANCELLED"}
        sel = selected_vertex_indices(obj)
        with object_data_mode(obj):
            me = obj.data
            targets = sel if sel is not None else range(len(me.vertices))
            if s.operation == "SMOOTH":
                self._smooth(obj, targets, vg.index, s.opacity, context)
            else:
                deform = deform_group_indices(obj)
                locked = {g.index for g in obj.vertex_groups if g.lock_weight}
                normalize = context.tool_settings.use_auto_normalize
                op, val, opa = s.operation, s.value, s.opacity
                gi = vg.index
                for vi in targets:
                    v = me.vertices[vi]
                    cur = 0.0
                    for g in v.groups:
                        if g.group == gi:
                            cur = g.weight
                            break
                    if op == "REPLACE":
                        new = cur + (val - cur) * opa
                    elif op == "ADD":
                        new = cur + val * opa
                    else:  # SCALE
                        new = cur * (1.0 + (val - 1.0) * opa)
                    set_weight_normalized(obj, vi, gi, new, deform, locked, normalize)
        return {"FINISHED"}

    def _smooth(self, obj, targets, gi, factor, context):
        me = obj.data
        adj = mesh_adjacency(me)
        deform = deform_group_indices(obj)
        locked = {g.index for g in obj.vertex_groups if g.lock_weight}
        normalize = context.tool_settings.use_auto_normalize

        def w_of(vi):
            for g in me.vertices[vi].groups:
                if g.group == gi:
                    return g.weight
            return 0.0

        snapshot = {vi: w_of(vi) for vi in range(len(me.vertices))}
        for vi in targets:
            nb = adj[vi]
            if not nb:
                continue
            avg = sum(snapshot[n] for n in nb) / len(nb)
            new = snapshot[vi] + (avg - snapshot[vi]) * factor
            set_weight_normalized(obj, vi, gi, new, deform, locked, normalize)


class MAYAWP_OT_brush_drag(bpy.types.Operator):
    """キーを押したままドラッグでブラシサイズ / Value を変更 (Maya の B / N ドラッグ)"""
    bl_idname = "maya_wp.brush_drag"
    bl_label = "Brush Drag Adjust"
    bl_options = {"REGISTER", "UNDO", "BLOCKING"}
    mode: EnumProperty(items=[("SIZE", "Size", ""), ("VALUE", "Value", ""), ("OPACITY", "Opacity", "")])

    def invoke(self, context, event):
        self.key = event.type
        self.start_x = event.mouse_x
        if self.mode == "SIZE":
            self.start = _get_param(context, "size")
        elif self.mode == "VALUE":
            self.start = context.scene.maya_wp.value
        else:
            self.start = context.scene.maya_wp.opacity
        self._header(context)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _header(self, context):
        s = context.scene.maya_wp
        if self.mode == "SIZE":
            txt = f"Brush Size: {_get_param(context, 'size')} px"
        elif self.mode == "VALUE":
            txt = f"Value: {s.value:.3f}"
        else:
            txt = f"Opacity: {s.opacity:.3f}"
        context.area.header_text_set(txt + "   (ドラッグで調整 / キーを離すと確定 / 右クリック・Esc でキャンセル)")

    def _restore(self, context):
        if self.mode == "SIZE":
            _set_param(context, "size", int(self.start))
        elif self.mode == "VALUE":
            context.scene.maya_wp.value = self.start
        else:
            context.scene.maya_wp.opacity = self.start

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._restore(context)
            context.area.header_text_set(None)
            return {"CANCELLED"}
        if (event.type == self.key and event.value == "RELEASE") or \
                (event.type == "LEFTMOUSE" and event.value == "RELEASE"):
            context.area.header_text_set(None)
            return {"FINISHED"}
        if event.type == "MOUSEMOVE":
            dx = event.mouse_x - self.start_x
            if self.mode == "SIZE":
                _set_param(context, "size", int(max(1, min(5000, self.start + dx))))
            elif self.mode == "VALUE":
                context.scene.maya_wp.value = max(0.0, min(1.0, self.start + dx / 300.0))
            else:
                context.scene.maya_wp.opacity = max(0.0, min(1.0, self.start + dx / 300.0))
            self._header(context)
            context.area.tag_redraw()
        return {"RUNNING_MODAL"}


class MAYAWP_OT_pick_influence(bpy.types.Operator):
    """カーソル下の頂点で最もウェイトの大きいインフルエンスを選択"""
    bl_idname = "maya_wp.pick_influence"
    bl_label = "Pick Influence Under Cursor"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and context.area and context.area.type == "VIEW_3D"

    def invoke(self, context, event):
        obj = context.active_object
        region, rv3d = context.region, context.region_data
        if rv3d is None:
            return {"CANCELLED"}
        coord = (event.mouse_region_x, event.mouse_region_y)
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)

        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        inv = eval_obj.matrix_world.inverted()
        o_local = inv @ origin
        d_local = (inv.to_3x3() @ direction).normalized()
        hit, loc, _n, face = eval_obj.ray_cast(o_local, d_local, depsgraph=depsgraph)
        if not hit:
            return {"CANCELLED"}
        eval_me = eval_obj.data
        if face >= len(eval_me.polygons):
            return {"CANCELLED"}
        poly = eval_me.polygons[face]
        vi = min(poly.vertices, key=lambda i: (eval_me.vertices[i].co - loc).length)
        if vi >= len(obj.data.vertices):
            return {"CANCELLED"}
        deform = deform_group_indices(obj)
        best = None
        for g in obj.data.vertices[vi].groups:
            if g.group in deform and (best is None or g.weight > best.weight):
                best = g
        if best is None:
            self.report({"INFO"}, "この頂点にはウェイトがありません")
            return {"CANCELLED"}
        obj.maya_wp_active_index = best.group
        name = obj.vertex_groups[best.group].name
        self.report({"INFO"}, f"Influence: {name} ({best.weight:.3f})")
        for area in context.screen.areas:
            area.tag_redraw()
        return {"FINISHED"}


class MAYAWP_OT_lock(bpy.types.Operator):
    """インフルエンスのロック操作"""
    bl_idname = "maya_wp.lock"
    bl_label = "Lock Influences"
    bl_options = {"REGISTER", "UNDO"}
    action: EnumProperty(items=[
        ("LOCK_ALL", "Lock All", ""),
        ("UNLOCK_ALL", "Unlock All", ""),
        ("LOCK_OTHERS", "Lock Others", "アクティブ以外をロック"),
        ("INVERT", "Invert", ""),
    ])

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context)

    def execute(self, context):
        obj = context.active_object
        active = obj.vertex_groups.active_index
        for vg in obj.vertex_groups:
            if self.action == "LOCK_ALL":
                vg.lock_weight = True
            elif self.action == "UNLOCK_ALL":
                vg.lock_weight = False
            elif self.action == "LOCK_OTHERS":
                vg.lock_weight = vg.index != active
            else:
                vg.lock_weight = not vg.lock_weight
        return {"FINISHED"}


class MAYAWP_OT_mirror(bpy.types.Operator):
    """Mirror Skin Weights (X 軸, 全インフルエンス, 左右の名前を入れ替え)"""
    bl_idname = "maya_wp.mirror"
    bl_label = "Mirror Skin Weights"
    bl_options = {"REGISTER", "UNDO"}
    use_topology: BoolProperty(name="Topology Mirror", default=False)

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and len(context.active_object.vertex_groups) > 0

    def execute(self, context):
        bpy.ops.object.vertex_group_mirror(
            mirror_weights=True, flip_group_names=True, all_groups=True, use_topology=self.use_topology)
        return {"FINISHED"}


class MAYAWP_OT_prune(bpy.types.Operator):
    """Prune Small Weights: しきい値未満のウェイトを削除して正規化"""
    bl_idname = "maya_wp.prune"
    bl_label = "Prune Small Weights"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and len(context.active_object.vertex_groups) > 0

    def execute(self, context):
        s = context.scene.maya_wp
        bpy.ops.object.vertex_group_clean(group_select_mode="BONE_DEFORM", limit=s.prune_threshold, keep_single=True)
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="BONE_DEFORM", lock_active=False)
        return {"FINISHED"}


class MAYAWP_OT_limit(bpy.types.Operator):
    """Max Influences: 1 頂点あたりのインフルエンス数を制限して正規化"""
    bl_idname = "maya_wp.limit"
    bl_label = "Limit Influences"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and len(context.active_object.vertex_groups) > 0

    def execute(self, context):
        s = context.scene.maya_wp
        bpy.ops.object.vertex_group_limit_total(group_select_mode="BONE_DEFORM", limit=s.max_influences)
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="BONE_DEFORM", lock_active=False)
        return {"FINISHED"}


class MAYAWP_OT_normalize(bpy.types.Operator):
    """Normalize Weights: 全頂点のデフォームウェイト合計を 1 にする (ロック尊重)"""
    bl_idname = "maya_wp.normalize"
    bl_label = "Normalize Weights"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and len(context.active_object.vertex_groups) > 0

    def execute(self, context):
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="BONE_DEFORM", lock_active=False)
        return {"FINISHED"}


class MAYAWP_OT_hammer(bpy.types.Operator):
    """Hammer Skin Weights: 選択頂点のウェイトを周囲の頂点の平均で置き換え"""
    bl_idname = "maya_wp.hammer"
    bl_label = "Hammer Skin Weights"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context)

    def execute(self, context):
        obj = context.active_object
        sel = selected_vertex_indices(obj)
        if not sel:
            self.report({"WARNING"}, "頂点を選択してください (編集モード or 頂点マスク)")
            return {"CANCELLED"}
        with object_data_mode(obj):
            me = obj.data
            adj = mesh_adjacency(me)
            deform = deform_group_indices(obj)
            sel_set = set(sel)
            snapshot = {vi: vertex_weights(me.vertices[vi], deform) for vi in range(len(me.vertices))}
            for vi in sel:
                nb = [n for n in adj[vi] if n not in sel_set] or list(adj[vi])
                if not nb:
                    continue
                acc = {}
                for n in nb:
                    for g, w in snapshot[n].items():
                        acc[g] = acc.get(g, 0.0) + w
                total = sum(acc.values())
                if total <= 1e-8:
                    continue
                write_weights(obj, vi, {g: w / total for g, w in acc.items()}, deform)
        return {"FINISHED"}


_COPY_BUFFER = {}


class MAYAWP_OT_copy_weights(bpy.types.Operator):
    """Copy Vertex Weights: 選択頂点の平均ウェイトをコピー"""
    bl_idname = "maya_wp.copy_weights"
    bl_label = "Copy Vertex Weights"

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context)

    def execute(self, context):
        obj = context.active_object
        sel = selected_vertex_indices(obj)
        if not sel:
            self.report({"WARNING"}, "コピー元の頂点を選択してください")
            return {"CANCELLED"}
        deform = deform_group_indices(obj)
        acc = {}
        for vi in sel:
            for g, w in vertex_weights(obj.data.vertices[vi], deform).items():
                name = obj.vertex_groups[g].name
                acc[name] = acc.get(name, 0.0) + w
        _COPY_BUFFER.clear()
        _COPY_BUFFER.update({k: v / len(sel) for k, v in acc.items()})
        self.report({"INFO"}, f"{len(_COPY_BUFFER)} influences copied")
        return {"FINISHED"}


class MAYAWP_OT_paste_weights(bpy.types.Operator):
    """Paste Vertex Weights: コピーしたウェイトを選択頂点に貼り付け (グループ名で対応)"""
    bl_idname = "maya_wp.paste_weights"
    bl_label = "Paste Vertex Weights"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and bool(_COPY_BUFFER)

    def execute(self, context):
        obj = context.active_object
        sel = selected_vertex_indices(obj)
        if not sel:
            self.report({"WARNING"}, "貼り付け先の頂点を選択してください")
            return {"CANCELLED"}
        with object_data_mode(obj):
            weights = {}
            for name, w in _COPY_BUFFER.items():
                vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                weights[vg.index] = w
            deform = deform_group_indices(obj) | set(weights)
            for vi in sel:
                write_weights(obj, vi, weights, deform)
        return {"FINISHED"}


class MAYAWP_OT_test_rotate(bpy.types.Operator):
    """アクティブなインフルエンスのボーンをマウスで回してウェイトを確認 (X/Y/Z で軸切替, Ctrl で 5° スナップ)"""
    bl_idname = "maya_wp.test_rotate"
    bl_label = "Test Rotate Bone"
    bl_options = {"REGISTER", "BLOCKING"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and active_pose_bone(context)[1] is not None

    def invoke(self, context, event):
        if _FLEX:
            flex_stop()
        _arm, pb = active_pose_bone(context)
        self.bone = pb.name
        self.start_q = get_rot_quat(pb)
        self.start_x = event.mouse_x
        self.axis = context.scene.maya_wp.test_axis
        self.angle = 0.0
        self._header(context)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _pb(self, context):
        arm = find_armature(context.active_object)
        return arm.pose.bones.get(self.bone) if arm else None

    def _apply(self, context):
        pb = self._pb(context)
        if pb is not None:
            set_rot_quat(pb, self.start_q @ Quaternion(AXIS_VEC[self.axis], self.angle))

    def _header(self, context):
        context.area.header_text_set(
            f"Test Rotate [{self.bone}]  軸: {self.axis}  角度: {math.degrees(self.angle):.1f}°"
            "   (左右ドラッグ / X Y Z: 軸 / Ctrl: 5°スナップ / クリック・Enter: 確定 / 右クリック・Esc: 戻す)")

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self.angle = 0.0
            self._apply(context)
            context.area.header_text_set(None)
            return {"CANCELLED"}
        if event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            context.area.header_text_set(None)
            return {"FINISHED"}
        if event.type in {"X", "Y", "Z"} and event.value == "PRESS":
            self.axis = event.type
            context.scene.maya_wp.test_axis = event.type
        if event.type in {"MOUSEMOVE", "X", "Y", "Z", "LEFT_CTRL", "RIGHT_CTRL"}:
            angle = (event.mouse_x - self.start_x) * 0.01
            if event.ctrl:
                step = math.radians(5)
                angle = round(angle / step) * step
            self.angle = angle
            self._apply(context)
            self._header(context)
            context.area.tag_redraw()
        return {"RUNNING_MODAL"}


class MAYAWP_OT_reset_pose(bpy.types.Operator):
    """テスト用に回したボーンを元に戻す"""
    bl_idname = "maya_wp.reset_pose"
    bl_label = "Reset Pose"
    bl_options = {"REGISTER"}
    all_bones: BoolProperty(name="All Bones", default=False)

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and find_armature(context.active_object) is not None

    def execute(self, context):
        flex_stop()
        arm, pb = active_pose_bone(context)
        bones = list(arm.pose.bones) if self.all_bones else ([pb] if pb else [])
        for b in bones:
            b.rotation_quaternion = (1, 0, 0, 0)
            b.rotation_euler = (0, 0, 0)
            b.rotation_axis_angle = (0, 0, 1, 0)
            if self.all_bones:
                b.location = (0, 0, 0)
                b.scale = (1, 1, 1)
        _redraw_views()
        return {"FINISHED"}


class MAYAWP_OT_flex(bpy.types.Operator):
    """自動スイング: アクティブなボーンを往復させながら塗れる (もう一度押すと停止して元に戻す)"""
    bl_idname = "maya_wp.flex"
    bl_label = "Auto Swing"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return bool(_FLEX) or (_mesh_poll(context) and active_pose_bone(context)[1] is not None)

    def execute(self, context):
        if _FLEX:
            flex_stop()
        elif not flex_start(context):
            self.report({"WARNING"}, "アクティブなインフルエンスに対応するボーンがありません")
            return {"CANCELLED"}
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

class MAYAWP_PT_main(bpy.types.Panel):
    bl_label = "Paint Skin Weights"
    bl_idname = "MAYAWP_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Maya Weights"

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context)

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        s = context.scene.maya_wp
        if context.mode != "PAINT_WEIGHT":
            layout.operator("maya_wp.enter", icon="BRUSH_DATA")
            arm = find_armature(obj)
            if arm is None:
                layout.label(text="Armature モディファイアがありません", icon="INFO")
            return

        # --- Influences -----------------------------------------------------
        box = layout.box()
        row = box.row()
        row.label(text="Influences", icon="ARMATURE_DATA")
        row.prop(s, "hierarchy", text="", icon="OUTLINER")
        row.prop(s, "show_all_groups", text="", icon="GROUP_VERTEX")
        box.template_list("MAYAWP_UL_influences", "", obj, "vertex_groups", obj,
                          "maya_wp_active_index", rows=10)
        row = box.row(align=True)
        row.operator("maya_wp.lock", text="Lock All", icon="LOCKED").action = "LOCK_ALL"
        row.operator("maya_wp.lock", text="Unlock All", icon="UNLOCKED").action = "UNLOCK_ALL"
        row = box.row(align=True)
        row.operator("maya_wp.lock", text="Lock Others").action = "LOCK_OTHERS"
        row.operator("maya_wp.lock", text="Invert").action = "INVERT"
        box.operator("maya_wp.pick_influence", text="Pick Under Cursor (Ctrl+Shift+Click)", icon="EYEDROPPER")

        # --- Paint Weights -------------------------------------------------
        box = layout.box()
        box.label(text="Paint Weights", icon="BRUSH_DATA")
        col = box.column(align=True)
        col.label(text="Paint Operation:")
        grid = col.grid_flow(columns=2, align=True)
        for ident, name, _d, ic, _n in OPERATIONS:
            grid.prop_enum(s, "operation", ident, text=name, icon=ic)

        col = box.column()
        col.label(text="Profile:")
        col.row(align=True).prop(s, "profile", expand=True)

        col = box.column(align=True)
        sub = col.column(align=True)
        sub.enabled = s.operation != "SMOOTH"
        sub.prop(s, "value", slider=True)
        row = sub.row(align=True)
        for v in (0.0, 0.25, 0.5, 0.75, 1.0):
            row.operator("maya_wp.set_value", text=f"{v:g}").value = v
        col.separator()
        col.prop(s, "opacity", slider=True)

        brush = _brush(context)
        ups = _ups(context)
        if brush is not None:
            src = ups if (ups is not None and ups.use_unified_size) else brush
            box.prop(src, "size", text="Brush Size (B+Drag)")

        box.operator("maya_wp.flood", text="Flood", icon="MOD_FLUIDSIM")

        # --- Display -------------------------------------------------------
        box = layout.box()
        box.label(text="Display", icon="HIDE_OFF")
        box.prop(s, "show_zero")
        box.prop(context.tool_settings, "use_auto_normalize", text="Normalize Weights (Interactive)")
        me = obj.data
        row = box.row(align=True)
        row.prop(me, "use_paint_mask_vertex", text="Vertex Mask", toggle=True)
        row.prop(me, "use_paint_mask", text="Face Mask", toggle=True)
        row = box.row(align=True)
        row.prop(me, "use_mirror_x", text="Mirror X", toggle=True)

        # --- Pose Test -----------------------------------------------------
        arm, pb = active_pose_bone(context)
        box = layout.box()
        box.label(text="Pose Test", icon="POSE_HLT")
        if arm is None:
            box.label(text="Armature がありません", icon="INFO")
            return
        box.row().prop(arm.data, "pose_position", expand=True)
        if pb is None:
            box.label(text="アクティブなインフルエンスにボーンがありません", icon="INFO")
        else:
            box.label(text=pb.name, icon="BONE_DATA")
            col = box.column(align=True)
            col.prop(s, "test_rot_x", text="Rotate X")
            col.prop(s, "test_rot_y", text="Rotate Y")
            col.prop(s, "test_rot_z", text="Rotate Z")
            row = box.row(align=True)
            row.operator("maya_wp.test_rotate", text="Drag Rotate (R)", icon="ORIENTATION_GIMBAL")
            row.operator("maya_wp.reset_pose", text="", icon="LOOP_BACK").all_bones = False
        box.operator("maya_wp.reset_pose", text="Reset All Bones (Alt+R)", icon="ARMATURE_DATA").all_bones = True

        sub = box.box()
        swinging = bool(_FLEX)
        sub.label(text="Auto Swing (Ctrl+R)", icon="ANIM")
        sub.row(align=True).prop(s, "test_axis", expand=True)
        sub.row(align=True).prop(s, "flex_mode", expand=True)
        row = sub.row(align=True)
        row.prop(s, "flex_angle")
        row.prop(s, "flex_period")
        sub.prop(s, "flex_follow")
        sub.operator("maya_wp.flex", text="Stop Swing" if swinging else "Start Swing",
                     icon="PAUSE" if swinging else "PLAY", depress=swinging)


class MAYAWP_PT_tools(bpy.types.Panel):
    bl_label = "Skin Tools"
    bl_idname = "MAYAWP_PT_tools"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Maya Weights"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and context.mode in {"PAINT_WEIGHT", "EDIT_MESH", "OBJECT"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.maya_wp
        col = layout.column(align=True)
        col.operator("maya_wp.mirror", icon="MOD_MIRROR")
        col.operator("maya_wp.hammer", icon="MESH_DATA")
        col.operator("maya_wp.normalize", icon="NORMALIZE_FCURVES")
        col.separator()
        row = col.row(align=True)
        row.operator("maya_wp.copy_weights", text="Copy", icon="COPYDOWN")
        row.operator("maya_wp.paste_weights", text="Paste", icon="PASTEDOWN")
        col.separator()
        row = col.row(align=True)
        row.prop(s, "prune_threshold", text="")
        row.operator("maya_wp.prune", text="Prune")
        row = col.row(align=True)
        row.prop(s, "max_influences", text="")
        row.operator("maya_wp.limit", text="Limit")


class MAYAWP_PT_vertex_weights(bpy.types.Panel):
    """Maya の Component Editor 風: 選択頂点のウェイト一覧 (平均)"""
    bl_label = "Selected Vertex Weights"
    bl_idname = "MAYAWP_PT_vertex_weights"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Maya Weights"
    bl_options = {"DEFAULT_CLOSED"}
    MAX_VERTS = 5000

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and context.mode in {"PAINT_WEIGHT", "EDIT_MESH"}

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        acc, count = {}, 0
        if obj.mode == "EDIT":
            import bmesh
            bm = bmesh.from_edit_mesh(obj.data)
            layer = bm.verts.layers.deform.active
            if layer is not None:
                for v in bm.verts:
                    if v.select:
                        count += 1
                        for g, w in v[layer].items():
                            acc[g] = acc.get(g, 0.0) + w
                        if count >= self.MAX_VERTS:
                            break
        else:
            sel = selected_vertex_indices(obj) or []
            for vi in sel[: self.MAX_VERTS]:
                count += 1
                for g in obj.data.vertices[vi].groups:
                    acc[g.group] = acc.get(g.group, 0.0) + g.weight
        if count == 0:
            layout.label(text="頂点が選択されていません (頂点マスクを使用)")
            return
        layout.label(text=f"{count} vertices (average)")
        col = layout.column(align=True)
        total = 0.0
        for g, w in sorted(acc.items(), key=lambda kv: -kv[1]):
            if g >= len(obj.vertex_groups):
                continue
            avg = w / count
            total += avg
            row = col.row()
            row.label(text=obj.vertex_groups[g].name, icon="BONE_DATA")
            row.label(text=f"{avg:.3f}")
        layout.label(text=f"Total: {total:.3f}")


class MAYAWP_MT_pie(bpy.types.Menu):
    """Maya の U マーキングメニュー風"""
    bl_label = "Paint Skin Weights"
    bl_idname = "MAYAWP_MT_pie"

    def draw(self, context):
        pie = self.layout.menu_pie()
        # 並び: 左, 右, 下, 上, 左上, 右上, 左下, 右下
        pie.operator("maya_wp.set_operation", text="Replace", icon="BRUSH_DATA").operation = "REPLACE"
        pie.operator("maya_wp.set_operation", text="Smooth", icon="MOD_SMOOTH").operation = "SMOOTH"
        pie.operator("maya_wp.flood", text="Flood", icon="MOD_FLUIDSIM")
        pie.operator("maya_wp.set_operation", text="Add", icon="ADD").operation = "ADD"
        pie.operator("maya_wp.set_value", text="Value 0").value = 0.0
        pie.operator("maya_wp.set_value", text="Value 1").value = 1.0
        pie.operator("maya_wp.set_operation", text="Scale", icon="FULLSCREEN_ENTER").operation = "SCALE"
        pie.operator("maya_wp.set_value", text="Value 0.5").value = 0.5


def _draw_object_menu(self, context):
    if _mesh_poll(context):
        self.layout.separator()
        self.layout.operator("maya_wp.enter", icon="BRUSH_DATA")


# ---------------------------------------------------------------------------
# 登録
# ---------------------------------------------------------------------------

classes = (
    MAYAWP_Settings,
    MAYAWP_UL_influences,
    MAYAWP_OT_enter,
    MAYAWP_OT_set_operation,
    MAYAWP_OT_set_value,
    MAYAWP_OT_flood,
    MAYAWP_OT_brush_drag,
    MAYAWP_OT_pick_influence,
    MAYAWP_OT_lock,
    MAYAWP_OT_mirror,
    MAYAWP_OT_prune,
    MAYAWP_OT_limit,
    MAYAWP_OT_normalize,
    MAYAWP_OT_hammer,
    MAYAWP_OT_copy_weights,
    MAYAWP_OT_paste_weights,
    MAYAWP_OT_test_rotate,
    MAYAWP_OT_reset_pose,
    MAYAWP_OT_flex,
    MAYAWP_PT_main,
    MAYAWP_PT_tools,
    MAYAWP_PT_vertex_weights,
    MAYAWP_MT_pie,
)

_keymaps = []


def _register_keymaps():
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is None:
        return
    km = kc.keymaps.new(name="Weight Paint", space_type="EMPTY")

    kmi = km.keymap_items.new("maya_wp.brush_drag", "B", "PRESS")
    kmi.properties.mode = "SIZE"
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.brush_drag", "B", "PRESS", shift=True)
    kmi.properties.mode = "VALUE"
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.brush_drag", "B", "PRESS", ctrl=True)
    kmi.properties.mode = "OPACITY"
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.pick_influence", "LEFTMOUSE", "PRESS", ctrl=True, shift=True)
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("wm.call_menu_pie", "U", "PRESS")
    kmi.properties.name = MAYAWP_MT_pie.bl_idname
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.test_rotate", "R", "PRESS")
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.reset_pose", "R", "PRESS", alt=True)
    kmi.properties.all_bones = True
    _keymaps.append((km, kmi))

    kmi = km.keymap_items.new("maya_wp.flex", "R", "PRESS", ctrl=True)
    _keymaps.append((km, kmi))


def _apply_ramp_deferred():
    try:
        apply_color_ramp()
    except Exception:
        pass
    return None


@bpy.app.handlers.persistent
def _on_load_pre(*_args):
    if bpy.app.timers.is_registered(_flex_tick):
        bpy.app.timers.unregister(_flex_tick)
    _FLEX.clear()


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.maya_wp = PointerProperty(type=MAYAWP_Settings)
    bpy.types.Object.maya_wp_active_index = IntProperty(
        name="Active Influence", get=_get_active_index, set=_set_active_index)
    bpy.types.VIEW3D_MT_object.append(_draw_object_menu)
    bpy.app.handlers.load_pre.append(_on_load_pre)
    bpy.app.timers.register(_apply_ramp_deferred, first_interval=0.1)
    _register_keymaps()


def unregister():
    flex_stop()
    if bpy.app.timers.is_registered(_apply_ramp_deferred):
        bpy.app.timers.unregister(_apply_ramp_deferred)
    try:
        owner = _weight_ramp_owner(bpy.context)
        if owner is not None:
            owner.use_weight_color_range = False
    except Exception:
        pass
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()
    bpy.types.VIEW3D_MT_object.remove(_draw_object_menu)
    del bpy.types.Object.maya_wp_active_index
    del bpy.types.Scene.maya_wp
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

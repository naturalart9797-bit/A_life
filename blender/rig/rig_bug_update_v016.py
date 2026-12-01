"""
bug リグの更新 v016 (bug_v015_rig.blend に実行する)

使い方:
  blender -b bug_v015_rig.blend --python rig_bug_update_v016.py -- bug_v016_rig.blend

やること:
  1. 肩のウェイト: 肩にかぶさっている部分 (clavicle のウェイト) のうち、肩関節より外側を
     upper_arm に少しずつ移す → 腕を上げると肩のかぶさりが腕と一緒に持ち上がり、腕がめり込まない
     (左右とも同じ計算。それ以外のウェイトは触らない)
  2. 頭の IK: head_ik を動かすと首 (neck) が向きを変え、頭は head_ik の向きになる
  3. IK / FK 切り替えパネル: 3D ビューのサイドバー (N) →「Bug Rig」タブ
     スライダーで IK / FK、ボタンで今のポーズを保ったまま切り替え (スナップ)
"""

import bpy
import sys
from mathutils import Vector

V = Vector
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

# 肩: 肩関節 (upper_arm の付け根) からの横方向の距離 s で、upper_arm に移す割合を決める
#   s <= SHOULDER_S0 : 0 (胸側はそのまま)
#   s >= SHOULDER_S1 : SHOULDER_SHARE (外側は 65% が腕と一緒に動く)
SHOULDER_SHARE = 0.65
SHOULDER_S0 = -0.05
SHOULDER_S1 = 0.05

HEAD_IK_LENGTH = 0.25        # head_ik の長さ (首の付け根から後ろ上へ)
UI_TEXT = "bug_rig_ui.py"


def log(*a):
    print("[rig_bug_update_v016]", *a)


arm = bpy.data.objects["bug_rig"]
data = arm.data
body = bpy.data.objects["body_geo"]


def set_mode(obj, mode):
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode=mode)


def smoothstep(a, b, x):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------------------
# 1. 肩のウェイト
# ---------------------------------------------------------------------------
set_mode(arm, "OBJECT")
done = body.get("bug_shoulder_fix", False)
if done:
    log("shoulder weights: already applied, skipped")
else:
    for s, sgn in (("L", 1), ("R", -1)):
        joint = data.bones["upper_arm." + s].head_local
        gc = body.vertex_groups["clavicle." + s]
        gu = body.vertex_groups["upper_arm." + s]
        moved = 0
        for v in body.data.vertices:
            if v.co.x * sgn <= 0:
                continue
            wc = next((g.weight for g in v.groups if g.group == gc.index), 0.0)
            if wc <= 0:
                continue
            f = SHOULDER_SHARE * smoothstep(SHOULDER_S0, SHOULDER_S1, (v.co.x - joint.x) * sgn)
            if f <= 0:
                continue
            wu = next((g.weight for g in v.groups if g.group == gu.index), 0.0)
            gc.add([v.index], wc * (1 - f), "REPLACE")
            gu.add([v.index], wu + wc * f, "REPLACE")
            moved += 1
        log(f"shoulder weights {s}: {moved} verts")
    body["bug_shoulder_fix"] = True     # 2 回実行しても重ねがけしない

# ---------------------------------------------------------------------------
# 2. 頭の IK
# ---------------------------------------------------------------------------
set_mode(arm, "EDIT")
eb = data.edit_bones
for n in ("head_ik", "MCH-head_ik"):
    if n in eb:
        eb.remove(eb[n])
head, neck = eb["head"], eb["neck"]
ctrl = eb.new("head_ik")
ctrl.head = head.head.copy()                           # 回転の支点 = 首の付け根 (頭の付け根)
ctrl.tail = head.head + V((0, 1, 1)).normalized() * HEAD_IK_LENGTH   # 後頭部から後ろ上へ出す
ctrl.roll = 0.0
ctrl.parent = eb["chest"]
ctrl.use_deform = False
t = eb.new("MCH-head_ik")
t.head, t.tail, t.roll = head.head.copy(), head.tail.copy(), head.roll
t.parent = ctrl
t.use_deform = False

bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones
data.collections["IK"].assign(data.bones["head_ik"])
data.collections["IK MCH"].assign(data.bones["MCH-head_ik"])

for p, names in ((pb["neck"], ("IK",)), (pb["head"], ("IK Rotation",))):
    for c in [c for c in p.constraints if c.name in names]:
        p.constraints.remove(c)
ik = pb["neck"].constraints.new("IK")
ik.name = "IK"
ik.target, ik.subtarget = arm, "MCH-head_ik"
ik.chain_count = 1
ik.use_stretch = False
cr = pb["head"].constraints.new("COPY_ROTATION")
cr.name = "IK Rotation"
cr.target, cr.subtarget = arm, "MCH-head_ik"
pb["neck"].ik_stretch = 0.0

hc = pb["head_ik"]
hc["ik_fk"] = 1.0
hc.id_properties_ui("ik_fk").update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                    description="1 = IK、0 = FK")
for con in (ik, cr):
    d = con.driver_add("influence").driver
    d.type = "AVERAGE"
    v = d.variables.new()
    v.name = "ik_fk"
    v.targets[0].id = arm
    v.targets[0].data_path = 'pose.bones["head_ik"]["ik_fk"]'
hc.lock_scale = (True, True, True)

# ---------------------------------------------------------------------------
# 3. IK / FK パネル (テキスト「bug_rig_ui.py」。ファイルを開くと登録される)
# ---------------------------------------------------------------------------
UI_CODE = r'''
# bug_rig の IK / FK 切り替えパネル (3D ビュー → サイドバー N →「Bug Rig」)
# 「登録」にチェックが入っているので、ファイルを開くと自動で読み込まれます
# (Python スクリプトの自動実行を許可していない場合は、このテキストを開いて「実行」)
import bpy
from mathutils import Matrix

RIG = "bug_rig"
# 名前, コントロール (ik_fk を持つ骨), IK の目標 (内部), FK の骨 (根元 → 先), ポール
LIMBS = [
    ("左腕", "hand_ik.L", "MCH-hand_ik.L", ["upper_arm.L", "forearm.L", "hand.L"], "elbow_pole.L"),
    ("右腕", "hand_ik.R", "MCH-hand_ik.R", ["upper_arm.R", "forearm.R", "hand.R"], "elbow_pole.R"),
    ("左脚", "foot_ik.L", "MCH-foot_ik.L", ["thigh.L", "shin.L", "foot.L", "toe.L"], "knee_pole.L"),
    ("右脚", "foot_ik.R", "MCH-foot_ik.R", ["thigh.R", "shin.R", "foot.R", "toe.R"], "knee_pole.R"),
    ("頭", "head_ik", "MCH-head_ik", ["neck", "head"], None),
]


def rig(context):
    ob = context.object
    if ob is None or ob.type != "ARMATURE" or ob.data.bones.get("hand_ik.L") is None:
        ob = bpy.data.objects.get(RIG)
    return ob


def limb(name):
    return next(l for l in LIMBS if l[1] == name)


def update(context):
    context.view_layer.update()


def key_if_auto(context, ob, names):
    if context.scene.tool_settings.use_keyframe_insert_auto:
        for n in names:
            p = ob.pose.bones[n]
            p.keyframe_insert("location")
            p.keyframe_insert("rotation_euler" if p.rotation_mode != "QUATERNION" else "rotation_quaternion")
            p.keyframe_insert('["ik_fk"]') if "ik_fk" in p.keys() else None


class BUGRIG_OT_to_fk(bpy.types.Operator):
    """今の IK のポーズのまま FK に切り替える (FK の骨を今の形に合わせる)"""
    bl_idname = "bug_rig.to_fk"
    bl_label = "FK にする"
    bl_options = {"REGISTER", "UNDO"}
    ctrl: bpy.props.StringProperty()

    def execute(self, context):
        ob = rig(context)
        _, ctrl, _, chain, _ = limb(self.ctrl)
        pb = ob.pose.bones
        mats = [pb[n].matrix.copy() for n in chain]
        pb[ctrl]["ik_fk"] = 0.0
        update(context)
        for n, m in zip(chain, mats):
            pb[n].matrix = m
            update(context)
        key_if_auto(context, ob, chain + [ctrl])
        return {"FINISHED"}


class BUGRIG_OT_to_ik(bpy.types.Operator):
    """今の FK のポーズのまま IK に切り替える (IK のコントロールを今の形に合わせる)"""
    bl_idname = "bug_rig.to_ik"
    bl_label = "IK にする"
    bl_options = {"REGISTER", "UNDO"}
    ctrl: bpy.props.StringProperty()

    def execute(self, context):
        ob = rig(context)
        _, ctrl, target, chain, pole = limb(self.ctrl)
        pb, bones = ob.pose.bones, ob.data.bones
        end = chain[2] if len(chain) > 2 else chain[-1]
        end_m = pb[end].matrix.copy()
        # 目標 (コントロールの子) が今の手首・足首・頭に重なるようにコントロールを置く
        rel = bones[target].matrix_local.inverted() @ bones[ctrl].matrix_local
        ctrl_m = end_m @ rel
        pole_pos = None
        if pole:
            a = pb[chain[0]].head
            j = pb[chain[1]].head
            c = pb[chain[1]].tail
            ac = (c - a).normalized()
            off = j - (a + ac * (j - a).dot(ac))
            dist = (bones[pole].head_local - bones[chain[1]].head_local).length
            if off.length > 1e-6:
                pole_pos = j + off.normalized() * dist
        pb[ctrl].matrix = ctrl_m
        update(context)
        if pole_pos is not None:
            m = pb[pole].matrix.copy()
            m.translation = pole_pos
            pb[pole].matrix = m
            update(context)
        pb[ctrl]["ik_fk"] = 1.0
        update(context)
        key_if_auto(context, ob, [ctrl] + ([pole] if pole else []))
        return {"FINISHED"}


class BUGRIG_PT_panel(bpy.types.Panel):
    bl_label = "IK / FK"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Bug Rig"

    @classmethod
    def poll(cls, context):
        return rig(context) is not None

    def draw(self, context):
        ob = rig(context)
        col = self.layout.column()
        for label, ctrl, _, _, _ in LIMBS:
            p = ob.pose.bones.get(ctrl)
            if p is None or "ik_fk" not in p.keys():
                continue
            box = col.box()
            row = box.row()
            row.label(text=f"{label}  ({'IK' if p['ik_fk'] >= 0.5 else 'FK'})")
            box.prop(p, '["ik_fk"]', text="IK ↔ FK", slider=True)
            row = box.row(align=True)
            row.operator("bug_rig.to_fk", text="FK にする").ctrl = ctrl
            row.operator("bug_rig.to_ik", text="IK にする").ctrl = ctrl


classes = (BUGRIG_OT_to_fk, BUGRIG_OT_to_ik, BUGRIG_PT_panel)


def register():
    for c in classes:
        try:
            bpy.utils.unregister_class(getattr(bpy.types, c.__name__))
        except Exception:
            pass
        bpy.utils.register_class(c)


register()
'''

txt = bpy.data.texts.get(UI_TEXT) or bpy.data.texts.new(UI_TEXT)
txt.clear()
txt.write(UI_CODE.lstrip())
txt.use_module = True
exec(compile(UI_CODE, UI_TEXT, "exec"), {"__name__": "bug_rig_ui"})

for p in pb:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)
bpy.ops.object.mode_set(mode="OBJECT")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

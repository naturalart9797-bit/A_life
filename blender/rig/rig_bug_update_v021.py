"""
bug リグの更新 v021 (rig_bug_mirror.py で左右をそろえたファイルに実行する)

使い方:
  blender -b bug_v021.blend --python rig_bug_mirror.py -- bug_v021_mirrored.blend
  blender -b bug_v021_mirrored.blend --python rig_bug_update_v021.py -- bug_v021_rig.blend

やること:
  1. 首と頭の連動回転 (v018 の neck_follow) をなくす
     - 首の IK の目標を head_ik の子 (MCH-head_ik) に戻す
     - Head Follow / Neck Counter コンストレイント、内部用の骨 MCH-neck_follow / MCH-neck_pivot /
       MCH-neck_target / MCH-head_ik_loc、プロパティ neck_follow、パネルのスライダーを削除
  2. 前腕 (forearm) を B-Bone にする → 手首を曲げる・ひねると、前腕も手首側からなめらかに曲がる・ねじれる
"""

import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

FOREARM_BBONE_SEGMENTS = 8
NECK_MCH = ("MCH-neck_follow", "MCH-neck_pivot", "MCH-neck_target", "MCH-head_ik_loc")
UI_TEXT = "bug_rig_ui.py"


def log(*a):
    print("[rig_bug_update_v021]", *a)


arm = bpy.data.objects["bug_rig"]
data = arm.data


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


# ---------------------------------------------------------------------------
# 1. 首と頭の連動をなくす
# ---------------------------------------------------------------------------
set_mode(arm, "POSE")
pb = arm.pose.bones
neck, head = pb["neck"], pb["head"]
for p, name in ((neck, "Head Follow"), (head, "Neck Counter")):
    c = p.constraints.get(name)
    if c is not None:
        p.constraints.remove(c)
neck.constraints["IK"].subtarget = "MCH-head_ik"
if "neck_follow" in head.keys():
    del head["neck_follow"]
ad = arm.animation_data
for fc in list(ad.drivers):
    if any(fc.data_path.startswith(f'pose.bones["{n}"]') for n in NECK_MCH) \
            or 'constraints["Head Follow"]' in fc.data_path or 'constraints["Neck Counter"]' in fc.data_path:
        ad.drivers.remove(fc)

set_mode(arm, "EDIT")
eb = data.edit_bones
for n in NECK_MCH:
    if n in eb:
        eb.remove(eb[n])

# ---------------------------------------------------------------------------
# 2. 前腕の B-Bone
#    手首側のハンドル = MCH-forearm_end (手首の位置、前腕と同じ向き。前腕の子)
#      - hand のひねり (Y) を 100% → 前腕が手首に向かってだんだんねじれる
#      - hand の曲げ (X / Z) を FOREARM_BEND_SHARE → 前腕の手首側がしなる
#    ひじ側はまっすぐ (ひじを曲げても前腕はふくらまない)
# ---------------------------------------------------------------------------
FOREARM_BEND_SHARE = 0.5
for s in ("L", "R"):
    n = "MCH-forearm_end." + s
    if n in eb:
        eb.remove(eb[n])
    fa = eb["forearm." + s]
    d = (fa.tail - fa.head).normalized()
    m = eb.new(n)
    m.head = fa.tail.copy()
    m.tail = fa.tail + d * fa.length * 0.25
    m.roll = fa.roll
    m.parent = fa
    m.use_deform = False
    fa.bbone_segments = FOREARM_BBONE_SEGMENTS
    fa.bbone_handle_type_start = "TANGENT"     # ハンドルの骨なし = ひじ側はまっすぐ
    fa.bbone_custom_handle_start = None
    fa.use_endroll_as_inroll = False
    fa.bbone_handle_type_end = "TANGENT"
    fa.bbone_custom_handle_end = m
    eb["hand." + s].use_endroll_as_inroll = False

set_mode(arm, "POSE")
pb = arm.pose.bones
mch = data.collections.get("IK MCH")
for s in ("L", "R"):
    n = "MCH-forearm_end." + s
    mch.assign(data.bones[n])
    p = pb[n]
    p.rotation_mode = "XYZ"
    for c in list(p.constraints):
        p.constraints.remove(c)
    for name, axes, infl in (("Hand Twist", (False, True, False), 1.0),
                             ("Hand Bend", (True, False, True), FOREARM_BEND_SHARE)):
        c = p.constraints.new("COPY_ROTATION")
        c.name = name
        c.target, c.subtarget = arm, "hand." + s
        c.use_x, c.use_y, c.use_z = axes
        c.mix_mode = "ADD"
        c.owner_space = "LOCAL"
        c.target_space = "LOCAL_OWNER_ORIENT"
        c.influence = infl
    log(f"forearm.{s}: B-Bone {FOREARM_BBONE_SEGMENTS} segments, end handle {n}")

# パネルの「首の追従」スライダーを外す
txt = bpy.data.texts.get(UI_TEXT)
if txt is not None:
    code = txt.as_string()
    blk = '''            if ctrl == "head_ik" and "neck_follow" in ob.pose.bones["head"].keys():
                box.prop(ob.pose.bones["head"], '["neck_follow"]', text="首の追従", slider=True)
'''
    if blk in code:
        code = code.replace(blk, "")
        txt.clear()
        txt.write(code)
        exec(compile(code, UI_TEXT, "exec"), {"__name__": "bug_rig_ui"})
        log("panel updated")

for p in pb:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)
bpy.ops.object.mode_set(mode="OBJECT")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

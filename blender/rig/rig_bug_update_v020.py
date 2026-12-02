"""
bug リグの更新 v020 (bug_v019_rig2.blend に実行する)

使い方:
  blender -b bug_v019_rig2.blend --python rig_bug_update_v020.py -- bug_v020_rig.blend

やること:
  1. 口の先端 IK をやめる (proboscis_tip・Tip IK・内部用のコピー MCH-proboscis.* を削除)
  2. 口の曲げコントロール proboscis_bend を PROB_BEND_CTRLS 本に増やし、先端まで均等に並べる
     (各区間の骨に回転を均等に分配。ほどく proboscis_uncoil はそのまま)
  3. hips を動かしても IK のコントロールが取り残されないように親を付け替える
     - hand_ik / elbow_pole → chest の子 (体と一緒に動く)
     - knee_pole → hips の子 (ひざが腰についていく)
     - foot_ik は root の子のまま (腰を動かしても足は地面に残る = 脚の IK の役目)
"""

import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

PROB_BEND_CTRLS = 10
UI_TEXT = "bug_rig_ui.py"


def log(*a):
    print("[rig_bug_update_v020]", *a)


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


set_mode(arm, "POSE")
pb = arm.pose.bones
deform = sorted([p.name for p in pb if p.name.startswith("proboscis.")])
count = len(deform)

# ---------------------------------------------------------------------------
# 1. 先端 IK を外す
# ---------------------------------------------------------------------------
last = pb[deform[-1]]
for c in [c for c in last.constraints if c.name == "Tip IK"]:
    last.constraints.remove(c)
for n in deform:
    pb[n].lock_ik_y = False
ad = arm.animation_data
for fc in list(ad.drivers):
    if fc.data_path.startswith(('pose.bones["MCH-proboscis.', 'pose.bones["proboscis_tip"]')) \
            or (fc.data_path.startswith(f'pose.bones["{deform[-1]}"].constraints["Tip IK"]')):
        ad.drivers.remove(fc)

# ---------------------------------------------------------------------------
# 2. 曲げコントロールを作り直す
# ---------------------------------------------------------------------------
set_mode(arm, "EDIT")
eb = data.edit_bones
for b in [b for b in eb if b.name.startswith(("MCH-proboscis.", "proboscis_bend.")) or b.name == "proboscis_tip"]:
    eb.remove(b)
joints = [eb[n].head.copy() for n in deform] + [eb[deform[-1]].tail.copy()]
seg = eb[deform[0]].length
sections = [round(k * count / PROB_BEND_CTRLS) for k in range(PROB_BEND_CTRLS + 1)]
bend_names = []
for k in range(PROB_BEND_CTRLS):
    a = sections[k]
    n = f"proboscis_bend.{k + 1:02d}"
    b = eb.new(n)
    src = eb[deform[a]]
    b.head = src.head.copy()
    b.tail = src.head + (src.tail - src.head).normalized() * seg * 1.5
    b.roll = src.roll
    b.parent = eb[deform[a - 1]] if a > 0 else eb["proboscis_base"]   # 1 つ手前の骨の子 (形について動く)
    b.use_deform = False
    bend_names.append(n)

# ---------------------------------------------------------------------------
# 3. IK コントロールの親
# ---------------------------------------------------------------------------
for s in ("L", "R"):
    eb["hand_ik." + s].parent = eb["chest"]
    eb["elbow_pole." + s].parent = eb["chest"]
    eb["knee_pole." + s].parent = eb["hips"]

set_mode(arm, "POSE")
pb = arm.pose.bones
for n in bend_names:
    data.collections["Proboscis"].assign(data.bones[n])
    p = pb[n]
    p.rotation_mode = "XYZ"
    p.lock_location = (True, True, True)
    p.lock_rotation = (False, True, False)
    p.lock_scale = (True, True, True)

# 変形用の骨のドライバー: ほどく部分はそのまま、曲げの部分を新しい区間で作り直す
drivers = {(fc.data_path, fc.array_index): fc for fc in ad.drivers}
for i, n in enumerate(deform):
    k = next(j for j in range(PROB_BEND_CTRLS) if sections[j] <= i < sections[j + 1])
    share = 1.0 / (sections[k + 1] - sections[k])
    for axis, var in ((0, "bx"), (2, "bz")):
        fc = drivers[(f'pose.bones["{n}"].rotation_euler', axis)]
        d = fc.driver
        v = d.variables.get(var)
        if v is None:
            v = d.variables.new()
            v.name = var
        v.type = "SINGLE_PROP"
        t = v.targets[0]
        t.id_type = "OBJECT"
        t.id = arm
        t.data_path = f'pose.bones["{bend_names[k]}"].rotation_euler[{axis}]'
        head = d.expression.split(f"+{var}*")[0] if axis == 0 else ""
        d.expression = (head + "+" if head else "") + f"{var}*{share:.6f}"
        assert d.is_simple_expression, d.expression

# パネルの「口の先端」スライダーを外す
txt = bpy.data.texts.get(UI_TEXT)
if txt is not None:
    code = txt.as_string()
    blk = '''
        p = ob.pose.bones.get("proboscis_tip")
        if p is not None and "ik_fk" in p.keys():
            box = col.box()
            box.label(text="口の先端")
            box.prop(p, '["ik_fk"]', text="IK", slider=True)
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
log(f"proboscis: {count} bones, {PROB_BEND_CTRLS} bend controls at bones {sections[:-1]}")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

"""
bug リグの更新 v019: 口 (proboscis) の先端 IK

使い方:
  blender -b bug_v019_rig.blend --python rig_bug_mirror.py -- bug_v019_mirrored.blend
  blender -b bug_v019_mirrored.blend --python rig_bug_update_v019.py -- bug_v019_rig.blend

やること:
  1. 口の付け根 proboscis_base は動かさない (回転・移動をロックして非表示に)
  2. 口の先端の IK コントロール proboscis_tip を追加
     - ほどく (proboscis_uncoil)・曲げる (proboscis_bend) で決まる形の先端にくっついて一緒に動く
     - G で動かすと、先端がそこへ届くように口全体がしなる (根元は固定)
     - proboscis_tip の ik_fk (初期 1) を 0 にすると IK を切る
  3. 内部用に、ほどく・曲げるだけで決まる形のコピー MCH-proboscis.01〜 を作る
     (先端 IK コントロールの親。曲げコントロールもこちらの子に付け替え)
"""

import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None
TIP = "proboscis_tip"
UI_TEXT = "bug_rig_ui.py"


def log(*a):
    print("[rig_bug_update_v019]", *a)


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


set_mode(arm, "EDIT")
eb = data.edit_bones
deform = sorted([b.name for b in eb if b.name.startswith("proboscis.")])
bends = sorted([b.name for b in eb if b.name.startswith("proboscis_bend.")])
for b in [b for b in eb if b.name.startswith("MCH-proboscis.") or b.name == TIP]:
    eb.remove(b)

# 形のコピー (変形しない)
prev = eb["proboscis_base"]
for n in deform:
    src = eb[n]
    m = eb.new("MCH-" + n)
    m.head, m.tail, m.roll = src.head.copy(), src.tail.copy(), src.roll
    m.parent = prev
    m.use_connect = True
    m.use_deform = False
    prev = m

# 曲げコントロールはコピーの側の子に (付け根側の骨の名前をそのまま MCH- に)
for n in bends:
    b = eb[n]
    if b.parent and b.parent.name.startswith("proboscis."):
        b.parent = eb["MCH-" + b.parent.name]

# 先端の IK コントロール
last = eb[deform[-1]]
d = (last.tail - last.head).normalized()
t = eb.new(TIP)
t.head = last.tail.copy()
t.tail = last.tail + d * 0.02
t.roll = last.roll
t.parent = eb["MCH-" + deform[-1]]
t.use_deform = False

bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones

mch = data.collections.get("Proboscis MCH") or data.collections.new("Proboscis MCH")
mch.is_visible = False
for n in deform:
    mch.assign(data.bones["MCH-" + n])
base = data.bones["proboscis_base"]
for c in list(base.collections):
    c.unassign(base)
mch.assign(base)
data.collections["Proboscis"].assign(data.bones[TIP])

# 付け根は固定
p = pb["proboscis_base"]
p.location = (0, 0, 0)
p.rotation_euler = (0, 0, 0)
p.rotation_quaternion = (1, 0, 0, 0)
p.lock_location = p.lock_rotation = p.lock_scale = (True, True, True)
p.lock_rotation_w = True

# 口のドライバーは、コントロールの「最終的な姿勢」ではなく「値」を読むようにする
# (先端 IK と組み合わせると、姿勢を読むドライバーは依存関係のループになるため。値は同じ)
CHANNEL = {"LOC_X": "location[0]", "LOC_Y": "location[1]", "LOC_Z": "location[2]",
           "ROT_X": "rotation_euler[0]", "ROT_Y": "rotation_euler[1]", "ROT_Z": "rotation_euler[2]"}
converted = 0
for fc in arm.animation_data.drivers:
    if not fc.data_path.startswith('pose.bones["proboscis'):
        continue
    for v in fc.driver.variables:
        t = v.targets[0]
        if v.type == "TRANSFORMS" and t.bone_target.startswith("proboscis") and t.transform_space == "LOCAL_SPACE":
            bone, chan = t.bone_target, CHANNEL[t.transform_type]
            v.type = "SINGLE_PROP"
            t = v.targets[0]
            t.id_type = "OBJECT"
            t.id = arm
            t.data_path = f'pose.bones["{bone}"].{chan}'
            converted += 1
log("driver variables converted:", converted)

# コピーにも変形用と同じドライバー (ほどく・曲げる)
drivers = {(fc.data_path, fc.array_index): fc for fc in arm.animation_data.drivers}
for n in deform:
    m = pb["MCH-" + n]
    m.rotation_mode = pb[n].rotation_mode
    m.lock_location = (True, True, True)
    for i in (0, 1, 2):
        src = drivers.get((f'pose.bones["{n}"].rotation_euler', i))
        if src is None:
            continue
        m.driver_remove("rotation_euler", i)
        dd = m.driver_add("rotation_euler", i).driver
        dd.type = src.driver.type
        for sv in src.driver.variables:
            v = dd.variables.new()
            v.name, v.type = sv.name, sv.type
            for st, tt in zip(sv.targets, v.targets):
                tt.id = st.id
                if sv.type == "TRANSFORMS":
                    tt.bone_target = st.bone_target
                    tt.transform_type = st.transform_type
                    tt.transform_space = st.transform_space
                else:
                    tt.data_path = st.data_path
        dd.expression = src.driver.expression

# 変形用の骨: 先端を IK で proboscis_tip へ (根元まで全部の骨で分担)
lastp = pb[deform[-1]]
for c in [c for c in lastp.constraints if c.name == "Tip IK"]:
    lastp.constraints.remove(c)
ik = lastp.constraints.new("IK")
ik.name = "Tip IK"
ik.target, ik.subtarget = arm, TIP
ik.chain_count = len(deform)
ik.use_tail = True
ik.use_stretch = False
for n in deform:
    pb[n].lock_ik_y = True              # 骨のねじれは起こさない
    pb[n].ik_stretch = 0.0

tp = pb[TIP]
tp["ik_fk"] = 1.0
tp.id_properties_ui("ik_fk").update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                    description="1 = 先端を IK で動かす、0 = IK を切る")
dd = ik.driver_add("influence").driver
dd.type = "AVERAGE"
v = dd.variables.new()
v.name = "ik_fk"
v.targets[0].id = arm
v.targets[0].data_path = f'pose.bones["{TIP}"]["ik_fk"]'
tp.lock_scale = (True, True, True)

# パネルに口の IK スライダー
txt = bpy.data.texts.get(UI_TEXT)
if txt is not None:
    code = txt.as_string()
    if TIP not in code:
        code = code.replace("\n\nclasses = (", '''
        p = ob.pose.bones.get("proboscis_tip")
        if p is not None and "ik_fk" in p.keys():
            box = col.box()
            box.label(text="口の先端")
            box.prop(p, '["ik_fk"]', text="IK", slider=True)


classes = (''', 1)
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
log(f"proboscis: {len(deform)} bones, tip IK on {deform[-1]}")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

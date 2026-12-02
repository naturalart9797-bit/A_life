"""
bug リグの更新 v018 (rig_bug_mirror.py で左右をそろえたファイルに実行する)

使い方:
  blender -b bug_v018.blend --python rig_bug_mirror.py -- bug_v018_mirrored.blend
  blender -b bug_v018_mirrored.blend --python rig_bug_update_v018.py -- bug_v018_rig.blend

やること:
  1. 背骨〜首 (spine.01 / spine.02 / chest / neck) を B-Bone にする
     → 1 本を回すと、つなぎ目で折れずに背骨全体がなめらかに曲がる
  2. 頭の角度が首に効く: 頭を回すと、その neck_follow (初期 0.5) の割合だけ首も同じ向きに回る
     - FK: head を回す → 首が一部を受け持ち、頭の向き (胸から見た向き) は回した通りのまま
     - IK: head_ik を回す → 首もその割合だけ傾く (頭の向きは head_ik 通り)
     - 割合は head の「neck_follow」(0 = 首は動かない、1 = 首も頭と同じだけ回る)
  3. 「Bug Rig」パネルの「頭」に neck_follow のスライダーを追加
"""

import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

SPINE = ["spine.01", "spine.02", "chest", "neck"]
SPINE_BBONE_SEGMENTS = 8
NECK_FOLLOW = 0.5
UI_TEXT = "bug_rig_ui.py"


def log(*a):
    print("[rig_bug_update_v018]", *a)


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
# 1. 背骨〜首の B-Bone
# ---------------------------------------------------------------------------
set_mode(arm, "EDIT")
eb = data.edit_bones
for n in SPINE:
    b = eb[n]
    b.bbone_segments = SPINE_BBONE_SEGMENTS
    b.bbone_handle_type_start = "AUTO"      # つながった親・子の向きでなめらかにつなぐ
    b.bbone_handle_type_end = "AUTO"

# 首の追従用 (内部): head と同じ位置・向き。chest の子
if "MCH-neck_follow" in eb:
    eb.remove(eb["MCH-neck_follow"])
h = eb["head"]
f = eb.new("MCH-neck_follow")
f.head, f.tail, f.roll = h.head.copy(), h.tail.copy(), h.roll
f.parent = eb["chest"]
f.use_deform = False

# IK 用 (内部): 首の付け根を支点に、head_ik の角度の一部だけ IK の目標を回す
#   MCH-head_ik_loc : head_ik の移動量を、胸から見た量に直す
#   MCH-neck_pivot  : 首の付け根。head_ik の移動 + 角度の neck_follow 倍
#   MCH-neck_target : 首の先 (MCH-neck_pivot の子) = 首の IK の目標
for n in ("MCH-head_ik_loc", "MCH-neck_pivot", "MCH-neck_target"):
    if n in eb:
        eb.remove(eb[n])
nk = eb["neck"]
loc = eb.new("MCH-head_ik_loc")
loc.head, loc.tail, loc.roll = nk.tail.copy(), nk.tail + (nk.tail - nk.head), nk.roll
piv = eb.new("MCH-neck_pivot")
piv.head, piv.tail, piv.roll = nk.head.copy(), nk.tail.copy(), nk.roll
tgt = eb.new("MCH-neck_target")
tgt.head, tgt.tail, tgt.roll = nk.tail.copy(), nk.tail + (nk.tail - nk.head), nk.roll
for b, par in ((loc, "chest"), (piv, "chest"), (tgt, "MCH-neck_pivot")):
    b.parent = eb[par]
    b.use_deform = False

bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones
for n in ("MCH-neck_follow", "MCH-head_ik_loc", "MCH-neck_pivot", "MCH-neck_target"):
    data.collections["IK MCH"].assign(data.bones[n])

p = pb["MCH-head_ik_loc"]
for c in list(p.constraints):
    p.constraints.remove(c)
c = p.constraints.new("COPY_LOCATION")
c.target, c.subtarget = arm, "head_ik"
p = pb["MCH-neck_pivot"]
for c in list(p.constraints):
    p.constraints.remove(c)
c = p.constraints.new("COPY_ROTATION")
c.target, c.subtarget = arm, "MCH-neck_follow"
c.owner_space, c.target_space = "LOCAL", "LOCAL_OWNER_ORIENT"
c = p.constraints.new("COPY_LOCATION")
c.target, c.subtarget = arm, "MCH-head_ik_loc"
c.owner_space = c.target_space = "LOCAL"
c.use_offset = True
pb["neck"].constraints["IK"].subtarget = "MCH-neck_target"

# ---------------------------------------------------------------------------
# 2. 頭の角度 → 首
# ---------------------------------------------------------------------------
head, neck, ctrl = pb["head"], pb["neck"], pb["head_ik"]
for p in (head, ctrl):
    p.rotation_mode = "XYZ"                  # ドライバーで角度を読むため Euler に
head["neck_follow"] = head.get("neck_follow", NECK_FOLLOW)
head.id_properties_ui("neck_follow").update(
    min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
    description="頭の角度のうち首が受け持つ割合 (0 = 首は動かない)")

mf = pb["MCH-neck_follow"]
mf.rotation_mode = "XYZ"
for i in range(3):
    mf.driver_remove("rotation_euler", i)
    d = mf.driver_add("rotation_euler", i).driver
    d.type = "SCRIPTED"
    for name, path in (("h", f'pose.bones["head"].rotation_euler[{i}]'),
                       ("c", f'pose.bones["head_ik"].rotation_euler[{i}]'),
                       ("k", 'pose.bones["head_ik"]["ik_fk"]'),
                       ("s", 'pose.bones["head"]["neck_follow"]')):
        v = d.variables.new()
        v.name = name
        v.targets[0].id = arm
        v.targets[0].data_path = path
    # FK のときは head の角度、IK のときは head_ik の角度。その s 倍
    d.expression = "s*(h*(1-k)+c*k)"
    assert d.is_simple_expression

for c in [c for c in neck.constraints if c.name == "Head Follow"]:
    neck.constraints.remove(c)
for c in [c for c in head.constraints if c.name == "Neck Counter"]:
    head.constraints.remove(c)

# 首: IK の後に、頭の角度の一部を上乗せ (向きは首自身の向きで解釈)
cn = neck.constraints.new("COPY_ROTATION")
cn.name = "Head Follow"
cn.target, cn.subtarget = arm, "MCH-neck_follow"
cn.mix_mode = "BEFORE"
cn.owner_space = "LOCAL"
cn.target_space = "LOCAL_OWNER_ORIENT"
d = cn.driver_add("influence").driver          # IK のときは目標の側で首を傾けるので、こちらは FK だけ
d.type = "SCRIPTED"
v = d.variables.new()
v.name = "k"
v.targets[0].id = arm
v.targets[0].data_path = 'pose.bones["head_ik"]["ik_fk"]'
d.expression = "1-k"

# 頭 (FK): 首が受け持った分を差し引いて、頭の向きは回した通りにする
ch = head.constraints.new("COPY_ROTATION")
ch.name = "Neck Counter"
ch.target, ch.subtarget = arm, "MCH-neck_follow"
ch.mix_mode = "BEFORE"
ch.owner_space = ch.target_space = "LOCAL"
ch.invert_x = ch.invert_y = ch.invert_z = True
# IK Rotation (ワールドで head_ik の向きに置き換え) より前に評価する
while head.constraints[0].name != "Neck Counter":
    head.constraints.move(list(head.constraints).index(ch), 0)

# ---------------------------------------------------------------------------
# 3. パネルに neck_follow を追加
# ---------------------------------------------------------------------------
txt = bpy.data.texts.get(UI_TEXT)
if txt is not None:
    code = txt.as_string()
    old = '''            row.operator("bug_rig.to_ik", text="IK にする").ctrl = ctrl
'''
    new = old + '''            if ctrl == "head_ik" and "neck_follow" in ob.pose.bones["head"].keys():
                box.prop(ob.pose.bones["head"], '["neck_follow"]', text="首の追従", slider=True)
'''
    # FK の骨にコンストレイント (首の追従など) があっても形が合うように、数回くり返して合わせる
    old_fk = """        for n, m in zip(chain, mats):
            pb[n].matrix = m
            update(context)
"""
    new_fk = """        for n, m in zip(chain, mats):
            pb[n].matrix = m
            update(context)
        for _ in range(30):
            for n, m in zip(chain, mats):
                # コンストレイント込みの結果と目標の差を、手で回した値の側で打ち消す
                err = pb[n].matrix.inverted() @ m
                pb[n].matrix_basis = pb[n].matrix_basis @ err
                update(context)
"""
    old_endm = """        end_m = pb[end].matrix.copy()
"""
    new_endm = """        end_m = pb[end].matrix.copy()
        fk_q = {n: pb[n].matrix.to_quaternion() for n in chain}
"""
    old_ik = """        pb[ctrl]["ik_fk"] = 1.0
        update(context)
        key_if_auto(context, ob, [ctrl] + ([pole] if pole else []))"""
    new_ik = """        pb[ctrl]["ik_fk"] = 1.0
        update(context)
        for _ in range(30):     # 首の追従などで位置が少しずれる分を、コントロールを動かして合わせる
            err = end_m.translation - pb[end].matrix.translation
            if err.length < 1e-6:
                break
            m = pb[ctrl].matrix.copy()
            m.translation += err
            pb[ctrl].matrix = m
            update(context)
        if pole is not None:    # 腕・脚: ひじ・ひざの向きのわずかなずれを、ポールを回して合わせる
            first = pb[chain[0]]
            for _ in range(10):
                d = first.matrix.to_quaternion().inverted() @ fk_q[chain[0]]
                twist = d.to_swing_twist("Y")[1]
                if abs(twist) < 1e-6:
                    break
                a = first.head
                axis = (pb[chain[1]].tail - a).normalized()
                m = pb[pole].matrix.copy()
                m.translation = a + Matrix.Rotation(twist, 4, axis).to_3x3() @ (m.translation - a)
                pb[pole].matrix = m
                update(context)
                d2 = first.matrix.to_quaternion().inverted() @ fk_q[chain[0]]
                if abs(d2.to_swing_twist("Y")[1]) > abs(twist):     # 逆向きだったら戻して反対へ
                    m.translation = a + Matrix.Rotation(-2 * twist, 4, axis).to_3x3() @ (m.translation - a)
                    pb[pole].matrix = m
                    update(context)
        if pole is None:        # 首 (1 本の IK) はねじれを決めるポールが無いので、FK のねじれに合わせる
            first = pb[chain[0]]
            for _ in range(10):
                d = first.matrix.to_quaternion().inverted() @ fk_q[chain[0]]
                twist = d.to_swing_twist("Y")[1]
                if abs(twist) < 1e-6:
                    break
                if first.rotation_mode == "QUATERNION":
                    first.rotation_quaternion = first.rotation_quaternion @ Quaternion((0, 1, 0), twist)
                else:
                    first.rotation_euler = (first.rotation_euler.to_quaternion() @ Quaternion((0, 1, 0), twist)).to_euler(first.rotation_mode)
                update(context)
        key_if_auto(context, ob, [ctrl] + ([pole] if pole else []))"""
    if "neck_follow" not in code and old in code:
        code = code.replace(old, new)
        code = code.replace(old_fk, new_fk)
        code = code.replace(old_ik, new_ik)
        code = code.replace(old_endm, new_endm)
        code = code.replace("from mathutils import Matrix", "from mathutils import Matrix, Quaternion")
        # ik_fk などのカスタムプロパティを変えたあと、ドライバーを確実に再計算させる
        code = code.replace("""def update(context):
    context.view_layer.update()""", """def update(context):
    ob = rig(context)
    if ob is not None:
        ob.update_tag()
    context.view_layer.update()""")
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

"""
bug_v014.blend 用 虫リグ セットアップ

使い方 (コマンドライン):
  blender -b bug_v014.blend --python rig_bug.py -- bug_v014_rig.blend [butterfly_proboscis の親フォルダ]
  (Blender の Scripting タブで実行する場合は、OUT_PATH を書き換えてから「実行」)

やること:
  - ボーン名の整理 (下の RENAME)
  - 体幹ボーンを x = 0 に揃えてロール 0、手足・触角・翅のロールを曲がる面に合わせて計算
  - 指を手首の子に付け替え、左 (.L) を右 (.R) にミラー
  - 足と腕に IK (IK/FK 切替プロパティ付き)、全体を動かす root を追加
  - ウェイト: 体 = 自動ウェイト (体の骨だけ)、触角・翅・目 = 各メッシュを専用の骨だけに 100%
    → 触角・翅・口を動かしても体のメッシュは動かない
  - 口 (straw_geo) は butterfly_proboscis アドオンの「Rig This Mesh」で head の子にリグ
  - メッシュの形・UV・マテリアル・カメラ・TwistedSpear には触らない
"""

import bpy
import sys
import os
import math
import bmesh
from mathutils import Vector, Matrix

V = Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else bpy.path.abspath("//bug_v014_rig.blend")
ADDON_PARENT = argv[1] if len(argv) > 1 else None

RIG_NAME = "bug_rig"
PROBOSCIS_BONES = 60

# 元の名前 -> 新しい名前 (左側だけ。右は .R にミラー)
RENAME = {
    "root_bone": "hips",
    "spine1_bone": "spine.01",
    "spine2_bone": "spine.02",
    "spine1": "chest",
    "neck_bone": "neck",
    "head_bone": "head",
    "shoulder": "clavicle.L",
    "shoulder_bone.L": "upper_arm.L",
    "arm_bone.L": "forearm.L",
    "arm_bone.L.001": "hand.L",
    "hand1a_bone.L": "finger1.01.L",
    "hand1b_bone.L": "finger1.02.L",
    "hand1c_bone.L": "finger1.03.L",
    "hand2a_bone.L": "finger2.01.L",
    "hand2b_bone.L": "finger2.02.L",
    "hand2c_bone.L": "finger2.03.L",
    "leg_bone.L": "thigh.L",
    "knee_bone.L": "shin.L",
    "ankle_bone.L": "foot.L",
    "toe_bone.L": "toe.L",
    "wing_bone.L": "wing.L",
}
for i in range(1, 11):
    RENAME[f"antena{i}_bone.L"] = f"antenna.{i:02d}.L"

CENTER = ["hips", "spine.01", "spine.02", "chest", "neck", "head"]
ANTENNA = [f"antenna.{i:02d}" for i in range(1, 11)]
FINGERS = [f"finger{f}.{j:02d}" for f in (1, 2) for j in (1, 2, 3)]
ARM_DEF = ["clavicle", "upper_arm", "forearm", "hand"]
LEG_DEF = ["thigh", "shin", "foot", "toe"]
SIDES = ("L", "R")

# ボーンコレクション: 名前 -> 骨 (サイド無し名)
COLLECTIONS = {
    "Root": ["root"],
    "Torso": CENTER,
    "Arms FK": ARM_DEF,
    "Fingers": FINGERS,
    "Legs FK": LEG_DEF,
    "IK": ["hand_ik", "elbow_pole", "foot_ik", "knee_pole"],
    "Antennae": ANTENNA,
    "Wings": ["wing"],
}

# 体のメッシュに効かせる骨 (自動ウェイトの対象)
BODY_DEFORM = CENTER + [f"{b}.{s}" for b in ARM_DEF + FINGERS + LEG_DEF for s in SIDES]


def log(*a):
    print("[rig_bug]", *a)


def set_mode(obj, mode):
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    if obj.mode != mode:
        bpy.ops.object.mode_set(mode=mode)


def plane_normal(points):
    """点列が乗る面の法線 (最小二乗)。"""
    import numpy as np
    P = np.array([tuple(p) for p in points])
    c = P.mean(axis=0)
    _, _, vt = np.linalg.svd(P - c)
    return V(vt[2]).normalized()


def roll_x_to(eb, x_axis):
    """骨の X 軸を x_axis (骨の向きに直交する成分) に合わせる。"""
    y = (eb.tail - eb.head).normalized()
    x = (x_axis - y * x_axis.dot(y)).normalized()
    eb.align_roll(x.cross(y))   # align_roll は Z 軸を合わせる (z = x × y)


# ---------------------------------------------------------------------------
# 0. 古い口吻リグの残り・不要データを掃除
# ---------------------------------------------------------------------------
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
arm.name = RIG_NAME
arm.data.name = RIG_NAME
straw = bpy.data.objects["straw_geo"]
for g in [g for g in straw.vertex_groups if g.name.startswith("proboscis.")]:
    straw.vertex_groups.remove(g)
for m in [m for m in straw.modifiers if m.type == "ARMATURE"]:
    straw.modifiers.remove(m)

set_mode(arm, "EDIT")
eb = arm.data.edit_bones
for name in [b.name for b in eb if b.name.startswith("MCH-proboscis")]:
    eb.remove(eb[name])

# ---------------------------------------------------------------------------
# 1. 名前の整理
# ---------------------------------------------------------------------------
for old, new in RENAME.items():
    eb[old].name = new
unknown = [b.name for b in eb if b.name not in RENAME.values()]
assert not unknown, f"想定外のボーン: {unknown}"

# 指は手首 (hand) の子に (元は前腕の子)
for f in (1, 2):
    b = eb[f"finger{f}.01.L"]
    b.parent = eb["hand.L"]
    b.use_connect = False

# ---------------------------------------------------------------------------
# 2. 体幹: x = 0、ロール 0
# ---------------------------------------------------------------------------
for n in CENTER:
    b = eb[n]
    b.head.x = 0.0
    b.tail.x = 0.0
for n in CENTER:
    eb[n].roll = 0.0

# ---------------------------------------------------------------------------
# 3. 左側のロール (X 軸 = 曲げる軸)
# ---------------------------------------------------------------------------
GX = V((1, 0, 0))


def side_sign(v, ref):
    return v if v.dot(ref) >= 0 else -v


# 脚: 太もも・すね・足首が作る面の法線。足・つま先も同じ軸で曲げる
leg_n = side_sign(plane_normal([eb["thigh.L"].head, eb["shin.L"].head, eb["shin.L"].tail]), GX)
for n in LEG_DEF:
    roll_x_to(eb[n + ".L"], leg_n)
# 腕
arm_n = side_sign(plane_normal([eb["upper_arm.L"].head, eb["forearm.L"].head, eb["forearm.L"].tail]), GX)
for n in ("upper_arm", "forearm", "hand"):
    roll_x_to(eb[n + ".L"], arm_n)
# 鎖骨: Z 軸を上へ
eb["clavicle.L"].align_roll(V((0, 0, 1)))
# 指: それぞれの指が曲がる面
for f in (1, 2):
    chain = [eb[f"finger{f}.{j:02d}.L"] for j in (1, 2, 3)]
    n = side_sign(plane_normal([chain[0].head] + [c.tail for c in chain]), arm_n)
    for c in chain:
        roll_x_to(c, n)
# 触角: カーブの面
chain = [eb[n + ".L"] for n in ANTENNA]
ant_n = side_sign(plane_normal([chain[0].head] + [c.tail for c in chain]), GX)
for c in chain:
    roll_x_to(c, ant_n)

# 骨の接続 (隙間が無いものは connect)
for b in eb:
    if b.parent and (b.head - b.parent.tail).length < 1e-5:
        b.use_connect = True

# ---------------------------------------------------------------------------
# 4. コントロール骨 (左)
# ---------------------------------------------------------------------------
root = eb.new("root")
root.head = V((0, 0, 0))
root.tail = V((0, 0.4, 0))
root.roll = 0.0
root.use_deform = False
eb["hips"].parent = root


def pole_position(a, b, c, dist):
    """関節 b を、a-c を結ぶ直線から離れる向きに dist だけ押し出した位置。"""
    ac = (c - a).normalized()
    proj = a + ac * (b - a).dot(ac)
    return b + (b - proj).normalized() * dist


def make_ctrl(name, head, tail, roll_src=None, parent=root):
    b = eb.new(name)
    b.head, b.tail = head.copy(), tail.copy()
    if roll_src is not None:
        b.roll = roll_src.roll
    b.parent = parent
    b.use_deform = False
    return b


foot = eb["foot.L"]
make_ctrl("foot_ik.L", foot.head, foot.tail, foot)
knee = pole_position(eb["thigh.L"].head, eb["shin.L"].head, eb["shin.L"].tail, 0.35)
make_ctrl("knee_pole.L", knee, knee + V((0, 0, 0.06)))
hand = eb["hand.L"]
make_ctrl("hand_ik.L", hand.head, hand.tail, hand)
elbow = pole_position(eb["upper_arm.L"].head, eb["forearm.L"].head, eb["forearm.L"].tail, 0.3)
make_ctrl("elbow_pole.L", elbow, elbow + V((0, 0, 0.06)))

# ---------------------------------------------------------------------------
# 5. 左 -> 右 ミラー
# ---------------------------------------------------------------------------
for b in eb:
    b.select = b.select_head = b.select_tail = b.name.endswith(".L")
bpy.ops.armature.symmetrize(direction="POSITIVE_X")
missing = [b.name[:-2] + ".R" for b in eb if b.name.endswith(".L") and b.name[:-2] + ".R" not in eb]
assert not missing, missing

# 翅: 翅メッシュの面の法線を Z 軸に (X 軸回り = 羽ばたき、Y 軸回り = ひねり)
wing_mesh = bpy.data.objects["wing_geo1"]
for s, sgn in (("L", 1), ("R", -1)):
    pts = [wing_mesh.matrix_world @ v.co for v in wing_mesh.data.vertices
           if v.co.x * sgn > 0]
    n = plane_normal(pts)
    n = n if n.y >= 0 else -n           # 背中側 (+Y) を向く
    eb["wing." + s].align_roll(n)

bpy.ops.object.mode_set(mode="POSE")

# ---------------------------------------------------------------------------
# 6. ボーンコレクション
# ---------------------------------------------------------------------------
data = arm.data
for c in list(data.collections_all):
    data.collections.remove(c)
for cname, names in COLLECTIONS.items():
    coll = data.collections.new(cname)
    for n in names:
        for full in ([n] if n in data.bones else [f"{n}.{s}" for s in SIDES]):
            coll.assign(data.bones[full])
left = [b.name for b in data.bones if not b.collections]
assert not left, f"コレクション未割当: {left}"
data.display_type = "OCTAHEDRAL"
arm.show_in_front = True

# ---------------------------------------------------------------------------
# 7. IK
# ---------------------------------------------------------------------------
pb = arm.pose.bones


def add_ik_switch(ctrl, constraints):
    ctrl["ik_fk"] = 1.0
    ui = ctrl.id_properties_ui("ik_fk")
    ui.update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
              description="1 = IK、0 = FK")
    for con in constraints:
        d = con.driver_add("influence").driver
        d.type = "AVERAGE"
        var = d.variables.new()
        var.name = "ik_fk"
        var.targets[0].id = arm
        var.targets[0].data_path = f'pose.bones["{ctrl.name}"]["ik_fk"]'


def pose_error(names):
    bpy.context.view_layer.update()
    err = 0.0
    for n in names:
        p = pb[n]
        rest = p.bone.matrix_local
        err += sum((p.matrix.col[i].xyz - rest.col[i].xyz).length for i in range(4))
    return err


def best_pole_angle(con, names):
    best = (1e9, 0.0)
    for deg in range(-180, 180, 2):
        con.pole_angle = math.radians(deg)
        e = pose_error(names)
        if e < best[0]:
            best = (e, math.radians(deg))
    lo, hi = best[1] - math.radians(2), best[1] + math.radians(2)
    for _ in range(40):            # 黄金分割で微調整
        m1, m2 = lo + (hi - lo) * 0.382, lo + (hi - lo) * 0.618
        con.pole_angle = m1
        e1 = pose_error(names)
        con.pole_angle = m2
        e2 = pose_error(names)
        if e1 < e2:
            hi = m2
        else:
            lo = m1
    con.pole_angle = (lo + hi) / 2
    return pose_error(names)


for s in SIDES:
    for upper, lower, end, ctrl, pole in (
            ("thigh", "shin", "foot", "foot_ik", "knee_pole"),
            ("upper_arm", "forearm", "hand", "hand_ik", "elbow_pole")):
        lo = pb[f"{lower}.{s}"]
        ik = lo.constraints.new("IK")
        ik.name = "IK"
        ik.target, ik.subtarget = arm, f"{ctrl}.{s}"
        ik.pole_target, ik.pole_subtarget = arm, f"{pole}.{s}"
        ik.chain_count = 2
        ik.use_stretch = False
        err = best_pole_angle(ik, [f"{upper}.{s}", f"{lower}.{s}"])
        log(f"IK {lower}.{s}: pole_angle {math.degrees(ik.pole_angle):.2f} deg, rest error {err:.2e}")
        cr = pb[f"{end}.{s}"].constraints.new("COPY_ROTATION")
        cr.name = "IK Rotation"
        cr.target, cr.subtarget = arm, f"{ctrl}.{s}"
        add_ik_switch(pb[f"{ctrl}.{s}"], [ik, cr])
        for n in (upper, lower):
            pb[f"{n}.{s}"].ik_stretch = 0.0

    for p in (pb[f"knee_pole.{s}"], pb[f"elbow_pole.{s}"]):
        p.lock_rotation = (True, True, True)
        p.lock_rotation_w = True
        p.lock_scale = (True, True, True)

# 体幹・手足の骨は移動ロック (connect されていない子も回転で動かす)
for n in CENTER[1:] + [f"{b}.{s}" for b in ("upper_arm", "forearm", "hand", "shin", "foot", "toe")
                       + tuple(FINGERS) + tuple(ANTENNA) for s in SIDES]:
    pb[n].lock_location = (True, True, True)

# ---------------------------------------------------------------------------
# 8. ウェイト
# ---------------------------------------------------------------------------
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.update()


def bind(obj):
    """Armature モディファイア (先頭) と親子付け。"""
    mw = obj.matrix_world.copy()
    obj.parent = arm
    obj.parent_type = "OBJECT"
    obj.matrix_parent_inverse = arm.matrix_world.inverted()
    obj.matrix_world = mw
    mod = next((m for m in obj.modifiers if m.type == "ARMATURE"), None)
    if mod is None:
        mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    obj.modifiers.move(list(obj.modifiers).index(mod), 0)


# 8-1 体: 体の骨だけを deform にして自動ウェイト
body = bpy.data.objects["body_geo"]
saved = {b.name: b.use_deform for b in data.bones}
for b in data.bones:
    b.use_deform = b.name in BODY_DEFORM
for g in list(body.vertex_groups):
    body.vertex_groups.remove(g)
for o in bpy.context.selected_objects:
    o.select_set(False)
body.select_set(True)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.parent_set(type="ARMATURE_AUTO")
for b in data.bones:
    b.use_deform = saved[b.name]
used = {x.group for v in body.data.vertices for x in v.groups if x.weight > 0.01}
unweighted = sum(1 for v in body.data.vertices if not any(x.weight > 0 for x in v.groups))
log("body groups:", len(body.vertex_groups),
    "empty:", [g.name for g in body.vertex_groups if g.index not in used],
    "unweighted verts:", unweighted)
bind(body)


def side_of(co):
    return "L" if co.x > 0 else "R"


# 8-2 翅: 左右それぞれ wing.L / wing.R に 100%
for name in ("wing_geo1", "wing_geo2"):
    o = bpy.data.objects[name]
    for g in list(o.vertex_groups):
        o.vertex_groups.remove(g)
    groups = {s: o.vertex_groups.new(name=f"wing.{s}") for s in SIDES}
    for v in o.data.vertices:
        groups[side_of(o.matrix_world @ v.co)].add([v.index], 1.0, "REPLACE")
    bind(o)

# 8-3 目: head に 100%
eye = bpy.data.objects["eye_geo"]
for g in list(eye.vertex_groups):
    eye.vertex_groups.remove(g)
eye.vertex_groups.new(name="head").add(list(range(len(eye.data.vertices))), 1.0, "REPLACE")
bind(eye)

# 8-4 触角: 骨の線に沿った位置で、隣の骨となめらかにブレンド
ant = bpy.data.objects["antena_geo"]
for g in list(ant.vertex_groups):
    ant.vertex_groups.remove(g)
for s in SIDES:
    bones = [data.bones[f"{n}.{s}"] for n in ANTENNA]
    groups = [ant.vertex_groups.new(name=b.name) for b in bones]
    pts = [bones[0].head_local] + [b.tail_local for b in bones]
    lens = [(pts[i + 1] - pts[i]).length for i in range(len(bones))]
    acc = [0.0]
    for ln in lens:
        acc.append(acc[-1] + ln)
    mids = [(acc[i] + acc[i + 1]) / 2 for i in range(len(bones))]
    for v in ant.data.vertices:
        co = ant.matrix_world @ v.co
        if side_of(co) != s:
            continue
        # 最も近い線分上の弧長
        best = (1e9, 0.0)
        for i in range(len(bones)):
            a, b = pts[i], pts[i + 1]
            ab = b - a
            t = max(0.0, min(1.0, (co - a).dot(ab) / ab.length_squared))
            d = (co - (a + ab * t)).length
            if d < best[0]:
                best = (d, acc[i] + t * lens[i])
        sv = best[1]
        if sv <= mids[0]:
            groups[0].add([v.index], 1.0, "REPLACE")
        elif sv >= mids[-1]:
            groups[-1].add([v.index], 1.0, "REPLACE")
        else:
            j = next(j for j in range(len(mids) - 1) if sv < mids[j + 1])
            t = (sv - mids[j]) / (mids[j + 1] - mids[j])
            groups[j].add([v.index], 1.0 - t, "REPLACE")
            groups[j + 1].add([v.index], t, "REPLACE")
bind(ant)

# ---------------------------------------------------------------------------
# 9. 口 (straw_geo): butterfly_proboscis アドオンの Rig This Mesh
# ---------------------------------------------------------------------------
if ADDON_PARENT and ADDON_PARENT not in sys.path:
    sys.path.insert(0, ADDON_PARENT)
if "proboscis_rig_mesh" not in dir(bpy.ops.object):
    import butterfly_proboscis
    butterfly_proboscis.register()

before = set(bpy.data.objects)
for o in bpy.context.selected_objects:
    o.select_set(False)
straw.select_set(True)
bpy.context.view_layer.objects.active = straw
res = bpy.ops.object.proboscis_rig_mesh(armature_name=arm.name, parent_bone="head",
                                        prefix="proboscis", bone_count=PROBOSCIS_BONES)
log("proboscis:", res)
bpy.ops.object.mode_set(mode="OBJECT")
grp = bpy.data.collections["bug_grp"]
for o in set(bpy.data.objects) - before:      # 目標の Empty を bug_grp へ
    for c in list(o.users_collection):
        c.objects.unlink(o)
    grp.objects.link(o)
    o.parent = arm
    o.matrix_parent_inverse = arm.matrix_world.inverted()
    log("added object:", o.name)

# ---------------------------------------------------------------------------
# 10. 仕上げ
# ---------------------------------------------------------------------------
for p in arm.pose.bones:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)
for o in bpy.context.selected_objects:
    o.select_set(False)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="POSE")
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
log("saved", OUT_PATH)

"""
bug_v014.blend 用 虫リグ セットアップ

使い方 (コマンドライン):
  blender -b bug_v014.blend --python rig_bug.py -- bug_v014_rig.blend
  (Blender の Scripting タブで実行する場合は、OUT_PATH を書き換えてから「実行」)

やること:
  - ボーン名の整理 (下の RENAME)
  - 体幹ボーンを x = 0 に揃えてロール 0、手足・触角・翅のロールを曲がる面に合わせて計算
  - 指を手首の子に付け替え、左 (.L) を右 (.R) にミラー
  - 足と腕に IK (IK/FK 切替プロパティ付き)、全体を動かす root を追加
  - ウェイト: 体 = 自動ウェイト (体の骨だけ)、触角・翅・目 = 各メッシュを専用の骨だけに 100%
    → 触角・翅・口を動かしても体のメッシュは動かない
  - 口 (straw_geo): 同じ長さの B-Bone チェーン。スライダーで根元からほどけて伸びる (アドオン不要)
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

RIG_NAME = "bug_rig"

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
    "Wings": ["wing_root", "wing_tip"],
    "Wings Deform": ["wing"],
    "Wings MCH": ["MCH-wing_end"],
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

# 翅のコントローラー
#   wing_root : 付け根。回すと翅全体が羽ばたく・ひねる
#   wing_tip  : 先端。動かすと翅が先端に向かってしなり、回すと先端の向き (しなりの形) とひねりが変わる
#   wing      : 変形用の B-Bone (付け根 → 先端の 2 つのハンドルで曲がる)
WING_BBONE_SEGMENTS = 12
for s, sgn in (("L", 1), ("R", -1)):
    w = eb["wing." + s]
    d = (w.tail - w.head).normalized()
    # 骨の長さを翅の先端まで延ばす (方向・付け根・ロールはそのまま)
    reach = max((wing_mesh.matrix_world @ v.co - w.head).dot(d)
                for v in wing_mesh.data.vertices if v.co.x * sgn > 0)
    roll = w.roll
    w.tail = w.head + d * reach
    w.roll = roll
    root_b = eb.new("wing_root." + s)
    root_b.head, root_b.tail = w.head.copy(), w.head + d * reach * 0.3
    root_b.roll = roll
    root_b.parent = w.parent
    root_b.use_deform = False
    tip_b = eb.new("wing_tip." + s)
    tip_b.head, tip_b.tail = w.tail.copy(), w.tail + d * reach * 0.2
    tip_b.roll = roll
    tip_b.parent = root_b
    tip_b.use_deform = False
    # 先端側のハンドル (内部用): wing_tip の子。翅の傾きの 2 倍だけ向きを変えて、
    # 先端を動かしたときに翅が S 字でなく弓なり (円弧) にしなるようにする
    end_b = eb.new("MCH-wing_end." + s)
    end_b.head, end_b.tail = tip_b.head.copy(), tip_b.head + d * reach * 0.1
    end_b.roll = roll
    end_b.parent = tip_b
    end_b.use_deform = False
    w.parent = root_b
    w.use_connect = False
    w.bbone_segments = WING_BBONE_SEGMENTS
    w.bbone_handle_type_start = "TANGENT"
    w.bbone_custom_handle_start = root_b
    w.bbone_handle_type_end = "TANGENT"
    w.bbone_custom_handle_end = end_b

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
data.collections["Wings MCH"].is_visible = False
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

# 触角: 根元 (antenna.01) を回すと、先の骨も同じだけずつ回って全体がぐねりと曲がる
#   X 回転 = 巻く向き、Z 回転 = 横。ひねり (Y) は伝えない
#   先の骨は Copy Rotation (Before) なので、1 本ずつ回して上乗せもできる
ANTENNA_BBONE_SEGMENTS = 6
for s in SIDES:
    for i, n in enumerate(ANTENNA):
        name = f"{n}.{s}"
        data.bones[name].bbone_segments = ANTENNA_BBONE_SEGMENTS
        if i == 0:
            continue
        cr = pb[name].constraints.new("COPY_ROTATION")
        cr.name = "Follow Root"
        cr.target, cr.subtarget = arm, f"{ANTENNA[0]}.{s}"
        cr.use_y = False
        cr.mix_mode = "BEFORE"
        cr.owner_space = cr.target_space = "LOCAL"

# 翅: wing は wing_tip の方を向く (長さは変わらない)。wing_tip の Y 回転で先端側がひねれる
for s in SIDES:
    w = pb["wing." + s]
    dt = w.constraints.new("DAMPED_TRACK")
    dt.name = "Track Tip"
    dt.target, dt.subtarget = arm, "wing_tip." + s
    d = w.driver_add("bbone_rollout").driver
    d.type = "SUM"
    v = d.variables.new()
    v.name = "twist"
    v.type = "TRANSFORMS"
    v.targets[0].id = arm
    v.targets[0].bone_target = "wing_tip." + s
    v.targets[0].transform_type = "ROT_Y"
    v.targets[0].rotation_mode = "SWING_TWIST_Y"
    v.targets[0].transform_space = "LOCAL_SPACE"
    for _ in range(2):          # 翅の傾き (wing の回転) を 2 回上乗せ = 2 倍
        cr = pb["MCH-wing_end." + s].constraints.new("COPY_ROTATION")
        cr.name = "Double Bend"
        cr.target, cr.subtarget = arm, "wing." + s
        cr.mix_mode = "BEFORE"
        cr.owner_space = cr.target_space = "LOCAL"
    w.lock_location = (True, True, True)
    w.lock_rotation = (True, True, True)
    w.lock_rotation_w = True
    pb["wing_root." + s].lock_location = (True, True, True)
    pb["wing_tip." + s].lock_scale = (True, True, True)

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
# 9. 口 (straw_geo): 同じ長さの B-Bone チェーン + ほどく仕組み
#    proboscis_base    : 口の付け根。回すと口全体の向きが変わる
#    proboscis_uncoil  : スライダー。ローカル Y に 0 → UNCOIL_DIST 動かすと
#                        根元から順にほどけて伸びる (0 = 巻いた形 = 元の形)
#    proboscis_bend.01〜: 区間ごとの曲げ (X 回転 = 巻く向き、Z 回転 = 横)
#    proboscis.01〜    : 変形用 (全部同じ長さの B-Bone)。ドライバーで動くので直接は回さない
# ---------------------------------------------------------------------------
import numpy as np

PROB_MAX_BEND = math.radians(65.0)   # 骨 1 本あたりの最大の曲がり (B-Bone なのでこれ以下なら十分なめらか)
PROB_MIN_BONES = 32
PROB_BBONE_SEGMENTS = 16
PROB_BEND_CTRLS = 4                  # 曲げコントロールの数
PROB_EXT_BEND = math.radians(20.0)   # 伸ばしきったときに残す反り (巻く向き)
PROB_SOFTNESS = 0.3                  # ほどける境目の幅 (全長に対する割合)
UNCOIL_DIST = 0.05                   # スライダーの移動量 (これで 100% 伸びる)


def _arc(pts):
    return np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])


def tube_centerline(obj):
    """四角ポリゴンの筒メッシュの中心線 (根元 = 渦の外側の端 → 先端)。

    筒の輪 (エッジループ) をトポロジーからたどり、各輪の頂点の平均を中心にする。
    きつく巻いた所でも輪がまざらない。両端はキャップの先まで接線方向に延ばす。
    """
    mw = obj.matrix_world
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    co = np.array([tuple(mw @ v.co) for v in bm.verts])
    rings = set()
    for e0 in bm.edges:
        loop, e, v = [e0], e0, e0.verts[1]
        while True:
            if len(v.link_edges) != 4:
                loop = None
                break
            faces = set(e.link_faces)
            nxt = [x for x in v.link_edges if x is not e and not (set(x.link_faces) & faces)]
            if len(nxt) != 1:
                loop = None
                break
            e = nxt[0]
            if e is e0:
                break
            loop.append(e)
            v = e.other_vert(v)
            if len(loop) > 128:
                loop = None
                break
        if loop:
            rings.add(frozenset(x for ed in loop for x in (ed.verts[0].index, ed.verts[1].index)))
    sizes = [len(r) for r in rings]
    size = max(set(sizes), key=sizes.count)          # 筒の輪の頂点数 (いちばん多いもの)
    rings = [r for r in rings if len(r) == size]
    owner = {}
    for k, r in enumerate(rings):
        for i in r:
            owner[i] = k
    nbr = [set() for _ in rings]
    for ed in bm.edges:
        a, b = ed.verts[0].index, ed.verts[1].index
        if a in owner and b in owner and owner[a] != owner[b]:
            nbr[owner[a]].add(owner[b])
            nbr[owner[b]].add(owner[a])
    ends = [k for k in range(len(rings)) if len(nbr[k]) == 1]
    assert len(ends) == 2, "口のメッシュが 1 本の筒になっていません"
    centers = np.array([co[list(r)].mean(axis=0) for r in rings])
    mid = centers.mean(axis=0)
    start = max(ends, key=lambda k: np.linalg.norm(centers[k] - mid))  # 渦の外側 = 根元
    order, prev, cur = [start], None, start
    while True:
        nx = [k for k in nbr[cur] if k != prev]
        if not nx:
            break
        prev, cur = cur, nx[0]
        order.append(cur)
    pts = centers[order]
    # キャップ (どの輪にも入っていない頂点) の先端まで延ばす
    cap = np.array([i for i in range(len(co)) if i not in owner])
    out = []
    for end, prev_pt in ((pts[0], pts[1]), (pts[-1], pts[-2])):
        t = (end - prev_pt) / np.linalg.norm(end - prev_pt)
        near = cap[np.linalg.norm(co[cap] - end, axis=1) < np.linalg.norm(pts[0] - pts[1]) * 4]
        reach = float(np.max((co[near] - end) @ t)) if len(near) else 0.0
        out.append(end + t * max(reach, 0.0))
    bm.free()
    log(f"proboscis: {len(rings)} rings x {size} verts")
    return np.vstack([out[0], pts, out[1]])


def equal_chain(pts, count):
    """折れ線に沿って、直線距離がすべて同じ count 本の骨の関節位置 (最後の関節 = 先端)。"""
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    seg_arc = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(seg_arc[-1])

    def place(length):
        """length の弦で count 本置く。(関節, 最後の関節から先端までの残りの弧長 / 置けなければ None)"""
        joints, cur, k, arc = [pts[0]], pts[0], 0, 0.0
        for _ in range(count):
            hit = None
            for j in range(k, len(pts) - 1):
                if np.linalg.norm(pts[j + 1] - cur) >= length:
                    d, f = pts[j + 1] - pts[j], pts[j] - cur
                    dd, fd = float(d @ d), float(f @ d)
                    disc = max(fd * fd - dd * (float(f @ f) - length * length), 0.0)
                    t = min(max((-fd + math.sqrt(disc)) / max(dd, 1e-20), 0.0), 1.0)
                    hit = (pts[j] + d * t, j, seg_arc[j] + seg[j] * t)
                    break
            if hit is None:
                return joints, None
            cur, k, arc = hit
            joints.append(cur)
        return joints, total - arc

    lo, hi = total / count * 0.5, total / count
    for _ in range(80):
        m = 0.5 * (lo + hi)
        rest = place(m)[1]
        if rest is None:
            hi = m
        else:
            lo = m
    # 先端はきつく巻いているので、最後の関節は先端のわずかに手前で止まる
    # (先端までの頂点は最後の骨が受け持つ)
    joints, _ = place(lo)
    return [V(j) for j in joints]


def signed_angle(a, b, axis):
    return math.atan2(axis.dot(a.cross(b)), a.dot(b))


# --- 中心線 (左右対称なので x = 0 の面に乗せる) ---
co = np.array([tuple(straw.matrix_world @ v.co) for v in straw.data.vertices])
center_pts = tube_centerline(straw)
center_pts[:, 0] = 0.0
center_arc = _arc(center_pts)
AX = V((1, 0, 0))                     # 巻きの軸 = 骨の X 軸 (全部同じ向き)

# 骨の本数: 1 本あたりの曲がりが PROB_MAX_BEND 以下になる最小の本数
for count in range(PROB_MIN_BONES, 200):
    joints = equal_chain(center_pts, count)
    dirs = [(joints[i + 1] - joints[i]).normalized() for i in range(count)]
    rel = [0.0] + [signed_angle(dirs[i - 1], dirs[i], AX) for i in range(1, count)]
    if max(abs(a) for a in rel) <= PROB_MAX_BEND:
        break
lens = [(joints[i + 1] - joints[i]).length for i in range(count)]
log(f"proboscis: {count} bones, length {min(lens):.5f}-{max(lens):.5f}, "
    f"max bend {math.degrees(max(abs(a) for a in rel)):.1f} deg, total {sum(lens):.4f}")

# --- 骨 ---
set_mode(arm, "EDIT")
eb = arm.data.edit_bones
seg = lens[0]
base = eb.new("proboscis_base")
base.head = joints[0] - dirs[0] * seg * 2.5
base.tail = joints[0].copy()
roll_x_to(base, AX)
base.parent = eb["head"]
base.use_deform = False

def_names = [f"proboscis.{i + 1:02d}" for i in range(count)]
prev = base
for i, n in enumerate(def_names):
    b = eb.new(n)
    b.head, b.tail = joints[i].copy(), joints[i + 1].copy()
    roll_x_to(b, AX)
    b.parent = prev
    b.use_connect = True
    b.bbone_segments = PROB_BBONE_SEGMENTS
    b.bbone_handle_type_start = "AUTO"
    b.bbone_handle_type_end = "AUTO"
    b.inherit_scale = "NONE"
    prev = b

# ほどくスライダー: 付け根の前 (-Y) に置き、前へ引くと伸びる
sl = eb.new("proboscis_uncoil")
sl.head = joints[0] + V((0, -0.03, 0))
sl.tail = sl.head + V((0, -0.02, 0))
roll_x_to(sl, AX)
sl.parent = base
sl.use_deform = False

# 曲げコントロール: 区間の最初の骨の付け根に置き、1 つ手前の骨の子に
sections = [round(k * count / PROB_BEND_CTRLS) for k in range(PROB_BEND_CTRLS + 1)]
bend_names = []
for k in range(PROB_BEND_CTRLS):
    a = sections[k]
    n = f"proboscis_bend.{k + 1:02d}"
    b = eb.new(n)
    b.head = joints[a].copy()
    b.tail = joints[a] + dirs[a] * seg * 1.5
    roll_x_to(b, AX)
    b.parent = eb[def_names[a - 1]] if a > 0 else base
    b.use_deform = False
    bend_names.append(n)

bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones

for c in ("Proboscis", "Proboscis Deform"):
    data.collections.new(c)
for n in ["proboscis_base", "proboscis_uncoil"] + bend_names:
    data.collections["Proboscis"].assign(data.bones[n])
for n in def_names:
    data.collections["Proboscis Deform"].assign(data.bones[n])

# スライダーは Y 方向だけ 0〜UNCOIL_DIST
p = pb["proboscis_uncoil"]
p.lock_location = (True, False, True)
p.lock_rotation = (True, True, True)
p.lock_rotation_w = True
p.lock_scale = (True, True, True)
lim = p.constraints.new("LIMIT_LOCATION")
lim.use_min_y = lim.use_max_y = True
lim.min_y, lim.max_y = 0.0, UNCOIL_DIST
lim.owner_space = "LOCAL"
lim.use_transform_limit = True
for n in bend_names:
    p = pb[n]
    p.rotation_mode = "XYZ"
    p.lock_location = (True, True, True)
    p.lock_rotation = (False, True, False)
    p.lock_scale = (True, True, True)
pb["proboscis_base"].rotation_mode = "XYZ"


def add_var(drv, name, bone, ttype):
    v = drv.variables.new()
    v.name = name
    v.type = "TRANSFORMS"
    v.targets[0].id = arm
    v.targets[0].bone_target = bone
    v.targets[0].transform_type = ttype
    v.targets[0].transform_space = "LOCAL_SPACE"


# ほどく: 骨 i は位置 t_i に「ほどけの波」が来たとき、巻いた角度から伸ばした角度へ移る
L = sum(lens)
mids = [(sum(lens[:i]) + lens[i] / 2) / L for i in range(count)]
ext = [0.0] + [PROB_EXT_BEND / (count - 1)] * (count - 1)
w = PROB_SOFTNESS
complex_exprs = 0
for i, n in enumerate(def_names):
    p = pb[n]
    p.rotation_mode = "XYZ"
    p.lock_location = (True, True, True)
    k = next(j for j in range(PROB_BEND_CTRLS) if sections[j] <= i < sections[j + 1])
    share = 1.0 / (sections[k + 1] - sections[k])
    # 波の位置 = u * (1 + w) - w。 t_i より手前 w の範囲でなめらかに 0 → 1
    t0 = mids[i] - w
    delta = ext[i] - rel[i]
    fx = p.driver_add("rotation_euler", 0).driver
    fx.type = "SCRIPTED"
    add_var(fx, "u", "proboscis_uncoil", "LOC_Y")
    add_var(fx, "bx", bend_names[k], "ROT_X")
    fx.expression = (f"{delta:.6f}*smoothstep({t0:.5f},{mids[i]:.5f},"
                     f"u*{(1 + w) / UNCOIL_DIST:.6f}-{w:.5f})+bx*{share:.6f}")
    fz = p.driver_add("rotation_euler", 2).driver
    fz.type = "SCRIPTED"
    add_var(fz, "bz", bend_names[k], "ROT_Z")
    fz.expression = f"bz*{share:.6f}"
    complex_exprs += (not fx.is_simple_expression) + (not fz.is_simple_expression)
assert complex_exprs == 0, "ドライバー式が Simple Expression になっていません"

# --- ウェイト: 弧長で 1 本の骨に 100% (B-Bone がなめらかにつなぐ) ---
bpy.ops.object.mode_set(mode="OBJECT")
for g in list(straw.vertex_groups):
    straw.vertex_groups.remove(g)
groups = [straw.vertex_groups.new(name=n) for n in def_names]
# 頂点を、いちばん近い骨 (線分) に割り当てる
jt = np.array([tuple(j) for j in joints])
a_, b_ = jt[:-1], jt[1:]
ab = b_ - a_
ab2 = np.einsum("ij,ij->i", ab, ab)
co_c = co.copy()
co_c[:, 0] = 0.0                      # 中心面に投影して左右の差をなくす
assign = [[] for _ in range(count)]
for vi, c in enumerate(co_c):
    t = np.clip(np.einsum("ij,ij->i", c - a_, ab) / ab2, 0, 1)
    d = np.linalg.norm(a_ + ab * t[:, None] - c, axis=1)
    assign[int(np.argmin(d))].append(vi)
for g, idx in zip(groups, assign):
    if idx:
        g.add(idx, 1.0, "REPLACE")
bind(straw)

# ---------------------------------------------------------------------------
# 10. 仕上げ
# ---------------------------------------------------------------------------
# 中身が空のアクション (元ファイルの ArmatureAction) が割り当たっていると、
# 「ユーザー トランスフォームをクリア」が何も戻さないので外す (キーがあるときは残す)
ad = arm.animation_data
if ad and ad.action:
    act = ad.action
    keys = sum(len(cb.fcurves) for layer in act.layers for st in layer.strips for cb in st.channelbags)
    if keys == 0:
        ad.action = None
        if act.users == 0:
            bpy.data.actions.remove(act)
        log("removed empty action from the rig")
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

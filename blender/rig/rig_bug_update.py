"""
bug リグの更新 (bug_v015.blend 用。rig_bug.py で作ったリグの上に実行する)

使い方:
  blender -b bug_v015.blend --python rig_bug_update.py -- bug_v015_rig.blend

やること (ウェイトの左側・骨の位置・オブジェクトの位置はそのまま):
  1. body_geo のウェイトを左 → 右へミラーコピー (.L ⇔ .R を入れ替え)
  2. 足の IK コントロールを足の下に水平に置き直し、つま先の付け根を支点にする
     → foot_ik を回すと、つま先は地面に付いたまま、かかとだけ上がる
  3. 手の IK コントロールを手首から外向きに置き直す (hand と重ならない)
  4. 変形用の骨 (翅・口) のコレクションを初期状態で非表示にする (コントローラーと重ならない)

何度実行しても同じ結果になる (前回作った骨は作り直す)。
"""

import bpy
import sys
import numpy as np
from mathutils import Vector, kdtree

V = Vector
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

SIDES = (("L", 1), ("R", -1))
MIRROR_TOL = 1e-4          # 左右の頂点を対応させる距離の許容値
CENTER_TOL = 1e-5          # |x| がこれ以下の頂点は中心線上
HAND_IK_LENGTH = 0.07      # 手の IK コントロールの長さ (手首から外向き)
HEEL_BACK = 0.035          # 足の IK コントロールの後ろ端 = 足首の真下からさらに後ろへ
HIDE_COLLECTIONS = ("Wings Deform", "Proboscis Deform")


def log(*a):
    print("[rig_bug_update]", *a)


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


def flip_name(n):
    if n.endswith(".L"):
        return n[:-2] + ".R"
    if n.endswith(".R"):
        return n[:-2] + ".L"
    return n


# ---------------------------------------------------------------------------
# 1. ウェイト: 左 → 右
# ---------------------------------------------------------------------------
set_mode(arm, "OBJECT")
verts = body.data.vertices
co = [v.co.copy() for v in verts]          # メッシュのローカル座標 (左右対称の面 x = 0)
kd = kdtree.KDTree(len(co))
for i, c in enumerate(co):
    kd.insert(c, i)
kd.balance()

groups = body.vertex_groups
for n in [g.name for g in groups]:          # 片側にしかないグループは反対側も作る
    if groups.get(flip_name(n)) is None:
        groups.new(name=flip_name(n))
idx_of = {g.name: g.index for g in groups}
name_of = {g.index: g.name for g in groups}
src = [{name_of[g.group]: g.weight for g in v.groups if g.weight > 0} for v in verts]

n_right = n_center = 0
worst = 0.0
new_w = {}
for i, c in enumerate(co):
    if c.x < -CENTER_TOL:                   # 右側: 鏡像の左の頂点からコピー
        _, j, d = kd.find(V((-c.x, c.y, c.z)))
        worst = max(worst, d)
        if d > MIRROR_TOL:
            raise RuntimeError(f"頂点 {i} に左右対称の相手が見つかりません (距離 {d:.6f})")
        new_w[i] = {flip_name(n): w for n, w in src[j].items()}
        n_right += 1
    elif c.x <= CENTER_TOL:                 # 中心線上: 左側の値を右にも入れて合計を元に戻す
        w = dict(src[i])
        total = sum(w.values())
        for n in list(w):
            if n.endswith(".L"):
                w[flip_name(n)] = w[n]
        s = sum(w.values())
        if s > 0 and total > 0:
            w = {n: x * total / s for n, x in w.items()}
        new_w[i] = w
        n_center += 1
for i, w in new_w.items():
    for g in verts[i].groups[:]:
        groups[g.group].remove([i])
    for n, x in w.items():
        groups[idx_of[n]].add([i], x, "REPLACE")
log(f"weights mirrored: {n_right} right verts, {n_center} center verts, max mirror distance {worst:.2e}")

# ---------------------------------------------------------------------------
# 2〜3. IK コントロールの作り直し
# ---------------------------------------------------------------------------
set_mode(arm, "EDIT")
eb = data.edit_bones
for b in [b for b in eb if b.name.startswith(("MCH-foot_ik", "MCH-hand_ik", "MCH-toe"))]:
    eb.remove(b)

for s, sgn in SIDES:
    foot, toe = eb["foot." + s], eb["toe." + s]
    # 足: つま先の付け根 (関節) から、かかとの後ろへ水平に
    ctrl = eb["foot_ik." + s]
    ball = toe.head.copy()
    heel = V((foot.head.x, foot.head.y + HEEL_BACK, ball.z))
    ctrl.head, ctrl.tail = ball, heel
    ctrl.align_roll(V((0, 0, 1)))           # Z 軸 = 上。X 回転でかかとが上下する
    # IK の目標 (足首) と足の向き: foot_ik の子
    t = eb.new("MCH-foot_ik." + s)
    t.head, t.tail, t.roll = foot.head.copy(), foot.tail.copy(), foot.roll
    t.parent = ctrl
    t.use_deform = False
    # つま先: foot_ik の位置と、かかとの上げ下げ以外の回転だけについていく
    piv = eb.new("MCH-toe_pivot." + s)
    piv.head, piv.tail, piv.roll = ctrl.head.copy(), ctrl.tail.copy(), ctrl.roll
    piv.parent = eb["root"]
    piv.use_deform = False
    tt = eb.new("MCH-toe." + s)
    tt.head, tt.tail, tt.roll = toe.head.copy(), toe.tail.copy(), toe.roll
    tt.parent = piv
    tt.use_deform = False

    # 手: 手首から体の外側へ
    hand = eb["hand." + s]
    ctrl = eb["hand_ik." + s]
    ctrl.head = hand.head.copy()
    ctrl.tail = hand.head + V((sgn * HAND_IK_LENGTH, 0, 0))
    ctrl.align_roll(V((0, 0, 1)))
    t = eb.new("MCH-hand_ik." + s)
    t.head, t.tail, t.roll = hand.head.copy(), hand.tail.copy(), hand.roll
    t.parent = ctrl
    t.use_deform = False

bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones

mch = data.collections.get("IK MCH") or data.collections.new("IK MCH")
mch.is_visible = False
for s, _ in SIDES:
    for n in ("MCH-foot_ik", "MCH-toe_pivot", "MCH-toe", "MCH-hand_ik"):
        mch.assign(data.bones[f"{n}.{s}"])

    for end, lower, ctrl in (("foot", "shin", "foot_ik"), ("hand", "forearm", "hand_ik")):
        ik = pb[f"{lower}.{s}"].constraints["IK"]
        ik.subtarget = f"MCH-{ctrl}.{s}"
        pb[f"{end}.{s}"].constraints["IK Rotation"].subtarget = f"MCH-{ctrl}.{s}"

    p = pb["foot_ik." + s]
    p.rotation_mode = "XYZ"                 # X = かかとの上げ下げ、Z = 向き、Y = 横の傾き
    piv = pb["MCH-toe_pivot." + s]
    for c in list(piv.constraints):
        piv.constraints.remove(c)
    cl = piv.constraints.new("COPY_LOCATION")
    cl.target, cl.subtarget = arm, "foot_ik." + s
    cr = piv.constraints.new("COPY_ROTATION")
    cr.target, cr.subtarget = arm, "foot_ik." + s
    cr.use_x = False                        # かかとの上げ下げはつま先に伝えない
    cr.euler_order = "XYZ"
    cr.owner_space = cr.target_space = "LOCAL"

    toe = pb["toe." + s]
    for c in [c for c in toe.constraints if c.name == "IK Toe"]:
        toe.constraints.remove(c)
    ct = toe.constraints.new("COPY_ROTATION")
    ct.name = "IK Toe"
    ct.target, ct.subtarget = arm, "MCH-toe." + s
    d = ct.driver_add("influence").driver   # foot_ik の ik_fk に合わせて切り替え
    d.type = "AVERAGE"
    v = d.variables.new()
    v.name = "ik_fk"
    v.targets[0].id = arm
    v.targets[0].data_path = f'pose.bones["foot_ik.{s}"]["ik_fk"]'

# ---------------------------------------------------------------------------
# 4. 変形用の骨は初期状態で非表示
# ---------------------------------------------------------------------------
for n in HIDE_COLLECTIONS:
    c = data.collections.get(n)
    if c is not None:
        c.is_visible = False

for p in pb:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)
bpy.ops.object.mode_set(mode="OBJECT")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

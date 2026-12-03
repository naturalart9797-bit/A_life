"""
bug リグ: 左半身 → 右半身へのミラー (左を調整したファイルに実行する。v017 以降で使用)

使い方:
  blender -b bug_v018.blend --python rig_bug_mirror.py -- bug_v018_mirrored.blend

やること:
  1. 左のウェイトの塗り残し・はみ出しの掃除 (骨から離れていて、骨の階層でも離れたグループの小さなウェイトを消す)
  2. ウェイトを左 → 右へミラー (body_geo・antena_geo・翅。.L ⇔ .R を入れ替え。中心線上は左の値を右にも入れて合計 1)
  3. 骨の位置: 左 (.L) の骨の位置・ロールを右 (.R) にミラー
  4. 腕・脚の IK のポール角度を、新しい骨の位置で計算し直す (IK にしてもレストの形が変わらない)
  5. 右の ik_fk を左と同じ値にする
"""

import bpy
import sys
import math
from mathutils import Vector, kdtree
from mathutils.geometry import intersect_point_line

V = Vector
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

CENTER_TOL = 1e-5
MIRROR_TOL = 1e-4
STRAY_HOPS = 3          # 一番強い骨から骨の階層でこれ以上離れていて
STRAY_DIST = 0.15       # 骨からこれ以上離れている (+ 骨の長さの 25%) 小さなウェイトは消す
STRAY_MAX_W = 0.3


def log(*a):
    print("[rig_bug_mirror]", *a)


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


set_mode(arm, "OBJECT")
# 中身が空のアクションが付いていると「ユーザートランスフォームをクリア」が効かなくなるので外す
ad = arm.animation_data
if ad and ad.action and not any(len(cb.fcurves) for layer in ad.action.layers
                                for st in layer.strips for cb in st.channelbags):
    log("removed empty action:", ad.action.name)
    act = ad.action
    ad.action = None
    if act.users == 0:
        bpy.data.actions.remove(act)
saved_action = ad.action if ad else None
if saved_action is not None:          # キーのあるアクションは、ポール角度の計算中だけ外す
    ad.action = None
bones = data.bones
groups = body.vertex_groups
verts = body.data.vertices
name_of = {g.index: g.name for g in groups}
to_arm = arm.matrix_world.inverted() @ body.matrix_world

# ---------------------------------------------------------------------------
# 1. はみ出したウェイトの掃除 (左と中心)
# ---------------------------------------------------------------------------
def ancestors(name):
    out, b = [], bones[name]
    while b:
        out.append(b.name)
        b = b.parent
    return out


def hops(a, b):
    ca, cb = ancestors(a), ancestors(b)
    for i, n in enumerate(ca):
        if n in cb:
            return i + cb.index(n)
    return 99


removed = []
for v in verts:
    if v.co.x < -CENTER_TOL:
        continue
    ws = {name_of[g.group]: g.weight for g in v.groups if g.weight > 0}
    if not ws:
        continue
    dom = max(ws, key=ws.get)
    p = to_arm @ v.co
    drop = []
    for n, w in ws.items():
        if n == dom or w > STRAY_MAX_W or n not in bones or hops(dom, n) < STRAY_HOPS:
            continue
        b = bones[n]
        _, f = intersect_point_line(p, b.head_local, b.tail_local)
        f = min(max(f, 0.0), 1.0)
        d = (p - b.head_local.lerp(b.tail_local, f)).length
        if d > STRAY_DIST + b.length * 0.25:
            drop.append(n)
    if drop:
        total = sum(ws.values())
        for n in drop:
            groups[n].remove([v.index])
            removed.append((v.index, n, round(ws[n], 3)))
            del ws[n]
        s = sum(ws.values())
        for n, w in ws.items():
            groups[n].add([v.index], w * total / s, "REPLACE")
log(f"stray weights removed: {len(removed)}", removed[:12])

# ---------------------------------------------------------------------------
# 2. ウェイト: 左 → 右
# ---------------------------------------------------------------------------
MIRROR_MESHES = ["body_geo", "antena_geo", "wing_geo1", "wing_geo2"]   # 左右で 1 つのメッシュになっているもの


def mirror_weights(obj):
    """obj のウェイトを左 → 右へ。左右対称でないメッシュはそのまま (False を返す)。"""
    verts, groups = obj.data.vertices, obj.vertex_groups
    co = [v.co.copy() for v in verts]
    kd = kdtree.KDTree(len(co))
    for i, c in enumerate(co):
        kd.insert(c, i)
    kd.balance()
    pairs = {}
    for i, c in enumerate(co):
        if c.x < -CENTER_TOL:
            _, j, d = kd.find(V((-c.x, c.y, c.z)))
            if d > MIRROR_TOL:
                log(f"{obj.name}: 頂点 {i} に左右対称の相手が無いのでミラーしません (距離 {d:.6f})")
                return False
            pairs[i] = j
    for n in [g.name for g in groups]:
        if groups.get(flip_name(n)) is None:
            groups.new(name=flip_name(n))
    idx_of = {g.name: g.index for g in groups}
    name_of = {g.index: g.name for g in groups}
    src = [{name_of[g.group]: g.weight for g in v.groups if g.weight > 0} for v in verts]
    new_w, n_c = {}, 0
    for i, c in enumerate(co):
        if i in pairs:
            new_w[i] = {flip_name(n): w for n, w in src[pairs[i]].items()}
        elif abs(c.x) <= CENTER_TOL:
            w = {n: x for n, x in src[i].items() if not n.endswith(".R")}
            for n in list(w):
                if n.endswith(".L"):
                    w[flip_name(n)] = w[n]
            s = sum(w.values())
            new_w[i] = {n: x / s for n, x in w.items()} if s > 0 else w
            n_c += 1
    for i, w in new_w.items():
        for g in verts[i].groups[:]:
            groups[g.group].remove([i])
        for n, x in w.items():
            groups[idx_of[n]].add([i], x, "REPLACE")
    log(f"weights mirrored ({obj.name}): {len(pairs)} right verts, {n_c} center verts")
    return True


for name in MIRROR_MESHES:
    o = bpy.data.objects.get(name)
    if o is not None and o.type == "MESH" and len(o.vertex_groups):
        ok = mirror_weights(o)
        if name == "body_geo" and not ok:
            raise RuntimeError("body_geo が左右対称ではありません")

# ---------------------------------------------------------------------------
# 3. 骨: 左 → 右
# ---------------------------------------------------------------------------
set_mode(arm, "EDIT")
eb = data.edit_bones
moved = []
for b in eb:
    if not b.name.endswith(".L"):
        continue
    r = eb.get(flip_name(b.name))
    if r is None:
        continue
    h = V((-b.head.x, b.head.y, b.head.z))
    t = V((-b.tail.x, b.tail.y, b.tail.z))
    if (r.head - h).length > 1e-6 or (r.tail - t).length > 1e-6 or abs(r.roll + b.roll) > 1e-5:
        moved.append(r.name)
        r.head, r.tail = h, t
        r.roll = -b.roll
log("right bones mirrored:", moved)

# ---------------------------------------------------------------------------
# 4. IK のポール角度 (レストポーズのまま IK にできるように)
# ---------------------------------------------------------------------------
bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones
for p in pb:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)


def pose_error(names):
    bpy.context.view_layer.update()
    return sum(sum((pb[n].matrix.col[i].xyz - pb[n].bone.matrix_local.col[i].xyz).length
                   for i in range(4)) for n in names)


def best_pole_angle(con, names):
    best = (1e9, 0.0)
    for deg in range(-180, 180, 2):
        con.pole_angle = math.radians(deg)
        e = pose_error(names)
        if e < best[0]:
            best = (e, math.radians(deg))
    lo, hi = best[1] - math.radians(2), best[1] + math.radians(2)
    for _ in range(40):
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


for s in ("L", "R"):
    for upper, lower, ctrl in (("upper_arm", "forearm", "hand_ik"), ("thigh", "shin", "foot_ik")):
        c = pb[f"{ctrl}.{s}"]
        saved = c["ik_fk"]
        c["ik_fk"] = 1.0
        ik = pb[f"{lower}.{s}"].constraints["IK"]
        err = best_pole_angle(ik, [f"{upper}.{s}", f"{lower}.{s}"])
        c["ik_fk"] = saved
        log(f"IK {lower}.{s}: pole_angle {math.degrees(ik.pole_angle):.2f} deg, rest error {err:.1e}")

# ---------------------------------------------------------------------------
# 5. 右の IK / FK を左に合わせる
# ---------------------------------------------------------------------------
for ctrl in ("hand_ik", "foot_ik"):
    pb[ctrl + ".R"]["ik_fk"] = pb[ctrl + ".L"]["ik_fk"]
if saved_action is not None:
    arm.animation_data.action = saved_action
bpy.context.view_layer.update()
bpy.ops.object.mode_set(mode="OBJECT")

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

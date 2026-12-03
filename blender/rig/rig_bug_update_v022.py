"""
bug リグの更新 v022 (bug_v021_rig.blend に実行する)

使い方:
  blender -b bug_v021_rig.blend --python rig_bug_update_v022.py -- bug_v022_rig.blend

やること:
  1. 触角の根元: ウェイトの無い根元の頂点を、新しい骨 antenna_base (head の子・回さない) に 100%
     → 触角を回しても根元は動かず、頭や体を動かすと根元もついてくる
  2. 手首: 前腕に伝えるのはひねり (Y 回転) だけにする (曲げの分配をやめる)
  3. コントローラーをカーブの形 (カスタムシェイプ) にする
     - 体・手足・指・触角・翅: 骨を囲む円 (メッシュの太さに合わせた大きさ)
     - root: 足元の大きな円 / foot_ik: 足の形の四角 / hand_ik・head_ik: 立方体
     - ポール・翅の先端: 球 / 口のほどく: 矢印 / 口の曲げ: 小さな円
     - 色: 左 = 青、右 = 赤、中心 = 黄
     形のカーブはコレクション「bug_rig_widgets」(非表示) に入っています
"""

import bpy
import sys
import math
import numpy as np
from mathutils import Vector
from mathutils.geometry import intersect_point_line

V = Vector
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None

WGT_COLL = "bug_rig_widgets"
SIDES = ("L", "R")


def log(*a):
    print("[rig_bug_update_v022]", *a)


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
# 1. 触角の根元
# ---------------------------------------------------------------------------
ant = bpy.data.objects["antena_geo"]
set_mode(arm, "EDIT")
eb = data.edit_bones
for s in SIDES:
    n = "antenna_base." + s
    if n in eb:
        eb.remove(eb[n])
    a1 = eb["antenna.01." + s]
    d = (a1.tail - a1.head).normalized()
    b = eb.new(n)
    b.head = a1.head - d * 0.03            # 頭の中から触角の付け根まで
    b.tail = a1.head.copy()
    b.roll = a1.roll
    b.parent = eb["head"]
    b.use_deform = True

set_mode(arm, "OBJECT")
groups = {s: (ant.vertex_groups.get("antenna_base." + s) or ant.vertex_groups.new(name="antenna_base." + s))
          for s in SIDES}
free = [v for v in ant.data.vertices if not any(g.weight > 0 for g in v.groups)]
for v in free:
    groups["L" if v.co.x > 0 else "R"].add([v.index], 1.0, "REPLACE")
log(f"antenna base: {len(free)} unweighted verts -> antenna_base.L/R")

# ---------------------------------------------------------------------------
# 2. 手首: ひねりだけ
# ---------------------------------------------------------------------------
set_mode(arm, "POSE")
pb = arm.pose.bones
for s in SIDES:
    p = pb["MCH-forearm_end." + s]
    c = p.constraints.get("Hand Bend")
    if c is not None:
        p.constraints.remove(c)
    p.rotation_euler = (0, 0, 0)

base_coll = data.collections.get("Antennae Base") or data.collections.new("Antennae Base")
base_coll.is_visible = False
for s in SIDES:
    for c in list(data.bones["antenna_base." + s].collections):
        c.unassign(data.bones["antenna_base." + s])
    base_coll.assign(data.bones["antenna_base." + s])
    p = pb["antenna_base." + s]
    p.lock_location = p.lock_rotation = p.lock_scale = (True, True, True)
    p.lock_rotation_w = True

# ---------------------------------------------------------------------------
# 3. カーブのコントローラー
# ---------------------------------------------------------------------------
wcoll = bpy.data.collections.get(WGT_COLL)
if wcoll is None:
    wcoll = bpy.data.collections.new(WGT_COLL)
    bpy.context.scene.collection.children.link(wcoll)
wcoll.hide_render = True


def circle(r=1.0, y=0.0, n=32, plane="XZ"):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        a, b = r * math.cos(t), r * math.sin(t)
        pts.append((a, y, b) if plane == "XZ" else (a, b + y, 0.0))
    return [(pts, True)]


def widget(name, splines):
    """splines: [(点のリスト, 閉じるか)]。同じ名前があれば作り直す。"""
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old)
    cu = bpy.data.curves.get(name) or bpy.data.curves.new(name, "CURVE")
    cu.splines.clear()
    cu.dimensions = "3D"
    for pts, closed in splines:
        sp = cu.splines.new("POLY")
        sp.points.add(len(pts) - 1)
        for p, co in zip(sp.points, pts):
            p.co = (*co, 1.0)
        sp.use_cyclic_u = closed
    ob = bpy.data.objects.new(name, cu)
    wcoll.objects.link(ob)
    return ob


W = {}
W["circle"] = widget("WGT-circle", circle(1.0, 0.5))                 # 骨の真ん中を囲む円
W["circle_base"] = widget("WGT-circle_base", circle(1.0, 0.0))       # 骨の付け根の円
W["ground"] = widget("WGT-ground", circle(1.0, 0.0, 48, "XY"))       # 地面の円 (root)
cube = []
for x in (-1, 1):
    for y in (-1, 1):
        cube.append(([(x, y, -1), (x, y, 1)], False))
        cube.append(([(x, -1, y), (x, 1, y)], False))
        cube.append(([(-1, x, y), (1, x, y)], False))
W["cube"] = widget("WGT-cube", cube)
W["sphere"] = widget("WGT-sphere", circle(1.0, 0.0) + circle(1.0, 0.0, 32, "XY")
                     + [([(0, math.cos(2 * math.pi * i / 32), math.sin(2 * math.pi * i / 32))
                          for i in range(32)], True)])
W["sphere_end"] = widget("WGT-sphere_end", [([(x, y + 1.0, z) for x, y, z in pts], c)
                                            for pts, c in circle(0.25, 0.0) + circle(0.25, 0.0, 32, "XY")])
W["foot"] = widget("WGT-foot", [([(-0.45, -1.0, 0), (0.45, -1.0, 0), (0.45, 1.15, 0), (-0.45, 1.15, 0)], True)])
W["arrow"] = widget("WGT-arrow", [([(0, 0, 0), (0, 1.6, 0)], False),
                                  ([(-0.35, 1.2, 0), (0, 1.6, 0), (0.35, 1.2, 0)], False)])

# 骨を囲む円の大きさ: その骨にウェイトのある頂点の、骨の軸からの距離
meshes = [bpy.data.objects[n] for n in ("body_geo", "antena_geo") if n in bpy.data.objects]
radius = {}
to_arm = arm.matrix_world.inverted()
for o in meshes:
    names = [g.name for g in o.vertex_groups]
    co = [to_arm @ (o.matrix_world @ v.co) for v in o.data.vertices]
    per = {}
    for v in o.data.vertices:
        for g in v.groups:
            if g.weight > 0.5:
                per.setdefault(names[g.group], []).append(v.index)
    for n, idx in per.items():
        b = data.bones.get(n)
        if b is None:
            continue
        ds = []
        for i in idx:
            q, f = intersect_point_line(co[i], b.head_local, b.tail_local)
            ds.append((co[i] - q).length)
        radius[n] = float(np.percentile(ds, 75)) * 1.25


def side_color(name):
    if name.endswith(".L"):
        return "THEME04"        # 青
    if name.endswith(".R"):
        return "THEME01"        # 赤
    return "THEME09"            # 黄


def shape(name, wgt, scale):
    p = pb.get(name)
    if p is None:
        return
    p.custom_shape = W[wgt]
    p.use_custom_shape_bone_size = True
    s = scale if isinstance(scale, tuple) else (scale, scale, scale)
    p.custom_shape_scale_xyz = s
    p.color.palette = side_color(name)
    data.bones[name].color.palette = side_color(name)


assigned = []
for b in data.bones:
    n = b.name
    if n.startswith("MCH-") or not any(c.is_visible for c in b.collections):
        continue
    L = b.length
    if n == "root":
        shape(n, "ground", 1.3)
    elif n.startswith("foot_ik."):
        shape(n, "foot", 1.0)
    elif n.startswith("hand_ik."):
        shape(n, "cube", 0.03 / L)
    elif n == "head_ik":
        shape(n, "sphere_end", 0.4)
    elif n.startswith(("knee_pole.", "elbow_pole.")):
        shape(n, "sphere", 0.02 / L)
    elif n.startswith("wing_tip."):
        shape(n, "sphere", 0.03 / L)
    elif n.startswith("wing_root."):
        shape(n, "circle_base", 0.06 / L)
    elif n == "proboscis_uncoil":
        shape(n, "arrow", 1.0)
    elif n.startswith("proboscis_bend."):
        shape(n, "circle_base", 0.012 / L)
    elif n in radius:
        r = radius[n] * (0.55 if n.startswith("clavicle.") else 1.0)   # 鎖骨は肩のかぶさりで大きく出るので小さめ
        shape(n, "circle", max(r, 0.006) / L)
    else:
        shape(n, "circle", 0.3)
        log("default size:", n)
    assigned.append(n)
data.display_type = "OCTAHEDRAL"
data.show_bone_custom_shapes = True
log(f"custom shapes on {len(assigned)} bones")

for p in pb:
    p.location = (0, 0, 0)
    p.rotation_quaternion = (1, 0, 0, 0)
    p.rotation_euler = (0, 0, 0)
    p.scale = (1, 1, 1)
bpy.ops.object.mode_set(mode="OBJECT")

# 形のカーブは表示しない (カスタムシェイプとしてだけ使う)
lc = bpy.context.view_layer.layer_collection.children.get(WGT_COLL)
if lc is not None:
    lc.exclude = True

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
    log("saved", OUT_PATH)

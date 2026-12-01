"""
flower_v013 (ユーザー調整版) → flower_v014 の更新

  1. 左半身のウェイトを右半身へミラー (.L → .R)。ウェイトの整理 (微小ウェイトの削除・合計 1 に正規化・飛び値をならす)
  2. 頭の IK: 顔の前の head_target を動かすと頭が向き、首も一部ついてくる (fairy_rig のプロパティ head_IK で切り替え)
  3. 回転のしやすさ: 回転の基準をローカルに / FK 骨は XYZ オイラー (各骨の X が主な曲げの軸)
  4. コントローラーを骨と重ならない位置・向きに (hand_ik は手首から横向き、head_target は顔の前)
  5. 背骨: spine を曲げると上の背骨もなめらかについてくる / 背骨・首・頭に回転範囲の制限

使い方: blender -b flower_v013.blend --python update_v014.py -- flower_v014.blend
"""

import bpy
import sys
import math
from mathutils import Vector, Matrix, kdtree

R = math.radians


def swap_side(name):
    if name.endswith('.L'):
        return name[:-2] + '.R'
    if name.endswith('.R'):
        return name[:-2] + '.L'
    return name


def mode(m):
    bpy.ops.object.mode_set(mode=m)


def set_active(o):
    for s in bpy.context.view_layer.objects:
        s.select_set(False)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)


# ================================================================ 1. ウェイト
def weight_report(ob, arm, tag):
    deform = {b.name for b in arm.data.bones if b.use_deform}
    names = {g.index: g.name for g in ob.vertex_groups}
    unnorm = tiny = none = 0
    for v in ob.data.vertices:
        ws = [g.weight for g in v.groups if names[g.group] in deform]
        s = sum(ws)
        if s < 1e-4:
            none += 1
        elif abs(s - 1) > 0.01:
            unnorm += 1
        tiny += sum(1 for w in ws if 0 < w < 0.005)
    print(f'[v014] weights {tag}: unnormalized {unnorm}, tiny {tiny}, unweighted {none}')


def clean_weights(ob, arm, jump=0.3, rings=2, iters=6):
    """不自然なウェイトの修正:
    隣の頂点とのウェイトの差が jump を超える「急な段差」を見つけ、その周り (rings 周) だけを
    なめらかにならす。そのあと微小ウェイト (<0.005) を消して合計 1 に正規化する。
    尾 (DEF-tail) は自動計算なので対象外。左側と中心だけを直し、右側はあとでミラーする"""
    me = ob.data
    deform = {b.name for b in arm.data.bones if b.use_deform}
    names = {g.index: g.name for g in ob.vertex_groups}
    nb = [[] for _ in me.vertices]
    for e in me.edges:
        a, b = e.vertices
        nb[a].append(b)
        nb[b].append(a)
    W = [{names[g.group]: g.weight for g in v.groups if names[g.group] in deform}
         for v in me.vertices]
    skip = lambda k: k.startswith('DEF-tail')
    hard = set()
    for e in me.edges:
        a, b = e.vertices
        if me.vertices[a].co.x < -1e-5 and me.vertices[b].co.x < -1e-5:
            continue
        for k in set(W[a]) | set(W[b]):
            if not skip(k) and abs(W[a].get(k, 0) - W[b].get(k, 0)) > jump:
                hard.update((a, b))
    area = set(hard)
    for _ in range(rings):
        area |= {j for i in area for j in nb[i]}
    area = {i for i in area if me.vertices[i].co.x >= -1e-5
            and not any(skip(k) for k in W[i])}
    for _ in range(iters):
        new = {}
        for i in area:
            keys = set(W[i])
            for j in nb[i]:
                keys |= set(W[j])
            new[i] = {k: 0.5 * W[i].get(k, 0) + 0.5 * sum(W[j].get(k, 0) for j in nb[i]) / len(nb[i])
                      for k in keys if not skip(k)}
        W.update(new) if isinstance(W, dict) else [W.__setitem__(i, w) for i, w in new.items()]
    for i, wd in enumerate(W):
        wd = {k: w for k, w in wd.items() if w >= 0.005}
        s = sum(wd.values())
        if s > 0:
            wd = {k: w / s for k, w in wd.items()}
        v = me.vertices[i]
        for g in list(v.groups):
            if names[g.group] in deform:
                ob.vertex_groups[g.group].remove([i])
        for k, w in wd.items():
            ob.vertex_groups[k].add([i], w, 'REPLACE')
    by = {}
    for i in hard:
        if me.vertices[i].co.x >= -1e-5:
            k = max(W[i], key=W[i].get) if W[i] else '?'
            by[k] = by.get(k, 0) + 1
    return len(area), by


def widen_waist(ob, lo=20.22, hi=20.40):
    """腰 (hips) → 背骨 (spine) の切り替わりを lo〜hi の幅でなめらかに。
    hips と spine だけでほぼできている頂点だけが対象 (ほかの骨のウェイトはそのまま)"""
    names = {g.index: g.name for g in ob.vertex_groups}
    hips, spine = ob.vertex_groups['hips'], ob.vertex_groups['spine']
    n = 0
    for v in ob.data.vertices:
        p = ob.matrix_world @ v.co
        if not (lo <= p.z <= hi) or abs(p.x) > 0.16:
            continue
        w = {names[g.group]: g.weight for g in v.groups}
        hs = w.get('hips', 0) + w.get('spine', 0)
        if hs < 0.9 * sum(w.values()):
            continue
        t = (p.z - lo) / (hi - lo)
        t = t * t * (3 - 2 * t)
        hips.add([v.index], hs * (1 - t), 'REPLACE')
        spine.add([v.index], hs * t, 'REPLACE')
        n += 1
    return n


def mirror_weights(ob):
    me = ob.data
    kd = kdtree.KDTree(len(me.vertices))
    for v in me.vertices:
        kd.insert(v.co, v.index)
    kd.balance()
    names = {g.index: g.name for g in ob.vertex_groups}
    for g in list(names.values()):
        if swap_side(g) not in ob.vertex_groups:
            ob.vertex_groups.new(name=swap_side(g))
    n = miss = 0
    for v in me.vertices:
        if v.co.x >= -1e-5:
            continue
        co, idx, d = kd.find((-v.co.x, v.co.y, v.co.z))
        if d > 1e-5:
            miss += 1
            continue
        for g in list(v.groups):
            ob.vertex_groups[g.group].remove([v.index])
        for g in me.vertices[idx].groups:
            ob.vertex_groups[swap_side(names[g.group])].add([v.index], g.weight, 'REPLACE')
        n += 1
    return n, miss


# ================================================================ 2〜5. リグ
def add_bone(arm, name, head, tail, parent, roll_axis, coll):
    eb = arm.data.edit_bones.get(name) or arm.data.edit_bones.new(name)
    inv = arm.matrix_world.inverted()
    eb.head, eb.tail = inv @ Vector(head), inv @ Vector(tail)
    eb.align_roll(inv.to_3x3() @ Vector(roll_axis))
    eb.parent = arm.data.edit_bones[parent]
    eb.use_connect = False
    eb.use_deform = False
    bc = arm.data.collections.get(coll) or arm.data.collections.new(coll)
    bc.assign(eb)
    return eb


def edit_rig(arm):
    set_active(arm)
    mode('EDIT')
    eb = arm.data.edit_bones
    W = arm.matrix_world
    # --- hand_ik: 手首から横向き (手の骨・指と重ならない)。手の向きは隠し骨経由でコピー
    for s in 'LR':
        hand = eb[f'hand.{s}']
        h_w = W @ hand.head
        y = (W.to_3x3() @ (hand.tail - hand.head)).normalized()
        side = y.cross(Vector((0, 0, 1))).normalized()
        if side.y < 0:
            side = -side                     # 後ろ (+Y) 側へ出す: 親指 (前) と反対
        ik = eb[f'hand_ik.{s}']
        ik.head = W.inverted() @ h_w
        ik.tail = W.inverted() @ (h_w + side * 0.07)
        ik.align_roll(W.inverted().to_3x3() @ Vector((0, 0, 1)))
        # 手の向きをそのまま持つ隠し骨 (hand_ik の子)
        f = eb.get(f'MCH-hand_ik.{s}') or eb.new(f'MCH-hand_ik.{s}')
        f.head, f.tail, f.roll = hand.head.copy(), hand.tail.copy(), hand.roll
        f.parent = ik
        f.use_deform = False
        arm.data.collections['MCH'].assign(f)
    # --- 頭の IK: 顔の前のターゲット
    head, neck = eb['head'], eb['neck']
    hz = (W.to_3x3() @ head.z_axis).normalized()         # 顔の正面
    nz = (W.to_3x3() @ neck.z_axis).normalized()
    hh, nh = W @ head.head, W @ neck.head
    dist = 0.45
    tgt = hh + hz * dist
    add_bone(arm, 'head_target', tgt, tgt + hz * 0.06, 'torso', (0, 0, 1), 'Head IK')
    # 首用のターゲット (首の軸の延長線上。head_target の子なので一緒に動く)
    nt = nh + nz * dist
    add_bone(arm, 'MCH-neck_target', nt, nt + hz * 0.03, 'head_target', (0, 0, 1), 'MCH')
    mode('POSE')


def driver_from_prop(con, arm, prop, expr=None):
    d = con.driver_add('influence').driver
    v = d.variables.new()
    v.name = 'p'
    v.type = 'SINGLE_PROP'
    v.targets[0].id = arm
    v.targets[0].data_path = f'["{prop}"]'
    if expr:
        d.type = 'SCRIPTED'
        d.expression = expr
    else:
        d.type = 'AVERAGE'


def limit(pbone, x, y, z, name='limit'):
    for c in list(pbone.constraints):
        if c.name == name:
            pbone.constraints.remove(c)
    c = pbone.constraints.new('LIMIT_ROTATION')
    c.name = name
    c.owner_space = 'LOCAL'
    c.use_limit_x = c.use_limit_y = c.use_limit_z = True
    c.min_x, c.max_x = -R(x), R(x)
    c.min_y, c.max_y = -R(y), R(y)
    c.min_z, c.max_z = -R(z), R(z)
    c.use_transform_limit = True
    return c


def pose_rig(arm):
    pb = arm.pose.bones
    # --- hand: hand_ik ではなく、手の向きを持つ隠し骨をコピー
    for s in 'LR':
        c = pb[f'hand.{s}'].constraints.get('IK hand')
        c.subtarget = f'MCH-hand_ik.{s}'
    # --- 回転: FK 骨は XYZ オイラー
    fk = ['spine', 'spine.001', 'chest', 'neck', 'head', 'torso', 'root', 'head_target']
    fk += [f'{b}.{s}' for s in 'LR' for b in ('shoulder', 'upper_arm', 'forearm', 'hand', 'hand_ik')]
    for n in fk:
        pb[n].rotation_mode = 'XYZ'
    # --- 背骨: spine を曲げると spine.001 / chest もついてくる (なめらかな背中のカーブ)
    for child, parent, w in (('spine.001', 'spine', 0.5), ('chest', 'spine.001', 0.5)):
        p = pb[child]
        for c in list(p.constraints):
            if c.name == 'spine follow':
                p.constraints.remove(c)
        c = p.constraints.new('COPY_ROTATION')
        c.name = 'spine follow'
        c.target, c.subtarget = arm, parent
        c.mix_mode = 'ADD'
        c.owner_space = c.target_space = 'LOCAL'
        c.influence = w
    # --- 回転範囲の制限 (X = 前後, Y = ねじり, Z = 左右)
    for n in ('spine', 'spine.001', 'chest'):
        limit(pb[n], 40, 35, 30)
    limit(pb['neck'], 45, 50, 35)
    limit(pb['head'], 55, 70, 40)
    # --- 頭の IK (head_IK: 1 = head_target を見る / 0 = FK)
    arm['head_IK'] = 1.0
    arm.id_properties_ui('head_IK').update(
        min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
        description='1 = 頭が head_target を向く (首も 40% ついてくる) / 0 = 首と頭を回して動かす')
    for n, tgt, w in (('neck', 'MCH-neck_target', 0.4), ('head', 'head_target', 1.0)):
        p = pb[n]
        for c in list(p.constraints):
            if c.name == 'look at':
                p.constraints.remove(c)
        c = p.constraints.new('DAMPED_TRACK')
        c.name = 'look at'
        c.target, c.subtarget = arm, tgt
        c.track_axis = 'TRACK_Z'          # 骨の Z = 顔の正面
        driver_from_prop(c, arm, 'head_IK', expr=f'p * {w}')
    for s in 'LR':
        pb[f'arm_pole.{s}'].rotation_mode = 'XYZ'


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    weight_report(fairy, arm, 'before')
    n_area, by = clean_weights(fairy, arm)
    print(f'[v014] smoothed {n_area} verts around abrupt weight steps; steps near bones: {by}')
    print(f'[v014] widened hips-spine blend on {widen_waist(fairy)} verts')
    n, miss = mirror_weights(fairy)
    print(f'[v014] mirrored weights to {n} right-side verts (unmatched {miss})')
    weight_report(fairy, arm, 'after')
    edit_rig(arm)
    pose_rig(arm)
    mode('OBJECT')
    # 回転の基準をローカルに (R → X でその骨の X 軸 = 主な曲げの軸で回る)
    sc = bpy.context.scene
    sc.transform_orientation_slots[0].type = 'LOCAL'
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v014] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

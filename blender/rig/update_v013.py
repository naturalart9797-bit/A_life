"""
flower_v012.blend → flower_v013.blend の更新
(ユーザーが左半身のウェイトを塗ったファイルを元に、以下だけを変更する)

  1. fairy_geo の左右非対称の頂点を修正 (左側を正として右側を合わせる / 中心の頂点は x=0)
  2. 左半身のウェイトを右半身にミラー (.L ↔ .R)
  3. 腕の IK/FK 切り替えを fairy_rig オブジェクトのプロパティ IK_FK_L / IK_FK_R に
  4. 指にコンストレイント (付け根を曲げると先の関節もついてくる / 曲がる範囲の制限)

使い方: blender -b flower_v012.blend --python update_v013.py -- flower_v013.blend
"""

import bpy
import sys
import math
from mathutils import Vector, kdtree

FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')


def swap_side(name):
    if name.endswith('.L'):
        return name[:-2] + '.R'
    if name.endswith('.R'):
        return name[:-2] + '.L'
    return name


# ---------------------------------------------------------------- 1. 左右対称
def fix_symmetry(ob, tol=1e-3):
    me = ob.data
    kd = kdtree.KDTree(len(me.vertices))
    for v in me.vertices:
        kd.insert(v.co, v.index)
    kd.balance()
    fixed = []
    for v in me.vertices:
        if abs(v.co.x) < 1e-5 and v.co.x != 0.0:
            v.co.x = 0.0
    for v in me.vertices:
        if v.co.x >= -1e-5:
            continue                       # 右側 (x<0) だけを直す
        co, idx, d = kd.find((-v.co.x, v.co.y, v.co.z))
        if 1e-5 < d < tol:              # 本当にずれている頂点だけ (浮動小数点の誤差は除く)
            src = me.vertices[idx].co
            v.co = Vector((-src.x, src.y, src.z))
            fixed.append(v.index)
    me.update()
    return fixed


# ---------------------------------------------------------------- 2. ウェイトのミラー
def mirror_weights(ob):
    me = ob.data
    kd = kdtree.KDTree(len(me.vertices))
    for v in me.vertices:
        kd.insert(v.co, v.index)
    kd.balance()
    groups = {g.index: g.name for g in ob.vertex_groups}
    for g in list(groups.values()):
        other = swap_side(g)
        if other not in ob.vertex_groups:
            ob.vertex_groups.new(name=other)
    count, missing = 0, 0
    for v in me.vertices:
        if v.co.x >= -1e-5:
            continue
        co, idx, d = kd.find((-v.co.x, v.co.y, v.co.z))
        if d > 1e-5:
            missing += 1
            continue
        src = me.vertices[idx]
        for g in list(v.groups):
            ob.vertex_groups[g.group].remove([v.index])
        for g in src.groups:
            ob.vertex_groups[swap_side(groups[g.group])].add([v.index], g.weight, 'REPLACE')
        count += 1
    return count, missing


# ---------------------------------------------------------------- 3. IK/FK スイッチ
def setup_ikfk_switch(arm):
    for s in 'LR':
        prop = f'IK_FK_{s}'
        old = arm.pose.bones[f'hand_ik.{s}']
        val = old.get('IK_FK', 1.0)
        arm[prop] = float(val)
        arm.id_properties_ui(prop).update(
            min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
            description=f'{"左" if s == "L" else "右"}腕: 1 = IK (hand_ik.{s} で動かす) / '
                        f'0 = FK (upper_arm.{s} / forearm.{s} / hand.{s} を回す)')
        if 'IK_FK' in old:
            del old['IK_FK']
    for fc in arm.animation_data.drivers:
        for var in fc.driver.variables:
            for t in var.targets:
                for s in 'LR':
                    if t.data_path == f'pose.bones["hand_ik.{s}"]["IK_FK"]':
                        t.data_path = f'["IK_FK_{s}"]'


# ---------------------------------------------------------------- 4. 指
def curl_sign(arm, finger, s):
    """local X 回転の + が手のひら側に曲げる向きなら +1"""
    bones = arm.data.bones
    hand = bones[f'hand.{s}']
    palm = -hand.matrix_local.col[2].to_3d().normalized()       # 手の甲の反対 = 手のひら側
    b = bones[f'{finger}.01.{s}']
    if finger == 'thumb':
        # 親指は実際に ± 両方向に曲げてみて、指先が手のひらの中心
        # (中指の付け根の少し手のひら側) に近づく方を曲げる向きとする
        target = arm.matrix_world @ (bones[f'middle.01.{s}'].head_local + palm * 0.01)
        pb = arm.pose.bones
        best = None
        for sg in (1.0, -1.0):
            for k in (1, 2, 3):
                pb[f'thumb.{k:02d}.{s}'].rotation_mode = 'XYZ'
                pb[f'thumb.{k:02d}.{s}'].rotation_euler = (math.radians(35 * sg), 0, 0)
            bpy.context.view_layer.update()
            tip = arm.matrix_world @ pb[f'thumb.03.{s}'].tail
            d = (tip - target).length
            if best is None or d < best[0]:
                best = (d, sg)
        for k in (1, 2, 3):
            pb[f'thumb.{k:02d}.{s}'].rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
        return best[1]
    x = b.matrix_local.col[0].to_3d().normalized()
    v = b.tail_local - b.head_local
    return 1.0 if x.cross(v).dot(palm) >= 0 else -1.0


def add_finger_constraints(arm):
    pb = arm.pose.bones
    R = math.radians
    for s in 'LR':
        for f in FINGERS:
            sg = curl_sign(arm, f, s)
            for k in (1, 2, 3):
                p = pb[f'{f}.{k:02d}.{s}']
                for c in list(p.constraints):
                    if c.name in ('curl follow', 'finger limit'):
                        p.constraints.remove(c)
                p.rotation_mode = 'XYZ'
                # 付け根 (.01) を曲げると .02 / .03 もついて曲がる
                if k > 1:
                    c = p.constraints.new('COPY_ROTATION')
                    c.name = 'curl follow'
                    c.target, c.subtarget = arm, f'{f}.{k - 1:02d}.{s}'
                    c.use_x, c.use_y, c.use_z = True, False, False
                    c.mix_mode = 'ADD'
                    c.owner_space = c.target_space = 'LOCAL'
                    c.influence = 0.8 if f == 'thumb' else 1.0
                # 曲がる範囲の制限 (手のひら側に曲げる / 反らしは少しだけ / ねじれなし)
                if f == 'thumb':
                    curl, back, side = (70, 20, 30) if k == 1 else (90, 10, 0)
                else:
                    curl, back, side = (95, 15, 20) if k == 1 else (100, 5, 0)
                lo, hi = (-back, curl) if sg > 0 else (-curl, back)
                c = p.constraints.new('LIMIT_ROTATION')
                c.name = 'finger limit'
                c.owner_space = 'LOCAL'
                c.use_limit_x = c.use_limit_y = c.use_limit_z = True
                c.min_x, c.max_x = R(lo), R(hi)
                c.min_y = c.max_y = 0.0
                c.min_z, c.max_z = -R(side), R(side)
                c.use_transform_limit = True     # 手で回すときもこの範囲で止まる
                # 最後の指 (小指) ほど少し広がる向きの余地はそのまま


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    fixed = fix_symmetry(fairy)
    print('[v013] symmetry fixed verts:', fixed)
    n, miss = mirror_weights(fairy)
    print(f'[v013] mirrored weights to {n} right-side verts (unmatched {miss})')
    setup_ikfk_switch(arm)
    add_finger_constraints(arm)
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v013] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0] if argv else bpy.data.filepath.replace('v012', 'v013'))

"""
flower_v017 (ユーザーが左半身のリグ・ウェイトを調整した版) → flower_v018 の更新

  1. 左半身の骨の位置・ロールを右半身にミラー (IK のポールアングルも計算し直し)
  2. 背骨 (spine / spine.001 / chest) のコンストレイントを外す (B-Bone はそのまま)
  3. 手首のひねり: 前腕の手首側に forearm_twist を追加。手のひねり (手の骨の Y 軸まわり) をコピーし、
     前腕のウェイトをひじ側 forearm → 手首側 forearm_twist になめらかに分けて、ひねりを前腕全体に分散
  4. 左半身のウェイトを右半身にミラー (前腕の分割以外、左・中心のウェイトは変えない)

使い方: blender -b flower_v017.blend --python update_v017.py -- flower_v018.blend
"""

import bpy
import os
import sys
import math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import update_v015 as v15                           # noqa: E402


def smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


# ================================================================ 2. 背骨のコンストレイントを外す
def remove_spine_constraints(arm):
    pb = arm.pose.bones
    removed = []
    for n in ('spine', 'spine.001', 'chest'):
        for c in list(pb[n].constraints):
            removed.append(f'{n}:{c.name}')
            pb[n].constraints.remove(c)
    if 'MCH-chest_rot' in arm.data.bones:
        arm.pose.bones['MCH-chest_rot'].driver_remove('rotation_euler')
        base.set_active(arm)
        base.mode('EDIT')
        arm.data.edit_bones.remove(arm.data.edit_bones['MCH-chest_rot'])
        base.mode('POSE')
        removed.append('bone MCH-chest_rot')
    return removed


# ================================================================ 3. 前腕のツイスト
def add_twist_bones(arm):
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    for s in 'LR':
        fo = eb[f'forearm.{s}']
        name = f'forearm_twist.{s}'
        t = eb.get(name) or eb.new(name)
        t.head = fo.head.lerp(fo.tail, 0.5)            # 前腕の手首側半分
        t.tail = fo.tail.copy()
        t.roll = fo.roll
        t.parent = fo
        t.use_connect = False
        t.use_deform = True
        arm.data.collections['Deform'].assign(t)
    base.mode('POSE')
    pb = arm.pose.bones
    for s in 'LR':
        p = pb[f'forearm_twist.{s}']
        p.rotation_mode = 'XYZ'
        base.remove_named(p, 'wrist twist')
        c = p.constraints.new('TRANSFORM')
        c.name = 'wrist twist'
        c.target, c.subtarget = arm, f'hand.{s}'
        c.owner_space = c.target_space = 'LOCAL'
        c.map_from = c.map_to = 'ROTATION'
        c.from_rotation_mode = 'SWING_TWIST_Y'          # 手の骨の Y 軸まわりのひねりだけ
        for ax in 'xyz':
            setattr(c, f'from_min_{ax}_rot', -math.pi)
            setattr(c, f'from_max_{ax}_rot', math.pi)
            setattr(c, f'map_to_{ax}_from', 'Y')
            setattr(c, f'to_min_{ax}_rot', 0.0)
            setattr(c, f'to_max_{ax}_rot', 0.0)
        c.to_min_y_rot, c.to_max_y_rot = -math.pi, math.pi
        c.mix_mode_rot = 'ADD'


def split_forearm_weights(ob, arm, s='L'):
    """前腕のウェイトを forearm (ひじ側) と forearm_twist (手首側) に分ける。合計は変えない"""
    B = arm.data.bones
    M = arm.matrix_world
    fo = B[f'forearm.{s}']
    a, b = M @ fo.head_local, M @ fo.tail_local
    ab = b - a
    gf, gt = ob.vertex_groups[f'forearm.{s}'], ob.vertex_groups.get(f'forearm_twist.{s}')
    if gt is None:
        gt = ob.vertex_groups.new(name=f'forearm_twist.{s}')
    n = 0
    for v in ob.data.vertices:
        if (s == 'L' and v.co.x < -1e-5) or (s == 'R' and v.co.x > 1e-5):
            continue
        w = next((g.weight for g in v.groups if g.group == gf.index), 0.0)
        if w <= 0:
            continue
        p = ob.matrix_world @ v.co
        t = (p - a).dot(ab) / ab.length_squared
        k = smoothstep(0.15, 0.95, t)                   # ひじ 0 → 手首 1
        gf.add([v.index], w * (1 - k), 'REPLACE')
        gt.add([v.index], w * k, 'REPLACE')
        n += 1
    return n


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    print('[v018] mirrored bones:', v15.mirror_bones(arm))
    print('[v018] IK pole angles:', v15.fix_pole_angles(arm))
    print('[v018] removed spine constraints:', remove_spine_constraints(arm))
    add_twist_bones(arm)
    print('[v018] forearm weights split on', split_forearm_weights(fairy, arm, 'L'), 'left verts')
    holes = base.fill_holes(fairy, arm)
    print(f'[v018] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v018] mirrored weights to {n} right-side verts (unmatched {miss})')
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v018] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

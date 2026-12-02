"""
flower_v017 (ユーザーが左半身のリグ・ウェイトを調整した版) → flower_v019 の更新

  1. 左半身の骨の位置・ロールを右半身にミラー (IK のポールアングルも計算し直し)
  2. 背骨 (spine / spine.001 / chest) のコンストレイントを外す (B-Bone はそのまま)
  3. 手首のひねり: 前腕を 3 等分した forearm_twist.01〜03 を追加。手のひねり (手の骨の Y 軸まわり) を
     1/3・2/3・全部の割合でコピーし、前腕のウェイトをひじ → 手首へなめらかに分けて、ひねりを前腕全体に分散
  4. 左半身のウェイトを右半身にミラー (前腕の分割以外、左・中心のウェイトは変えない)

使い方: blender -b flower_v017.blend --python update_v017.py -- flower_v019.blend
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
N_TWIST = 3
# 前腕に沿った位置 (ひじ 0 → 手首 1) と、手のひねりをコピーする割合
TWIST_POS = [0.0] + [(k + 1) / N_TWIST for k in range(N_TWIST)]       # forearm, twist.01..03
TWIST_AMT = [0.0] + [(k + 1) / N_TWIST for k in range(N_TWIST)]


def twist_names(s):
    return [f'forearm_twist.{k + 1:02d}.{s}' for k in range(N_TWIST)]


def add_twist_bones(arm):
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    for s in 'LR':
        fo = eb[f'forearm.{s}']
        for k, name in enumerate(twist_names(s)):
            t = eb.get(name) or eb.new(name)
            t.head = fo.head.lerp(fo.tail, k / N_TWIST)
            t.tail = fo.head.lerp(fo.tail, (k + 1) / N_TWIST)
            t.roll = fo.roll
            t.parent = fo
            t.use_connect = False
            t.use_deform = True
            arm.data.collections['Deform'].assign(t)
    base.mode('POSE')
    pb = arm.pose.bones
    for s in 'LR':
        for k, name in enumerate(twist_names(s)):
            p = pb[name]
            p.rotation_mode = 'XYZ'
            base.remove_named(p, 'wrist twist')
            c = p.constraints.new('TRANSFORM')
            c.name = 'wrist twist'
            c.target, c.subtarget = arm, f'hand.{s}'
            c.owner_space = c.target_space = 'LOCAL'
            c.map_from = c.map_to = 'ROTATION'
            c.from_rotation_mode = 'SWING_TWIST_Y'      # 手の骨の Y 軸まわりのひねりだけ
            amt = TWIST_AMT[k + 1]
            for ax in 'xyz':
                setattr(c, f'from_min_{ax}_rot', -math.pi)
                setattr(c, f'from_max_{ax}_rot', math.pi)
                setattr(c, f'map_to_{ax}_from', 'Y')
                setattr(c, f'to_min_{ax}_rot', 0.0)
                setattr(c, f'to_max_{ax}_rot', 0.0)
            c.to_min_y_rot, c.to_max_y_rot = -math.pi * amt, math.pi * amt
            c.mix_mode_rot = 'ADD'


def split_forearm_weights(ob, arm, s='L'):
    """前腕のウェイトを forearm (ひじ) → twist.01 → .02 → .03 (手首) になめらかに分ける。合計は変えない"""
    B = arm.data.bones
    M = arm.matrix_world
    fo = B[f'forearm.{s}']
    a, b = M @ fo.head_local, M @ fo.tail_local
    ab = b - a
    groups = [ob.vertex_groups[f'forearm.{s}']]
    for name in twist_names(s):
        groups.append(ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name))
    gf = groups[0]
    n = 0
    for v in ob.data.vertices:
        if (s == 'L' and v.co.x < -1e-5) or (s == 'R' and v.co.x > 1e-5):
            continue
        w = next((g.weight for g in v.groups if g.group == gf.index), 0.0)
        if w <= 0:
            continue
        p = ob.matrix_world @ v.co
        t = min(max((p - a).dot(ab) / ab.length_squared, 0.0), 1.0)
        # 隣り合う 2 本のあいだでなめらかに受け渡す
        share = [0.0] * len(groups)
        for k in range(len(TWIST_POS) - 1):
            t0, t1 = TWIST_POS[k], TWIST_POS[k + 1]
            if t0 <= t <= t1:
                u = smoothstep(t0, t1, t)
                share[k], share[k + 1] = 1 - u, u
                break
        for g, sh in zip(groups, share):
            if sh > 1e-4:
                g.add([v.index], w * sh, 'REPLACE')
            else:
                g.remove([v.index])
        n += 1
    return n


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    print('[v019] mirrored bones:', v15.mirror_bones(arm))
    print('[v019] IK pole angles:', v15.fix_pole_angles(arm))
    print('[v019] removed spine constraints:', remove_spine_constraints(arm))
    add_twist_bones(arm)
    print('[v019] forearm weights split on', split_forearm_weights(fairy, arm, 'L'), 'left verts')
    holes = base.fill_holes(fairy, arm)
    print(f'[v019] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v019] mirrored weights to {n} right-side verts (unmatched {miss})')
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v019] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

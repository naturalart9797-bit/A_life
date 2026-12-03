"""
flower_v017 (ユーザー調整版) → flower_v020 の更新

v019 (前腕を 3 本のツイスト骨に分割) の代わりに、前腕を B-Bone にして手首のひねりを受ける版。
  1. 左半身の骨・ウェイトを右半身にミラー、IK のポールアングルを計算し直し (v018/v019 と同じ)
  2. 背骨のコンストレイントを外す (v018/v019 と同じ)
  3. forearm を B-Bone (12 分割、ハンドルは AUTO) に。手首側のハンドルが手の骨につながっているので、
     手をひねると前腕がひじ 0 → 手首 100% で連続してねじれる。ウェイトは調整済みの forearm のまま

使い方: blender -b flower_v017.blend --python update_v020.py -- flower_v020.blend
"""

import bpy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import update_v015 as v15                           # noqa: E402
import update_v017 as v17                           # noqa: E402

SEGMENTS = 12


def forearm_bbone_twist(arm):
    base.set_active(arm)
    base.mode('EDIT')
    for s in 'LR':
        b = arm.data.edit_bones[f'forearm.{s}']
        b.bbone_segments = SEGMENTS
        b.bbone_handle_type_start = 'AUTO'
        b.bbone_handle_type_end = 'AUTO'
        b.bbone_easein = 0.0       # カーブの強さ 0: 前腕は曲がらず、ねじれだけ受ける
        b.bbone_easeout = 0.0
    base.mode('POSE')
    # 手首側のハンドルが AUTO で手とつながっているので、手のひねりは B-Bone が自動で受け取る
    # (ドライバーは不要。足すとひねりが二重になる)
    for s in 'LR':
        arm.pose.bones[f'forearm.{s}'].driver_remove('bbone_rollout')


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    print('[v020] mirrored bones:', v15.mirror_bones(arm))
    print('[v020] IK pole angles:', v15.fix_pole_angles(arm))
    print('[v020] removed spine constraints:', v17.remove_spine_constraints(arm))
    forearm_bbone_twist(arm)
    holes = base.fill_holes(fairy, arm)
    print(f'[v020] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v020] mirrored weights to {n} right-side verts (unmatched {miss})')
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v020] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

"""
flower_v015 (ユーザーが左半身のウェイトを調整した版) → flower_v016 の更新

  1. 左半身のウェイトを右半身にミラー (左・中心のウェイトは変えない)
  2. 背骨 (hips / spine / spine.001 / chest) を B-Bone に: 骨 1 本が隣の骨の向きに合わせて
     曲線で曲がるので、つなぎ目でも背中がなめらかに曲がる

使い方: blender -b flower_v015.blend --python update_v016.py -- flower_v016.blend
"""

import bpy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402

SPINE = ('hips', 'spine', 'spine.001', 'chest')
SEGMENTS = 6


def spine_bbones(arm):
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    for n in SPINE:
        b = eb[n]
        b.bbone_segments = SEGMENTS
        b.bbone_handle_type_start = 'AUTO'
        b.bbone_handle_type_end = 'AUTO'
    base.mode('POSE')
    for n in SPINE:
        arm.data.bones[n].use_endroll_as_inroll = True   # ねじりも隣の骨からなめらかにつなぐ


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    holes = base.fill_holes(fairy, arm)
    print(f'[v016] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v016] mirrored weights to {n} right-side verts (unmatched {miss})')
    spine_bbones(arm)
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v016] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

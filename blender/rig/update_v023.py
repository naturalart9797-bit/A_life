"""
flower_v022 → flower_v023 の更新
  首 (neck) を B-Bone (6 分割、ハンドル AUTO) に。首の骨は回さなくても、
  首のメッシュが胸と頭の向きに合わせてなめらかにしなる。ウェイトは今の neck のまま

使い方: blender -b flower_v022.blend --python update_v023.py -- flower_v023.blend
"""
import bpy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402

SEGMENTS = 6


def main(out_path):
    arm = bpy.data.objects['fairy_rig']
    base.set_active(arm)
    base.mode('EDIT')
    b = arm.data.edit_bones['neck']
    b.bbone_segments = SEGMENTS
    b.bbone_handle_type_start = 'AUTO'
    b.bbone_handle_type_end = 'AUTO'
    b.bbone_easein = b.bbone_easeout = 1.0
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v023] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

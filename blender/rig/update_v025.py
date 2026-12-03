"""
flower_v024 (ユーザーがウェイトを調整した版) → flower_v025 の更新

  1. 左半身のウェイトを右半身にミラー (左・中心は変えない)
  2. 首 (neck) の回転制限を外す
  3. ジンバルで回したときに、ほかの軸に小さな値が入らないように
     - クォータニオンのままだった骨 (tail_start / hips) を XYZ オイラーに
     - 回転制限 (指・頭) の「トランスフォームに影響」をオフ (制限は結果にだけかかり、値は書き換えない)

使い方: blender -b flower_v024.blend --python update_v025.py -- flower_v025.blend
"""
import bpy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    pb = arm.pose.bones
    holes = base.fill_holes(fairy, arm)
    print(f'[v025] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v025] mirrored weights to {n} right-side verts (unmatched {miss})')
    base.remove_named(pb['neck'], 'limit')
    print('[v025] neck constraints:', [c.name for c in pb['neck'].constraints])
    changed = []
    for p in pb:
        if p.name.startswith(('MCH', 'DEF')):
            continue
        if p.rotation_mode in ('QUATERNION', 'AXIS_ANGLE'):
            q = p.matrix_basis.to_quaternion()
            p.rotation_mode = 'XYZ'
            p.rotation_euler = q.to_euler('XYZ')
            changed.append(p.name)
    print('[v025] to XYZ euler:', changed)
    n = 0
    for p in pb:
        for c in p.constraints:
            if c.type == 'LIMIT_ROTATION' and c.use_transform_limit:
                c.use_transform_limit = False
                n += 1
    print('[v025] limit rotation affect-transform off on', n, 'constraints')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v025] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

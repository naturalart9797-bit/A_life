"""
flower_v031 → flower_v032: 空を青みがかった霧の背景にする

v031 の空気遠近 (Render Layers の Mist → Color Ramp.002 → Mix.003) の値だけを変える。ノードは足さない
  - Mix.003 の B (霞の色) を青い霧の色に
  - Color Ramp.002 の白の明るさ (霞の最大量) を上げる
  - ミストの始まりと長さ (ワールド → ミストパス) を、遠くの地面が霧に溶けて地平線の境目が消えるように

使い方: blender -b flower_v031.blend --python fog.py -- flower_v032.blend
"""
import bpy
import sys

FOG_COLOR = (0.12, 0.32, 0.62, 1.0)    # 霧の色 (リニア)
FOG_MAX = 0.95                          # 霞の最大量 (Color Ramp.002 の白)
MIST_START = 200.0
MIST_DEPTH = 110.0                      # 始まり + 長さ ≒ カメラのクリップの終わり (307)


def main(out_path):
    sc = bpy.context.scene
    nt = sc.compositing_node_group
    nt.nodes['Mix.003'].inputs['B'].default_value = FOG_COLOR
    e = nt.nodes['Color Ramp.002'].color_ramp.elements[-1]
    e.color = (FOG_MAX, FOG_MAX, FOG_MAX, 1.0)
    ms = sc.world.mist_settings
    ms.start, ms.depth = MIST_START, MIST_DEPTH
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[fog] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) > 1:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[-1])

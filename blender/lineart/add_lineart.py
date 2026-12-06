"""
flower_v031 → flower_v032: 輪郭線をグリースペンシルの Line Art にする

  - オブジェクト LineArt (シーンの Line Art)。メッシュの形から線を作るので、なめらかで、空には線が出ない
      線の太さ: LineArt の モディファイアー → Line Art の「半径」 (Radius)
  - コンポジット: 黒い輪郭線を混ぜる Mix.002 の Factor を、Color Ramp.001 (Kirsch) から
    Line Art の線 (Render Layers の Grease Pencil パス → Separate Color の Alpha) につなぎ替えた。
    線は今までの輪郭線と同じ所 (Kuwahara の後、霞の前) で黒く入る。ほかのノードはそのまま

使い方: blender -b flower_v031.blend --python add_lineart.py -- flower_v032.blend
"""
import bpy
import sys

RADIUS = 0.15          # 線の半径 (Blender 単位)。今のカメラ (花から約 270) で線幅 2〜3 ピクセル


def main(out_path):
    sc = bpy.context.scene
    bpy.ops.object.grease_pencil_add(type='LINEART_SCENE')
    o = bpy.context.active_object
    if RADIUS is not None:
        o.modifiers[0].radius = RADIUS
    sc.view_layers[0].use_pass_grease_pencil = True
    nt = sc.compositing_node_group
    N, L = nt.nodes, nt.links
    rl = next(n for n in N if n.bl_idname == 'CompositorNodeRLayers')
    mix = N['Mix.002']
    sep = N.new('CompositorNodeSeparateColor')
    sep.location = (mix.location.x - 250, mix.location.y - 250)
    L.new(rl.outputs['Grease Pencil'], sep.inputs['Image'])
    L.new(sep.outputs['Alpha'], mix.inputs['Factor'])
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[lineart] saved', out_path, o.name, o.modifiers[0].radius)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) > 1:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[-1])

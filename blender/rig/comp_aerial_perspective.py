"""
コンポジット: 今のルックの最後 (Mix.002) の後ろに、空気遠近法を足す (シンプル版)
  Render Layers の Mist → Color Ramp (効き具合) → Mix の Factor
  Mix: A = 今の絵, B = 背景の色
既存のノードは変えない。新しいノードの名前は Blender の初期のまま。
使い方: blender -b flower_v030.blend --python comp_aerial_perspective.py -- flower_v031.blend
"""
import bpy
import sys

MIST_START = 32.0
MIST_DEPTH = 28.0
MAX_AMOUNT = 0.8
BG_COLOR = (0.25, 0.21, 0.32, 1.0)   # 空気の色 (遠くと背景がこの色にまとまる)


def main(out_path):
    sc = bpy.context.scene
    nt = sc.compositing_node_group
    bpy.context.view_layer.use_pass_mist = True
    ms = sc.world.mist_settings
    ms.start, ms.depth, ms.falloff = MIST_START, MIST_DEPTH, 'LINEAR'
    N, L = nt.nodes, nt.links
    rl = next(n for n in N if n.bl_idname == 'CompositorNodeRLayers')
    look = N['Mix.002']
    out = next(n for n in N if n.bl_idname == 'NodeGroupOutput')
    viewer = next((n for n in N if n.bl_idname == 'CompositorNodeViewer'), None)
    ramp = N.new('ShaderNodeValToRGB')
    ramp.location = (look.location.x + 200, look.location.y - 250)
    e = ramp.color_ramp.elements
    e[0].position, e[0].color = 0.0, (0, 0, 0, 1)
    e[1].position, e[1].color = 1.0, (MAX_AMOUNT, MAX_AMOUNT, MAX_AMOUNT, 1)
    mix = N.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.location = (look.location.x + 450, look.location.y)
    mix.inputs['B'].default_value = BG_COLOR
    for l in list(L):
        if l.from_node == look and l.to_node in (out, viewer):
            L.remove(l)
    L.new(rl.outputs['Mist'], ramp.inputs['Fac'])
    L.new(ramp.outputs['Color'], mix.inputs['Factor'])
    L.new(look.outputs['Result'], mix.inputs['A'])
    L.new(mix.outputs['Result'], out.inputs['Image'])
    if viewer:
        L.new(mix.outputs['Result'], viewer.inputs['Image'])
    print('[comp] added', ramp.name, mix.name)
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[1])

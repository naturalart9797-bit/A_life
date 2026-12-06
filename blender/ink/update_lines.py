"""
flower_v031 → flower_v032: 輪郭線をペン画らしく (細く鋭い線 + シルエットは少し太く)

  コンポジットの黒い線 (Filter.001 → Color Ramp.001 → Mix.002) だけを変える。ほかのノードはそのまま
  1. 細く鋭く
     - Filter.001 (Kirsch) が線を拾う元を、Kuwahara の後の絵から Kuwahara の前の絵 (Render Layers の Image) にする
     - Color Ramp.001 の幅を狭める (THIN_RAMP): 薄いもやもやした線を消し、くっきりさせる
  2. シルエットは少し太く
     - Depth パス → 上限 10000 (Minimum) → Kirsch (Filter) → Depth で割る (奥行きの差の割合) → Color Ramp → Dilate/Erode (Feather、SIL_WIDTH ピクセル太く)
     - これと 1 の線の大きい方 (Maximum) を Mix.002 の Factor へ
     Depth を使うので、ビューレイヤーの Z パスをオンにする

使い方: blender -b flower_v031.blend --python update_lines.py -- flower_v032.blend
"""
import bpy
import sys

THIN_RAMP = (0.5, 0.9)      # Color Ramp.001 の黒 → 白 の位置
SIL_RAMP = (0.4, 0.8)        # 奥行きの段差 (Kirsch ÷ Depth) がこの値を超えたらシルエット
SIL_WIDTH = 2                # シルエットを太くするピクセル数
SIL_TYPE = 'Feather'         # ぼかしながら太らせる (Steps だとギザギザになる)
LINE_FROM_RAW = True         # True: Kuwahara の前の絵から線を拾う


def main(out_path):
    sc = bpy.context.scene
    sc.view_layers[0].use_pass_z = True
    nt = sc.compositing_node_group
    N, L = nt.nodes, nt.links
    rl = next(n for n in N if n.bl_idname == 'CompositorNodeRLayers')
    f1, r1, mix = N['Filter.001'], N['Color Ramp.001'], N['Mix.002']

    # 1. 細く鋭く
    if LINE_FROM_RAW:
        L.new(rl.outputs['Image'], f1.inputs['Image'])
    e = r1.color_ramp.elements
    e[0].position, e[-1].position = THIN_RAMP

    # 2. シルエット
    x, y = f1.location.x, f1.location.y - 300
    # 空の Depth は無限大なので上限をかける (そのままだと計算が壊れて四角いノイズが出る)
    cl = N.new('ShaderNodeMath')
    cl.operation = 'MINIMUM'
    cl.inputs[1].default_value = 10000.0
    cl.location = (x - 200, y)
    L.new(rl.outputs['Depth'], cl.inputs[0])
    fd = N.new('CompositorNodeFilter')
    fd.location = (x, y)
    fd.inputs['Type'].default_value = 'Kirsch'
    L.new(cl.outputs[0], fd.inputs['Image'])
    div = N.new('ShaderNodeMath')
    div.operation = 'DIVIDE'
    div.location = (x + 200, y)
    L.new(fd.outputs['Image'], div.inputs[0])
    L.new(cl.outputs[0], div.inputs[1])
    rs = N.new('ShaderNodeValToRGB')
    rs.location = (x + 400, y)
    rs.color_ramp.elements[0].position, rs.color_ramp.elements[1].position = SIL_RAMP
    L.new(div.outputs[0], rs.inputs['Fac'])
    de = N.new('CompositorNodeDilateErode')
    de.location = (x + 700, y)
    de.inputs['Size'].default_value = SIL_WIDTH
    de.inputs['Type'].default_value = SIL_TYPE
    L.new(rs.outputs['Color'], de.inputs['Mask'])
    mx = N.new('ShaderNodeMath')
    mx.operation = 'MAXIMUM'
    mx.location = (mix.location.x - 200, mix.location.y - 250)
    L.new(r1.outputs['Color'], mx.inputs[0])
    L.new(de.outputs['Mask'], mx.inputs[1])
    L.new(mx.outputs[0], mix.inputs['Factor'])

    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[lines] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) > 1:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[-1])

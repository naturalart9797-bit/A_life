"""
コンポジット: 今の水彩風のルックを保ったまま、空気遠近法 (遠いほど背景になじむ) を足す

今のルック (Render Layers → Kuwahara → 輪郭 (Kirsch) の焼き込み → 線) の最後の Mix.002 の後ろに足す。
前段のノードには触らない。
  1. ビューレイヤーのミストパスをオン。ワールドのミスト: 開始 MIST_START、奥行き MIST_DEPTH (カメラからの距離)
  2. 「遠近の強さ」(カラーランプ): ミスト 0〜1 → 効き具合。右端の白を暗くすると全体に弱まる
  3. 「遠くのにじみ」: 遠いほど水彩のようにぼける (Blur)
  4. 「背景になじませる」: まわりの背景の色へ、遠いほど混ぜる。背景の色は、遠いピクセルだけを
     重み付きで大きくぼかして作る (手前の花の色は背景に混ざらない)
  5. 「空気の色」: さらに好きな色を混ぜたいとき (初期は 0 = 効かない)
すべて「空気遠近」のフレームに入れる。

使い方: blender -b flower_v030.blend --python comp_aerial_perspective.py -- flower_v031.blend
"""
import bpy
import sys

MIST_START = 32.0       # これより近い物はそのまま (花の頭はカメラから約 33)
MIST_DEPTH = 28.0       # 開始からこの距離で最大 (胃袋 約 42 → 0.36、根元 約 51 → 0.68)
MAX_AMOUNT = 0.8        # 一番遠くでの効き (1 = 完全に背景になる)
SOFT_BLUR = 6           # 遠くのにじみ (px, 1920 幅のとき)
BG_BLUR = 450           # 背景の色を取るぼかし (px)。大きいほど画面全体の背景の色に近づく


def main(out_path):
    sc = bpy.context.scene
    nt = sc.compositing_node_group
    for n in [n for n in nt.nodes if n.get('aerial')]:
        nt.nodes.remove(n)
    vl = bpy.context.view_layer
    vl.use_pass_mist = True
    ms = sc.world.mist_settings
    ms.start, ms.depth, ms.falloff = MIST_START, MIST_DEPTH, 'LINEAR'

    N = nt.nodes
    rl = next(n for n in N if n.bl_idname == 'CompositorNodeRLayers')
    look = N['Mix.002']                         # 今のルックの最後
    out = next(n for n in N if n.bl_idname == 'NodeGroupOutput')
    viewer = next((n for n in N if n.bl_idname == 'CompositorNodeViewer'), None)
    x0, y0 = look.location.x + 250, look.location.y

    def node(t, name, label, x, y):
        n = N.new(t)
        n.name, n.label = name, label
        n.location = (x0 + x, y0 + y)
        n['aerial'] = 1
        return n

    frame = node('NodeFrame', 'Aerial Frame', '空気遠近', -20, 60)
    ramp = node('ShaderNodeValToRGB', 'Aerial Ramp', '遠近の強さ', 0, -350)
    e = ramp.color_ramp.elements
    e[0].position, e[0].color = 0.0, (0, 0, 0, 1)
    e[1].position, e[1].color = 1.0, (MAX_AMOUNT, MAX_AMOUNT, MAX_AMOUNT, 1)
    # 背景 (何も無い所、ミスト = 1) には効果をかけない (物の色が背景ににじみ出ないように)
    isobj = node('ShaderNodeMath', 'Aerial Is Object', '物がある所', 0, -800)
    isobj.operation = 'LESS_THAN'
    isobj.inputs[1].default_value = 0.999
    amt = node('ShaderNodeMath', 'Aerial Amount', '効き具合', 140, -350)
    amt.operation = 'MULTIPLY'
    soft = node('CompositorNodeBlur', 'Aerial Soft Blur', '遠くのにじみ', 0, 0)
    soft.inputs['Size'].default_value = (SOFT_BLUR, SOFT_BLUR)
    mix_soft = node('ShaderNodeMix', 'Aerial Soft Mix', 'にじみを混ぜる', 280, 0)
    mix_soft.data_type = 'RGBA'
    # 背景の色 = blur(絵 × 遠さ) ÷ blur(遠さ)  (遠いピクセルだけの平均)
    farw = node('ShaderNodeValToRGB', 'Aerial Far Weight', '背景とみなす遠さ', 0, -600)
    fe = farw.color_ramp.elements
    fe[0].position, fe[0].color = 0.6, (0, 0, 0, 1)
    fe[1].position, fe[1].color = 0.95, (1, 1, 1, 1)
    wimg = node('ShaderNodeMix', 'Aerial Weighted', '絵 × 遠さ', 280, -400)
    wimg.data_type = 'RGBA'
    wimg.blend_type = 'MULTIPLY'
    wimg.inputs['Factor'].default_value = 1.0
    bg = node('CompositorNodeBlur', 'Aerial BG Blur', '背景の色 (大きくぼかす)', 280, -200)
    bg.inputs['Size'].default_value = (BG_BLUR, BG_BLUR)
    bgw = node('CompositorNodeBlur', 'Aerial BG Weight Blur', '遠さをぼかす', 280, -600)
    bgw.inputs['Size'].default_value = (BG_BLUR, BG_BLUR)
    bgw_safe = node('ShaderNodeMath', 'Aerial BG Weight Safe', '', 420, -600)
    bgw_safe.operation = 'MAXIMUM'
    bgw_safe.inputs[1].default_value = 1e-3
    bgdiv = node('ShaderNodeMix', 'Aerial BG Div', '遠いピクセルだけの平均', 420, -200)
    bgdiv.data_type = 'RGBA'
    bgdiv.blend_type = 'DIVIDE'
    bgdiv.inputs['Factor'].default_value = 1.0
    mix_bg = node('ShaderNodeMix', 'Aerial BG Mix', '背景になじませる', 560, 0)
    mix_bg.data_type = 'RGBA'
    tint_amt = node('ShaderNodeMath', 'Aerial Tint Amount', '空気の色の強さ', 560, -350)
    tint_amt.operation = 'MULTIPLY'
    tint_amt.inputs[1].default_value = 0.0
    mix_tint = node('ShaderNodeMix', 'Aerial Tint Mix', '空気の色', 840, 0)
    mix_tint.data_type = 'RGBA'
    mix_tint.inputs['B'].default_value = (0.62, 0.70, 0.82, 1.0)
    for n in (isobj, amt, ramp, soft, mix_soft, farw, wimg, bg, bgw, bgw_safe, bgdiv, mix_bg, tint_amt, mix_tint):
        n.parent = frame

    L = nt.links
    for l in list(L):
        if l.from_node == look and l.to_node in (out, viewer):
            L.remove(l)
    L.new(rl.outputs['Mist'], ramp.inputs['Fac'])
    L.new(rl.outputs['Mist'], isobj.inputs[0])
    L.new(ramp.outputs['Color'], amt.inputs[0])
    L.new(isobj.outputs['Value'], amt.inputs[1])
    L.new(look.outputs['Result'], soft.inputs['Image'])
    L.new(look.outputs['Result'], mix_soft.inputs['A'])
    L.new(soft.outputs['Image'], mix_soft.inputs['B'])
    L.new(amt.outputs['Value'], mix_soft.inputs['Factor'])
    L.new(rl.outputs['Mist'], farw.inputs['Fac'])
    L.new(mix_soft.outputs['Result'], wimg.inputs['A'])
    L.new(farw.outputs['Color'], wimg.inputs['B'])
    L.new(wimg.outputs['Result'], bg.inputs['Image'])
    L.new(farw.outputs['Color'], bgw.inputs['Image'])
    L.new(bgw.outputs['Image'], bgw_safe.inputs[0])
    L.new(bg.outputs['Image'], bgdiv.inputs['A'])
    L.new(bgw_safe.outputs['Value'], bgdiv.inputs['B'])
    L.new(mix_soft.outputs['Result'], mix_bg.inputs['A'])
    L.new(bgdiv.outputs['Result'], mix_bg.inputs['B'])
    L.new(amt.outputs['Value'], mix_bg.inputs['Factor'])
    L.new(mix_bg.outputs['Result'], mix_tint.inputs['A'])
    L.new(amt.outputs['Value'], tint_amt.inputs[0])
    L.new(tint_amt.outputs['Value'], mix_tint.inputs['Factor'])
    L.new(mix_tint.outputs['Result'], out.inputs['Image'])
    if viewer:
        L.new(mix_tint.outputs['Result'], viewer.inputs['Image'])
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[comp] aerial perspective added; saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

"""
flower_v031 → flower_v032: 空に雲のボリュームを足す

  - コレクション Clouds
      cloud_volume : 雲の入れ物 (箱)。マテリアル cloud_mtl (Principled Volume) で雲の形を作る
      cloud_sun    : 雲だけを照らす太陽 (ライトリンクで Clouds だけに当たる)。
                     向きと色は Sky Texture の太陽 (+Y 方向、高度 12°、赤紫) に合わせてある
      cloud_hole   : この Empty の中は雲が消える。カメラ → 花の視線に沿って置いてあり、
                     花と妖精が雲に隠れないようにする。動かす・拡大すると、晴れ間の場所と大きさが変わる
  - 雲の形 (cloud_mtl の「雲の形」ノードの入力。中身はノードグループ cloud_density)
      量       : 空に占める雲の割合 (0〜1)
      濃さ     : 雲の密度。上げると白く固く、下げると薄く透ける
      大きさ   : 雲のかたまりの大きさ (Blender 単位)
      風       : 1 フレームで流れる距離 (X 方向)
      形の変化 : 1 フレームで形が変わる速さ
    雲の底と天辺の高さは cloud_volume の箱の下面と上面 (箱を動かす・拡大すると変わる)
  - EEVEE のボリューム設定: 自分の影 (セルフシャドウ) をオン、解像度を上げる
  - コンポジットは変えない

使い方: blender -b flower_v031.blend --python add_clouds.py -- flower_v032.blend
"""
import bpy
import sys
import math
from mathutils import Vector

# 雲の層 (Blender 単位)。カメラは高さ 209、花は原点
LAYER_MIN = Vector((-220.0, -150.0, 60.0))
LAYER_MAX = Vector((220.0, 150.0, 150.0))
COVERAGE = 0.5
DENSITY = 0.4
CLOUD_SIZE = 45.0
WIND = 0.08
EVOLVE = 0.0005
SUN_ELEVATION = 12.0                  # Sky Texture と同じ
SUN_COLOR = (1.0, 0.42, 0.45)
SUN_STRENGTH = 150.0                  # 強い太陽 + 暗めの雲の色 = 日なたと影のコントラスト
CLOUD_TINT = (0.45, 0.42, 0.44, 1.0)  # 雲の地の色 (わずかに赤紫)
NEAR_FADE = (150.0, 200.0)            # カメラからこの距離までの雲は消す
TILE_SIZE = '2'
EDGE_SOFT = 0.12                      # 雲の縁の柔らかさ


def node(nt, kind, loc, label=None, **inputs):
    n = nt.nodes.new(kind)
    n.location = loc
    if label:
        n.label = label
    for k, v in inputs.items():
        n.inputs[k].default_value = v
    return n


def math_node(nt, op, loc, a=None, b=None, clamp=False):
    n = nt.nodes.new('ShaderNodeMath')
    n.operation = op
    n.location = loc
    n.use_clamp = clamp
    if a is not None:
        n.inputs[0].default_value = a
    if b is not None:
        n.inputs[1].default_value = b
    return n


def value(nt, v, loc, label):
    n = nt.nodes.new('ShaderNodeValue')
    n.outputs[0].default_value = v
    n.location = loc
    n.label = label
    return n


CONTROLS = [('量', 'COVERAGE', 0.0, 1.0), ('濃さ', 'DENSITY', 0.0, 10.0),
            ('大きさ', 'CLOUD_SIZE', 1.0, 1000.0), ('風', 'WIND', -10.0, 10.0),
            ('形の変化', 'EVOLVE', 0.0, 1.0)]


def make_density_group(hole, cam):
    """雲の密度を作るノードグループ cloud_density (入力 = 雲の形のつまみ、出力 = Density)"""
    g = bpy.data.node_groups.get('cloud_density')
    if g:
        bpy.data.node_groups.remove(g)
    nt = bpy.data.node_groups.new('cloud_density', 'ShaderNodeTree')
    for name, key, lo, hi in CONTROLS:
        s = nt.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketFloat')
        s.default_value, s.min_value, s.max_value = globals()[key], lo, hi
    nt.interface.new_socket('Density', in_out='OUTPUT', socket_type='NodeSocketFloat')
    L = nt.links.new
    gi = node(nt, 'NodeGroupInput', (-1650, 250))
    go = node(nt, 'NodeGroupOutput', (2050, 0))
    cov, den, size, wspd, evo = (gi.outputs[n] for n, *_ in CONTROLS)

    # 時間 (#frame のドライバー)
    t = value(nt, 1.0, (-1400, -150), 'frame')
    d = t.outputs[0].driver_add('default_value').driver
    d.expression = 'frame'

    geo = node(nt, 'ShaderNodeNewGeometry', (-1400, -300))
    # 風: 位置を X にずらす
    wind = math_node(nt, 'MULTIPLY', (-1200, 100))
    L(t.outputs[0], wind.inputs[0])
    L(wspd, wind.inputs[1])
    wvec = node(nt, 'ShaderNodeCombineXYZ', (-1000, 100))
    L(wind.outputs[0], wvec.inputs['X'])
    p = node(nt, 'ShaderNodeVectorMath', (-800, -100))
    p.operation = 'SUBTRACT'
    L(geo.outputs['Position'], p.inputs[0])
    L(wvec.outputs[0], p.inputs[1])
    # 大きさで割る
    inv = math_node(nt, 'DIVIDE', (-1200, 250), 1.0)
    L(size, inv.inputs[1])
    ps = node(nt, 'ShaderNodeVectorMath', (-600, -100))
    ps.operation = 'SCALE'
    L(p.outputs[0], ps.inputs[0])
    L(inv.outputs[0], ps.inputs['Scale'])
    # 形の変化 (4D ノイズの W)
    w = math_node(nt, 'MULTIPLY', (-1200, -50))
    L(t.outputs[0], w.inputs[0])
    L(evo, w.inputs[1])

    # 大きなかたまり
    n1 = node(nt, 'ShaderNodeTexNoise', (-350, 200), 'かたまり', Scale=1.0, Detail=5.0,
              Roughness=0.55, Distortion=0.3)
    n1.noise_dimensions = '4D'
    L(ps.outputs[0], n1.inputs['Vector'])
    L(w.outputs[0], n1.inputs['W'])
    # もこもこ (反転ボロノイ)
    vor = node(nt, 'ShaderNodeTexVoronoi', (-350, -100), 'もこもこ', Scale=4.0)
    vor.voronoi_dimensions = '4D'
    vor.feature = 'F1'
    L(ps.outputs[0], vor.inputs['Vector'])
    L(w.outputs[0], vor.inputs['W'])
    # 細かい崩れ
    n2 = node(nt, 'ShaderNodeTexNoise', (-350, -400), '細部', Scale=14.0, Detail=4.0,
              Roughness=0.55)
    n2.noise_dimensions = '4D'
    L(ps.outputs[0], n2.inputs['Vector'])
    L(w.outputs[0], n2.inputs['W'])

    # 高さ 0〜1 (箱の下面 = 0、上面 = 1)。Generated 座標の Z
    tc = node(nt, 'ShaderNodeTexCoord', (-1400, -550))
    sep = node(nt, 'ShaderNodeSeparateXYZ', (-1200, -550))
    L(tc.outputs['Generated'], sep.inputs[0])
    h = sep.outputs['Z']

    # かたまり: 量でしきい値 (高いほどしきい値が上がる → 天辺が丸くなる)
    thr = math_node(nt, 'SUBTRACT', (-150, 450), 1.0)
    L(cov, thr.inputs[1])
    ero_h = math_node(nt, 'MULTIPLY', (-150, 600), None, 0.35)
    L(h, ero_h.inputs[0])
    thr2 = math_node(nt, 'ADD', (50, 500))
    L(thr.outputs[0], thr2.inputs[0])
    L(ero_h.outputs[0], thr2.inputs[1])
    # base = (noise - thr) / (1 - thr) を 0..1 に
    base = node(nt, 'ShaderNodeMapRange', (250, 300), 'かたまり')
    base.clamp = True
    L(n1.outputs['Fac'], base.inputs['Value'])
    L(thr2.outputs[0], base.inputs['From Min'])
    # From Max を thr2 + 0.25 にする (縁の柔らかさ)
    thr3 = math_node(nt, 'ADD', (50, 350), None, EDGE_SOFT)
    L(thr2.outputs[0], thr3.inputs[0])
    L(thr3.outputs[0], base.inputs['From Max'])

    # もこもこで縁を削る: billow = 1 - F1。base が小さい所 (縁) ほど強く削る
    billow = math_node(nt, 'SUBTRACT', (-100, -100), 1.0)
    L(vor.outputs['Distance'], billow.inputs[1])
    det = node(nt, 'ShaderNodeMix', (100, -250))
    det.data_type = 'FLOAT'
    det.inputs['Factor'].default_value = 0.35
    L(billow.outputs[0], det.inputs['A'])
    L(n2.outputs['Fac'], det.inputs['B'])
    one_m = math_node(nt, 'SUBTRACT', (450, 100), 1.0)
    L(base.outputs['Result'], one_m.inputs[1])
    ero = math_node(nt, 'MULTIPLY', (650, 0))
    L(det.outputs['Result'], ero.inputs[0])
    L(one_m.outputs[0], ero.inputs[1])
    ero_amt = math_node(nt, 'MULTIPLY', (850, 0), None, 0.9)
    L(ero.outputs[0], ero_amt.inputs[0])
    shape = math_node(nt, 'SUBTRACT', (1050, 200), clamp=True)
    L(base.outputs['Result'], shape.inputs[0])
    L(ero_amt.outputs[0], shape.inputs[1])
    # 中は濃く、縁は薄く
    shape_c = node(nt, 'ShaderNodeMapRange', (1250, 200), '縁', **{'From Max': 0.3})
    shape_c.clamp = True
    shape_c.interpolation_type = 'SMOOTHSTEP'
    L(shape.outputs[0], shape_c.inputs['Value'])

    # 高さの形: 底は平ら (急に始まる)、天辺はなだらか
    bot = node(nt, 'ShaderNodeMapRange', (-150, -700), '底', **{'From Min': 0.0, 'From Max': 0.06})
    bot.interpolation_type = 'SMOOTHSTEP'
    L(h, bot.inputs['Value'])
    top = node(nt, 'ShaderNodeMapRange', (-150, -900), '天辺',
               **{'From Min': 1.0, 'From Max': 0.55})
    top.interpolation_type = 'SMOOTHSTEP'
    L(h, top.inputs['Value'])
    hp = math_node(nt, 'MULTIPLY', (100, -800))
    L(bot.outputs['Result'], hp.inputs[0])
    L(top.outputs['Result'], hp.inputs[1])

    # 晴れ間: cloud_hole (Empty) の中では雲を消す。Empty の大きさ 1 = 半径
    tch = node(nt, 'ShaderNodeTexCoord', (-1400, -1100))
    tch.object = hole
    hl = node(nt, 'ShaderNodeVectorMath', (-1200, -1100))
    hl.operation = 'LENGTH'
    L(tch.outputs['Object'], hl.inputs[0])
    hm = node(nt, 'ShaderNodeMapRange', (-1000, -1100), '晴れ間', **{'From Min': 0.7, 'From Max': 1.0})
    hm.interpolation_type = 'SMOOTHSTEP'
    L(hl.outputs['Value'], hm.inputs['Value'])

    # カメラの遠くの端 (clip end) の手前で消す: 雲がスパッと切れないように
    camd = node(nt, 'ShaderNodeCameraData', (-1400, -1300))
    clip = cam.data.clip_end
    fm = node(nt, 'ShaderNodeMapRange', (-1000, -1300), '遠くで消す',
              **{'From Min': clip - 5.0, 'From Max': clip - 60.0})
    fm.interpolation_type = 'SMOOTHSTEP'
    L(camd.outputs['View Distance'], fm.inputs['Value'])
    # カメラのすぐ近くも消す: 大きくぼやけた雲が手前をふさがないように
    nm = node(nt, 'ShaderNodeMapRange', (-1000, -1500), '近くで消す',
              **{'From Min': NEAR_FADE[0], 'From Max': NEAR_FADE[1]})
    nm.interpolation_type = 'SMOOTHSTEP'
    L(camd.outputs['View Distance'], nm.inputs['Value'])
    fm2 = math_node(nt, 'MULTIPLY', (-800, -1350))
    L(fm.outputs['Result'], fm2.inputs[0])
    L(nm.outputs['Result'], fm2.inputs[1])

    mask = math_node(nt, 'MULTIPLY', (300, -1000))
    L(hm.outputs['Result'], mask.inputs[0])
    L(fm2.outputs[0], mask.inputs[1])
    mask2 = math_node(nt, 'MULTIPLY', (500, -800))
    L(hp.outputs[0], mask2.inputs[0])
    L(mask.outputs[0], mask2.inputs[1])

    dens = math_node(nt, 'MULTIPLY', (1600, 0))
    L(shape_c.outputs['Result'], dens.inputs[0])
    L(mask2.outputs[0], dens.inputs[1])
    dens2 = math_node(nt, 'MULTIPLY', (1800, 0))
    L(dens.outputs[0], dens2.inputs[0])
    L(den, dens2.inputs[1])
    L(dens2.outputs[0], go.inputs['Density'])
    return nt


def make_material(hole, cam):
    """cloud_mtl: 雲の形 (cloud_density) → Principled Volume"""
    grp = make_density_group(hole, cam)
    m = bpy.data.materials.get('cloud_mtl') or bpy.data.materials.new('cloud_mtl')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    L = nt.links.new
    out = node(nt, 'ShaderNodeOutputMaterial', (400, 0))
    g = node(nt, 'ShaderNodeGroup', (-300, 0))
    g.node_tree = grp
    g.name = g.label = '雲の形'
    vol = node(nt, 'ShaderNodeVolumePrincipled', (50, 0))
    vol.inputs['Color'].default_value = CLOUD_TINT
    vol.inputs['Anisotropy'].default_value = 0.55   # 逆光で縁が光る (シルバーライニング)
    vol.inputs['Absorption Color'].default_value = (0.0, 0.0, 0.0, 1.0)
    L(g.outputs['Density'], vol.inputs['Density'])
    L(vol.outputs['Volume'], out.inputs['Volume'])
    return m


def ensure_collection(sc, name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        sc.collection.children.link(c)
    return c


def make_box(name, lo, hi, col):
    me = bpy.data.meshes.get(name) or bpy.data.meshes.new(name)
    me.clear_geometry()
    c = (lo + hi) / 2
    s = (hi - lo) / 2
    vs = [(c.x + sx * s.x, c.y + sy * s.y, c.z + sz * s.z)
          for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    fs = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    me.from_pydata([Vector(v) - c for v in vs], [], fs)
    ob = bpy.data.objects.get(name) or bpy.data.objects.new(name, me)
    ob.data = me
    ob.location = c
    if ob.name not in col.objects:
        col.objects.link(ob)
    return ob


def main(out_path):
    sc = bpy.context.scene
    cam = sc.camera
    col = ensure_collection(sc, 'Clouds')

    # 晴れ間: カメラ → 花 (原点の少し上) の線に沿った細長い楕円体
    hole = bpy.data.objects.get('cloud_hole') or bpy.data.objects.new('cloud_hole', None)
    if hole.name not in col.objects:
        col.objects.link(hole)
    hole.empty_display_type = 'SPHERE'
    a = cam.matrix_world.translation.copy()
    b = Vector((0.0, 0.0, 15.0))
    hole.location = (a + b) / 2
    hole.rotation_euler = (b - a).to_track_quat('Z', 'Y').to_euler()
    hole.scale = (40.0, 40.0, (b - a).length / 2)

    box = make_box('cloud_volume', LAYER_MIN, LAYER_MAX, col)
    box.data.materials.clear()
    box.data.materials.append(make_material(hole, cam))
    box.display_type = 'BOUNDS'

    # 雲だけを照らす太陽
    ld = bpy.data.lights.get('cloud_sun') or bpy.data.lights.new('cloud_sun', 'SUN')
    ld.color = SUN_COLOR
    ld.energy = SUN_STRENGTH
    ld.angle = math.radians(0.6)
    sun = bpy.data.objects.get('cloud_sun') or bpy.data.objects.new('cloud_sun', ld)
    if sun.name not in col.objects:
        col.objects.link(sun)
    sun.location = (0.0, 250.0, 120.0)
    sun.rotation_euler = (math.radians(-(90.0 - SUN_ELEVATION)), 0.0, 0.0)
    sun.light_linking.receiver_collection = col
    sun.light_linking.blocker_collection = col

    # EEVEE のボリューム
    ee = sc.eevee
    ee.use_volume_custom_range = True
    ee.volumetric_start = NEAR_FADE[0]
    ee.volumetric_end = cam.data.clip_end
    ee.volumetric_tile_size = TILE_SIZE
    ee.volumetric_samples = 128
    ee.volumetric_sample_distribution = 0.5
    ee.use_volumetric_shadows = True
    ee.volumetric_shadow_samples = 32
    ee.volumetric_ray_depth = 16

    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[clouds] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) > 1:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[-1])

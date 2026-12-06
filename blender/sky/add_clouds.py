"""
flower_v031 → flower_v032: 空に雲のボリュームを足す

  - コレクション Clouds
      cloud_volume : 雲の入れ物 (箱)。マテリアル cloud_mtl (Principled Volume)
      cloud_sun    : 雲だけを照らす太陽 (ライトリンク)。Sky Texture の太陽 (+Y、高度 12°) に合わせてある
      cloud_hole   : この Empty の中は雲が消える (カメラ → 花の視線に沿って置いてある)
  - cloud_mtl のノード
      Noise Texture の Scale : 雲の大きさ (小さいほど大きな雲)
      Map Range の From Min  : 雲の量 (下げると増える)
      Multiply (濃さ)        : 雲の濃さ
      Float Curve (高さ)     : 箱の下から上へ、雲のできにくさ。底はゆるやかに減らして、直線で切れないようにする
      Mapping の Location X / Noise の W : ドライバー (風で流れる / 形が変わる)
  - コンポジット: 雲には輪郭線を出さない
      Volume Direct パス (雲だけが持つ) → Blur → Color Ramp (雲 = 黒) を、
      輪郭線の Color Ramp.001 と Color Ramp の後ろに Multiply で掛ける

使い方: blender -b flower_v031.blend --python add_clouds.py -- flower_v032.blend
"""
import bpy
import sys
import math
from mathutils import Vector

LAYER_MIN = Vector((-260.0, -100.0, 40.0))     # 雲の箱 (Blender 単位)。カメラは高さ 209、花は原点
LAYER_MAX = Vector((260.0, 160.0, 140.0))
NOISE_SCALE = 0.011                            # 雲の大きさ
COVERAGE_MIN = 0.5                             # 雲の量
DENSITY = 0.4
WIND = 'frame * 0.08'
EVOLVE = 'frame * 0.0005'
SUN_ELEVATION = 12.0
SUN_COLOR = (1.0, 0.42, 0.45)
SUN_STRENGTH = 150.0
CLOUD_TINT = (0.45, 0.42, 0.44, 1.0)


def new(nt, kind, x, y, label=None):
    n = nt.nodes.new(kind)
    n.location = (x, y)
    if label:
        n.label = label
    return n


def make_material(hole, cam):
    m = bpy.data.materials.get('cloud_mtl') or bpy.data.materials.new('cloud_mtl')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    L = nt.links.new

    tc = new(nt, 'ShaderNodeTexCoord', -1200, 200)
    mp = new(nt, 'ShaderNodeMapping', -1000, 200)
    mp.inputs['Location'].driver_add('default_value', 0).driver.expression = '-(' + WIND + ')'
    L(tc.outputs['Object'], mp.inputs['Vector'])

    noise = new(nt, 'ShaderNodeTexNoise', -800, 200)
    noise.noise_dimensions = '4D'
    noise.inputs['Scale'].default_value = NOISE_SCALE
    noise.inputs['Detail'].default_value = 8.0
    noise.inputs['Roughness'].default_value = 0.55
    noise.inputs['W'].driver_add('default_value').driver.expression = EVOLVE
    L(mp.outputs['Vector'], noise.inputs['Vector'])

    # 高さ (箱の下 = 0、上 = 1) → 雲のできにくさ
    sep = new(nt, 'ShaderNodeSeparateXYZ', -1000, -150)
    L(tc.outputs['Generated'], sep.inputs[0])
    curve = new(nt, 'ShaderNodeFloatCurve', -800, -150, '高さ')
    c = curve.mapping.curves[0]
    pts = [(0.0, 1.0), (0.35, 0.05), (0.6, 0.0), (1.0, 1.0)]
    while len(c.points) < len(pts):
        c.points.new(0.5, 0.5)
    for p, (x, y) in zip(c.points, pts):
        p.location = (x, y)
    curve.mapping.update()
    L(sep.outputs['Z'], curve.inputs['Value'])

    sub = new(nt, 'ShaderNodeMath', -550, 100)
    sub.operation = 'SUBTRACT'
    L(noise.outputs['Fac'], sub.inputs[0])
    L(curve.outputs['Value'], sub.inputs[1])

    rng = new(nt, 'ShaderNodeMapRange', -350, 100, '量')
    rng.inputs['From Min'].default_value = COVERAGE_MIN
    rng.inputs['From Max'].default_value = COVERAGE_MIN + 0.06
    L(sub.outputs[0], rng.inputs['Value'])

    # 晴れ間 (cloud_hole の中は 0)
    th = new(nt, 'ShaderNodeTexCoord', -1200, -450)
    th.object = hole
    ln = new(nt, 'ShaderNodeVectorMath', -1000, -450)
    ln.operation = 'LENGTH'
    L(th.outputs['Object'], ln.inputs[0])
    hm = new(nt, 'ShaderNodeMapRange', -800, -450, '晴れ間')
    hm.inputs['From Min'].default_value = 0.7
    L(ln.outputs['Value'], hm.inputs['Value'])

    # カメラのクリップの終わりで雲がスパッと切れないように
    cd = new(nt, 'ShaderNodeCameraData', -1000, -700)
    fm = new(nt, 'ShaderNodeMapRange', -800, -700, '遠くで消す')
    fm.inputs['From Min'].default_value = cam.data.clip_end - 5.0
    fm.inputs['From Max'].default_value = cam.data.clip_end - 60.0
    L(cd.outputs['View Distance'], fm.inputs['Value'])

    m1 = new(nt, 'ShaderNodeMath', -550, -550)
    m1.operation = 'MULTIPLY'
    L(hm.outputs['Result'], m1.inputs[0])
    L(fm.outputs['Result'], m1.inputs[1])
    m2 = new(nt, 'ShaderNodeMath', -150, 0)
    m2.operation = 'MULTIPLY'
    L(rng.outputs['Result'], m2.inputs[0])
    L(m1.outputs[0], m2.inputs[1])
    den = new(nt, 'ShaderNodeMath', 50, 0, '濃さ')
    den.operation = 'MULTIPLY'
    den.inputs[1].default_value = DENSITY
    L(m2.outputs[0], den.inputs[0])

    vol = new(nt, 'ShaderNodeVolumePrincipled', 250, 0)
    vol.inputs['Color'].default_value = CLOUD_TINT
    vol.inputs['Anisotropy'].default_value = 0.55
    L(den.outputs[0], vol.inputs['Density'])
    out = new(nt, 'ShaderNodeOutputMaterial', 550, 0)
    L(vol.outputs['Volume'], out.inputs['Volume'])
    return m


def make_box(name, lo, hi, col):
    me = bpy.data.meshes.get(name) or bpy.data.meshes.new(name)
    me.clear_geometry()
    c, s = (lo + hi) / 2, (hi - lo) / 2
    vs = [(sx * s.x, sy * s.y, sz * s.z) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    fs = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    me.from_pydata(vs, [], fs)
    ob = bpy.data.objects.get(name) or bpy.data.objects.new(name, me)
    ob.location = c
    if ob.name not in col.objects:
        col.objects.link(ob)
    return ob


def comp_no_outline(sc):
    """雲の所は輪郭線 (Color Ramp.001 → Mix.002、Color Ramp → Mix) を 0 にする"""
    sc.view_layers[0].eevee.use_pass_volume_direct = True
    nt = sc.compositing_node_group
    N, L = nt.nodes, nt.links
    rl = next(n for n in N if n.bl_idname == 'CompositorNodeRLayers')
    x, y = rl.location.x + 250, rl.location.y - 600
    blur = N.new('CompositorNodeBlur')
    blur.location = (x, y)
    blur.inputs['Size'].default_value = (12, 12)
    L.new(rl.outputs['Volume Direct'], blur.inputs['Image'])
    ramp = N.new('ShaderNodeValToRGB')
    ramp.location = (x + 200, y)
    e = ramp.color_ramp.elements
    e[0].position, e[0].color = 0.0, (1, 1, 1, 1)
    e[1].position, e[1].color = 0.003, (0, 0, 0, 1)
    L.new(blur.outputs['Image'], ramp.inputs['Fac'])
    for src, mix in (('Color Ramp.001', 'Mix.002'), ('Color Ramp', 'Mix')):
        mul = N.new('ShaderNodeMath')
        mul.operation = 'MULTIPLY'
        mul.location = (N[mix].location.x - 200, N[mix].location.y - 200)
        L.new(N[src].outputs['Color'], mul.inputs[0])
        L.new(ramp.outputs['Color'], mul.inputs[1])
        L.new(mul.outputs[0], N[mix].inputs['Factor'])


def main(out_path):
    sc = bpy.context.scene
    cam = sc.camera
    col = bpy.data.collections.get('Clouds') or bpy.data.collections.new('Clouds')
    if col.name not in sc.collection.children:
        sc.collection.children.link(col)

    hole = bpy.data.objects.get('cloud_hole') or bpy.data.objects.new('cloud_hole', None)
    if hole.name not in col.objects:
        col.objects.link(hole)
    hole.empty_display_type = 'SPHERE'
    a, b = cam.matrix_world.translation.copy(), Vector((0.0, 0.0, 15.0))
    hole.location = (a + b) / 2
    hole.rotation_euler = (b - a).to_track_quat('Z', 'Y').to_euler()
    hole.scale = (40.0, 40.0, (b - a).length / 2)

    box = make_box('cloud_volume', LAYER_MIN, LAYER_MAX, col)
    box.data.materials.clear()
    box.data.materials.append(make_material(hole, cam))
    box.display_type = 'BOUNDS'

    ld = bpy.data.lights.get('cloud_sun') or bpy.data.lights.new('cloud_sun', 'SUN')
    ld.color, ld.energy = SUN_COLOR, SUN_STRENGTH
    sun = bpy.data.objects.get('cloud_sun') or bpy.data.objects.new('cloud_sun', ld)
    if sun.name not in col.objects:
        col.objects.link(sun)
    sun.location = (0.0, 250.0, 120.0)
    sun.rotation_euler = (math.radians(SUN_ELEVATION - 90.0), 0.0, 0.0)
    sun.light_linking.receiver_collection = col
    sun.light_linking.blocker_collection = col

    ee = sc.eevee
    ee.use_volume_custom_range = True
    ee.volumetric_start, ee.volumetric_end = 50.0, cam.data.clip_end
    ee.volumetric_tile_size = '2'
    ee.volumetric_samples = 128
    ee.use_volumetric_shadows = True

    comp_no_outline(sc)
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[clouds] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:]
    if len(argv) > 1:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    main(argv[-1])

"""
flower_v028 (ユーザーが口・茎のウェイトを調整した版) → flower_v029 の更新
ユーザーが塗ったウェイトはそのまま (下の 2 と 3 で、合計を変えずに分ける・移すだけ)

  1. 口の突起: 各突起の B-Bone (8 分割) の先端に曲げ用のコントローラー <突起>.tip を追加。
     tip を回すと突起が先端に向かってやわらかくカーブする (B-Bone のカスタムハンドル)
     花びら: B-Bone を 8 分割にして、関節をよりなめらかに
  2. 根元: root は変形に使わない。root に乗っていたウェイトを stalk.01 に移す
  3. 胃袋: まわりに 3 つの膨らみ用コントローラー stomach_bulge.01〜03。スケールでその部分だけ膨らむ。
     stomach に乗っているウェイトの一部 (その方向のまわり) を分けて渡す (胃袋に貼り付いた枝・つるも同じ)

使い方: blender -b flower_v028.blend --python update_flower_v029.py -- flower_v029.blend
"""
import bpy
import os
import sys
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import rig_flower as rf                             # noqa: E402

smoothstep = rf.smoothstep
MESHES = ['petal_geo', 'mouth_geo', 'stomach_geo'] + rf.STEMS
# 膨らみの方向 (正面から 120° ずつ、少し上向き)
BULGE_DIRS = [(math.radians(a), math.radians(10)) for a in (270, 30, 150)]
CAP_OUT, CAP_IN = math.radians(75), math.radians(25)      # 影響する範囲 (中心から 25° は全部 → 75° で 0)


def move_root_weights():
    for n in MESHES:
        o = rf.obj(n)
        g = o.vertex_groups.get('root')
        if g is None:
            continue
        s1 = o.vertex_groups.get('stalk.01') or o.vertex_groups.new(name='stalk.01')
        for v in o.data.vertices:
            w = next((x.weight for x in v.groups if x.group == g.index), 0.0)
            if w > 0:
                cur = next((x.weight for x in v.groups if x.group == s1.index), 0.0)
                s1.add([v.index], cur + w, 'REPLACE')
        o.vertex_groups.remove(g)


def main(out_path):
    arm = bpy.data.objects['flower_rig']
    M = arm.matrix_world
    inv = M.inverted()
    move_root_weights()

    st = rf.obj('stomach_geo')
    st_world = rf.world_verts(st)
    bvh = BVHTree.FromPolygons(st_world, [p.vertices[:] for p in st.data.polygons])
    c = M @ arm.data.bones['stomach'].head_local
    dirs = []
    for az, el in BULGE_DIRS:
        dirs.append(Vector((math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el))))

    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    eb['root'].use_deform = False
    tips = []
    for b in list(eb):
        if b.name.startswith('mouth_') and not b.name.endswith('.tip'):
            b.bbone_segments = 8
            n = b.name.rsplit('.', 1)[0] + '.tip'
            t = eb.get(n) or eb.new(n)
            d = (b.tail - b.head)
            t.head = b.tail.copy()
            t.tail = b.tail + d * 0.35
            t.roll = b.roll
            t.parent = b
            t.use_connect = False
            t.use_deform = False
            b.bbone_handle_type_start = 'AUTO'
            b.bbone_handle_type_end = 'TANGENT'
            b.bbone_custom_handle_end = t
            tips.append((n, b.name))
        elif b.name.startswith('petal.'):
            b.bbone_segments = 8
    for k, d in enumerate(dirs):
        hit = bvh.ray_cast(c, d)
        surf = hit[0] if hit[0] is not None else c + d * 1.8
        n = f'stomach_bulge.{k + 1:02d}'
        b = eb.get(n) or eb.new(n)
        b.head = inv @ c
        b.tail = inv @ (surf + d * 0.25)
        b.align_roll(inv.to_3x3() @ Vector((0, 0, 1)))
        b.parent = eb['stomach']
        b.use_deform = True
    base.mode('POSE')
    pb = arm.pose.bones
    for n, owner in tips:
        arm.data.collections['Mouth'].assign(arm.data.bones[n])
        p = pb[n]
        p.rotation_mode = 'XYZ'
        p.lock_location = (True, True, True)
        p.color.palette = 'THEME09'
        arm.data.bones[n].color.palette = 'THEME09'
    for k in range(len(dirs)):
        n = f'stomach_bulge.{k + 1:02d}'
        arm.data.collections['Stomach'].assign(arm.data.bones[n])
        p = pb[n]
        p.rotation_mode = 'XYZ'
        p.color.palette = 'THEME03'
        arm.data.bones[n].color.palette = 'THEME03'
        ref = pb.get('stomach')
        if ref and ref.custom_shape:
            W = bpy.data.objects.get('WGT-fairy-sphere_end')
            if W:
                p.custom_shape = W
                p.custom_shape_scale_xyz = (0.5, 0.5, 0.5)
    base.mode('OBJECT')

    # ---- 胃袋のウェイトの一部を膨らみへ (合計は変えない)
    cos_out, cos_in = math.cos(CAP_OUT), math.cos(CAP_IN)

    def shares(p):
        d = p - c
        if d.length < 1e-6:
            return [0.0] * len(dirs)
        d.normalize()
        f = [smoothstep(cos_out, cos_in, d.dot(a)) for a in dirs]
        s = sum(f)
        return [x / s for x in f] if s > 1 else f

    moved = 0
    for n in ['stomach_geo'] + rf.STEMS:
        o = rf.obj(n)
        gs = o.vertex_groups.get('stomach')
        if gs is None:
            continue
        gb = [o.vertex_groups.get(f'stomach_bulge.{k + 1:02d}') or
              o.vertex_groups.new(name=f'stomach_bulge.{k + 1:02d}') for k in range(len(dirs))]
        for v in o.data.vertices:
            w = next((x.weight for x in v.groups if x.group == gs.index), 0.0)
            if w <= 0:
                continue
            p = o.matrix_world @ v.co
            hit = bvh.find_nearest(p)
            q = hit[0] if hit[0] is not None else p        # 枝は胃袋の表面の近い点で判断
            f = shares(q)
            if sum(f) <= 1e-4:
                continue
            for g, x in zip(gb, f):
                if x > 1e-4:
                    g.add([v.index], w * x, 'REPLACE')
            gs.add([v.index], w * (1 - sum(f)), 'REPLACE')
            moved += 1
    print('[v029] stomach weight split on', moved, 'verts; mouth tips', len(tips))
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v029] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

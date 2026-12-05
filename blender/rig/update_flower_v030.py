"""
flower_v029 → flower_v030 の更新

  1. 口の突起: 先端のコントローラー (.tip) をなくし、突起ごとに回転用のコントローラー <突起>.ctrl を付ける
     ctrl を回すと、突起が付け根から先端へなめらかな弧を描いて曲がる:
       - 付け根の向きは口の表面に沿ったまま (B-Bone の始点ハンドル = 元の向きのコピー MCH-<突起>.base)
       - 先端の向きは ctrl の回転どおり (終点ハンドル = ctrl)
       - 変形用の骨 (<突起>.1) は ctrl の回転の半分だけ傾く (弦の向き) → 全体が円弧になる
     変形用の骨は非表示のコレクション Mouth Deform に移す (名前・ウェイトはそのまま)
  2. 胃袋の部分的な膨らみ: 上の段 3 つ + 下の段 3 つ (60° ずらす) の 6 つに。stomach_bulge.01〜06
     いまの 3 つのウェイトを stomach に戻してから、6 つに分け直す (合計は変えない)

使い方: blender -b flower_v029.blend --python update_flower_v030.py -- flower_v030.blend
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
import update_flower_v028 as f28                    # noqa: E402

smoothstep = rf.smoothstep
# (方位, 仰角): 上の段は 270/30/150°、下の段は 60° ずらして 330/90/210°
BULGES = [(270, 35), (30, 35), (150, 35), (330, -35), (90, -35), (210, -35)]
CAP_OUT, CAP_IN = math.radians(60), math.radians(20)


def mouth_curl(arm):
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    for b in [b for b in eb if b.name.startswith('mouth_') and b.name.endswith('.tip')]:
        eb.remove(b)
    spikes = [b.name for b in eb if b.name.startswith('mouth_') and b.name.endswith('.1')]
    for n in spikes:
        d = eb[n]
        stem = n[:-2]
        c = eb.get(stem + '.ctrl') or eb.new(stem + '.ctrl')
        c.head, c.tail, c.roll = d.head.copy(), d.tail.copy(), d.roll
        c.parent = eb['flower_head']
        c.use_deform = False
        m = eb.get('MCH-' + stem + '.base') or eb.new('MCH-' + stem + '.base')
        m.head, m.tail, m.roll = d.head.copy(), d.tail.copy(), d.roll
        m.parent = eb['flower_head']
        m.use_deform = False
        d.bbone_segments = 8
        d.bbone_handle_type_start = 'TANGENT'
        d.bbone_custom_handle_start = m
        d.bbone_handle_type_end = 'TANGENT'
        d.bbone_custom_handle_end = c
    base.mode('POSE')
    data = arm.data
    deform_c = data.collections.get('Mouth Deform') or data.collections.new('Mouth Deform')
    mch = data.collections.get('MCH') or data.collections.new('MCH')
    pb = arm.pose.bones
    for n in spikes:
        stem = n[:-2]
        data.collections['Mouth'].unassign(data.bones[n])
        deform_c.assign(data.bones[n])
        data.collections['Mouth'].assign(data.bones[stem + '.ctrl'])
        mch.assign(data.bones['MCH-' + stem + '.base'])
        p = pb[n]
        p.rotation_mode = 'XYZ'
        p.rotation_euler = (0, 0, 0)
        for c in list(p.constraints):
            p.constraints.remove(c)
        c = p.constraints.new('COPY_ROTATION')
        c.name = 'half of ctrl'
        c.target, c.subtarget = arm, stem + '.ctrl'
        c.owner_space = c.target_space = 'LOCAL'
        c.mix_mode = 'REPLACE'
        c.influence = 0.5
        q = pb[stem + '.ctrl']
        q.rotation_mode = 'XYZ'
        q.lock_location = (True, True, True)
        q.color.palette = 'THEME09'
        data.bones[stem + '.ctrl'].color.palette = 'THEME09'
        if p.custom_shape:
            q.custom_shape = p.custom_shape
            q.custom_shape_scale_xyz = p.custom_shape_scale_xyz
            q.use_custom_shape_bone_size = p.use_custom_shape_bone_size
    deform_c.is_visible = False
    mch.is_visible = False
    base.mode('OBJECT')
    return len(spikes)


def stomach_bulges(arm):
    old = [b.name for b in arm.data.bones if b.name.startswith('stomach_bulge')]
    for n in ['stomach_geo'] + rf.STEMS:
        f28.merge_groups(rf.obj(n), old, 'stomach')
    M = arm.matrix_world
    inv = M.inverted()
    st = rf.obj('stomach_geo')
    st_world = rf.world_verts(st)
    bvh = BVHTree.FromPolygons(st_world, [p.vertices[:] for p in st.data.polygons])
    c = M @ arm.data.bones['stomach'].head_local
    dirs = [Vector((math.cos(math.radians(a)) * math.cos(math.radians(e)),
                    math.sin(math.radians(a)) * math.cos(math.radians(e)),
                    math.sin(math.radians(e)))) for a, e in BULGES]
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    for n in old:
        eb.remove(eb[n])
    for k, d in enumerate(dirs):
        hit = bvh.ray_cast(c, d)
        surf = hit[0] if hit[0] is not None else c + d * 1.8
        b = eb.new(f'stomach_bulge.{k + 1:02d}')
        b.head = inv @ c
        b.tail = inv @ (surf + d * 0.25)
        b.align_roll(inv.to_3x3() @ Vector((0, 0, 1)))
        b.parent = eb['stomach']
        b.use_deform = True
    base.mode('POSE')
    W = bpy.data.objects.get('WGT-fairy-sphere_end')
    for k in range(len(dirs)):
        n = f'stomach_bulge.{k + 1:02d}'
        arm.data.collections['Stomach'].assign(arm.data.bones[n])
        p = arm.pose.bones[n]
        p.rotation_mode = 'XYZ'
        p.color.palette = 'THEME03'
        arm.data.bones[n].color.palette = 'THEME03'
        if W:
            p.custom_shape = W
            p.custom_shape_scale_xyz = (0.5, 0.5, 0.5)
    base.mode('OBJECT')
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
        gb = [o.vertex_groups.new(name=f'stomach_bulge.{k + 1:02d}') for k in range(len(dirs))]
        for v in o.data.vertices:
            w = next((x.weight for x in v.groups if x.group == gs.index), 0.0)
            if w <= 0:
                continue
            p = o.matrix_world @ v.co
            hit = bvh.find_nearest(p)
            f = shares(hit[0] if hit[0] is not None else p)
            if sum(f) <= 1e-4:
                continue
            for g, x in zip(gb, f):
                if x > 1e-4:
                    g.add([v.index], w * x, 'REPLACE')
            gs.add([v.index], w * (1 - sum(f)), 'REPLACE')
            moved += 1
    return moved


def main(out_path):
    arm = bpy.data.objects['flower_rig']
    print('[v030] mouth spike curl controls:', mouth_curl(arm))
    print('[v030] stomach split over 6 bulges on', stomach_bulges(arm), 'verts')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v030] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

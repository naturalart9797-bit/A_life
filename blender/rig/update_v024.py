"""
flower_v023 (ユーザーが左半身を調整した版) → flower_v024 の更新

  1. 左半身の骨・ウェイトを右半身にミラー、腕の IK のポールアングルを計算し直し
  2. カーブのコントローラー (bug と同じ方式): 操作する骨すべてにカーブの形 (カスタムシェイプ) を付ける
     色: 左 = 青、右 = 赤、中心 = 黄。形のカーブはコレクション fairy_rig_widgets (ビューレイヤーで除外)
     変形用の骨 (尾の DEF-tail・hips・DEF-tail_base) は自動で動くので非表示に

使い方: blender -b flower_v023.blend --python update_v024.py -- flower_v024.blend
"""

import bpy
import os
import sys
import math
from mathutils.geometry import intersect_point_line

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import update_v015 as v15                           # noqa: E402

WGT_COLL = 'fairy_rig_widgets'


def circle(r=1.0, y=0.0, n=32, plane='XZ'):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        a, b = r * math.cos(t), r * math.sin(t)
        pts.append((a, y, b) if plane == 'XZ' else (a, b + y, 0.0))
    return [(pts, True)]


def make_widgets():
    wcoll = bpy.data.collections.get(WGT_COLL)
    if wcoll is None:
        wcoll = bpy.data.collections.new(WGT_COLL)
        bpy.context.scene.collection.children.link(wcoll)
    wcoll.hide_render = True

    def widget(name, splines):
        old = bpy.data.objects.get(name)
        if old is not None:
            bpy.data.objects.remove(old)
        cu = bpy.data.curves.get(name) or bpy.data.curves.new(name, 'CURVE')
        cu.splines.clear()
        cu.dimensions = '3D'
        for pts, closed in splines:
            sp = cu.splines.new('POLY')
            sp.points.add(len(pts) - 1)
            for p, co in zip(sp.points, pts):
                p.co = (*co, 1.0)
            sp.use_cyclic_u = closed
        ob = bpy.data.objects.new(name, cu)
        wcoll.objects.link(ob)
        return ob

    W = {}
    W['circle'] = widget('WGT-fairy-circle', circle(1.0, 0.5))           # 骨の真ん中を囲む円
    W['ring'] = widget('WGT-fairy-ring', circle(1.0, 0.0, 32, 'XY'))      # 横向きの骨の付け根の水平な輪
    W['square'] = widget('WGT-fairy-square', [([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], True)])
    cube = []
    for x in (-1, 1):
        for y in (-1, 1):
            cube.append(([(x, y, -1), (x, y, 1)], False))
            cube.append(([(x, -1, y), (x, 1, y)], False))
            cube.append(([(-1, x, y), (1, x, y)], False))
    W['cube'] = widget('WGT-fairy-cube', cube)
    sph = circle(1.0, 0.0) + circle(1.0, 0.0, 32, 'XY') + \
        [([(0, math.cos(2 * math.pi * i / 32), math.sin(2 * math.pi * i / 32)) for i in range(32)], True)]
    W['sphere'] = widget('WGT-fairy-sphere', sph)
    W['sphere_end'] = widget('WGT-fairy-sphere_end',
                             [([(x * 0.25, y * 0.25 + 1.0, z * 0.25) for x, y, z in pts], c) for pts, c in sph])
    return W


def side_color(name):
    if name.endswith('.L'):
        return 'THEME04'        # 青
    if name.endswith('.R'):
        return 'THEME01'        # 赤
    return 'THEME09'            # 黄


def add_shapes(arm, fairy, W):
    data, pb = arm.data, arm.pose.bones
    # 変形専用の骨は非表示 (尾は tail_ctrl / torso、腰は torso で動かす)
    data.collections['Deform'].is_visible = False
    # 円の大きさ: その骨にウェイトのある頂点の、骨の軸からの距離
    to_arm = arm.matrix_world.inverted()
    names = [g.name for g in fairy.vertex_groups]
    co = [to_arm @ (fairy.matrix_world @ v.co) for v in fairy.data.vertices]
    per = {}
    for v in fairy.data.vertices:
        for g in v.groups:
            if g.weight > 0.5:
                per.setdefault(names[g.group], []).append(v.index)
    radius = {}
    for n, idx in per.items():
        b = data.bones.get(n)
        if b is None:
            continue
        ds = sorted((co[i] - intersect_point_line(co[i], b.head_local, b.tail_local)[0]).length
                    for i in idx)
        radius[n] = ds[int(len(ds) * 0.75)] * 1.25

    def shape(name, wgt, scale):
        p = pb[name]
        p.custom_shape = W[wgt]
        p.use_custom_shape_bone_size = True
        p.custom_shape_scale_xyz = (scale, scale, scale)
        p.color.palette = side_color(name)
        data.bones[name].color.palette = side_color(name)

    done = []
    for b in data.bones:
        n = b.name
        if n.startswith('MCH') or not any(c.is_visible for c in b.collections):
            continue
        L = b.length
        if n == 'root':
            shape(n, 'square', 0.32 / L)                   # 腰の水平な四角 (全体)
        elif n == 'torso':
            shape(n, 'ring', 0.22 / L)                     # 腰の水平な輪 (上半身)
        elif n == 'tail_start' or n.startswith('tail_ctrl'):
            shape(n, 'ring', 0.10 / L)                     # 尾を囲む水平な輪
        elif n.startswith('hand_ik.'):
            shape(n, 'cube', 0.018 / L)
        elif n.startswith('arm_pole.'):
            shape(n, 'sphere', 0.02 / L)
        elif n == 'head_ctrl':
            shape(n, 'sphere_end', 0.4)                    # 後頭部の後ろの球
        elif n in radius:
            r = radius[n] * (0.45 if n.startswith('shoulder.') else 1.0)   # 肩は胸までウェイトがあり大きく出るので小さめ
            shape(n, 'circle', max(r, 0.006) / L)
        else:
            shape(n, 'circle', 0.3)
        done.append(n)
    data.show_bone_custom_shapes = True
    return done


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    print('[v024] mirrored bones:', v15.mirror_bones(arm))
    print('[v024] IK pole angles:', v15.fix_pole_angles(arm))
    holes = base.fill_holes(fairy, arm)
    print(f'[v024] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v024] mirrored weights to {n} right-side verts (unmatched {miss})')
    W = make_widgets()
    print('[v024] custom shapes on', len(add_shapes(arm, fairy, W)), 'bones')
    base.mode('OBJECT')
    lc = bpy.context.view_layer.layer_collection.children.get(WGT_COLL)
    if lc is not None:
        lc.exclude = True
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v024] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

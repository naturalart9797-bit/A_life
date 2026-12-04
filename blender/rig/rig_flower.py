"""
花のリグ (flower_rig)

  - 茎: 地面 → 胃袋 → 花の付け根まで B-Bone のチェーン (FK)。曲げると全体がやわらかくしなる
    地面の根元は root に固定
  - 胃袋: stomach をスケール → 全体が膨張 / 収縮。stomach_lobe.* (6 方向) の Y スケールで部分的に
    胃袋に絡む枝・つるは、胃袋の表面と一緒に動く
  - 口: ふちの大きな突起 10 本 (3 関節) と内側の突起 10 本 (2 関節)。それぞれ B-Bone で、回すとうにょうにょ曲がる
  - 花びら: 花の頭 flower_head と、のどから外へ放射状に 8 本 (3 関節) の B-Bone。花びらをやわらかく曲げられる
  - コントローラーはカーブの形 (fairy と同じ。中心 = 黄)
  - 妖精 (fairy_rig) は flower_head の子にする (花が揺れると一緒に動く)

ウェイトはスクリプトで計算する。メッシュの形・シェイプキー・マテリアルは変えない。

使い方: blender -b flower_v026.blend --python rig_flower.py -- flower_v027.blend
"""

import bpy
import os
import sys
import math
import heapq
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import update_v024 as v24                           # noqa: E402

V = Vector
RIG = 'flower_rig'
COLL = 'flower_geo'
STEMS = ['stem_geo1', 'stem_geo2', 'stem_geo3', 'stem_geo4', 'stem_geo5']

# 茎の中心線 (下から): 地面 → 胃袋の下 → 胃袋の上 → 幹 → 花の付け根
STALK = [(0.0, 0.0, 0.0), (-0.2, -0.2, 3.7), (-0.35, -0.43, 7.4), (-0.30, -0.20, 11.6),
         (-0.20, -0.22, 12.6), (-0.12, -0.15, 13.6), (-0.06, 0.00, 14.6), (0.02, 0.06, 15.6),
         (0.03, 0.03, 16.6)]
STOMACH_SEG = 2                 # stalk.03 (7.4 → 11.6) が胃袋の区間
HEAD = ((0.03, 0.03, 16.6), (0.03, 0.03, 18.4))
LOBES = {'stomach_lobe.R': (1, 0, 0), 'stomach_lobe.L': (-1, 0, 0),
         'stomach_lobe.back': (0, 1, 0), 'stomach_lobe.front': (0, -1, 0),
         'stomach_lobe.top': (0, 0, 1), 'stomach_lobe.bottom': (0, 0, -1)}
N_PETAL = 8


def smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def obj(n):
    return bpy.data.objects[n]


def world_verts(o):
    return [o.matrix_world @ v.co for v in o.data.vertices]


def assign(o, weights):
    o.vertex_groups.clear()
    groups = {}
    for i, wd in enumerate(weights):
        s = sum(wd.values())
        for bn, w in wd.items():
            if w / s < 1e-3:
                continue
            g = groups.get(bn) or o.vertex_groups.new(name=bn)
            groups[bn] = g
            g.add([i], w / s, 'REPLACE')


def add_armature_mod(o, arm):
    for m in list(o.modifiers):
        if m.type == 'ARMATURE':
            o.modifiers.remove(m)
    m = o.modifiers.new('Armature', 'ARMATURE')
    m.object = arm
    o.modifiers.move(len(o.modifiers) - 1, 0)        # Fluid などより前


# ================================================================ 形の解析
def mesh_graph(o):
    nb = [[] for _ in o.data.vertices]
    for e in o.data.edges:
        a, b = e.vertices
        nb[a].append(b)
        nb[b].append(a)
    return nb


def dijkstra(vs, nb, src, limit=1e9):
    d = {i: 0.0 for i in src}
    pq = [(0.0, i) for i in src]
    heapq.heapify(pq)
    while pq:
        dd, i = heapq.heappop(pq)
        if dd > d.get(i, 1e9) or dd > limit:
            continue
        for j in nb[i]:
            nd = dd + (vs[i] - vs[j]).length
            if nd < d.get(j, 1e9) and nd <= limit:
                d[j] = nd
                heapq.heappush(pq, (nd, j))
    return d


def mouth_spikes(o):
    """口の突起: ふち 10 本 + 内側 10 本。先端から表面距離が等しい輪の中心をたどって中心線を作る"""
    vs = world_verts(o)
    nb = mesh_graph(o)
    cx = sum(v.x for v in vs) / len(vs)
    cy = sum(v.y for v in vs) / len(vs)

    def ring(i, k):
        s = {i}
        for _ in range(k):
            s |= {j for x in s for j in nb[x]}
        return s
    tips = [i for i in range(len(vs)) if all(vs[i].z >= vs[j].z for j in ring(i, 4))]
    tips.sort(key=lambda i: -vs[i].z)
    rim = [i for i in tips if vs[i].z > 18.1][:10]
    inner = [i for i in tips if 17.85 < vs[i].z <= 18.1 and math.hypot(vs[i].x - cx, vs[i].y - cy) < 0.4][:10]
    out = []
    # 突起の長さ (先端から付け根までの表面距離)
    for kind, lst, nbones, L0 in (('rim', rim, 3, None), ('inner', inner, 2, 0.13)):
        for ti in lst:
            # ふちの突起は高さがそれぞれ違うので、付け根の高さ (約 17.86) までの長さにする
            L = L0 if L0 else min(max((vs[ti].z - 17.86) * 1.1, 0.2), 0.45)
            d = dijkstra(vs, nb, [ti], limit=L * 1.3)
            line = [(0.0, vs[ti].copy())]
            step = 0.01
            dd = step
            while dd <= L + 1e-6:
                band = [vs[i] for i, x in d.items() if abs(x - dd) < step * 0.6]
                if len(band) >= 4:
                    line.append((dd, sum(band, V()) / len(band)))
                dd += step

            def at(x):
                for (d0, c0), (d1, c1) in zip(line, line[1:]):
                    if d0 <= x <= d1:
                        return c0.lerp(c1, (x - d0) / max(d1 - d0, 1e-9))
                return line[-1][1]
            pts = [at(L * (1 - k / nbones)) for k in range(nbones + 1)]   # 付け根 → 先端
            ang = math.degrees(math.atan2(vs[ti].y - cy, vs[ti].x - cx)) % 360
            out.append({'kind': kind, 'tip': ti, 'len': L, 'pts': pts, 'ang': ang, 'dist': d})
    return out


def petal_profile(o, head_axis):
    """花びら: のど (半径 R0) から外へ、半径ごとの平均の高さ"""
    vs = world_verts(o)
    c = V(head_axis)
    rmax = max(math.hypot(v.x - c.x, v.y - c.y) for v in vs)
    return vs, rmax


# ================================================================ リグ
def build(out_path):
    flower_meshes = ['petal_geo', 'mouth_geo', 'stomach_geo'] + STEMS
    for n in [RIG]:
        if n in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[n])
    data = bpy.data.armatures.new(RIG)
    arm = bpy.data.objects.new(RIG, data)
    arm.show_in_front = True
    bpy.data.collections[COLL].objects.link(arm)
    bpy.context.view_layer.update()

    spikes = mouth_spikes(obj('mouth_geo'))
    pvs, rmax = petal_profile(obj('petal_geo'), HEAD[0])
    head_c = V(HEAD[0])
    R0 = 0.9                                     # のど (口のまわり) の半径。これより内側は flower_head

    # 花びらの各方向の断面 (半径 → 平均の位置)
    def petal_line(theta):
        dirv = V((math.cos(theta), math.sin(theta), 0))
        in_dir = [v for v in pvs
                  if V((v.x - head_c.x, v.y - head_c.y, 0)).normalized().dot(dirv) > math.cos(math.radians(10))]
        r_end = max(math.hypot(v.x - head_c.x, v.y - head_c.y) for v in in_dir) * 0.95
        pts = []
        for k in range(4):
            r = R0 + (r_end - R0) * k / 3
            sel = [v for v in pvs
                   if abs(math.hypot(v.x - head_c.x, v.y - head_c.y) - r) < 0.25 and
                   (V((v.x - head_c.x, v.y - head_c.y, 0)).normalized().dot(dirv) > math.cos(math.radians(14)))]
            if sel:
                z = sum(v.z for v in sel) / len(sel)
            else:
                z = pts[-1].z if pts else HEAD[1][2]
            pts.append(V((head_c.x + dirv.x * r, head_c.y + dirv.y * r, z)))
        return pts

    base.set_active(arm)
    base.mode('EDIT')
    eb = data.edit_bones
    colls = {}

    def bone(name, h, t, parent=None, deform=True, roll=(0, -1, 0), connect=False, coll='Flower',
             seg=1):
        b = eb.new(name)
        b.head, b.tail = V(h), V(t)
        b.align_roll(V(roll))
        if parent:
            b.parent = eb[parent]
            b.use_connect = connect
        b.use_deform = deform
        if seg > 1:
            b.bbone_segments = seg
            b.bbone_handle_type_start = b.bbone_handle_type_end = 'AUTO'
        colls.setdefault(coll, []).append(name)
        return b

    bone('root', (0, 0, 0), (0, -2.5, 0), deform=True, roll=(0, 0, 1), coll='Root')
    stalk = []
    prev = 'root'
    for i in range(len(STALK) - 1):
        n = f'stalk.{i + 1:02d}'
        bone(n, STALK[i], STALK[i + 1], parent=prev, connect=i > 0, seg=8)
        stalk.append(n)
        prev = n
    bone('flower_head', HEAD[0], HEAD[1], parent=prev, connect=True, seg=4)

    # 胃袋
    st = obj('stomach_geo')
    bb = [st.matrix_world @ V(c) for c in st.bound_box]
    sc = (V((min(p.x for p in bb), min(p.y for p in bb), min(p.z for p in bb))) +
          V((max(p.x for p in bb), max(p.y for p in bb), max(p.z for p in bb)))) / 2
    bone('stomach', sc, sc + V((0, -2.6, 0)), parent=stalk[STOMACH_SEG], deform=False,
         roll=(0, 0, 1), coll='Stomach')
    for n, d in LOBES.items():
        roll = (0, 0, 1) if abs(d[2]) < 0.5 else (0, -1, 0)
        bone(n, sc, sc + V(d) * 1.4, parent='stomach', roll=roll, coll='Stomach')

    # 口の突起
    names_spike = []
    for k, sp in enumerate(sorted(spikes, key=lambda s: (s['kind'], s['ang']))):
        tag = f"{'mouth_rim' if sp['kind'] == 'rim' else 'mouth_inner'}.{k % 10 + 1:02d}"
        pts = sp['pts']
        prev = 'flower_head'
        chain = []
        for j in range(len(pts) - 1):
            n = f'{tag}.{j + 1}'
            out_dir = V((pts[j].x - head_c.x, pts[j].y - head_c.y, 0)).normalized()
            bone(n, pts[j], pts[j + 1], parent=prev, connect=j > 0, roll=out_dir, coll='Mouth', seg=4)
            chain.append(n)
            prev = n
        sp['bones'] = chain
        names_spike.append(chain)

    # 花びら
    petals = []
    for k in range(N_PETAL):
        th = 2 * math.pi * k / N_PETAL
        pts = petal_line(th)
        prev = 'flower_head'
        chain = []
        for j in range(3):
            n = f'petal.{k + 1:02d}.{j + 1}'
            bone(n, pts[j], pts[j + 1], parent=prev, connect=j > 0, roll=(0, 0, 1), coll='Petals', seg=4)
            chain.append(n)
            prev = n
        petals.append((th, chain, pts))
    base.mode('POSE')
    for cname, names in colls.items():
        bc = data.collections.get(cname) or data.collections.new(cname)
        for n in names:
            bc.assign(data.bones[n])
    for p in arm.pose.bones:
        p.rotation_mode = 'XYZ'
    base.mode('OBJECT')

    # ============================================================ ウェイト
    joints = [p[2] for p in STALK]
    chain_all = ['root'] + stalk + ['flower_head']
    blend = 0.45

    def chain_w(z):
        if z < 0.15:
            return {'root': 1.0}
        for j in range(1, len(joints)):
            zj = joints[j]
            lo, hi = chain_all[j], chain_all[j + 1]
            if z < zj - blend:
                return {lo: 1.0} if j > 0 else {'root': 1.0}
            if z <= zj + blend:
                t = smoothstep(zj - blend, zj + blend, z)
                return {lo: 1 - t, hi: t}
        return {'flower_head': 1.0}

    # 根元: z < 0.6 は root に寄せる (地面に固定)
    def ground_w(z, wd):
        k = smoothstep(0.1, 0.8, z)
        out = {b: w * k for b, w in wd.items()}
        out['root'] = out.get('root', 0) + (1 - k)
        return out

    st_world = world_verts(st)
    bvh = BVHTree.FromPolygons(st_world, [p.vertices[:] for p in st.data.polygons])
    dirs = {n: V(d) for n, d in LOBES.items()}

    def lobe_w(p):
        d = p - sc
        if d.length < 1e-6:
            return {n: 1 / 6 for n in dirs}
        d.normalize()
        w = {n: max(0.0, d.dot(a)) ** 2 for n, a in dirs.items()}
        s = sum(w.values()) or 1
        return {n: x / s for n, x in w.items() if x > 1e-4}

    assign(st, [lobe_w(p) for p in st_world])
    for n in STEMS:
        o = obj(n)
        pts = world_verts(o)
        # 胃袋についていく割合 k: 表面に近いほど 1。枝に沿ってなめらかに広げる (途中で切れないように)
        ks = []
        for p in pts:
            hit = bvh.find_nearest(p)
            dist = (hit[0] - p).length if hit[0] is not None else 1e9
            inside = hit[0] is not None and hit[1].dot(p - hit[0]) < 0
            ks.append(1.0 if inside else 1.0 - smoothstep(0.05, 0.5, dist))
        nbr = mesh_graph(o)
        for _ in range(60):
            ks = [(ks[i] + sum(ks[j] for j in nbr[i]) / len(nbr[i])) / 2 if nbr[i] else ks[i]
                  for i in range(len(ks))]
        ws = []
        for p, k in zip(pts, ks):
            base_w = ground_w(p.z, chain_w(p.z))
            k = min(1.0, k * 1.3)
            if k > 1e-3:
                wd = {b: x * (1 - k) for b, x in base_w.items()}
                for b, x in lobe_w(p).items():
                    wd[b] = wd.get(b, 0) + x * k
            else:
                wd = base_w
            ws.append(wd)
        assign(o, ws)

    # 口: 突起は先端からの表面距離で関節に分け、付け根で flower_head へなじませる
    mo = obj('mouth_geo')
    mws = [{'flower_head': 1.0} for _ in mo.data.vertices]
    for sp in spikes:
        L, bones = sp['len'], sp['bones']
        nbn = len(bones)
        for i, x in sp['dist'].items():
            if x > L * 1.15:
                continue
            u = 1.0 - x / L                       # 0 = 付け根, 1 = 先端
            f = min(max(u * nbn - 0.5, 0.0), nbn - 1.0)
            j0 = int(f)
            t = smoothstep(0.0, 1.0, f - j0)
            w = {bones[j0]: 1 - t}
            if j0 + 1 < nbn:
                w[bones[j0 + 1]] = t
            k = smoothstep(-0.15, 0.2, u)          # 付け根のまわりは flower_head となじませる
            cur = mws[i]
            mws[i] = {b: x2 * (1 - k) for b, x2 in cur.items()}
            for b, x2 in w.items():
                mws[i][b] = mws[i].get(b, 0) + x2 * k
    assign(mo, mws)

    # 花びら: 方向で隣り合う 2 本に分け、半径で関節に分ける。のどより内側は flower_head
    po = obj('petal_geo')
    step = 2 * math.pi / N_PETAL
    pw = []
    for p in world_verts(po):
        dx, dy = p.x - head_c.x, p.y - head_c.y
        r = math.hypot(dx, dy)
        th = math.atan2(dy, dx) % (2 * math.pi)
        a = th / step
        k0 = int(a) % N_PETAL
        t = smoothstep(0.0, 1.0, a - int(a))
        wd = {}
        for kk, wa in ((k0, 1 - t), ((k0 + 1) % N_PETAL, t)):
            _, chain, pts = petals[kk]
            rs = [math.hypot(q.x - head_c.x, q.y - head_c.y) for q in pts]
            f = (r - rs[0]) / (rs[-1] - rs[0]) * 3 - 0.5
            f = min(max(f, 0.0), 2.0)
            j0 = int(f)
            u = smoothstep(0.0, 1.0, f - j0)
            wd[chain[j0]] = wd.get(chain[j0], 0) + wa * (1 - u)
            if j0 + 1 < 3:
                wd[chain[j0 + 1]] = wd.get(chain[j0 + 1], 0) + wa * u
        kin = smoothstep(R0 * 0.7, R0 * 1.25, r)
        wd = {b: x * kin for b, x in wd.items()}
        if kin < 1:
            hw = chain_w(p.z)
            for b, x in hw.items():
                wd[b] = wd.get(b, 0) + x * (1 - kin)
        pw.append(wd)
    assign(po, pw)

    for n in flower_meshes:
        add_armature_mod(obj(n), arm)

    # 妖精は flower_head の子に (ワールドの位置はそのまま)
    fairy = bpy.data.objects.get('fairy_rig')
    if fairy is not None:
        mw = fairy.matrix_world.copy()
        fairy.parent = arm
        fairy.parent_type = 'BONE'
        fairy.parent_bone = 'flower_head'
        bpy.context.view_layer.update()
        pbh = arm.pose.bones['flower_head']
        fairy.matrix_parent_inverse = (arm.matrix_world @ pbh.matrix @
                                       Matrix.Translation((0, pbh.length, 0))).inverted()
        fairy.matrix_world = mw

    # コントローラーの形 (fairy と同じ形を使う)
    W = v24.make_widgets()
    pb = arm.pose.bones

    def shape(n, wgt, scale):
        p = pb[n]
        p.custom_shape = W[wgt]
        p.use_custom_shape_bone_size = False
        p.custom_shape_scale_xyz = (scale, scale, scale)
        p.color.palette = 'THEME09'
        data.bones[n].color.palette = 'THEME09'

    shape('root', 'ring', 4.0)
    for n in stalk:
        shape(n, 'circle', 0.45 if n != stalk[STOMACH_SEG] else 2.6)
    shape('flower_head', 'circle', 1.0)
    shape('stomach', 'sphere', 0.35)
    for n in LOBES:
        pb[n].custom_shape = W['sphere_end']
        pb[n].custom_shape_scale_xyz = (0.5, 0.5, 0.5)
        pb[n].color.palette = 'THEME03'
        data.bones[n].color.palette = 'THEME03'
    for chain in names_spike:
        for n in chain:
            shape(n, 'circle', 0.045 if 'rim' in n else 0.03)
    for _, chain, _ in petals:
        for n in chain:
            shape(n, 'circle', 0.35)
    data.show_bone_custom_shapes = True
    data.display_type = 'OCTAHEDRAL'
    lc = bpy.context.view_layer.layer_collection.children.get(v24.WGT_COLL)
    if lc is not None:
        lc.exclude = True

    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[flower] spikes', len(spikes), 'petals', len(petals), 'bones', len(data.bones), 'saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        build(argv[1])
    else:
        build(argv[0])

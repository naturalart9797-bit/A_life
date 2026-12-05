"""
flower_v027 (ユーザーが花びら・口の骨を調整した版) → flower_v028 の更新

  1. 胃袋: 部分の骨 stomach_lobe.* をなくし、stomach 1 本 (スケールと回転) で動かす
     (胃袋と、胃袋に貼り付いた枝・つるのウェイトを stomach にまとめる)
  2. 口: 3 段目 (いちばん下) の内向きのトゲ 10 本に骨 mouth_low.01〜10 を追加 (1・2 段目と同じく 1 本ずつ)
     骨の構成が変わったので、口のウェイトを今の骨 (ふち・内側・下) に合わせて付け直す
  3. 花びら: 骨を 5 方向に減らしたので、花びらのウェイトを今の骨に合わせて付け直す

使い方: blender -b flower_v027.blend --python update_flower_v028.py -- flower_v028.blend
"""
import bpy
import os
import sys
import math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402
import rig_flower as rf                             # noqa: E402

V = rf.V
smoothstep = rf.smoothstep


def merge_groups(o, names, into):
    if not any(n in o.vertex_groups for n in names):
        return
    g_into = o.vertex_groups.get(into) or o.vertex_groups.new(name=into)
    idx = {o.vertex_groups[n].index for n in names if n in o.vertex_groups}
    for v in o.data.vertices:
        w = sum(g.weight for g in v.groups if g.group in idx)
        if w > 0:
            cur = next((g.weight for g in v.groups if g.group == g_into.index), 0.0)
            g_into.add([v.index], cur + w, 'REPLACE')
    for n in names:
        if n in o.vertex_groups:
            o.vertex_groups.remove(o.vertex_groups[n])


def stomach_single(arm):
    lobes = [b.name for b in arm.data.bones if b.name.startswith('stomach_lobe')]
    for n in ['stomach_geo'] + rf.STEMS:
        merge_groups(rf.obj(n), lobes, 'stomach')
    base.set_active(arm)
    base.mode('EDIT')
    for n in lobes:
        arm.data.edit_bones.remove(arm.data.edit_bones[n])
    arm.data.edit_bones['stomach'].use_deform = True
    base.mode('OBJECT')
    if 'Stomach' in arm.data.collections:
        pass
    return lobes


def low_spikes(mo):
    vs = rf.world_verts(mo)
    nb = rf.mesh_graph(mo)
    cx = sum(v.x for v in vs) / len(vs)
    cy = sum(v.y for v in vs) / len(vs)
    R = lambda i: math.hypot(vs[i].x - cx, vs[i].y - cy)

    def ring(i, k):
        s = {i}
        for _ in range(k):
            s |= {j for x in s for j in nb[x]}
        return s
    tips = [i for i in range(len(vs))
            if 17.6 < vs[i].z < 17.82 and R(i) < 0.25 and all(R(i) <= R(j) for j in ring(i, 4))]
    out = []
    L = 0.09
    for ti in tips:
        d = rf.dijkstra(vs, nb, [ti], limit=L * 1.3)
        band = [vs[i] for i, x in d.items() if abs(x - L) < 0.008]
        basep = sum(band, V()) / len(band) if band else vs[ti]
        ang = math.degrees(math.atan2(vs[ti].y - cy, vs[ti].x - cx)) % 360
        out.append((ang, basep, vs[ti].copy()))
    out.sort()
    return out, (cx, cy)


def main(out_path):
    arm = bpy.data.objects['flower_rig']
    print('[v028] removed stomach lobes:', stomach_single(arm))

    # ---- 口の 3 段目
    mo = rf.obj('mouth_geo')
    lows, (cx, cy) = low_spikes(mo)
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    inv = arm.matrix_world.inverted()
    names_low = []
    for k, (ang, bp, tp) in enumerate(lows):
        n = f'mouth_low.{k + 1:02d}.1'
        b = eb.get(n) or eb.new(n)
        b.head, b.tail = inv @ bp, inv @ tp
        b.align_roll(inv.to_3x3() @ V((0, 0, 1)))
        b.parent = eb['flower_head']
        b.use_deform = True
        b.bbone_segments = 4
        b.bbone_handle_type_start = b.bbone_handle_type_end = 'AUTO'
        names_low.append(n)
    base.mode('POSE')
    for n in names_low:
        arm.data.collections['Mouth'].assign(arm.data.bones[n])
        p = arm.pose.bones[n]
        p.rotation_mode = 'XYZ'
        p.color.palette = 'THEME09'
        arm.data.bones[n].color.palette = 'THEME09'
        ref = arm.pose.bones.get('mouth_inner.01.1')
        if ref and ref.custom_shape:
            p.custom_shape = ref.custom_shape
            p.use_custom_shape_bone_size = False
            p.custom_shape_scale_xyz = (0.02, 0.02, 0.02)
    base.mode('OBJECT')
    print('[v028] added low mouth spikes:', len(names_low))

    # ---- 口のウェイト: 今の突起の骨ごとに、先端からの表面距離で
    vs = rf.world_verts(mo)
    nb = rf.mesh_graph(mo)
    M = arm.matrix_world
    spike_bones = [b for b in arm.data.bones if b.name.startswith('mouth_')]
    mws = [{'flower_head': 1.0} for _ in vs]
    for b in spike_bones:
        tail, head = M @ b.tail_local, M @ b.head_local
        ti = min(range(len(vs)), key=lambda i: (vs[i] - tail).length)
        L = (tail - head).length * 1.05
        d = rf.dijkstra(vs, nb, [ti], limit=L * 1.2)
        for i, x in d.items():
            u = 1.0 - x / L                         # 0 = 付け根, 1 = 先端
            k = smoothstep(-0.15, 0.2, u)
            if k <= 0:
                continue
            cur = mws[i]
            mws[i] = {bn: w * (1 - k) for bn, w in cur.items()}
            mws[i][b.name] = mws[i].get(b.name, 0) + k
    rf.assign(mo, mws)

    # ---- 花びらのウェイト: 今の骨 (5 方向) に合わせて
    po = rf.obj('petal_geo')
    head_c = V(rf.HEAD[0])
    chains = {}
    for b in arm.data.bones:
        if b.name.startswith('petal.'):
            _, k, j = b.name.split('.')
            chains.setdefault(k, []).append((int(j), b))
    petals = []
    for k, lst in chains.items():
        lst.sort()
        bones = [b.name for _, b in lst]
        pts = [M @ lst[0][1].head_local] + [M @ b.tail_local for _, b in lst]
        tip = pts[-1]
        th = math.atan2(tip.y - head_c.y, tip.x - head_c.x) % (2 * math.pi)
        rs = [math.hypot(q.x - head_c.x, q.y - head_c.y) for q in pts]
        petals.append((th, bones, rs))
    petals.sort()
    np_ = len(petals)
    pw = []
    for p in rf.world_verts(po):
        dx, dy = p.x - head_c.x, p.y - head_c.y
        r = math.hypot(dx, dy)
        th = math.atan2(dy, dx) % (2 * math.pi)
        # 両隣の骨の方向のあいだで分ける
        for a in range(np_):
            t0 = petals[a][0]
            t1 = petals[(a + 1) % np_][0] + (2 * math.pi if a == np_ - 1 else 0)
            tt = th if th >= t0 else th + 2 * math.pi
            if t0 <= tt <= t1:
                t = smoothstep(0.0, 1.0, (tt - t0) / (t1 - t0))
                pair = ((a, 1 - t), ((a + 1) % np_, t))
                break
        wd = {}
        for kk, wa in pair:
            _, bones, rs = petals[kk]
            nbn = len(bones)
            f = (r - rs[0]) / (rs[-1] - rs[0]) * nbn - 0.5
            f = min(max(f, 0.0), nbn - 1.0)
            j0 = int(f)
            u = smoothstep(0.0, 1.0, f - j0)
            wd[bones[j0]] = wd.get(bones[j0], 0) + wa * (1 - u)
            if j0 + 1 < nbn:
                wd[bones[j0 + 1]] = wd.get(bones[j0 + 1], 0) + wa * u
        r0 = sum(petals[kk][2][0] for kk in range(np_)) / np_
        kin = smoothstep(r0 * 0.7, r0 * 1.25, r)
        wd = {bn: x * kin for bn, x in wd.items()}
        if kin < 1:
            t = smoothstep(16.15, 17.05, p.z)
            wd['flower_head'] = wd.get('flower_head', 0) + (1 - kin) * t
            if t < 1:
                wd['stalk.08'] = wd.get('stalk.08', 0) + (1 - kin) * (1 - t)
        pw.append(wd)
    rf.assign(po, pw)
    print('[v028] petal directions:', [round(math.degrees(t)) for t, _, _ in petals])

    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v028] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])

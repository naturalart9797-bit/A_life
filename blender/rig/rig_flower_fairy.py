"""
flower_v008.blend 用 妖精リグ + 胃袋の膨張・収縮 セットアップ

使い方:
  Blender で flower_v008.blend を開き、Scripting タブでこのファイルを開いて「実行」
  (またはコマンドライン: blender -b flower_v008.blend --python rig_flower_fairy.py -- out.blend)

方針: リグ以外は変えない
  - 花・茎・花びら・口・カメラ・シーン設定・既存の Armature には触らない
  - 変更するのは fairy_geo (ウェイト + Armature モディファイア) と目 (head にペアレント) だけ
  - 胃袋はボーンを入れず、シェイプキー「膨張」「収縮」で動かす
    (胃袋に絡む蔓も同じスライダーに追従。値 0 なら元と完全に同じ形)

fairy_rig:
  root (腰。全体を腰基準で動かす) / tail_start (口の底の穴 = 尾の始まり)
   ├ tail_ctrl.01〜18 : 蛇部分のコントローラー (穴から境目まで等間隔) (NURBS + Spline IK, 骨 40 本, 移動のみ)
   └ torso → hips → spine → spine.001 → chest → neck → head  (尾とは独立)
                                         chest → shoulder → 腕 (IK/FK 切替) → 指
"""

import bpy
import sys
import math
import bmesh
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

V = Vector

Y = 0.03            # 体の中心 (y)
HOLE_Z = 16.98      # 口 (mouth_geo) の底の穴
HIP_Z = 20.2        # 尾と上半身の境目 (お腹のふくらみの一番太いところ)
N_TAIL = 40         # 蛇部分の骨の数
N_TAIL_CTRL = 18    # 途中のコントローラーの数 (根元と torso を除く)
BBONE_SEGMENTS = 8  # 尾の骨 1 本あたりの曲線の分割数 (なめらかさ)
END_TAN = 0.05      # 両端をまっすぐにする長さ (穴から / 上半身へ)
RIG_COLL = 'fairy_grp'
WGT_COLL = 'fairy_rig_widgets'

# 左手の指 (付け根 xy, 指先 xyz)。右手は x を反転
FINGERS = {
    'thumb':  ((0.497, -0.040), (0.509, -0.073, 20.280)),
    'index':  ((0.534, -0.046), (0.5747, -0.0628, 20.2748)),
    'middle': ((0.536, -0.031), (0.5801, -0.0398, 20.2687)),
    'ring':   ((0.535, -0.017), (0.5789, -0.0231, 20.2706)),
    'pinky':  ((0.532, 0.000), (0.5693, 0.0012, 20.2816)),
}

# ユーザーが調整した骨の位置 (flower_v009_rig.blend の左側 + 体幹、ワールド座標)
# head / tail / z (ロール方向の Z 軸)。右側は左をミラーして作る。体幹のロールはまっすぐに直す
BONE_LAYOUT = {
    'hips': {'head': (0.0, 0.03, 20.2), 'tail': (0.0, 0.02498, 20.3), 'z': (-0.0, -0.99874, -0.0501)},
    'spine': {'head': (0.0, 0.02498, 20.3), 'tail': (0.0, 0.02581, 20.40768), 'z': (0.0, -0.99997, 0.00771)},
    'spine.001': {'head': (0.0, 0.02581, 20.40768), 'tail': (0.0, 0.03269, 20.51138), 'z': (0.0, -0.99781, 0.06618)},
    'chest': {'head': (0.0, 0.03269, 20.51138), 'tail': (0.0, 0.02891, 20.61811), 'z': (0.0, -0.99937, -0.03543)},
    'neck': {'head': (0.0, 0.02891, 20.61811), 'tail': (0.0, -0.0128, 20.7042), 'z': (0.0, -0.89996, -0.43597)},
    'head': {'head': (0.0, -0.0128, 20.7042), 'tail': (0.0, -0.01549, 20.90782), 'z': (0.0, -0.99991, -0.01324)},
    'arm_pole.L': {'head': (0.33273, 0.21552, 20.42614), 'tail': (0.33273, 0.26552, 20.42614), 'z': (-0.0, 0.0, 1.0)},
    'shoulder.L': {'head': (0.02, 0.04, 20.55548), 'tail': (0.1376, 0.06, 20.55239), 'z': (0.02531, 0.0054, 0.99966)},
    'upper_arm.L': {'head': (0.1376, 0.06, 20.55239), 'tail': (0.3386, 0.06648, 20.43222), 'z': (0.51272, 0.01545, 0.85842)},
    'forearm.L': {'head': (0.3386, 0.06648, 20.43222), 'tail': (0.48565, -0.00499, 20.35351), 'z': (0.44023, -0.07915, 0.89439)},
    'hand.L': {'head': (0.48565, -0.00499, 20.35351), 'tail': (0.52053, -0.01748, 20.32953), 'z': (0.47278, -0.28271, 0.8346)},
    'thumb.01.L': {'head': (0.48332, -0.02084, 20.34566), 'tail': (0.49491, -0.05238, 20.32251), 'z': (-0.93042, -0.36514, 0.03164)},
    'thumb.02.L': {'head': (0.49491, -0.05238, 20.32251), 'tail': (0.50138, -0.06606, 20.30077), 'z': (-0.92598, -0.37555, -0.03891)},
    'thumb.03.L': {'head': (0.50138, -0.06606, 20.30077), 'tail': (0.50748, -0.07588, 20.28289), 'z': (-0.90781, -0.41083, -0.08425)},
    'index.01.L': {'head': (0.53198, -0.04116, 20.31973), 'tail': (0.5542, -0.05155, 20.30189), 'z': (0.52057, -0.27432, 0.80856)},
    'index.02.L': {'head': (0.5542, -0.05155, 20.30189), 'tail': (0.565, -0.05631, 20.28901), 'z': (0.66638, -0.31634, 0.67517)},
    'index.03.L': {'head': (0.565, -0.05631, 20.28901), 'tail': (0.57484, -0.06061, 20.27322), 'z': (0.73777, -0.37437, 0.56173)},
    'middle.01.L': {'head': (0.53689, -0.02524, 20.31779), 'tail': (0.55863, -0.0316, 20.29929), 'z': (0.63026, -0.089, 0.77126)},
    'middle.02.L': {'head': (0.55863, -0.0316, 20.29929), 'tail': (0.57014, -0.0356, 20.28327), 'z': (0.78634, -0.14337, 0.60093)},
    'middle.03.L': {'head': (0.57014, -0.0356, 20.28327), 'tail': (0.57945, -0.03979, 20.26497), 'z': (0.86265, -0.16738, 0.47731)},
    'ring.01.L': {'head': (0.53896, -0.00978, 20.31754), 'tail': (0.55959, -0.01506, 20.29964), 'z': (0.65025, -0.03254, 0.75902)},
    'ring.02.L': {'head': (0.55959, -0.01506, 20.29964), 'tail': (0.57059, -0.01886, 20.28396), 'z': (0.81222, -0.04851, 0.58133)},
    'ring.03.L': {'head': (0.57059, -0.01886, 20.28396), 'tail': (0.57803, -0.02164, 20.26907), 'z': (0.88819, -0.06114, 0.4554)},
    'pinky.01.L': {'head': (0.53885, 0.00314, 20.31616), 'tail': (0.55405, 0.00158, 20.30227), 'z': (0.67655, 0.11164, 0.72788)},
    'pinky.02.L': {'head': (0.55405, 0.00158, 20.30227), 'tail': (0.56159, 0.00059, 20.29218), 'z': (0.80208, 0.03263, 0.59632)},
    'pinky.03.L': {'head': (0.56159, 0.00059, 20.29218), 'tail': (0.56925, -0.00044, 20.27915), 'z': (0.86052, 0.10971, 0.49746)},
}

COL_CENTER, COL_L, COL_R, COL_IK, COL_TAIL = 'THEME09', 'THEME04', 'THEME01', 'THEME02', 'THEME03'


# ---------------------------------------------------------------- utils
def obj(name):
    return bpy.data.objects[name]


def set_active(o):
    for s in bpy.context.view_layer.objects:
        s.select_set(False)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)


def mode(m):
    bpy.ops.object.mode_set(mode=m)


def get_coll(name, parent=None, exclude=False):
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(coll)
    if exclude:
        def find(lc):
            if lc.collection == coll:
                return lc
            for c in lc.children:
                r = find(c)
                if r:
                    return r
        lc = find(bpy.context.view_layer.layer_collection)
        if lc:
            lc.exclude = True
    return coll


def smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- widgets
USE_WIDGETS = False   # 骨に形・色を付けない (Blender の標準の骨の表示)


def _wire(name, verts, edges):
    if not USE_WIDGETS:
        return None
    wname = 'WGT-' + name
    if wname in bpy.data.objects:
        return bpy.data.objects[wname]
    me = bpy.data.meshes.new(wname)
    me.from_pydata(verts, edges, [])
    o = bpy.data.objects.new(wname, me)
    o.hide_render = True
    get_coll(WGT_COLL).objects.link(o)
    return o


def wgt_circle(name, r, seg=32):
    """ボーンの軸 (Y) に垂直な円"""
    vs = [(r * math.cos(2 * math.pi * i / seg), 0, r * math.sin(2 * math.pi * i / seg))
          for i in range(seg)]
    return _wire(name, vs, [(i, (i + 1) % seg) for i in range(seg)])


def wgt_square(name, r):
    """ボーンの軸 (Y) に垂直な四角 (root 用)"""
    vs = [(-r, 0, -r), (r, 0, -r), (r, 0, r), (-r, 0, r)]
    return _wire(name, vs, [(0, 1), (1, 2), (2, 3), (3, 0)])


def wgt_box(name, sx, sy, sz, y0=0.0):
    vs = [(x * sx, y0 + y * sy, z * sz) for x in (-1, 1) for y in (0, 1) for z in (-1, 1)]
    es = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7),
          (0, 4), (1, 5), (2, 6), (3, 7)]
    return _wire(name, vs, es)


def wgt_sphere(name, r, seg=16):
    vs, es = [], []
    for axis in range(3):
        base = len(vs)
        for i in range(seg):
            a = 2 * math.pi * i / seg
            p = [0, 0, 0]
            p[(axis + 1) % 3] = r * math.cos(a)
            p[(axis + 2) % 3] = r * math.sin(a)
            vs.append(tuple(p))
            es.append((base + i, base + (i + 1) % seg))
    return _wire(name, vs, es)


# ---------------------------------------------------------------- bones
class Rig:
    def __init__(self, name, location):
        data = bpy.data.armatures.new(name)
        data.display_type = 'OCTAHEDRAL'
        self.o = bpy.data.objects.new(name, data)
        self.o.location = V(location)
        self.o.show_in_front = True
        get_coll(RIG_COLL).objects.link(self.o)
        bpy.context.view_layer.update()
        self.inv = self.o.matrix_world.inverted()
        self.colls = {}

    def bone(self, name, head, tail, parent=None, deform=False, roll=(0, -1, 0),
             connect=False, coll=None):
        eb = self.o.data.edit_bones.new(name)
        eb.head = self.inv @ V(head)
        eb.tail = self.inv @ V(tail)
        if roll is not None:
            eb.align_roll(self.inv.to_3x3() @ V(roll))
        if parent:
            eb.parent = self.o.data.edit_bones[parent]
            eb.use_connect = connect
        eb.use_deform = deform
        if coll:
            self.colls.setdefault(coll, []).append(name)
        return eb

    def finish_collections(self, hidden=()):
        for cname, names in self.colls.items():
            bc = self.o.data.collections.new(cname)
            for n in names:
                bc.assign(self.o.data.bones[n])
            bc.is_visible = cname not in hidden

    def shape(self, name, wgt, color, rot=None):
        if wgt is None:
            return
        pb = self.o.pose.bones[name]
        pb.custom_shape = wgt
        pb.use_custom_shape_bone_size = False
        if rot:
            pb.custom_shape_rotation_euler = rot
        pb.color.palette = color
        self.o.data.bones[name].color.palette = color


# ================================================================ FAIRY
def mesh_center_near(verts, x, y, r=0.005, z_hint=None):
    s = [p for p in verts if (p.x - x) ** 2 + (p.y - y) ** 2 < r * r and
         (z_hint is None or abs(p.z - z_hint) < 0.04)]
    return sum(p.z for p in s) / len(s) if s else None


def finger_chains(fairy):
    """左手の各指の関節位置をメッシュから求める。
    指先からの表面距離が等しい頂点の「輪」の中心をたどって指の中心線を作り、
    輪が急に太くなる所 (水かき) を付け根とする。"""
    import heapq
    me = fairy.data
    vs = [fairy.matrix_world @ v.co for v in me.vertices]
    hand = [i for i, p in enumerate(vs) if p.x > 0.44 and p.z > 20.1]
    hs = set(hand)
    adj = {i: [] for i in hand}
    for e in me.edges:
        a, b = e.vertices
        if a in hs and b in hs:
            adj[a].append(b)
            adj[b].append(a)

    def dijkstra(src):
        d = {i: 1e9 for i in hand}
        pq = [(0.0, i) for i in src]
        for i in src:
            d[i] = 0.0
        heapq.heapify(pq)
        while pq:
            dd, i = heapq.heappop(pq)
            if dd > d[i]:
                continue
            for j in adj[i]:
                nd = dd + (vs[i] - vs[j]).length
                if nd < d[j]:
                    d[j] = nd
                    heapq.heappush(pq, (nd, j))
        return d

    dw = dijkstra([i for i in hand if vs[i].x < 0.455])
    tips = []
    for i in hand:
        if dw[i] > 1e8:
            continue
        ring = {i}
        for _ in range(3):
            ring |= {k for j in ring for k in adj[j]}
        if all(dw[i] >= dw[j] for j in ring):
            tips.append(i)
    tips = sorted(tips, key=lambda i: -dw[i])[:5]
    tips = sorted(tips, key=lambda i: vs[i].y)          # 親指 (前 = -Y) から小指へ
    wrist = V((0.462, 0.0, 20.355))
    out = {}
    for name, ti in zip(('thumb', 'index', 'middle', 'ring', 'pinky'), tips):
        dt = dijkstra([ti])
        line = [(0.0, vs[ti].copy())]
        rs = []
        d = 0.004
        while d < 0.12:
            band = [vs[i] for i in hand if abs(dt[i] - d) < 0.0015]
            if len(band) >= 4:
                c = sum(band, V()) / len(band)
                r = max((p - c).length for p in band)
                if len(rs) >= 5 and r > 1.6 * sorted(rs)[len(rs) // 2]:
                    break
                rs.append(r)
                line.append((d, c))
            d += 0.002
        L = line[-1][0]

        def at(dd):
            for (d0, c0), (d1, c1) in zip(line, line[1:]):
                if d0 <= dd <= d1:
                    return c0.lerp(c1, (dd - d0) / (d1 - d0))
            return line[-1][1]
        # 水かき付近は隣の指と混ざるので、指のまっすぐな部分 (50〜85%) から向きを決める
        web = at(L * 0.85)
        dirv = (web - at(L * 0.5)).normalized()
        if name == 'thumb':
            base = wrist.lerp(web, 0.3)
            pts = [base, at(L * 0.6), at(L * 0.28), vs[ti].copy()]
        else:
            knuckle = web + dirv * (0.3 * L)
            T = L * 1.15
            pts = [knuckle, at(T * 0.55), at(T * 0.25), vs[ti].copy()]
        out[name] = pts
    return out


def build_fairy():
    fairy = obj('fairy_geo')
    fverts = [fairy.matrix_world @ v.co for v in fairy.data.vertices]
    rig = Rig('fairy_rig', (0, Y, HIP_Z))      # 原点は腰
    arm = rig.o
    set_active(arm)
    mode('EDIT')

    # --- root と蛇部分
    # root は腰 (全体を腰基準で動かす)。尾の始まり (穴) は tail_start
    # 操作専用の骨は背骨・尾と重ならないよう、横向き (後ろ / 前) にする
    rig.bone('root', (0, Y, HIP_Z), (0, Y + 0.35, HIP_Z), roll=(0, 0, 1), coll='Root')
    rig.bone('tail_start', (0, Y, HOLE_Z), (0, Y + 0.08, HOLE_Z), parent='root',
             roll=(0, 0, 1), coll='Tail')
    rig.bone('DEF-tail_base', (0, Y, HOLE_Z), (0, Y, HOLE_Z - 0.3), parent='tail_start',
             deform=True, coll='Deform')
    tail = []
    prev = 'root'
    for i in range(N_TAIL):
        z0 = HOLE_Z + (HIP_Z - HOLE_Z) * i / N_TAIL
        z1 = HOLE_Z + (HIP_Z - HOLE_Z) * (i + 1) / N_TAIL
        n = f'DEF-tail.{i + 1:03d}'
        eb = rig.bone(n, (0, Y, z0), (0, Y, z1), parent=prev, connect=i > 0,
                      deform=True, coll='Deform')
        eb.inherit_scale = 'NONE'     # 親の伸びを継承しない (ねじれ補正でゆがまないように)
        # B-Bone: 1 本の骨を曲線として曲げる (隣の骨の向きに自動で合わせる)
        eb.bbone_segments = BBONE_SEGMENTS
        eb.bbone_handle_type_start = 'AUTO'
        eb.bbone_handle_type_end = 'AUTO'
        tail.append(n)
        prev = n
    # 中間チェーン: fit = 穴〜torso を結ぶ (伸縮あり) / fix = 長さ固定
    for kind in ('fit', 'fix'):
        prev = 'root'
        for i in range(N_TAIL):
            z0 = HOLE_Z + (HIP_Z - HOLE_Z) * i / N_TAIL
            z1 = HOLE_Z + (HIP_Z - HOLE_Z) * (i + 1) / N_TAIL
            n = f'MCH-tail_{kind}.{i + 1:03d}'
            rig.bone(n, (0, Y, z0), (0, Y, z1), parent=prev, connect=i > 0, coll='MCH')
            prev = n
        # ねじれ測定用: チェーンの先にぶら下がり、torso の向きをコピーする
        rig.bone(f'MCH-twist_{kind}', (0, Y, HIP_Z), (0, Y, HIP_Z + 0.1), parent=prev,
                 coll='MCH')

    # コントローラー: root (穴) / tail_ctrl.01〜 (穴〜境目を等間隔) / torso (境目 = 上半身)
    rig.bone('torso', (0, Y, HIP_Z), (0, Y - 0.22, HIP_Z), parent='root', roll=(0, 0, 1),
             coll='Torso')
    lo, hi = HOLE_Z, HIP_Z
    ctrl_names = []
    for i in range(1, N_TAIL_CTRL + 1):
        z = lo + (hi - lo) * i / (N_TAIL_CTRL + 1)
        n = f'tail_ctrl.{i:02d}'
        rig.bone(n, (0, Y, z), (0, Y + 0.06, z), parent='root', roll=(0, 0, 1), coll='Tail')
        ctrl_names.append((n, z))
    # カーブの点: 両端は 2 点ずつ (穴からまっすぐ出て、上半身の向きにまっすぐ入る)
    curve_pts = ([('tail_start', HOLE_Z), ('tail_start', HOLE_Z + END_TAN)] + ctrl_names +
                 [('torso', HIP_Z - END_TAN), ('torso', HIP_Z)])

    # --- 体幹 (deform ボーンをそのまま FK コントローラーとして使う)
    # 上半身は torso にぶら下がる (尾を動かしても上半身は動かない)
    LB = BONE_LAYOUT
    body = [('hips', 'torso'), ('spine', 'hips'), ('spine.001', 'spine'), ('chest', 'spine.001'),
            ('neck', 'chest'), ('head', 'neck')]
    for n, p in body:
        h, t = LB[n]['head'], LB[n]['tail']
        # 体幹は中心線上 (x=0)、ロールは正面 (-Y) 基準でまっすぐ
        h, t = (0.0, h[1], h[2]), (0.0, t[1], t[2])
        rig.bone(n, h, t, parent=p, deform=True, connect=p != 'torso', roll=(0, -1, 0),
                 coll='Deform' if n == 'hips' else 'Body')   # hips は torso と同じなので操作は torso で

    # --- 腕・手・指
    arm_pts = {}
    for s, sx in (('L', 1), ('R', -1)):
        def P(x, y, z):
            return V((x * sx, y, z))
        def LBone(base, parent, connect, coll, deform=True):
            d = LB[f'{base}.L']
            rig.bone(f'{base}.{s}', P(*d['head']), P(*d['tail']), parent=parent,
                     connect=connect, deform=deform, roll=P(*d['z']), coll=coll)
        LBone('shoulder', 'chest', False, 'Arms')
        LBone('upper_arm', f'shoulder.{s}', True, 'Arms')
        LBone('forearm', f'upper_arm.{s}', True, 'Arms')
        LBone('hand', f'forearm.{s}', True, 'Arms')
        # IK: 手のコントローラーは hand と同じ位置、肘のポールは調整された位置
        hd = LB['hand.L']
        rig.bone(f'hand_ik.{s}', P(*hd['head']), P(*hd['tail']), parent='hips',
                 roll=P(*hd['z']), coll='Arm IK')
        pd = LB['arm_pole.L']
        rig.bone(f'arm_pole.{s}', P(*pd['head']), P(*pd['tail']), parent='hips',
                 roll=(0, 0, 1), coll='Arm IK')
        for f in ('thumb', 'index', 'middle', 'ring', 'pinky'):
            prevf = f'hand.{s}'
            for k in range(3):
                base = f'{f}.{k + 1:02d}'
                LBone(base, prevf, k > 0, 'Fingers')
                prevf = f'{base}.{s}'
    mode('OBJECT')
    rig.finish_collections(hidden=('MCH',))

    # ---------------- 蛇部分: Spline IK カーブ
    cu = bpy.data.curves.new('fairy_tail_curve', 'CURVE')
    cu.dimensions = '3D'
    # NURBS: 制御点を動かすだけで常になめらか (ハンドルがないのでねじれない)
    sp = cu.splines.new('NURBS')
    sp.points.add(len(curve_pts) - 1)
    for i, pt in enumerate(sp.points):
        pt.co = (0, Y, curve_pts[i][1], 1.0)
    sp.order_u = 4
    sp.use_endpoint_u = True
    sp.resolution_u = 12
    cobj = bpy.data.objects.new('fairy_tail_curve', cu)
    cobj.hide_render = True
    cobj.hide_select = True
    get_coll(RIG_COLL).objects.link(cobj)
    cobj.parent = arm
    cobj.matrix_parent_inverse = arm.matrix_world.inverted()
    bpy.context.view_layer.update()
    pb = arm.pose.bones
    for i, (n, _) in enumerate(curve_pts):
        h = cobj.modifiers.new(f'Hook-{i:02d}-{n}', 'HOOK')
        h.object = arm
        h.subtarget = n
        h.vertex_indices_set([i])
        bw = arm.matrix_world @ pb[n].matrix
        h.matrix_inverse = (cobj.matrix_world.inverted() @ bw).inverted()
        h.center = cobj.matrix_world.inverted() @ bw.translation
    for kind, ymode in (('fit', 'FIT_CURVE'), ('fix', 'BONE_ORIGINAL')):
        ik = pb[f'MCH-tail_{kind}.{N_TAIL:03d}'].constraints.new('SPLINE_IK')
        ik.target = cobj
        ik.chain_count = N_TAIL
        ik.y_scale_mode = ymode
        ik.xz_scale_mode = 'NONE'
        ik.use_curve_radius = False
        ik.use_even_divisions = True

    # tail_length_lock: 0 = 上半身は torso に固定 (尾が伸縮) / 1 = 尾の長さ固定 (上半身は尾の先へ)
    tor = pb['torso']
    tor['tail_length_lock'] = 0.0
    tor.id_properties_ui('tail_length_lock').update(
        min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
        description='0 = 上半身は torso の位置に固定 (尾が伸縮して届く) / '
                    '1 = 尾の長さを固定 (上半身の位置は尾の先、向きは torso)')

    def lock_driver(con):
        d = con.driver_add('influence').driver
        d.type = 'AVERAGE'
        v = d.variables.new()
        v.type = 'SINGLE_PROP'
        v.targets[0].id = arm
        v.targets[0].data_path = 'pose.bones["torso"]["tail_length_lock"]'

    for i in range(N_TAIL):
        for kind in ('fit', 'fix'):
            c = pb[tail[i]].constraints.new('COPY_TRANSFORMS')
            c.name = kind
            c.target, c.subtarget = arm, f'MCH-tail_{kind}.{i + 1:03d}'
            if kind == 'fix':
                lock_driver(c)
    # ---- ツイスト補正: 尾の先と torso のねじれの差を、尾全体に根元 0% → 先端 100% で分配
    for kind in ('fit', 'fix'):
        c = pb[f'MCH-twist_{kind}'].constraints.new('COPY_ROTATION')
        c.target, c.subtarget = arm, 'hips'      # hips = torso の向き (縦向きの骨)
    for i in range(N_TAIL):
        f = (i + 1) / N_TAIL
        for kind in ('fit', 'fix'):
            c = pb[tail[i]].constraints.new('TRANSFORM')
            c.name = f'twist {kind}'
            c.target, c.subtarget = arm, f'MCH-twist_{kind}'
            c.owner_space = c.target_space = 'LOCAL'
            c.map_from = 'ROTATION'
            c.from_rotation_mode = 'SWING_TWIST_Y'
            c.from_min_y_rot, c.from_max_y_rot = -math.pi, math.pi
            c.map_to = 'ROTATION'
            c.map_to_x_from = c.map_to_y_from = c.map_to_z_from = 'Y'
            c.to_min_x_rot = c.to_max_x_rot = 0.0
            c.to_min_z_rot = c.to_max_z_rot = 0.0
            c.to_min_y_rot, c.to_max_y_rot = -math.pi * f, math.pi * f
            c.mix_mode_rot = 'AFTER'
            if kind == 'fix':
                lock_driver(c)
            else:
                d = c.driver_add('influence').driver
                d.type = 'SCRIPTED'
                v = d.variables.new()
                v.name = 'lock'
                v.type = 'SINGLE_PROP'
                v.targets[0].id = arm
                v.targets[0].data_path = 'pose.bones["torso"]["tail_length_lock"]'
                d.expression = '1 - lock'

    c = pb['hips'].constraints.new('COPY_LOCATION')
    c.name = 'ride tail tip'
    c.target, c.subtarget = arm, f'MCH-tail_fix.{N_TAIL:03d}'
    c.head_tail = 1.0
    lock_driver(c)

    # ---------------- 腕 IK / FK
    for s in ('L', 'R'):
        ctrl = pb[f'hand_ik.{s}']
        ctrl['IK_FK'] = 1.0
        ctrl.id_properties_ui('IK_FK').update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                              description='1 = IK (hand_ik で動かす) / 0 = FK (腕の骨を回す)')
        c = pb[f'forearm.{s}'].constraints.new('IK')
        c.name = 'IK'
        c.target, c.subtarget = arm, f'hand_ik.{s}'
        c.pole_target, c.pole_subtarget = arm, f'arm_pole.{s}'
        c.chain_count = 2
        c.pole_angle = best_pole_angle(arm, s)
        cr = pb[f'hand.{s}'].constraints.new('COPY_TRANSFORMS')
        cr.name = 'IK hand'
        cr.target, cr.subtarget = arm, f'hand_ik.{s}'
        cr.mix_mode = 'REPLACE'
        for con in (c, cr):
            d = con.driver_add('influence').driver
            d.type = 'AVERAGE'
            v = d.variables.new()
            v.type = 'SINGLE_PROP'
            v.targets[0].id = arm
            v.targets[0].data_path = f'pose.bones["hand_ik.{s}"]["IK_FK"]'

    # ---------------- 形状と色
    # 横向きの骨なので、輪は 90° 回して水平に表示
    rig.shape('root', wgt_square('root', 0.32), COL_CENTER, rot=(math.pi / 2, 0, 0))
    rig.shape('tail_start', wgt_circle('tail_start', 0.17), COL_TAIL, rot=(math.pi / 2, 0, 0))
    rig.shape('torso', wgt_circle('torso', 0.20), COL_CENTER, rot=(math.pi / 2, 0, 0))
    for n, z in ctrl_names:
        rig.shape(n, wgt_circle('tail_ctrl', 0.13), COL_TAIL, rot=(math.pi / 2, 0, 0))
    sizes = {'spine': 0.12, 'spine.001': 0.12, 'chest': 0.15,
             'neck': 0.06, 'head': 0.13}
    for n, r in sizes.items():
        rig.shape(n, wgt_circle(n, r), COL_CENTER)
    for s, col in (('L', COL_L), ('R', COL_R)):
        rig.shape(f'shoulder.{s}', wgt_circle('shoulder', 0.05), col)
        rig.shape(f'upper_arm.{s}', wgt_circle('upper_arm', 0.04), col)
        rig.shape(f'forearm.{s}', wgt_circle('forearm', 0.035), col)
        rig.shape(f'hand.{s}', wgt_circle('hand', 0.04), col)
        rig.shape(f'hand_ik.{s}', wgt_box('hand_ik', 0.035, 0.11, 0.03, -0.015), COL_IK)
        rig.shape(f'arm_pole.{s}', wgt_sphere('arm_pole', 0.025), COL_IK)
        for f in FINGERS:
            for k in (1, 2, 3):
                rig.shape(f'{f}.{k:02d}.{s}', wgt_circle('finger', 0.008), col)
    # 動かさなくていいチャンネルはロック
    # 蛇部分の輪は「移動だけ」で形を作る (回転・スケールは効かないのでロック)
    pb['torso'].rotation_mode = 'XYZ'
    for n, _ in ctrl_names:
        pb[n].rotation_mode = 'XYZ'
        pb[n].lock_rotation = (True, True, True)
        pb[n].lock_rotation_w = True
        pb[n].lock_scale = (True, True, True)
    for p in pb:
        if p.name.startswith(('upper_arm', 'forearm', 'hand', 'shoulder', 'neck', 'head',
                              'spine', 'chest', 'hips', 'thumb', 'index', 'middle', 'ring',
                              'pinky')) and '_ik' not in p.name:
            p.lock_location = (True, True, True)
    for s in 'LR':
        pb[f'arm_pole.{s}'].lock_rotation = (True, True, True)

    # ---------------- ウェイト
    weight_fairy(fairy, arm, tail)
    fix_head_weights(fairy)
    for n in ['eye_L_geo', 'eye_R_geo']:
        parent_to_bone(obj(n), arm, 'head')
    return arm


def best_pole_angle(arm, s):
    """レストポーズで腕がねじれない pole_angle を探す"""
    bones = arm.data.bones
    base, ikb, pole = bones[f'upper_arm.{s}'], bones[f'forearm.{s}'], bones[f'arm_pole.{s}']
    axis = base.tail_local - base.head_local
    pole_normal = (ikb.tail_local - base.head_local).cross(pole.head_local - base.head_local)
    proj = pole_normal.cross(axis)
    x_axis = base.matrix_local.col[0].to_3d()
    ang = x_axis.angle(proj)
    if x_axis.cross(proj).angle(axis) < 1:
        ang = -ang
    return ang


def weight_fairy(fairy, arm, tail):
    fairy.vertex_groups.clear()
    set_active(arm)
    fairy.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    mw = fairy.matrix_world.copy()
    fairy.parent = None
    fairy.matrix_world = mw
    for m in list(fairy.modifiers):
        if m.type == 'ARMATURE':
            fairy.modifiers.remove(m)
    m = fairy.modifiers.new('Armature', 'ARMATURE')
    m.object = arm
    fairy.modifiers.move(len(fairy.modifiers) - 1, 0)     # サブディビジョンより前

    deform = [b for b in arm.data.bones if b.use_deform]
    for b in deform:
        if b.name not in fairy.vertex_groups:
            fairy.vertex_groups.new(name=b.name)
    segs = {b.name: (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
            for b in deform}

    def seg_dist(p, a, b):
        ab = b - a
        t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
        return (a + ab * t - p).length

    n = len(tail)
    # つなぎ目: BLEND_LO〜BLEND_HI で尾の先 → hips になめらかに移る
    BLEND_LO, BLEND_HI = HIP_Z - 0.12, HIP_Z + 0.08
    tail_top = BLEND_HI
    for v in fairy.data.vertices:
        p = fairy.matrix_world @ v.co
        if p.z < tail_top and abs(p.x) < 0.2:      # 体の中心付近だけ (下ろした手・指先は除く)
            for g in list(v.groups):
                fairy.vertex_groups[g.group].remove([v.index])
            if p.z < HOLE_Z - 0.04:
                fairy.vertex_groups['DEF-tail_base'].add([v.index], 1.0, 'REPLACE')
                continue
            f = (p.z - HOLE_Z) / (HIP_Z - HOLE_Z) * n - 0.5
            i0 = math.floor(f)
            t = smoothstep(0.0, 1.0, f - i0)
            pairs = {}
            for i, w in ((i0, 1 - t), (i0 + 1, t)):
                name = ('DEF-tail_base' if p.z < HOLE_Z else tail[0]) if i < 0 else \
                       tail[min(i, n - 1)]
                pairs[name] = pairs.get(name, 0) + w
            k = smoothstep(BLEND_LO, BLEND_HI, p.z)
            if k > 0:
                pairs = {bn: w * (1 - k) for bn, w in pairs.items()}
                pairs['hips'] = pairs.get('hips', 0) + k
            for bn, w in pairs.items():
                fairy.vertex_groups[bn].add([v.index], w, 'REPLACE')
        elif sum(g.weight for g in v.groups) < 1e-3:
            best = min(segs, key=lambda k: seg_dist(p, *segs[k]))
            fairy.vertex_groups[best].add([v.index], 1.0, 'REPLACE')


def fix_head_weights(fairy):
    """頭 (顎の下まで) は head に 100%。顎の下〜首の後ろを結ぶ面より上を頭とし、
    その下の薄い帯だけ首となめらかにつなぐ"""
    # 面: 顎の下 (y=-0.06, z=20.662) と 首の後ろ (y=0.07, z=20.695) を通る、左右方向に水平な面
    fy, fz, by, bz = -0.06, 20.662, 0.07, 20.695
    band = 0.012
    head = fairy.vertex_groups['head']
    neck = fairy.vertex_groups['neck']
    for v in fairy.data.vertices:
        p = fairy.matrix_world @ v.co
        if abs(p.x) > 0.15 or p.z < 20.6:
            continue
        zp = fz + (p.y - fy) * (bz - fz) / (by - fy)
        d = p.z - zp
        if d < -band:
            continue
        t = 1.0 if d >= 0 else smoothstep(-band, 0.0, d)
        for g in list(v.groups):
            fairy.vertex_groups[g.group].remove([v.index])
        head.add([v.index], t, 'REPLACE')
        if t < 1.0:
            neck.add([v.index], 1.0 - t, 'REPLACE')


def parent_to_bone(child, arm, bone_name):
    mw = child.matrix_world.copy()
    child.parent = arm
    child.parent_type = 'BONE'
    child.parent_bone = bone_name
    bpy.context.view_layer.update()
    pb = arm.pose.bones[bone_name]
    parent_mat = arm.matrix_world @ pb.matrix @ Matrix.Translation(V((0, pb.length, 0)))
    child.matrix_parent_inverse = parent_mat.inverted()
    child.matrix_world = mw


# ================================================================ STOMACH (シェイプキー)
def build_stomach_keys(amount=0.15):
    st = obj('stomach_geo')
    ws = [st.matrix_world @ v.co for v in st.data.vertices]
    lo = V((min(p.x for p in ws), min(p.y for p in ws), min(p.z for p in ws)))
    hi = V((max(p.x for p in ws), max(p.y for p in ws), max(p.z for p in ws)))
    c_world = (lo + hi) / 2
    inv = st.matrix_world.inverted()
    c = inv @ c_world

    if st.data.shape_keys is None:
        st.shape_key_add(name='Basis', from_mix=False)
    keys = {}
    for name, sign in (('膨張', 1), ('収縮', -1)):
        kb = st.data.shape_keys.key_blocks.get(name) or st.shape_key_add(name=name, from_mix=False)
        for i, v in enumerate(st.data.vertices):
            kb.data[i].co = v.co + (v.co - c) * amount * sign
        kb.slider_min, kb.slider_max, kb.value = 0.0, 2.0, 0.0
        keys[name] = kb

    # 胃袋に絡む蔓を追従させる (同じ名前のシェイプキーを作り、胃袋のスライダーに連動)
    tris = [p.vertices[:] for p in st.data.polygons]
    bvh = BVHTree.FromPolygons(ws, tris)
    for n in ['stem_geo1', 'stem_geo2', 'stem_geo3', 'stem_geo4', 'stem_geo5']:
        o = obj(n)
        ks = []
        for i, v in enumerate(o.data.vertices):
            p = o.matrix_world @ v.co
            hit = bvh.find_nearest(p)
            if hit[0] is None:
                continue
            d = (hit[0] - p).length
            inside = hit[1].dot(p - hit[0]) < 0
            k = 1.0 if inside else 1.0 - smoothstep(0.08, 0.45, d)
            if k > 0:
                ks.append((i, k))
        if not ks:
            continue
        if o.data.shape_keys is None:
            o.shape_key_add(name='Basis', from_mix=False)
        oinv = o.matrix_world.inverted().to_3x3()
        for name, sign in (('膨張', 1), ('収縮', -1)):
            kb = o.data.shape_keys.key_blocks.get('胃袋_' + name) or \
                o.shape_key_add(name='胃袋_' + name, from_mix=False)
            for i, k in ks:
                p = o.matrix_world @ o.data.vertices[i].co
                kb.data[i].co = o.data.vertices[i].co + oinv @ ((p - c_world) * amount * sign * k)
            kb.slider_min, kb.slider_max = 0.0, 2.0
            fc = kb.driver_add('value')
            d = fc.driver
            d.type = 'AVERAGE'
            var = d.variables.new()
            var.type = 'SINGLE_PROP'
            var.targets[0].id_type = 'KEY'
            var.targets[0].id = st.data.shape_keys
            var.targets[0].data_path = f'key_blocks["{name}"].value'


# ================================================================ main
def main(out_path=None):
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        mode('OBJECT')
    for n in ['fairy_rig', 'fairy_tail_curve']:
        if n in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[n])
    # 元ファイルに入っていた未使用の Armature (どのメッシュにもつながっていない仮の骨) は削除
    old = bpy.data.objects.get('Armature')
    if old and old.type == 'ARMATURE' and not any(
            m.type == 'ARMATURE' and m.object == old
            for o in bpy.data.objects for m in getattr(o, 'modifiers', [])):
        data = old.data
        bpy.data.objects.remove(old)
        if data.users == 0:
            bpy.data.armatures.remove(data)
    active = bpy.context.view_layer.objects.active
    frame = bpy.context.scene.frame_current

    if USE_WIDGETS:
        get_coll(WGT_COLL, exclude=True)
    build_fairy()
    build_stomach_keys()

    bpy.context.scene.frame_current = frame
    if active:
        set_active(active)
    # 元ファイルで未使用 (ユーザー 0) のデータも保存時に消えないようにする
    for attr in ('images', 'materials', 'node_groups', 'textures', 'meshes', 'actions'):
        for b in getattr(bpy.data, attr):
            if b.users == 0 and not b.use_fake_user:
                b.use_fake_user = True
    if out_path:
        # 画像の相対パスを書き換えない (元ファイルと同じフォルダに保存すること)
        bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
        print('[rig] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if argv and argv[0].endswith('.blend') and len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    elif argv:
        main(argv[0])
    else:
        main()

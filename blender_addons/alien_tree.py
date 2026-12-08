# SPDX-License-Identifier: GPL-3.0-or-later
"""
Alien Tree Generator
--------------------
ねじれ合う筋でできた幹・先端が触手のように巻く枝・地面を這う根を持つ
「うねった異形の木」を生成する Blender アドオン。

使い方:
    1. Edit > Preferences > Add-ons > (右上の▼) Install from Disk... でこのファイル（または zip）を選択
    2. 3D ビューのサイドバー (N キー) > "Alien Tree" タブ
    3. プリセットを選んで「木を生成」（3D カーソル位置に生成）
       地面オブジェクトを選択して「地面に散布」で複数本を地表に配置
"""

bl_info = {
    "name": "Alien Tree Generator",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Alien Tree / Add > Curve > Alien Tree",
    "description": "ねじれた幹と巻きつく触手状の枝を持つ異形の木を生成",
    "category": "Add Curve",
}

import math
import random

import bpy
from mathutils import Matrix, Quaternion, Vector, noise
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
)

OBJ_NAME = "AlienTree"
MAT_NAME = "AlienTree_Mat"
COLL_NAME = "AlienTrees"
UP = Vector((0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
#  幾何ユーティリティ
# ---------------------------------------------------------------------------

def _smoothstep(e0, e1, x):
    t = min(max((x - e0) / max(e1 - e0, 1e-9), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def _perp(v, rng):
    """v に垂直なランダム単位ベクトル。"""
    r = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
    p = v.cross(r)
    if p.length < 1e-6:
        p = v.orthogonal()
    return p.normalized()


def _rand_offset(rng):
    return Vector((rng.uniform(-500, 500), rng.uniform(-500, 500), rng.uniform(-500, 500)))


def _sign(rng):
    return 1.0 if rng.random() < 0.5 else -1.0


def _vary(rng, irr, lo, hi):
    """不規則さ irr に応じて 1 の周りで揺らした係数。"""
    return 1.0 + rng.uniform(-lo, hi) * irr


def grow(start, direction, length, r0, r1, s, rng, *, gravity=0.0, spread_dir=None,
         spread=0.0, curl=None, floor_z=None, allow_curl=True):
    """
    うねりながら伸びる 1 本の筋を作り [(位置, 半径), ...] を返す。
    巻くかどうか・巻きの強さ・範囲・ねじれ方は枝ごとにばらばらに決める。
    """
    irr = s.irregularity
    step = s.step_length
    n = max(6, int(length / step))
    seg = length / n

    wander = s.wander * _vary(rng, irr, 0.5, 0.7)
    base_curl = s.curl if curl is None else curl
    if allow_curl and rng.random() < s.curl_chance:
        curl = base_curl * _vary(rng, irr, 0.75, 0.6) * _sign(rng)
    else:
        curl = base_curl * rng.uniform(0.0, 0.25) * _sign(rng)      # 軽く曲がる程度
    region = min(max(s.curl_region * _vary(rng, irr, 0.6, 0.6), 0.05), 0.95)
    n_tip = max(1, int(n * region))
    tighten = min(s.tip_tighten * _vary(rng, irr, 0.7, 0.5), 0.85)
    curl_pow = 1.0 + rng.uniform(-0.4, 1.2) * irr                  # 巻き始めの急さ
    axis_drift = rng.uniform(-0.8, 0.8) * irr                       # 巻きがわずかに立体的に
    bend_rate = 0.3 * irr                                           # 1m あたりの大きな曲がりの発生率
    bend_axis = None
    bend_left = 0
    bend_step = 0.0
    freq = _vary(rng, irr, 0.4, 0.6) / max(s.wander_scale, 0.05)
    off = _rand_offset(rng)
    off2 = _rand_offset(rng)
    off_r = _rand_offset(rng)
    knot = s.knots * irr

    d = direction.normalized()
    axis = _perp(d, rng)
    p = start.copy()
    pts = []
    norm = sum(((j + 1) / n_tip) ** curl_pow for j in range(n_tip))
    for i in range(n + 1):
        t = i / n
        r = r1 + (r0 - r1) * (1.0 - t) ** s.taper_power
        if knot > 0.0:                                              # こぶ・くびれ
            r *= max(1.0 + knot * noise.noise(p * 1.7 + off_r), 0.45)
        pts.append((p.copy(), r))
        if i == n:
            break

        # 大きなうねり＋細かな揺れ
        nv = noise.noise_vector(p * freq + off) + noise.noise_vector(p * freq * 2.7 + off2) * (0.12 * irr)
        d = d + nv * (wander * seg * 1.3)
        if spread_dir is not None and spread > 0.0:
            d = d + spread_dir * (spread * seg * (1.0 - _smoothstep(0.0, 0.5, t)))
        d = d + UP * (gravity * seg * 0.3)
        d.normalize()

        # ときどき大きく曲がる（一瞬で折れず、ある程度の長さをかけてなめらかに）
        if bend_left <= 0 and rng.random() < bend_rate * seg:
            bend_axis = _perp(d, rng)
            steps = max(2, int(rng.uniform(0.8, 2.2) / seg))
            bend_step = math.radians(rng.uniform(20.0, 60.0)) * irr / steps
            bend_left = steps
        if bend_left > 0:
            d = Quaternion(bend_axis, bend_step) @ d
            bend_left -= 1

        # 巻き軸はゆっくりねじれる（螺旋・S 字・フック状などに変化）
        axis = Quaternion(d, axis_drift * seg) @ axis
        axis = axis - d * axis.dot(d)
        if axis.length < 1e-6:
            axis = _perp(d, rng)
        axis.normalize()

        j = i - (n - n_tip)
        if j >= 0 and curl != 0.0:
            ang = curl * ((j + 1) / n_tip) ** curl_pow / norm
            d = Quaternion(axis, ang) @ d

        if floor_z is not None and p.z < floor_z and d.z < 0.0:
            d.z *= 0.2
            d.normalize()

        shrink = 1.0 - tighten * _smoothstep(1.0 - region, 1.0, t)
        p = p + d * seg * max(shrink, 0.15)
    return pts


def _tangent(pts, i):
    a = pts[max(i - 1, 0)][0]
    b = pts[min(i + 1, len(pts) - 1)][0]
    v = b - a
    return v.normalized() if v.length > 1e-9 else UP.copy()


def grow_children(parent, level, s, rng, out, parent_len, gravity=None):
    """親の筋から子枝を再帰的に生やす（数・位置・角度・長さは不揃い）。"""
    if level > s.branch_levels:
        return
    irr = s.irregularity
    g0 = s.gravity if gravity is None else gravity
    mean = s.children / (1.0 + 0.35 * (level - 1))
    count = max(0, int(round(mean * _vary(rng, irr, 0.8, 0.8))))
    n = len(parent)
    for _ in range(count):
        t = rng.uniform(0.12, 0.9)
        i = int(t * (n - 1))
        pos, pr = parent[i]
        if pr < s.tip_radius * 3.0:
            continue
        tan = _tangent(parent, i)
        side = _perp(tan, rng)
        ang = math.radians(rng.uniform(20.0, 50.0 + 40.0 * irr))
        d = (tan * math.cos(ang) + side * math.sin(ang)).normalized()
        length = parent_len * (1.0 - 0.6 * t) * rng.uniform(0.25, 0.85) * s.child_length
        if length < s.step_length * 6:
            continue
        r0 = pr * rng.uniform(0.35, 0.75)
        length = min(length, r0 * s.slenderness)          # 細い枝ほど短く
        if length < s.step_length * 6:
            continue
        g = g0 - 0.2 * level + rng.uniform(-0.6, 0.4) * irr
        pts = grow(pos - tan * pr * 0.3, d, length, r0, s.tip_radius, s, rng, gravity=g)
        out.append(pts)
        grow_children(pts, level + 1, s, rng, out, length, g)


def build_tree_paths(s, seed):
    """木全体の筋（スプライン）のリストを作る。"""
    rng = random.Random(seed)
    irr = s.irregularity
    paths = []
    H = s.height
    R = s.trunk_radius
    K = max(1, s.strands)
    rs = min(R * 0.75, R * math.sin(math.pi / K) * 1.25) if K > 1 else R
    ring = R - rs * 0.55 if K > 1 else 0.0

    # 幹の中心線：傾き＋2 段階の揺れ
    lean_dir = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 0.0))
    if lean_dir.length < 1e-6:
        lean_dir = Vector((1.0, 0.0, 0.0))
    lean_dir.normalize()
    c_off = _rand_offset(rng)
    c_off2 = _rand_offset(rng)
    n_full = max(8, int(H / s.step_length))

    def center(t):
        sway = noise.noise_vector(c_off + Vector((t * 1.4, 0.0, 0.0)))
        sway += noise.noise_vector(c_off2 + Vector((t * 4.5, 0.0, 0.0))) * (0.35 * irr)
        sway.z = 0.0
        return (UP * (H * t)
                + lean_dir * (s.lean * H * t ** 1.5)
                + sway * (s.wander * R * (1.5 + 2.0 * irr) * t))

    twist = s.twist * 2.0 * math.pi
    base_angle = rng.uniform(0.0, 2.0 * math.pi)

    # 筋ごとの太さはばらばら。いちばん太い筋は必ず頂上まで行く
    weights = [_vary(rng, irr, 0.6, 0.5) for _ in range(K)]
    main = max(range(K), key=lambda k: weights[k])

    for k in range(K):
        a0 = base_angle + 2.0 * math.pi * k / K + rng.uniform(-1.0, 1.0) * (math.pi / K) * 1.3 * irr
        strand_r = rs * weights[k]
        twist_k = twist * _vary(rng, irr, 0.7, 0.7)
        ring_k = ring * _vary(rng, irr, 0.55, 0.3)
        splay_k = s.crown_splay * _vary(rng, irr, 0.7, 0.8)
        n_off = _rand_offset(rng)
        if k == main or rng.random() < 1.0 - 0.6 * irr:
            t_exit = 1.0
        else:
            t_exit = rng.uniform(0.4, 0.95)       # 途中で幹から剥がれて枝になる
        n_trunk = max(4, int(n_full * t_exit))

        # --- 幹部分 ---
        trunk = []
        for i in range(n_trunk + 1):
            t = t_exit * i / n_trunk
            nz = noise.noise(n_off + Vector((t * 3.0, 0.0, 0.0)))
            nz2 = noise.noise(n_off + Vector((0.0, t * 2.2, 0.0)))
            # ねじれの速さは高さで変わる（一定の螺旋にしない）
            tw = t + 0.35 * irr * noise.noise(n_off + Vector((0.0, 0.0, t * 1.6)))
            a = a0 + twist_k * tw + 1.2 * irr * nz2
            splay = 1.0 + splay_k * _smoothstep(0.7, 1.0, t) \
                + 0.6 * irr * _smoothstep(t_exit - 0.15, t_exit, t) * (t_exit < 1.0)
            flare = 1.0 + s.root_flare * (1.0 - _smoothstep(0.0, 0.15, t))
            dist = ring_k * splay * flare * (1.0 + 0.45 * irr * nz)
            off = Vector((math.cos(a), math.sin(a), 0.0)) * dist
            r = strand_r * (1.0 - 0.3 * t) * (1.0 + 0.4 * (flare - 1.0))
            r *= max(1.0 + s.knots * irr * nz2, 0.5)
            trunk.append((center(t) + off, r))

        # --- 根（長さ・向き・数は不揃い、ときどき枝分かれ） ---
        root = []
        if s.roots and rng.random() < 1.0 - 0.25 * irr or k == main:
            ra = a0 + rng.uniform(-0.7, 0.7) * irr
            out_dir = Vector((math.cos(ra), math.sin(ra), 0.0))
            d = (out_dir * 0.75 + Vector((0.0, 0.0, -rng.uniform(0.35, 0.9)))).normalized()
            rlen = s.root_length * _vary(rng, irr, 0.65, 0.7)
            root = grow(trunk[0][0], d, rlen, trunk[0][1], s.tip_radius, s, rng,
                        gravity=-0.35, floor_z=-trunk[0][1] * 2.5, curl=s.curl * 0.8)
            if rng.random() < 0.5 * irr and s.roots:
                fork = []
                grow_children(root, max(s.branch_levels, 1), s, rng, fork, rlen, -0.4)
                for f in fork:
                    paths.append(f)

        # --- 主枝（幹の筋がそのまま伸びて開く） ---
        top_pos, top_r = trunk[-1]
        tan = _tangent(trunk, len(trunk) - 1)
        out_dir = (top_pos - center(t_exit))
        out_dir.z = 0.0
        out_dir = out_dir.normalized() if out_dir.length > 1e-6 else _perp(UP, rng)
        blen = s.branch_length * _vary(rng, irr, 0.55, 0.6) * (0.6 + 0.4 * t_exit)
        branch = grow(top_pos, tan, blen, top_r, s.tip_radius, s, rng,
                      gravity=s.gravity + rng.uniform(-0.5, 0.5) * irr,
                      spread_dir=out_dir, spread=s.crown_spread * _vary(rng, irr, 0.6, 0.6))

        path = list(reversed(root[1:])) + trunk + branch[1:]
        paths.append(path)
        grow_children(branch, 1, s, rng, paths, blen)

    # 幹の途中から出る脇枝
    n_side = int(round(s.side_branches * _vary(rng, irr, 0.7, 0.7)))
    for _ in range(max(n_side, 0)):
        t = rng.uniform(0.25, 0.9)
        c = center(t)
        side = _perp(UP, rng)
        d = (side + UP * rng.uniform(-0.2, 0.8)).normalized()
        length = s.branch_length * rng.uniform(0.25, 0.9)
        r0 = rs * rng.uniform(0.25, 0.65)
        pts = grow(c + side * ring * 0.5, d, length, r0, s.tip_radius, s, rng,
                   gravity=s.gravity * 0.5 + rng.uniform(-0.5, 0.3) * irr)
        paths.append(pts)
        grow_children(pts, 2, s, rng, paths, length)

    return paths


# ---------------------------------------------------------------------------
#  カーブ／メッシュ化
# ---------------------------------------------------------------------------

def build_curve(paths, s, name):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_mode = "ROUND"
    cu.bevel_depth = 1.0
    cu.bevel_resolution = s.bevel_resolution
    cu.use_fill_caps = True
    cu.twist_mode = "MINIMUM"
    cu.resolution_u = 2
    for pts in paths:
        if len(pts) < 2:
            continue
        sp = cu.splines.new("NURBS")
        sp.points.add(len(pts) - 1)
        co = []
        rad = []
        for p, r in pts:
            co.extend((p.x, p.y, p.z, 1.0))
            rad.append(max(r, 0.001))
        sp.points.foreach_set("co", co)
        sp.points.foreach_set("radius", rad)
        sp.order_u = 3
        sp.use_endpoint_u = True
        sp.use_smooth = True
    return cu


def to_mesh(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    me.name = obj.name
    return me


# ---------------------------------------------------------------------------
#  マテリアル
# ---------------------------------------------------------------------------

def _sock(sockets, name, stype=None):
    for sk in sockets:
        if sk.name == name and (stype is None or sk.type == stype):
            return sk
    raise KeyError(name)


def _mix(nt, blend, loc, fac, a, b):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = "RGBA"
    m.blend_type = blend
    m.location = loc
    f = _sock(m.inputs, "Factor", "VALUE")
    if isinstance(fac, (int, float)):
        f.default_value = fac
    else:
        nt.links.new(fac, f)
    for nm, val in (("A", a), ("B", b)):
        sk = _sock(m.inputs, nm, "RGBA")
        if isinstance(val, tuple):
            sk.default_value = val
        else:
            nt.links.new(val, sk)
    return _sock(m.outputs, "Result", "RGBA")


def build_material(s):
    """
    向きに依存しない樹皮：細かなしわ（ノイズ）＋縦にやや長い樹皮のひび（ボロノイの境界）。
    融合メッシュは UV を持たないので、オブジェクト座標だけで破綻しない模様にする。
    """
    mat = bpy.data.materials.get(MAT_NAME) or bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    bc = s.bark_color
    mat.diffuse_color = (bc[0], bc[1], bc[2], 1.0)
    nt = mat.node_tree
    nt.nodes.clear()
    L = nt.links.new

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (1200, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (900, 0)
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1300, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-1100, 0)
    mapping.inputs["Scale"].default_value = (1.0, 1.0, 0.3)    # 縦に引き伸ばした樹皮
    L(tc.outputs["Object"], mapping.inputs["Vector"])
    vec = mapping.outputs["Vector"]

    # 細かなしわ
    wrinkle = nt.nodes.new("ShaderNodeTexNoise")
    wrinkle.location = (-800, 300)
    wrinkle.inputs["Scale"].default_value = 14.0
    wrinkle.inputs["Detail"].default_value = 10.0
    wrinkle.inputs["Roughness"].default_value = 0.6
    wrinkle.inputs["Distortion"].default_value = 3.0
    L(vec, wrinkle.inputs["Vector"])

    # 樹皮のひび
    plates = nt.nodes.new("ShaderNodeTexVoronoi")
    plates.location = (-800, 0)
    plates.feature = "DISTANCE_TO_EDGE"
    plates.inputs["Scale"].default_value = 7.0
    if "Randomness" in plates.inputs:
        plates.inputs["Randomness"].default_value = 1.0
    warp = nt.nodes.new("ShaderNodeTexNoise")
    warp.location = (-1000, -250)
    warp.inputs["Scale"].default_value = 3.0
    warp.inputs["Detail"].default_value = 8.0
    wmix = _mix(nt, "LINEAR_LIGHT", (-800, -250), 0.3, vec, warp.outputs["Color"])
    L(tc.outputs["Object"], warp.inputs["Vector"])
    L(wmix, plates.inputs["Vector"])
    crack = nt.nodes.new("ShaderNodeMapRange")
    crack.location = (-550, 0)
    crack.inputs["From Min"].default_value = 0.0
    crack.inputs["From Max"].default_value = 0.04
    crack.inputs["To Min"].default_value = 0.35
    L(plates.outputs["Distance"], crack.inputs["Value"])     # 0=ひびの底, 1=樹皮の面

    # 大きな色ムラ（苔・湿り）
    blotch = nt.nodes.new("ShaderNodeTexNoise")
    blotch.location = (-800, -500)
    blotch.inputs["Scale"].default_value = 0.8
    blotch.inputs["Detail"].default_value = 5.0
    L(tc.outputs["Object"], blotch.inputs["Vector"])
    moss = nt.nodes.new("ShaderNodeMapRange")
    moss.location = (-550, -500)
    moss.inputs["From Min"].default_value = 0.55
    moss.inputs["From Max"].default_value = 0.75
    L(blotch.outputs["Fac"], moss.inputs["Value"])

    dark = (bc[0] * 0.3, bc[1] * 0.3, bc[2] * 0.3, 1.0)
    base = (bc[0], bc[1], bc[2], 1.0)
    light = (bc[0] * 1.8, bc[1] * 1.8, bc[2] * 1.7, 1.0)
    tint = s.sheen_color
    col = _mix(nt, "MIX", (-300, 300), wrinkle.outputs["Fac"], base, light)
    col = _mix(nt, "MIX", (-100, 200), moss.outputs["Result"], col, (tint[0], tint[1], tint[2], 1.0))
    col = _mix(nt, "MIX", (150, 150), crack.outputs["Result"], dark, col)
    L(col, bsdf.inputs["Base Color"])

    rough = nt.nodes.new("ShaderNodeMapRange")
    rough.location = (150, -150)
    rough.inputs["To Min"].default_value = 0.9
    rough.inputs["To Max"].default_value = 0.45     # 湿った部分はぬめる
    L(moss.outputs["Result"], rough.inputs["Value"])
    L(rough.outputs["Result"], bsdf.inputs["Roughness"])

    height = nt.nodes.new("ShaderNodeMath")
    height.location = (400, -350)
    height.operation = "MULTIPLY_ADD"
    height.inputs[1].default_value = 0.8
    L(wrinkle.outputs["Fac"], height.inputs[0])
    L(crack.outputs["Result"], height.inputs[2])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (650, -350)
    bump.inputs["Strength"].default_value = s.bump_strength
    bump.inputs["Distance"].default_value = 0.03
    L(height.outputs["Value"], bump.inputs["Height"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ---------------------------------------------------------------------------
#  プロパティ
# ---------------------------------------------------------------------------

PRESETS = {
    "TWISTED": dict(
        height=7.0, trunk_radius=0.6, strands=7, curl_chance=0.55, twist=0.7, lean=0.12, wander=0.6,
        branch_length=6.0, branch_levels=2, children=3, side_branches=2,
        curl=7.0, curl_region=0.5, gravity=0.1, crown_spread=1.2, crown_splay=0.8,
        roots=True, root_length=3.5, child_length=1.0,
    ),
    "TENTACLE": dict(
        height=3.0, trunk_radius=0.6, strands=8, curl_chance=0.85, twist=0.6, lean=0.05, wander=0.8,
        branch_length=8.0, branch_levels=1, children=2, side_branches=0,
        curl=10.0, curl_region=0.6, gravity=0.6, crown_spread=1.8, crown_splay=1.2,
        roots=True, root_length=4.5, child_length=0.8,
    ),
    "SPIRE": dict(
        height=14.0, trunk_radius=0.7, strands=8, curl_chance=0.4, twist=1.4, lean=0.05, wander=0.35,
        branch_length=4.0, branch_levels=2, children=2, side_branches=4,
        curl=5.0, curl_region=0.4, gravity=0.8, crown_spread=0.5, crown_splay=0.4,
        roots=True, root_length=3.0, child_length=0.9,
    ),
    "DEAD": dict(
        height=6.0, trunk_radius=0.45, strands=4, curl_chance=0.25, twist=0.8, lean=0.3, wander=0.9,
        branch_length=5.0, branch_levels=3, children=3, side_branches=1,
        curl=3.0, curl_region=0.35, gravity=-0.2, crown_spread=1.5, crown_splay=0.6,
        roots=True, root_length=2.5, child_length=1.1,
    ),
}


def _apply_preset(self, context):
    if self.preset in PRESETS:
        self["_lock"] = True
        for k, v in PRESETS[self.preset].items():
            setattr(self, k, v)
        self["_lock"] = False
    _auto(self, context)


def _auto(self, context):
    if self.auto_update and not self.get("_lock", False):
        try:
            generate(context, self, keep_selection=True)
        except Exception as exc:  # 自動更新中のエラーで UI を止めない
            print("Alien Tree auto update failed:", exc)


class AlienTreeSettings(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="プリセット",
        items=[
            ("TWISTED", "ねじれ木", "ねじれ合う幹と巻く枝（参考画像寄り）"),
            ("TENTACLE", "触手", "低い幹から長い触手が巻き上がる"),
            ("SPIRE", "尖塔", "高くねじれ上がる塔のような木"),
            ("DEAD", "枯れ木", "細く枝分かれした枯れ木"),
            ("CUSTOM", "カスタム", "手動で調整"),
        ],
        default="TWISTED",
        update=_apply_preset,
    )
    seed: IntProperty(name="シード", default=11, min=0, update=_auto)
    irregularity: FloatProperty(name="不規則さ", default=0.85, min=0.0, max=1.0, subtype="FACTOR",
                                description="0 で整った形、1 で筋・枝・巻きがばらばらの有機的な形",
                                update=_auto)
    knots: FloatProperty(name="こぶ・くびれ", default=0.35, min=0.0, max=1.0, subtype="FACTOR",
                         update=_auto)

    height: FloatProperty(name="幹の高さ", default=7.0, min=0.2, unit="LENGTH", update=_auto)
    trunk_radius: FloatProperty(name="幹の太さ", default=0.6, min=0.02, unit="LENGTH", update=_auto)
    strands: IntProperty(name="幹の筋の数", default=7, min=1, max=16, update=_auto)
    twist: FloatProperty(name="ねじれ（回転数）", default=0.7, min=-6.0, max=6.0, update=_auto)
    lean: FloatProperty(name="傾き", default=0.12, min=0.0, max=1.5, update=_auto)
    wander: FloatProperty(name="うねり", default=0.6, min=0.0, max=3.0, update=_auto)
    wander_scale: FloatProperty(name="うねりの大きさ", default=3.5, min=0.1, max=20.0,
                                unit="LENGTH", update=_auto)

    branch_length: FloatProperty(name="枝の長さ", default=6.0, min=0.2, unit="LENGTH", update=_auto)
    crown_spread: FloatProperty(name="枝の開き", default=1.2, min=0.0, max=5.0, update=_auto)
    crown_splay: FloatProperty(name="幹先端の広がり", default=0.8, min=0.0, max=4.0, update=_auto)
    gravity: FloatProperty(name="上向き↔垂れ", default=0.1, min=-2.0, max=2.0,
                           description="正で上へ、負で垂れ下がる", update=_auto)
    branch_levels: IntProperty(name="分岐の深さ", default=2, min=0, max=4, update=_auto)
    children: IntProperty(name="子枝の数", default=3, min=0, max=8, update=_auto)
    slenderness: FloatProperty(name="細枝の長さ上限", default=70.0, min=5.0, max=400.0,
                               description="枝の長さ ≦ 根元半径 × この値。小さいと細い枝が短くなる",
                               update=_auto)
    child_length: FloatProperty(name="子枝の長さ", default=1.0, min=0.1, max=3.0, update=_auto)
    side_branches: IntProperty(name="幹からの脇枝", default=2, min=0, max=12, update=_auto)

    curl: FloatProperty(name="先端の巻き", default=7.0, min=0.0, max=15.0, subtype="ANGLE",
                        description="枝先が巻き込む角度の合計", update=_auto)
    curl_chance: FloatProperty(name="巻く枝の割合", default=0.55, min=0.0, max=1.0,
                               subtype="FACTOR", update=_auto)
    curl_region: FloatProperty(name="巻く範囲", default=0.5, min=0.05, max=1.0,
                               subtype="FACTOR", update=_auto)
    tip_tighten: FloatProperty(name="渦の締まり", default=0.35, min=0.0, max=0.85,
                               subtype="FACTOR", description="先端ほど細かく巻く", update=_auto)

    roots: BoolProperty(name="根", default=True, update=_auto)
    root_length: FloatProperty(name="根の長さ", default=3.5, min=0.1, unit="LENGTH", update=_auto)
    root_flare: FloatProperty(name="根元の広がり", default=0.6, min=0.0, max=3.0, update=_auto)

    taper_power: FloatProperty(name="先細りカーブ", default=0.7, min=0.2, max=4.0, update=_auto)
    tip_radius: FloatProperty(name="先端の太さ", default=0.012, min=0.001, unit="LENGTH", update=_auto)
    step_length: FloatProperty(name="分割の細かさ", default=0.18, min=0.03, max=2.0, unit="LENGTH",
                               description="小さいほど滑らか・重い", update=_auto)
    bevel_resolution: IntProperty(name="断面の滑らかさ", default=3, min=0, max=12, update=_auto)

    bark_color: bpy.props.FloatVectorProperty(
        name="樹皮の色", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.018, 0.02, 0.017), update=_auto)
    sheen_color: bpy.props.FloatVectorProperty(
        name="苔の色", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.04, 0.06, 0.035), update=_auto)
    bump_strength: FloatProperty(name="バンプ強度", default=0.4, min=0.0, max=1.0,
                                 subtype="FACTOR", update=_auto)

    fuse: BoolProperty(name="筋を融合", default=True,
                       description="幹の筋や枝の付け根をなめらかに一体化（メッシュで出力、やや重い）",
                       update=_auto)
    fuse_voxel: FloatProperty(name="融合の細かさ", default=0.025, min=0.004, max=0.5, unit="LENGTH",
                              description="ボクセルサイズ。小さいほど精細・重い", update=_auto)
    fuse_smooth: IntProperty(name="付け根の丸み", default=6, min=0, max=40, update=_auto)
    convert_mesh: BoolProperty(name="メッシュに変換", default=False,
                               description="カーブではなくメッシュとして出力（編集・スカルプト用）")
    replace_existing: BoolProperty(name="既存の木を置き換え", default=True)
    auto_update: BoolProperty(name="自動更新", default=False,
                              description="値を変えるたびに再生成")

    scatter_count: IntProperty(name="本数", default=8, min=1, max=200)
    scatter_scale_min: FloatProperty(name="最小スケール", default=0.6, min=0.05, max=5.0)
    scatter_scale_max: FloatProperty(name="最大スケール", default=1.3, min=0.05, max=5.0)
    scatter_margin: FloatProperty(name="縁の余白", default=0.1, min=0.0, max=0.45, subtype="FACTOR")


# ---------------------------------------------------------------------------
#  生成本体
# ---------------------------------------------------------------------------

def fuse_mesh(context, me, s):
    """筋同士を一体化し、付け根になめらかな肉付きをつける（ボクセル化→平滑化）。"""
    obj = bpy.data.objects.new("_alien_tree_fuse", me)
    context.scene.collection.objects.link(obj)
    rm = obj.modifiers.new("Remesh", "REMESH")
    rm.mode = "VOXEL"
    rm.voxel_size = s.fuse_voxel
    rm.adaptivity = 0.0
    rm.use_smooth_shade = True
    if s.fuse_smooth > 0:
        sm = obj.modifiers.new("Smooth", "SMOOTH")
        sm.factor = 0.5
        sm.iterations = s.fuse_smooth
    out = to_mesh(obj)
    bpy.data.objects.remove(obj)
    bpy.data.meshes.remove(me)
    return out


def make_tree_data(context, s, seed, name):
    paths = build_tree_paths(s, seed)
    if s.fuse:
        # 細すぎる先端はボクセルで消えるので最小半径を保証
        floor_r = s.fuse_voxel * 0.8
        paths = [[(p, max(r, floor_r)) for p, r in pts] for pts in paths]
    cu = build_curve(paths, s, name)
    mat = build_material(s)
    cu.materials.append(mat)
    if not (s.convert_mesh or s.fuse):
        return cu
    tmp = bpy.data.objects.new("_alien_tree_tmp", cu)
    context.scene.collection.objects.link(tmp)
    me = to_mesh(tmp)
    bpy.data.objects.remove(tmp)
    bpy.data.curves.remove(cu)
    if s.fuse:
        me = fuse_mesh(context, me, s)
        me.name = name
    if len(me.materials) == 0:
        me.materials.append(mat)
    return me


def _swap_data(obj, data):
    old = obj.data
    obj.data = data
    if old.users == 0:
        if isinstance(old, bpy.types.Curve):
            bpy.data.curves.remove(old)
        elif isinstance(old, bpy.types.Mesh):
            bpy.data.meshes.remove(old)


def generate(context, s, keep_selection=False):
    data = make_tree_data(context, s, s.seed, OBJ_NAME)
    obj = bpy.data.objects.get(OBJ_NAME) if s.replace_existing else None
    if obj is not None and obj.type in {"CURVE", "MESH"} and \
            (obj.type == "MESH") == isinstance(data, bpy.types.Mesh):
        _swap_data(obj, data)
    else:
        if obj is not None and s.replace_existing:
            bpy.data.objects.remove(obj)
        obj = bpy.data.objects.new(OBJ_NAME, data)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
    if not keep_selection:
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
    return obj


def _get_collection(context):
    coll = bpy.data.collections.get(COLL_NAME)
    if coll is None:
        coll = bpy.data.collections.new(COLL_NAME)
        context.scene.collection.children.link(coll)
    return coll


def scatter(context, s, ground):
    coll = _get_collection(context)
    for o in list(coll.objects):
        data = o.data
        bpy.data.objects.remove(o)
        if data is not None and data.users == 0:
            if isinstance(data, bpy.types.Curve):
                bpy.data.curves.remove(data)
            elif isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)

    rng = random.Random(s.seed * 7919 + 1)
    bb = [Vector(c) for c in ground.bound_box]
    lo = Vector((min(v.x for v in bb), min(v.y for v in bb), min(v.z for v in bb)))
    hi = Vector((max(v.x for v in bb), max(v.y for v in bb), max(v.z for v in bb)))
    span = hi - lo
    m = s.scatter_margin
    placed = 0
    tries = 0
    while placed < s.scatter_count and tries < s.scatter_count * 20:
        tries += 1
        x = lo.x + span.x * rng.uniform(m, 1.0 - m)
        y = lo.y + span.y * rng.uniform(m, 1.0 - m)
        origin = Vector((x, y, hi.z + 10.0))
        hit, loc, normal, _idx = ground.ray_cast(origin, Vector((0.0, 0.0, -1.0)))
        if not hit:
            continue
        data = make_tree_data(context, s, rng.randint(0, 10 ** 6), f"{OBJ_NAME}_{placed:03d}")
        obj = bpy.data.objects.new(data.name, data)
        coll.objects.link(obj)
        sc = rng.uniform(s.scatter_scale_min, s.scatter_scale_max)
        obj.matrix_world = (ground.matrix_world @ Matrix.Translation(loc - normal * 0.15)) \
            @ Matrix.Rotation(rng.uniform(0, 2 * math.pi), 4, "Z") \
            @ Matrix.Scale(sc, 4)
        placed += 1
    return placed


class ALIENTREE_OT_generate(bpy.types.Operator):
    bl_idname = "alien_tree.generate"
    bl_label = "木を生成"
    bl_description = "3D カーソル位置にうねった木を生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = generate(context, context.scene.alien_tree)
        n = len(obj.data.splines) if obj.type == "CURVE" else len(obj.data.vertices)
        unit = "本の筋" if obj.type == "CURVE" else "頂点"
        self.report({"INFO"}, f"{obj.name}: {n:,} {unit}")
        return {"FINISHED"}


class ALIENTREE_OT_randomize(bpy.types.Operator):
    bl_idname = "alien_tree.randomize"
    bl_label = "ランダム"
    bl_description = "シードを変えて再生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.alien_tree
        s["_lock"] = True
        s.seed = random.randint(0, 99999)
        s["_lock"] = False
        generate(context, s)
        return {"FINISHED"}


class ALIENTREE_OT_scatter(bpy.types.Operator):
    bl_idname = "alien_tree.scatter"
    bl_label = "地面に散布"
    bl_description = ("選択中のメッシュ（なければ AlienGround）の表面に木を複数配置。"
                      "前回散布した木は置き換え")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        ground = context.active_object
        if ground is None or ground.type != "MESH" or ground.name.startswith(OBJ_NAME):
            ground = bpy.data.objects.get("AlienGround")
        if ground is None or ground.type != "MESH":
            self.report({"ERROR"}, "地面にするメッシュを選択してください")
            return {"CANCELLED"}
        n = scatter(context, context.scene.alien_tree, ground)
        self.report({"INFO"}, f"{n} 本の木を {ground.name} に配置")
        return {"FINISHED"}


class ALIENTREE_PT_panel(bpy.types.Panel):
    bl_label = "Alien Tree"
    bl_idname = "ALIENTREE_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Alien Tree"

    def draw(self, context):
        s = context.scene.alien_tree
        lay = self.layout
        lay.prop(s, "preset")
        row = lay.row(align=True)
        row.scale_y = 1.5
        row.operator(ALIENTREE_OT_generate.bl_idname, icon="OUTLINER_OB_CURVES")
        row.operator(ALIENTREE_OT_randomize.bl_idname, icon="FILE_REFRESH", text="")
        lay.prop(s, "auto_update")
        lay.prop(s, "replace_existing")
        lay.prop(s, "fuse")
        if s.fuse:
            col = lay.column(align=True)
            col.prop(s, "fuse_voxel")
            col.prop(s, "fuse_smooth")
        else:
            lay.prop(s, "convert_mesh")

        def box(title, icon, props):
            b = lay.box()
            b.label(text=title, icon=icon)
            col = b.column(align=True)
            for p in props:
                col.prop(s, p)

        box("幹", "MOD_SCREW", ("seed", "irregularity", "knots", "height", "trunk_radius", "strands", "twist",
                               "lean", "wander", "wander_scale"))
        box("枝", "OUTLINER_OB_CURVES", ("branch_length", "crown_spread", "crown_splay",
                                        "gravity", "branch_levels", "children",
                                        "child_length", "slenderness", "side_branches"))
        box("触手の巻き", "FORCE_VORTEX", ("curl", "curl_chance", "curl_region", "tip_tighten"))
        box("根", "CURVE_NCURVE", ("roots", "root_length", "root_flare"))
        box("形状・品質", "MESH_DATA", ("taper_power", "tip_radius", "step_length",
                                     "bevel_resolution"))
        box("見た目", "MATERIAL", ("bark_color", "sheen_color", "bump_strength"))

        b = lay.box()
        b.label(text="地面に散布", icon="PARTICLES")
        col = b.column(align=True)
        for p in ("scatter_count", "scatter_scale_min", "scatter_scale_max", "scatter_margin"):
            col.prop(s, p)
        b.operator(ALIENTREE_OT_scatter.bl_idname, icon="OUTLINER_OB_POINTCLOUD")


def _menu_add(self, context):
    self.layout.operator(ALIENTREE_OT_generate.bl_idname, text="Alien Tree",
                         icon="OUTLINER_OB_CURVES")


classes = (
    AlienTreeSettings,
    ALIENTREE_OT_generate,
    ALIENTREE_OT_randomize,
    ALIENTREE_OT_scatter,
    ALIENTREE_PT_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.alien_tree = PointerProperty(type=AlienTreeSettings)
    bpy.types.VIEW3D_MT_curve_add.append(_menu_add)


def unregister():
    bpy.types.VIEW3D_MT_curve_add.remove(_menu_add)
    del bpy.types.Scene.alien_tree
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

# SPDX-License-Identifier: GPL-3.0-or-later
"""
Susuki Field Ground
-------------------
ススキ草原の「地面だけ」を生成する Blender アドオン。

- なだらかな起伏（高原・河川敷・斜面）
- ススキの株元の小さな盛り上がり（株立ち）
- 踏み分け道（けもの道）と、くぼ地の湿り
- 枯れ草の敷きわら・土・下草が混ざった地表マテリアル
- あとでススキを生やすための密度頂点グループ（susuki_density / grass_density）

使い方:
    1. Edit > Preferences > Add-ons > (右上の▼) Install from Disk... で zip を選択
    2. 3D ビューのサイドバー (N キー) > "Susuki Ground" タブ
    3. プリセットを選んで「地面を生成」
"""

bl_info = {
    "name": "Susuki Field Ground",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Susuki Ground / Add > Mesh > Susuki Ground",
    "description": "ススキ草原の地面（株元の盛り上がり・踏み分け道・枯れ草の地表）を生成",
    "category": "Add Mesh",
}

import math
import random

import bpy
import numpy as np
from mathutils import noise
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
)

OBJ_NAME = "SusukiGround"
MAT_NAME = "SusukiGround_Mat"


# ---------------------------------------------------------------------------
#  数値ユーティリティ
# ---------------------------------------------------------------------------

def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / np.maximum(e1 - e0, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _normalize01(a, lo_pct=1.0, hi_pct=99.0):
    lo, hi = np.percentile(a, [lo_pct, hi_pct])
    return np.clip((a - lo) / max(hi - lo, 1e-9), 0.0, 1.0)


def _blur(grid, passes):
    g = grid
    for _ in range(passes):
        p = np.pad(g, 1, mode="edge")
        g = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + p[1:-1, 1:-1] * 2.0) / 6.0
    return g


def _field(fn, xs, ys, z):
    """mathutils.noise の関数を格子点ごとに評価して numpy 配列で返す。"""
    out = np.empty(xs.size)
    for i in range(xs.size):
        out[i] = fn((xs[i], ys[i], z))
    return out


# ---------------------------------------------------------------------------
#  地形生成
# ---------------------------------------------------------------------------

def _path_polyline(s, rng, size):
    """草原を横切る、ゆるく蛇行した踏み分け道の中心線（メートル座標）。"""
    side = rng.choice((0, 1))
    n = 120
    t = np.linspace(-0.6, 0.6, n) * size
    off = rng.uniform(-300, 300)
    amp = size * 0.12 * s.path_wiggle
    wob = np.array([noise.noise((ti / size * 2.2 + off, 0.3, off * 0.5)) for ti in t]) * amp
    wob += np.array([noise.noise((ti / size * 7.0 + off, 1.7, 0.0)) for ti in t]) * amp * 0.25
    base = rng.uniform(-0.25, 0.25) * size
    if side == 0:
        return np.column_stack((t, base + wob))
    return np.column_stack((base + wob, t))


def _distance_to_polyline(px, py, line):
    d = np.full(px.size, np.inf)
    a = line[:-1]
    b = line[1:]
    for (ax, ay), (bx, by) in zip(a, b):
        vx, vy = bx - ax, by - ay
        ll = vx * vx + vy * vy
        if ll < 1e-12:
            continue
        t = np.clip(((px - ax) * vx + (py - ay) * vy) / ll, 0.0, 1.0)
        dx = px - (ax + t * vx)
        dy = py - (ay + t * vy)
        d = np.minimum(d, dx * dx + dy * dy)
    return np.sqrt(d)


def compute_terrain(s):
    n = s.resolution
    size = s.size
    rng = random.Random(s.seed)

    def off():
        return rng.uniform(-400, 400)

    lin = np.linspace(-0.5, 0.5, n)
    gx, gy = np.meshgrid(lin, lin)
    px = (gx * size).ravel()
    py = (gy * size).ravel()

    # --- なだらかな丘 ---
    f = s.hill_scale / size          # 1/m
    o1, o2, o3, o4, o5, o6 = (off() for _ in range(6))
    hills = _field(lambda p: noise.fractal(p, 1.0, 2.0, 5), px * f + o1, py * f + o1, o2)
    hills = (_normalize01(hills) - 0.5) * s.hill_height

    # 斜面（山の中腹など）
    ang = rng.uniform(0, 2 * math.pi)
    slope = (px * math.cos(ang) + py * math.sin(ang)) * math.tan(math.radians(s.slope))

    # 細かな凹凸（土の起伏）
    micro = _field(lambda p: noise.fractal(p, 0.8, 2.0, 4), px * 0.9 + o3, py * 0.9 + o3, o4)
    micro = (_normalize01(micro) - 0.5) * s.micro_height

    h = hills + slope + micro

    # --- 踏み分け道 ---
    path_mask = np.zeros(px.size)
    if s.path_enabled:
        line = _path_polyline(s, rng, size)
        dist = _distance_to_polyline(px, py, line)
        # 道幅は場所でゆらぐ
        wv = _field(lambda p: noise.noise(p), px * 0.15 + o5, py * 0.15 + o5, o6)
        width = s.path_width * (1.0 + 0.35 * wv)
        path_mask = 1.0 - _smoothstep(width * 0.35, width * 0.75, dist)
        edge = _smoothstep(width * 0.5, width * 0.8, dist) * (1.0 - _smoothstep(width * 0.8, width * 1.3, dist))
        h -= path_mask * s.path_depth
        h += edge * s.path_depth * 0.35      # 道の両脇はわずかに盛り上がる

    # --- 群生の濃淡（ススキが密な所・まばらな所） ---
    o7, o8 = off(), off()
    dens = _field(lambda p: noise.fractal(p, 1.0, 2.0, 3),
                  px * (3.0 / size) + o7, py * (3.0 / size) + o7, o8)
    dens = _smoothstep(1.0 - s.coverage - 0.25, 1.0 - s.coverage + 0.25, _normalize01(dens))
    dens *= (1.0 - path_mask)

    # --- 株元の盛り上がり（株立ち） ---
    clump = np.zeros(px.size)
    spacing = size / (n - 1)
    grid_h = h.reshape(n, n)
    clump_grid = clump.reshape(n, n)
    dens_grid = dens.reshape(n, n)
    count = int(s.clump_density * size * size)
    for _ in range(count):
        cx = rng.uniform(-0.5, 0.5) * size
        cy = rng.uniform(-0.5, 0.5) * size
        ix = int((cx / size + 0.5) * (n - 1))
        iy = int((cy / size + 0.5) * (n - 1))
        if rng.random() > dens_grid[iy, ix]:
            continue
        rad = s.clump_radius * rng.uniform(0.6, 1.5)
        hgt = s.clump_height * rng.uniform(0.5, 1.3) * (rad / s.clump_radius) ** 0.5
        win = int(rad * 2.2 / spacing) + 1
        x0, x1 = max(ix - win, 0), min(ix + win + 1, n)
        y0, y1 = max(iy - win, 0), min(iy + win + 1, n)
        if x0 >= x1 or y0 >= y1:
            continue
        sx = (lin[x0:x1] * size)[None, :]
        sy = (lin[y0:y1] * size)[:, None]
        # 少し楕円・ゆがみのある株
        e = rng.uniform(0.75, 1.25)
        a = rng.uniform(0, math.pi)
        dx = sx - cx
        dy = sy - cy
        u = (dx * math.cos(a) + dy * math.sin(a)) * e
        v = (-dx * math.sin(a) + dy * math.cos(a)) / e
        r = np.sqrt(u * u + v * v) / rad
        mound = np.exp(-(r ** 2) * 2.2)
        # 株の中心はわずかに凹む（枯れた芯）
        mound -= 0.25 * np.exp(-(r ** 2) * 18.0)
        grid_h[y0:y1, x0:x1] += mound * hgt
        clump_grid[y0:y1, x0:x1] = np.maximum(clump_grid[y0:y1, x0:x1], np.exp(-(r ** 2) * 1.2))
    h = grid_h.ravel()
    clump = clump_grid.ravel()

    # --- 仕上げ ---
    h -= np.median(h)
    gh = h.reshape(n, n)
    cav = (gh - _blur(gh, 8)).ravel()
    cav01 = np.clip(0.5 + cav / max(cav.std() * 4.0, 1e-9), 0.0, 1.0)

    # 下草（緑の芝・苔）は道の脇やまばらな場所に
    o9, o10 = off(), off()
    g = _field(lambda p: noise.fractal(p, 1.0, 2.0, 4),
               px * (6.0 / size) + o9, py * (6.0 / size) + o9, o10)
    grass = _smoothstep(1.0 - s.green_amount - 0.15, 1.0 - s.green_amount + 0.15, _normalize01(g))
    grass *= (1.0 - 0.45 * dens) * (1.0 - path_mask)

    # 敷きわら（枯れ草の堆積）は株の周りと群生地に多い
    litter = np.clip(dens * 0.7 + clump * 0.6, 0.0, 1.0) * (1.0 - path_mask)

    susuki_w = np.clip(dens * (0.35 + 0.65 * clump), 0.0, 1.0)

    return {
        "n": n, "x": px, "y": py, "z": h,
        "u": (gx + 0.5).ravel(), "v": (gy + 0.5).ravel(),
        "height01": _normalize01(h),
        "cavity": cav01,
        "path": np.clip(path_mask, 0.0, 1.0),
        "clump": np.clip(clump, 0.0, 1.0),
        "grass": np.clip(grass, 0.0, 1.0),
        "litter": litter,
        "susuki_w": susuki_w,
    }


def build_mesh(data, name):
    n = data["n"]
    verts = np.column_stack((data["x"], data["y"], data["z"])).astype(np.float32)
    idx = np.arange(n * n, dtype=np.int32).reshape(n, n)
    faces = np.column_stack((
        idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel(),
    ))
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(verts))
    mesh.vertices.foreach_set("co", verts.ravel())
    mesh.loops.add(faces.size)
    mesh.loops.foreach_set("vertex_index", faces.ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set("loop_start", np.arange(0, faces.size, 4, dtype=np.int32))
    try:
        mesh.polygons.foreach_set("loop_total", np.full(len(faces), 4, dtype=np.int32))
    except (AttributeError, TypeError, RuntimeError):
        pass
    mesh.update(calc_edges=True)

    uv_layer = mesh.uv_layers.new(name="UVMap")
    uv = np.column_stack((data["u"], data["v"])).astype(np.float32)
    uv_layer.data.foreach_set("uv", uv[faces.ravel()].ravel())

    for key in ("height01", "cavity", "path", "clump", "grass", "litter"):
        attr = mesh.attributes.new("sg_" + key, "FLOAT", "POINT")
        attr.data.foreach_set("value", data[key].astype(np.float32))

    if hasattr(mesh, "shade_smooth"):
        mesh.shade_smooth()
    else:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.validate()
    return mesh


def add_vertex_groups(obj, data):
    """パーティクル（ヘア）や Geometry Nodes の密度に使える頂点グループ。"""
    n_verts = len(obj.data.vertices)
    for name, w in (("susuki_density", data["susuki_w"]), ("grass_density", data["grass"]),
                    ("path", data["path"])):
        vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
        idx = np.arange(n_verts)
        # 同じ重みごとにまとめて add するとかなり速い
        q = np.round(w * 50).astype(np.int32)
        for level in np.unique(q):
            sel = idx[q == level].tolist()
            vg.add(sel, float(level) / 50.0, "REPLACE")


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


def _attr(nt, name, loc):
    a = nt.nodes.new("ShaderNodeAttribute")
    a.attribute_name = name
    a.location = loc
    return a.outputs["Fac"]


def _maprange(nt, inp, loc, fmin, fmax, tmin=0.0, tmax=1.0):
    m = nt.nodes.new("ShaderNodeMapRange")
    m.location = loc
    m.inputs["From Min"].default_value = fmin
    m.inputs["From Max"].default_value = fmax
    m.inputs["To Min"].default_value = tmin
    m.inputs["To Max"].default_value = tmax
    nt.links.new(inp, m.inputs["Value"])
    return m.outputs["Result"]


def _math(nt, op, loc, a, b):
    m = nt.nodes.new("ShaderNodeMath")
    m.operation = op
    m.location = loc
    for i, v in enumerate((a, b)):
        if isinstance(v, (int, float)):
            m.inputs[i].default_value = v
        else:
            nt.links.new(v, m.inputs[i])
    return m.outputs["Value"]


def _rgb(c, k=1.0):
    return (c[0] * k, c[1] * k, c[2] * k, 1.0)


def _straw_layer(nt, vec, loc, cell_scale, blade_scale, offset):
    """
    倒れた枯れ葉の層。ボロノイのセルごとにランダムな向きへ回転させてから
    細長く引き伸ばしたノイズで「葉」を描くので、向きがばらばらになる。
    """
    shift = nt.nodes.new("ShaderNodeMapping")
    shift.location = loc
    shift.inputs["Location"].default_value = (offset, offset * 1.7, offset * 0.3)
    nt.links.new(vec, shift.inputs["Vector"])
    v = shift.outputs["Vector"]

    cells = nt.nodes.new("ShaderNodeTexVoronoi")
    cells.location = (loc[0] + 180, loc[1] + 120)
    cells.inputs["Scale"].default_value = cell_scale
    nt.links.new(v, cells.inputs["Vector"])

    angle = _math(nt, "MULTIPLY", (loc[0] + 360, loc[1] + 120), cells.outputs["Color"], 40.0)
    rot = nt.nodes.new("ShaderNodeVectorRotate")
    rot.location = (loc[0] + 540, loc[1])
    rot.rotation_type = "Z_AXIS"
    nt.links.new(v, rot.inputs["Vector"])
    # セル中心まわりに回す（Position はスケール前の座標）
    center = nt.nodes.new("ShaderNodeVectorMath")
    center.location = (loc[0] + 360, loc[1] - 60)
    center.operation = "DIVIDE"
    center.inputs[1].default_value = (cell_scale, cell_scale, cell_scale)
    nt.links.new(cells.outputs["Position"], center.inputs[0])
    nt.links.new(center.outputs["Vector"], rot.inputs["Center"])
    nt.links.new(angle, rot.inputs["Angle"])

    stretch = nt.nodes.new("ShaderNodeMapping")
    stretch.location = (loc[0] + 720, loc[1])
    stretch.inputs["Scale"].default_value = (blade_scale * 0.035, blade_scale, blade_scale)
    nt.links.new(rot.outputs["Vector"], stretch.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.location = (loc[0] + 900, loc[1])
    nz.inputs["Scale"].default_value = 1.0
    nz.inputs["Detail"].default_value = 1.0
    nt.links.new(stretch.outputs["Vector"], nz.inputs["Vector"])
    return _maprange(nt, nz.outputs["Fac"], (loc[0] + 1080, loc[1]), 0.56, 0.66)


def build_material(s):
    mat = bpy.data.materials.get(MAT_NAME) or bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    mat.diffuse_color = _rgb(s.straw_color, 0.8)
    nt = mat.node_tree
    nt.nodes.clear()
    L = nt.links.new

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (1900, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (1600, 0)
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1700, 0)
    vec = tc.outputs["Object"]

    path = _attr(nt, "sg_path", (-1400, -600))
    clump = _attr(nt, "sg_clump", (-1400, -750))
    grass = _attr(nt, "sg_grass", (-1400, -900))
    litter = _attr(nt, "sg_litter", (-1400, -1050))
    cavity = _attr(nt, "sg_cavity", (-1400, -1200))

    # --- 土 ---
    soil_n = nt.nodes.new("ShaderNodeTexNoise")
    soil_n.location = (-1200, 500)
    soil_n.inputs["Scale"].default_value = 1.5
    soil_n.inputs["Detail"].default_value = 8.0
    L(vec, soil_n.inputs["Vector"])
    soil = _mix(nt, "MIX", (-950, 500), soil_n.outputs["Fac"],
                _rgb(s.soil_color, 0.7), _rgb(s.soil_color, 1.3))
    # 小石・砂粒
    pebble = nt.nodes.new("ShaderNodeTexVoronoi")
    pebble.location = (-1200, 250)
    pebble.inputs["Scale"].default_value = 28.0
    L(vec, pebble.inputs["Vector"])
    peb_mask = _maprange(nt, pebble.outputs["Distance"], (-950, 250), 0.12, 0.05)
    soil = _mix(nt, "MIX", (-700, 450), _math(nt, "MULTIPLY", (-850, 300), peb_mask, 0.6),
                soil, _rgb(s.soil_color, 2.2))

    # 道は踏み固められて明るく乾いた土
    path_col = _mix(nt, "MIX", (-450, 450), soil_n.outputs["Fac"],
                    _rgb(s.path_color, 0.85), _rgb(s.path_color, 1.15))

    # --- 枯れ草（敷きわら）：方向の違う筋を重ねて絡んだ感じに ---
    s1 = _straw_layer(nt, vec, (-2400, -100), 2.2, 55.0, 0.0)
    s2 = _straw_layer(nt, vec, (-2400, -350), 3.1, 70.0, 13.7)
    s3 = _straw_layer(nt, vec, (-2400, -600), 4.3, 45.0, 41.3)
    straw = _math(nt, "MAXIMUM", (-650, -200), _math(nt, "MAXIMUM", (-750, -150), s1, s2), s3)
    straw_var = nt.nodes.new("ShaderNodeTexNoise")
    straw_var.location = (-900, 100)
    straw_var.inputs["Scale"].default_value = 0.6
    straw_var.inputs["Detail"].default_value = 4.0
    L(vec, straw_var.inputs["Vector"])
    straw_base = _mix(nt, "MIX", (-450, 150), straw_var.outputs["Fac"],
                      _rgb(s.straw_color, 0.22), _rgb(s.straw_color, 0.5))   # 下層の朽ちた枯れ草
    straw_col = _mix(nt, "MIX", (-250, 100), straw, straw_base, _rgb(s.straw_color, 0.95))

    # 枯れ草の被覆率：堆積マスク＋ノイズで土が透ける
    cover_n = nt.nodes.new("ShaderNodeTexNoise")
    cover_n.location = (-900, -450)
    cover_n.inputs["Scale"].default_value = 3.0
    cover_n.inputs["Detail"].default_value = 6.0
    L(vec, cover_n.inputs["Vector"])
    cover = _math(nt, "ADD", (-650, -450), _math(nt, "MULTIPLY", (-750, -400), litter, 0.8),
                  _math(nt, "MULTIPLY", (-750, -500),
                        _math(nt, "SUBTRACT", (-850, -550), cover_n.outputs["Fac"], 0.5), 2.0))
    cover = _math(nt, "ADD", (-500, -400), cover, _math(nt, "MULTIPLY", (-600, -350), straw, 0.5))
    cover = _maprange(nt, cover, (-350, -400), 0.25 - s.litter_amount * 0.5,
                      0.6 - s.litter_amount * 0.5)

    col = _mix(nt, "MIX", (0, 300), cover, soil, straw_col)

    # 株元：古い茎の切り株が密集した暗い部分
    stub = nt.nodes.new("ShaderNodeTexVoronoi")
    stub.location = (-450, 700)
    stub.inputs["Scale"].default_value = 60.0
    nt.links.new(vec, stub.inputs["Vector"])
    stub_dot = _maprange(nt, stub.outputs["Distance"], (-250, 700), 0.35, 0.15)
    stub_col = _mix(nt, "MIX", (-50, 650), stub_dot, _rgb(s.soil_color, 0.6), _rgb(s.straw_color, 0.6))
    clump_core = _maprange(nt, clump, (-250, 550), 0.55, 0.9)
    col = _mix(nt, "MIX", (150, 350), clump_core, col, stub_col)

    # --- 下草（緑） ---
    green_n = nt.nodes.new("ShaderNodeTexNoise")
    green_n.location = (-450, -700)
    green_n.inputs["Scale"].default_value = 18.0
    green_n.inputs["Detail"].default_value = 4.0
    L(vec, green_n.inputs["Vector"])
    green_col = _mix(nt, "MIX", (-200, -650), green_n.outputs["Fac"],
                     _rgb(s.green_color, 0.6), _rgb(s.green_color, 1.3))
    green_f = _math(nt, "MULTIPLY", (0, -750), grass,
                    _maprange(nt, green_n.outputs["Fac"], (-200, -800), 0.35, 0.55))
    col = _mix(nt, "MIX", (250, 200), green_f, col, green_col)

    # --- 道 ---
    path_f = _maprange(nt, path, (0, -1000), 0.2, 0.8)
    col = _mix(nt, "MIX", (500, 200), path_f, col, path_col)

    # --- くぼ地の湿り ---
    wet = _maprange(nt, cavity, (300, -1100), 0.45, 0.2, 0.0, s.wetness)
    col = _mix(nt, "MULTIPLY", (750, 200), wet, col, (0.45, 0.42, 0.4, 1.0))
    L(col, bsdf.inputs["Base Color"])

    rough = _maprange(nt, wet, (1000, -300), 0.0, 1.0, 0.92, 0.55)
    L(rough, bsdf.inputs["Roughness"])

    # --- バンプ：枯れ草の筋＋土の粒 ---
    h = _math(nt, "MULTIPLY", (900, -600), straw, cover)
    h = _math(nt, "ADD", (1050, -600), h, _math(nt, "MULTIPLY", (950, -750), peb_mask, 0.4))
    h = _math(nt, "ADD", (1200, -600), h, _math(nt, "MULTIPLY", (1100, -800),
              soil_n.outputs["Fac"], 0.3))
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (1350, -500)
    bump.inputs["Strength"].default_value = s.bump_strength
    bump.inputs["Distance"].default_value = 0.01
    L(h, bump.inputs["Height"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ---------------------------------------------------------------------------
#  雰囲気セット（任意）
# ---------------------------------------------------------------------------

def setup_atmosphere(context, size):
    """秋の夕方の斜光：暖色の低い太陽、青〜橙の空、低いカメラ。"""
    scene = context.scene
    world = bpy.data.worlds.get("SusukiWorld") or bpy.data.worlds.new("SusukiWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (600, 0)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-600, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-400, 0)
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-200, 0)
    els = ramp.color_ramp.elements
    els[0].position = 0.0
    els[0].color = (0.9, 0.55, 0.3, 1.0)        # 地平線の夕焼け
    els[1].position = 0.6
    els[1].color = (0.1, 0.18, 0.4, 1.0)        # 天頂の青
    mid = els.new(0.12)
    mid.color = (0.55, 0.5, 0.48, 1.0)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (300, 0)
    bg.inputs["Strength"].default_value = 0.8
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    sun_data = bpy.data.lights.get("SusukiSun") or bpy.data.lights.new("SusukiSun", "SUN")
    sun_data.energy = 3.0
    sun_data.color = (1.0, 0.8, 0.58)
    sun_data.angle = math.radians(1.5)
    sun = bpy.data.objects.get("SusukiSun") or bpy.data.objects.new("SusukiSun", sun_data)
    if sun.name not in scene.collection.objects:
        scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(74), 0.0, math.radians(110))

    cam_data = bpy.data.cameras.get("SusukiCam") or bpy.data.cameras.new("SusukiCam")
    cam_data.lens = 28
    cam_data.clip_end = size * 4
    cam = bpy.data.objects.get("SusukiCam") or bpy.data.objects.new("SusukiCam", cam_data)
    if cam.name not in scene.collection.objects:
        scene.collection.objects.link(cam)
    ground = bpy.data.objects.get(OBJ_NAME)
    z = 1.6
    if ground is not None:
        hit, loc, _n, _i = ground.ray_cast((0.0, -size * 0.42, 100.0), (0.0, 0.0, -1.0))
        if hit:
            z = loc.z + 1.6
    cam.location = (0.0, -size * 0.42, z)
    cam.rotation_euler = (math.radians(80), 0.0, 0.0)
    scene.camera = cam


# ---------------------------------------------------------------------------
#  プロパティ
# ---------------------------------------------------------------------------

PRESETS = {
    "HIGHLAND": dict(   # 高原のススキ野（なだらかな丘）
        hill_scale=1.5, hill_height=2.5, slope=0.0, micro_height=0.06, coverage=0.75,
        clump_density=0.9, clump_radius=0.35, clump_height=0.06, path_enabled=True,
        green_amount=0.35, litter_amount=0.6, wetness=0.4,
    ),
    "RIVERBANK": dict(  # 河川敷（平坦・下草多め）
        hill_scale=1.2, hill_height=0.6, slope=0.0, micro_height=0.04, coverage=0.6,
        clump_density=0.7, clump_radius=0.4, clump_height=0.06, path_enabled=True,
        green_amount=0.6, litter_amount=0.45, wetness=0.7,
    ),
    "HILLSIDE": dict(   # 山の斜面
        hill_scale=2.0, hill_height=2.0, slope=14.0, micro_height=0.07, coverage=0.85,
        clump_density=1.1, clump_radius=0.32, clump_height=0.07, path_enabled=True,
        green_amount=0.25, litter_amount=0.7, wetness=0.3,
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
            print("Susuki Ground auto update failed:", exc)


class SusukiGroundSettings(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="プリセット",
        items=[
            ("HIGHLAND", "高原", "なだらかな丘のススキ野"),
            ("RIVERBANK", "河川敷", "平坦で下草の多い地面"),
            ("HILLSIDE", "山の斜面", "傾斜地のススキ原"),
            ("CUSTOM", "カスタム", "手動で調整"),
        ],
        default="HIGHLAND",
        update=_apply_preset,
    )
    seed: IntProperty(name="シード", default=3, min=0, update=_auto)
    resolution: IntProperty(name="解像度", default=400, min=32, max=1500,
                            description="一辺の頂点数", update=_auto)
    size: FloatProperty(name="サイズ", default=40.0, min=1.0, unit="LENGTH", update=_auto)

    hill_scale: FloatProperty(name="丘の細かさ", default=1.5, min=0.1, max=20.0, update=_auto)
    hill_height: FloatProperty(name="丘の高さ", default=2.5, min=0.0, unit="LENGTH", update=_auto)
    slope: FloatProperty(name="斜面の傾き(°)", default=0.0, min=0.0, max=40.0, update=_auto)
    micro_height: FloatProperty(name="土の凹凸", default=0.06, min=0.0, unit="LENGTH", update=_auto)

    coverage: FloatProperty(name="群生の広さ", default=0.75, min=0.0, max=1.0, subtype="FACTOR",
                            description="ススキが茂る領域の割合（株元の盛り上がり・枯れ草が増える）",
                            update=_auto)
    clump_density: FloatProperty(name="株の密度(/㎡)", default=0.9, min=0.0, max=6.0, update=_auto)
    clump_radius: FloatProperty(name="株の大きさ", default=0.35, min=0.05, max=2.0, unit="LENGTH",
                                update=_auto)
    clump_height: FloatProperty(name="株元の盛り上がり", default=0.06, min=0.0, max=1.0,
                                unit="LENGTH", update=_auto)

    path_enabled: BoolProperty(name="踏み分け道", default=True, update=_auto)
    path_width: FloatProperty(name="道幅", default=1.0, min=0.2, max=6.0, unit="LENGTH", update=_auto)
    path_depth: FloatProperty(name="道のくぼみ", default=0.08, min=0.0, max=1.0, unit="LENGTH",
                              update=_auto)
    path_wiggle: FloatProperty(name="道の蛇行", default=1.0, min=0.0, max=3.0, update=_auto)

    green_amount: FloatProperty(name="下草（緑）", default=0.35, min=0.0, max=1.0,
                                subtype="FACTOR", update=_auto)
    litter_amount: FloatProperty(name="枯れ草の量", default=0.6, min=0.0, max=1.0,
                                 subtype="FACTOR", update=_auto)
    wetness: FloatProperty(name="くぼ地の湿り", default=0.4, min=0.0, max=1.0,
                           subtype="FACTOR", update=_auto)

    soil_color: FloatVectorProperty(name="土の色", subtype="COLOR", size=3, min=0.0, max=1.0,
                                    default=(0.08, 0.05, 0.028), update=_auto)
    path_color: FloatVectorProperty(name="道の色", subtype="COLOR", size=3, min=0.0, max=1.0,
                                    default=(0.19, 0.13, 0.08), update=_auto)
    straw_color: FloatVectorProperty(name="枯れ草の色", subtype="COLOR", size=3, min=0.0, max=1.0,
                                     default=(0.46, 0.31, 0.14), update=_auto)
    green_color: FloatVectorProperty(name="下草の色", subtype="COLOR", size=3, min=0.0, max=1.0,
                                     default=(0.09, 0.13, 0.04), update=_auto)
    bump_strength: FloatProperty(name="バンプ強度", default=0.3, min=0.0, max=1.0,
                                 subtype="FACTOR", update=_auto)

    replace_existing: BoolProperty(name="既存の地面を置き換え", default=True)
    auto_update: BoolProperty(name="自動更新", default=False,
                              description="値を変えるたびに再生成（解像度を下げて使うと快適）")


# ---------------------------------------------------------------------------
#  生成本体
# ---------------------------------------------------------------------------

def generate(context, s, keep_selection=False):
    data = compute_terrain(s)
    mesh = build_mesh(data, OBJ_NAME)
    mesh.materials.append(build_material(s))

    obj = bpy.data.objects.get(OBJ_NAME) if s.replace_existing else None
    if obj is not None and obj.type == "MESH":
        old = obj.data
        obj.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    else:
        obj = bpy.data.objects.new(OBJ_NAME, mesh)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
    add_vertex_groups(obj, data)
    if not keep_selection:
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
    return obj


class SUSUKIGROUND_OT_generate(bpy.types.Operator):
    bl_idname = "susuki_ground.generate"
    bl_label = "地面を生成"
    bl_description = "ススキ草原の地面を生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = generate(context, context.scene.susuki_ground)
        self.report({"INFO"}, f"{obj.name}: {len(obj.data.vertices):,} 頂点")
        return {"FINISHED"}


class SUSUKIGROUND_OT_randomize(bpy.types.Operator):
    bl_idname = "susuki_ground.randomize"
    bl_label = "ランダム"
    bl_description = "シードを変えて再生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.susuki_ground
        s["_lock"] = True
        s.seed = random.randint(0, 99999)
        s["_lock"] = False
        generate(context, s)
        return {"FINISHED"}


class SUSUKIGROUND_OT_atmosphere(bpy.types.Operator):
    bl_idname = "susuki_ground.atmosphere"
    bl_label = "夕暮れの光をセット"
    bl_description = "秋の夕方の斜光・空・低いカメラを配置"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        setup_atmosphere(context, context.scene.susuki_ground.size)
        return {"FINISHED"}


class SUSUKIGROUND_PT_panel(bpy.types.Panel):
    bl_label = "Susuki Ground"
    bl_idname = "SUSUKIGROUND_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Susuki Ground"

    def draw(self, context):
        s = context.scene.susuki_ground
        lay = self.layout
        lay.prop(s, "preset")
        row = lay.row(align=True)
        row.scale_y = 1.5
        row.operator(SUSUKIGROUND_OT_generate.bl_idname, icon="WORLD")
        row.operator(SUSUKIGROUND_OT_randomize.bl_idname, icon="FILE_REFRESH", text="")
        lay.prop(s, "auto_update")
        lay.prop(s, "replace_existing")

        def box(title, icon, props):
            b = lay.box()
            b.label(text=title, icon=icon)
            col = b.column(align=True)
            for p in props:
                col.prop(s, p)

        box("全体", "MESH_GRID", ("seed", "resolution", "size"))
        box("起伏", "RNDCURVE", ("hill_scale", "hill_height", "slope", "micro_height"))
        box("ススキの株元", "OUTLINER_OB_POINTCLOUD",
            ("coverage", "clump_density", "clump_radius", "clump_height"))
        box("踏み分け道", "CURVE_PATH", ("path_enabled", "path_width", "path_depth", "path_wiggle"))
        box("地表", "MATERIAL", ("litter_amount", "green_amount", "wetness", "bump_strength"))
        box("色", "COLOR", ("soil_color", "path_color", "straw_color", "green_color"))
        lay.operator(SUSUKIGROUND_OT_atmosphere.bl_idname, icon="LIGHT_SUN")
        lay.label(text="頂点グループ susuki_density をススキの密度に使えます", icon="INFO")


def _menu_add(self, context):
    self.layout.operator(SUSUKIGROUND_OT_generate.bl_idname, text="Susuki Ground", icon="WORLD")


classes = (
    SusukiGroundSettings,
    SUSUKIGROUND_OT_generate,
    SUSUKIGROUND_OT_randomize,
    SUSUKIGROUND_OT_atmosphere,
    SUSUKIGROUND_PT_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.susuki_ground = PointerProperty(type=SusukiGroundSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(_menu_add)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(_menu_add)
    del bpy.types.Scene.susuki_ground
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

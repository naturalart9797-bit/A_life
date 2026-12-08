# SPDX-License-Identifier: GPL-3.0-or-later
"""
Alien Ground Generator
----------------------
暗く荒涼とした異星の地面（ひび割れた台地・地を這う筋状の根・クレーター）を
ワンクリックで生成する Blender アドオン。

使い方:
    1. Edit > Preferences > Add-ons > (右上の▼) Install from Disk... でこのファイルを選択
    2. 3D ビューのサイドバー (N キー) > "Alien Ground" タブ
    3. プリセットを選んで「地面を生成」
"""

bl_info = {
    "name": "Alien Ground Generator",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Alien Ground / Add > Mesh > Alien Ground",
    "description": "ダークな異星の地形（ひび割れ・筋状の根・クレーター）を生成",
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
    IntProperty,
    PointerProperty,
)

OBJ_NAME = "AlienGround"
MAT_NAME = "AlienGround_Mat"


# ---------------------------------------------------------------------------
#  数値ユーティリティ
# ---------------------------------------------------------------------------

def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / max(e1 - e0, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _normalize01(a, lo_pct=1.0, hi_pct=99.0):
    lo, hi = np.percentile(a, [lo_pct, hi_pct])
    return np.clip((a - lo) / max(hi - lo, 1e-9), 0.0, 1.0)


def _standardize(a):
    return (a - a.mean()) / max(a.std(), 1e-9)


def _blur(grid, passes):
    g = grid
    for _ in range(passes):
        p = np.pad(g, 1, mode="edge")
        g = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + p[1:-1, 1:-1] * 2.0) / 6.0
    return g


# ---------------------------------------------------------------------------
#  地形生成
# ---------------------------------------------------------------------------

def compute_terrain(s):
    """Scene の設定 s から高さと各種マスクを計算して返す。"""
    n = s.resolution
    size = s.size
    rng = random.Random(s.seed)

    def off():
        return (rng.uniform(-300, 300), rng.uniform(-300, 300), rng.uniform(-300, 300))

    o_warp, o_base, o_ridge, o_va, o_vb, o_vm, o_crack, o_det, o_warp2 = (off() for _ in range(9))

    lin = np.linspace(-0.5, 0.5, n)
    gx, gy = np.meshgrid(lin, lin)          # gy: 行 (Y), gx: 列 (X)
    qx = (gx * 4.0 * s.noise_scale).ravel()
    qy = (gy * 4.0 * s.noise_scale).ravel()

    count = n * n
    base = np.empty(count)
    ridge = np.empty(count)
    vein_a = np.empty(count)
    vein_b = np.empty(count)
    vein_m = np.empty(count)
    crack = np.empty(count)
    detail = np.empty(count)

    warp = s.warp
    vs = s.vein_scale
    cs = s.crack_scale
    nz_vec = noise.noise_vector
    nz = noise.noise
    fractal = noise.fractal
    ridged = noise.ridged_multi_fractal
    voronoi = noise.voronoi

    for i in range(count):
        x = qx[i]
        y = qy[i]
        # ドメインワープ（有機的にうねらせる）
        w = nz_vec((x * 0.45 + o_warp[0], y * 0.45 + o_warp[1], o_warp[2]))
        wx = x + w[0] * warp
        wy = y + w[1] * warp

        base[i] = fractal((wx * 0.6 + o_base[0], wy * 0.6 + o_base[1], o_base[2]), 0.9, 2.0, 6)
        ridge[i] = ridged((wx * 1.3 + o_ridge[0], wy * 1.3 + o_ridge[1], o_ridge[2]),
                          1.0, 2.1, 6, 1.0, 2.0)

        # 筋状の根：ゼロ交差線を太らせてチューブにする。さらに強くワープさせて絡ませる
        w2 = nz_vec((x * 1.1 + o_warp2[0], y * 1.1 + o_warp2[1], o_warp2[2]))
        vx = wx + w2[0] * warp * 0.6
        vy = wy + w2[1] * warp * 0.6
        vein_a[i] = nz((vx * vs + o_va[0], vy * vs + o_va[1], o_va[2]), noise_basis="PERLIN_NEW")
        vein_b[i] = nz((vx * vs * 2.4 + o_vb[0], vy * vs * 2.4 + o_vb[1], o_vb[2]),
                       noise_basis="PERLIN_NEW")
        vein_m[i] = fractal((x * 0.5 + o_vm[0], y * 0.5 + o_vm[1], o_vm[2]), 1.0, 2.0, 3)

        d, _pts = voronoi((wx * cs + o_crack[0], wy * cs + o_crack[1], o_crack[2]))
        crack[i] = d[1] - d[0]

        detail[i] = fractal((x * 14.0 + o_det[0], y * 14.0 + o_det[1], o_det[2]), 0.7, 2.0, 5)

    # --- 大地形 ---------------------------------------------------------------
    base01 = _normalize01(base)
    ridge01 = _normalize01(ridge)
    h = base01 * s.base_height + (ridge01 ** 1.6) * s.ridge_height

    # 段丘（地層の段差）
    if s.terrace_amount > 0.0 and s.terrace_steps > 0:
        hmax = max(h.max(), 1e-6)
        hn = h / hmax * s.terrace_steps
        fl = np.floor(hn)
        fr = hn - fl
        stepped = (fl + fr ** s.terrace_sharpness) / s.terrace_steps * hmax
        h = h + (stepped - h) * s.terrace_amount

    # 細かな凹凸
    h += (_normalize01(detail) - 0.5) * s.roughness

    # --- ひび割れ -------------------------------------------------------------
    # F2-F1 をおおよそメートルに換算し、幅は最低でも数頂点分を確保
    cell_m = size / (4.0 * s.noise_scale * s.crack_scale)
    crack_m = crack * cell_m
    width_m = max(s.crack_width, (size / (n - 1)) * 2.5)
    jitter = 0.6 + 0.8 * _normalize01(detail)
    groove = 1.0 - _smoothstep(0.0, width_m, crack_m)
    groove = _blur((groove * jitter.clip(0.0, 1.0)).reshape(n, n), 1).ravel()
    h -= groove * s.crack_depth

    # --- クレーター -----------------------------------------------------------
    px = (gx * size).ravel()
    py = (gy * size).ravel()
    crater_mask = np.zeros(count)
    for _ in range(s.crater_count):
        cx = rng.uniform(-0.45, 0.45) * size
        cy = rng.uniform(-0.45, 0.45) * size
        rad = rng.uniform(0.03, 0.11) * size * s.crater_size
        depth = rad * rng.uniform(0.25, 0.45) * s.crater_depth
        r = np.sqrt((px - cx) ** 2 + (py - cy) ** 2) / rad
        bowl = np.where(r < 1.0, -(1.0 - r * r) * depth, 0.0)
        rim = np.exp(-((r - 1.0) / 0.22) ** 2) * depth * 0.45
        h += bowl + rim
        crater_mask = np.maximum(crater_mask, np.clip(1.0 - r, 0.0, 1.0))

    # --- 筋状の根（地表に乗る） -----------------------------------------------
    density = _smoothstep(1.0 - s.vein_coverage - 0.15, 1.0 - s.vein_coverage + 0.15,
                          _normalize01(vein_m))
    # ノイズのゼロ交差線までの距離（メートル）を |n| / |∇n| で近似 → 太さが均一なチューブ
    spacing = size / (n - 1)

    def line_distance(field):
        g = field.reshape(n, n)
        dy, dx = np.gradient(g)
        grad = np.sqrt(dx * dx + dy * dy).ravel()
        return np.abs(field) / np.maximum(grad, 1e-6) * spacing

    taper = 0.45 + 0.75 * _normalize01(vein_m)          # 太い幹と細い枝
    rad_a = s.vein_width * taper
    rad_b = s.vein_width * 0.45 * taper
    ta = np.clip(1.0 - line_distance(vein_a) / rad_a, 0.0, 1.0)
    tb = np.clip(1.0 - line_distance(vein_b) / rad_b, 0.0, 1.0)
    tube_a = np.sqrt(ta * (2.0 - ta)) * taper           # 円形断面
    tube_b = np.sqrt(tb * (2.0 - tb)) * taper * 0.5
    veins = np.maximum(tube_a, tube_b) * density
    veins = _blur(veins.reshape(n, n), 1).ravel()       # エイリアシング除去
    # 根は地面の凹みに沿って少し沈み込むように
    h += veins * s.vein_height

    # --- 仕上げ ---------------------------------------------------------------
    h -= np.median(h)
    grid_h = h.reshape(n, n)
    cav = (grid_h - _blur(grid_h, 6)).ravel()
    cav01 = np.clip(0.5 + cav / max(cav.std() * 4.0, 1e-9), 0.0, 1.0)

    return {
        "n": n,
        "x": px,
        "y": py,
        "z": h,
        "u": (gx + 0.5).ravel(),
        "v": (gy + 0.5).ravel(),
        "vein": np.clip(veins, 0.0, 1.0),
        "crack": np.clip(groove, 0.0, 1.0),
        "height01": _normalize01(h),
        "cavity": cav01,
        "crater": crater_mask,
    }


def build_mesh(data, name):
    n = data["n"]
    verts = np.column_stack((data["x"], data["y"], data["z"])).astype(np.float32)

    idx = np.arange(n * n, dtype=np.int32).reshape(n, n)
    faces = np.column_stack((
        idx[:-1, :-1].ravel(),
        idx[:-1, 1:].ravel(),
        idx[1:, 1:].ravel(),
        idx[1:, :-1].ravel(),
    ))

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(verts))
    mesh.vertices.foreach_set("co", verts.ravel())
    mesh.loops.add(faces.size)
    mesh.loops.foreach_set("vertex_index", faces.ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set("loop_start", np.arange(0, faces.size, 4, dtype=np.int32))
    try:  # Blender 3.x 互換（4.x では loop_start だけで良い）
        mesh.polygons.foreach_set("loop_total", np.full(len(faces), 4, dtype=np.int32))
    except (AttributeError, TypeError, RuntimeError):
        pass
    mesh.update(calc_edges=True)

    uv_layer = mesh.uv_layers.new(name="UVMap")
    uv = np.column_stack((data["u"], data["v"])).astype(np.float32)
    uv_layer.data.foreach_set("uv", uv[faces.ravel()].ravel())

    for key in ("vein", "crack", "height01", "cavity", "crater"):
        attr = mesh.attributes.new("ag_" + key, "FLOAT", "POINT")
        attr.data.foreach_set("value", data[key].astype(np.float32))

    if hasattr(mesh, "shade_smooth"):
        mesh.shade_smooth()
    else:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.validate()
    return mesh


# ---------------------------------------------------------------------------
#  マテリアル
# ---------------------------------------------------------------------------

def _sock(sockets, name, stype=None):
    for sk in sockets:
        if sk.name == name and (stype is None or sk.type == stype):
            return sk
    raise KeyError(name)


def _mix(nt, blend, loc, fac=None, a=None, b=None):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = "RGBA"
    m.blend_type = blend
    m.location = loc
    f = _sock(m.inputs, "Factor", "VALUE")
    if isinstance(fac, (int, float)):
        f.default_value = fac
    elif fac is not None:
        nt.links.new(fac, f)
    for name, val in (("A", a), ("B", b)):
        s = _sock(m.inputs, name, "RGBA")
        if isinstance(val, tuple):
            s.default_value = val
        elif val is not None:
            nt.links.new(val, s)
    return _sock(m.outputs, "Result", "RGBA")


def _attr(nt, name, loc):
    a = nt.nodes.new("ShaderNodeAttribute")
    a.attribute_name = name
    a.location = loc
    return a.outputs["Fac"]


def _ramp(nt, inp, loc, stops):
    r = nt.nodes.new("ShaderNodeValToRGB")
    r.location = loc
    els = r.color_ramp.elements
    while len(els) > len(stops):
        els.remove(els[-1])
    while len(els) < len(stops):
        els.new(0.5)
    for el, (pos, col) in zip(els, stops):
        el.position = pos
        el.color = col
    nt.links.new(inp, r.inputs["Fac"])
    return r


def build_material(s):
    mat = bpy.data.materials.get(MAT_NAME) or bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    mat.diffuse_color = (0.03, 0.035, 0.028, 1.0)
    nt = mat.node_tree
    nt.nodes.clear()
    L = nt.links.new

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (1600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (1300, 0)
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1400, 0)
    obj_co = tc.outputs["Object"]

    # 土のムラ
    soil_n = nt.nodes.new("ShaderNodeTexNoise")
    soil_n.location = (-1150, 300)
    soil_n.inputs["Scale"].default_value = 0.35
    soil_n.inputs["Detail"].default_value = 10.0
    soil_n.inputs["Roughness"].default_value = 0.62
    L(obj_co, soil_n.inputs["Vector"])

    dark = s.ground_color
    tint = s.accent_color
    soil = _ramp(nt, soil_n.outputs["Fac"], (-900, 300), [
        (0.35, (dark[0] * 0.5, dark[1] * 0.5, dark[2] * 0.5, 1.0)),
        (0.55, (dark[0], dark[1], dark[2], 1.0)),
        (0.75, (dark[0] * 2.2, dark[1] * 2.0, dark[2] * 1.6, 1.0)),
    ]).outputs["Color"]

    # 高いところに積もる乾いた塵
    height = _attr(nt, "ag_height01", (-1150, -50))
    dust_mask = nt.nodes.new("ShaderNodeMapRange")
    dust_mask.location = (-900, -50)
    dust_mask.inputs["From Min"].default_value = 0.55
    dust_mask.inputs["From Max"].default_value = 1.0
    L(height, dust_mask.inputs["Value"])
    dust_col = (dark[0] * 3.5 + 0.02, dark[1] * 3.5 + 0.022, dark[2] * 3.0 + 0.012, 1.0)
    col = _mix(nt, "MIX", (-650, 200), dust_mask.outputs["Result"], soil, dust_col)

    # 凹みを暗く（AO 的）
    cav = _attr(nt, "ag_cavity", (-1150, -250))
    cav_r = _ramp(nt, cav, (-900, -250), [(0.2, (0.25, 0.25, 0.25, 1)), (0.55, (1, 1, 1, 1))])
    col = _mix(nt, "MULTIPLY", (-400, 150), 1.0, col, cav_r.outputs["Color"])

    # ひび割れの奥にうっすら病的な緑
    crack = _attr(nt, "ag_crack", (-1150, -450))
    col = _mix(nt, "MIX", (-150, 100), crack, col, (tint[0], tint[1], tint[2], 1.0))

    # 筋状の根：黒く、ぬめり、繊維の縞
    vein = _attr(nt, "ag_vein", (-1150, -650))
    vein_mask = nt.nodes.new("ShaderNodeMapRange")
    vein_mask.location = (-900, -650)
    vein_mask.inputs["From Min"].default_value = 0.02
    vein_mask.inputs["From Max"].default_value = 0.25
    L(vein, vein_mask.inputs["Value"])
    vmask = vein_mask.outputs["Result"]

    fiber = nt.nodes.new("ShaderNodeTexWave")
    fiber.location = (-650, -700)
    fiber.wave_type = "BANDS"
    fiber.bands_direction = "DIAGONAL"
    fiber.inputs["Scale"].default_value = 18.0
    fiber.inputs["Distortion"].default_value = 14.0
    fiber.inputs["Detail"].default_value = 6.0
    fiber.inputs["Detail Scale"].default_value = 1.5
    L(obj_co, fiber.inputs["Vector"])
    vein_col = _mix(nt, "MIX", (-400, -650), fiber.outputs["Fac"],
                    (0.004, 0.005, 0.004, 1.0), (0.03, 0.032, 0.025, 1.0))
    col = _mix(nt, "MIX", (100, 0), vmask, col, vein_col)

    L(col, bsdf.inputs["Base Color"])

    # 粗さ：地面はマット、根は湿った艶
    rough = nt.nodes.new("ShaderNodeMapRange")
    rough.location = (100, -300)
    rough.inputs["To Min"].default_value = 0.88
    rough.inputs["To Max"].default_value = 0.5
    L(vmask, rough.inputs["Value"])
    L(rough.outputs["Result"], bsdf.inputs["Roughness"])

    # 微細バンプ：砂礫 + 微小なひび + 繊維
    grit = nt.nodes.new("ShaderNodeTexNoise")
    grit.location = (-650, -950)
    grit.inputs["Scale"].default_value = 25.0
    grit.inputs["Detail"].default_value = 12.0
    grit.inputs["Roughness"].default_value = 0.7
    L(obj_co, grit.inputs["Vector"])

    micro = nt.nodes.new("ShaderNodeTexVoronoi")
    micro.location = (-650, -1200)
    micro.feature = "DISTANCE_TO_EDGE"
    micro.inputs["Scale"].default_value = 3.0
    L(obj_co, micro.inputs["Vector"])
    micro_r = _ramp(nt, micro.outputs["Distance"], (-400, -1200),
                    [(0.0, (0, 0, 0, 1)), (0.04, (1, 1, 1, 1))])

    bump_col = _mix(nt, "MULTIPLY", (-150, -1000), 1.0, grit.outputs["Color"], micro_r.outputs["Color"])
    bump_col = _mix(nt, "MIX", (100, -1000), vmask, bump_col, fiber.outputs["Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (1000, -500)
    bump.inputs["Strength"].default_value = s.bump_strength
    bump.inputs["Distance"].default_value = 0.05
    L(bump_col, bump.inputs["Height"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ---------------------------------------------------------------------------
#  雰囲気セット（任意）
# ---------------------------------------------------------------------------

def setup_atmosphere(context, size):
    scene = context.scene
    world = scene.world or bpy.data.worlds.new("AlienWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (600, 0)
    # 地平線がぼんやり明るく、天頂は暗い空
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-600, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-400, 0)
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    sky = _ramp(nt, sep.outputs["Z"], (-200, 0), [
        (0.0, (0.03, 0.04, 0.03, 1.0)),
        (0.5, (0.22, 0.28, 0.19, 1.0)),
        (0.62, (0.06, 0.085, 0.065, 1.0)),
        (1.0, (0.006, 0.009, 0.008, 1.0)),
    ])
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (300, 0)
    bg.inputs["Strength"].default_value = 1.0
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # 霧は地形を囲む箱で表現（ワールドボリュームは空と太陽光を遮ってしまうため）
    fog_mat = bpy.data.materials.get("AlienFog_Mat") or bpy.data.materials.new("AlienFog_Mat")
    fog_mat.use_nodes = True
    fnt = fog_mat.node_tree
    fnt.nodes.clear()
    fout = fnt.nodes.new("ShaderNodeOutputMaterial")
    fout.location = (300, 0)
    vol = fnt.nodes.new("ShaderNodeVolumePrincipled")
    vol.inputs["Color"].default_value = (0.5, 0.62, 0.5, 1.0)
    vol.inputs["Density"].default_value = 0.35 / size
    vol.inputs["Anisotropy"].default_value = 0.35
    fnt.links.new(vol.outputs["Volume"], fout.inputs["Volume"])

    fog = bpy.data.objects.get("AlienFog")
    if fog is None:
        import bmesh
        me = bpy.data.meshes.new("AlienFog")
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bm.to_mesh(me)
        bm.free()
        fog = bpy.data.objects.new("AlienFog", me)
        scene.collection.objects.link(fog)
    fog.data.materials.clear()
    fog.data.materials.append(fog_mat)
    fog.display_type = "WIRE"
    fog.hide_select = True
    fog.location = (0.0, 0.0, size * 0.12)
    fog.scale = (size * 1.2, size * 1.2, size * 0.36)

    # 逆光気味の鈍い緑がかった太陽
    sun_data = bpy.data.lights.get("AlienSun") or bpy.data.lights.new("AlienSun", "SUN")
    sun_data.energy = 3.0
    sun_data.color = (0.75, 0.9, 0.7)
    sun_data.angle = math.radians(8)
    sun = bpy.data.objects.get("AlienSun") or bpy.data.objects.new("AlienSun", sun_data)
    if sun.name not in scene.collection.objects:
        scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(80), 0.0, math.radians(200))

    # 低い視点のカメラ
    cam_data = bpy.data.cameras.get("AlienCam") or bpy.data.cameras.new("AlienCam")
    cam_data.lens = 24
    cam_data.clip_end = size * 4
    cam = bpy.data.objects.get("AlienCam") or bpy.data.objects.new("AlienCam", cam_data)
    if cam.name not in scene.collection.objects:
        scene.collection.objects.link(cam)
    cam.location = (0.0, -size * 0.47, size * 0.11)
    cam.rotation_euler = (math.radians(78), 0.0, 0.0)
    scene.camera = cam

    if hasattr(scene, "view_settings"):
        try:
            scene.view_settings.look = "AgX - High Contrast"
        except TypeError:
            pass


# ---------------------------------------------------------------------------
#  プロパティ
# ---------------------------------------------------------------------------

PRESETS = {
    "WASTELAND": dict(
        noise_scale=0.6, warp=1.1, base_height=2.2, ridge_height=0.8, terrace_amount=0.4,
        terrace_steps=7, crack_scale=2.2, crack_depth=0.45, vein_coverage=0.5, vein_scale=1.2,
        vein_height=0.8, vein_width=0.9, crater_count=2, roughness=0.25,
    ),
    "SINEW": dict(
        noise_scale=0.8, warp=1.4, base_height=1.5, ridge_height=1.0, terrace_amount=0.2,
        terrace_steps=5, crack_scale=3.0, crack_depth=0.25, vein_coverage=0.9, vein_scale=1.5,
        vein_height=1.0, vein_width=1.1, crater_count=0, roughness=0.2,
    ),
    "CRACKED": dict(
        noise_scale=1.2, warp=0.5, base_height=2.0, ridge_height=0.8, terrace_amount=0.85,
        terrace_steps=9, crack_scale=1.6, crack_depth=0.9, vein_coverage=0.3, vein_scale=1.0,
        vein_height=0.6, vein_width=0.6, crater_count=1, roughness=0.25,
    ),
    "CRATERS": dict(
        noise_scale=1.0, warp=0.7, base_height=1.4, ridge_height=1.0, terrace_amount=0.3,
        terrace_steps=6, crack_scale=2.6, crack_depth=0.35, vein_coverage=0.45, vein_scale=1.2,
        vein_height=0.7, vein_width=0.7, crater_count=8, roughness=0.25,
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
            print("Alien Ground auto update failed:", exc)


class AlienGroundSettings(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="プリセット",
        items=[
            ("WASTELAND", "荒野", "ひび割れた台地と絡む根（参考画像寄り）"),
            ("SINEW", "筋の原野", "地面を覆う筋状の根"),
            ("CRACKED", "割れた段丘", "段丘状の地層と深い亀裂"),
            ("CRATERS", "クレーター", "衝突痕の多い地面"),
            ("CUSTOM", "カスタム", "手動で調整"),
        ],
        default="WASTELAND",
        update=_apply_preset,
    )
    seed: IntProperty(name="シード", default=7, min=0, update=_auto)
    resolution: IntProperty(name="解像度", default=300, min=32, max=1500,
                            description="一辺の頂点数（大きいほど精細・重い）", update=_auto)
    size: FloatProperty(name="サイズ", default=60.0, min=1.0, unit="LENGTH", update=_auto)
    noise_scale: FloatProperty(name="地形スケール", default=0.6, min=0.05, max=10.0,
                               description="大きいほど起伏が細かくなる", update=_auto)
    warp: FloatProperty(name="うねり", default=1.1, min=0.0, max=4.0, update=_auto)

    base_height: FloatProperty(name="起伏の高さ", default=2.2, min=0.0, unit="LENGTH", update=_auto)
    ridge_height: FloatProperty(name="尾根の高さ", default=0.8, min=0.0, unit="LENGTH", update=_auto)
    roughness: FloatProperty(name="ざらつき", default=0.25, min=0.0, unit="LENGTH", update=_auto)

    terrace_amount: FloatProperty(name="段丘の強さ", default=0.4, min=0.0, max=1.0,
                                  subtype="FACTOR", update=_auto)
    terrace_steps: IntProperty(name="段数", default=7, min=1, max=40, update=_auto)
    terrace_sharpness: FloatProperty(name="段の鋭さ", default=3.0, min=1.0, max=12.0, update=_auto)

    crack_scale: FloatProperty(name="ひびの密度", default=2.2, min=0.2, max=30.0, update=_auto)
    crack_width: FloatProperty(name="ひびの幅", default=0.5, min=0.01, max=10.0, unit="LENGTH",
                              update=_auto)
    crack_depth: FloatProperty(name="ひびの深さ", default=0.45, min=0.0, unit="LENGTH", update=_auto)

    vein_coverage: FloatProperty(name="根の量", default=0.5, min=0.0, max=1.0,
                                 subtype="FACTOR", update=_auto)
    vein_scale: FloatProperty(name="根の密度", default=1.2, min=0.1, max=20.0, update=_auto)
    vein_width: FloatProperty(name="根の太さ", default=0.9, min=0.05, max=20.0, unit="LENGTH",
                             description="根の半径（解像度が低いと細い根はギザつく）", update=_auto)
    vein_height: FloatProperty(name="根の盛り上がり", default=0.8, min=0.0, unit="LENGTH", update=_auto)

    crater_count: IntProperty(name="クレーター数", default=2, min=0, max=60, update=_auto)
    crater_size: FloatProperty(name="クレーターの大きさ", default=1.0, min=0.1, max=5.0, update=_auto)
    crater_depth: FloatProperty(name="クレーターの深さ", default=1.0, min=0.0, max=5.0, update=_auto)

    ground_color: bpy.props.FloatVectorProperty(
        name="地面の色", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.022, 0.025, 0.019), update=_auto)
    accent_color: bpy.props.FloatVectorProperty(
        name="亀裂の色", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.045, 0.07, 0.035), update=_auto)
    bump_strength: FloatProperty(name="バンプ強度", default=0.35, min=0.0, max=1.0,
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
    mat = build_material(s)
    mesh.materials.append(mat)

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
    if not keep_selection:
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
    return obj


class ALIENGROUND_OT_generate(bpy.types.Operator):
    bl_idname = "alien_ground.generate"
    bl_label = "地面を生成"
    bl_description = "設定に従って異星の地面を生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.alien_ground
        obj = generate(context, s)
        self.report({"INFO"}, f"{obj.name}: {len(obj.data.vertices):,} 頂点")
        return {"FINISHED"}


class ALIENGROUND_OT_randomize(bpy.types.Operator):
    bl_idname = "alien_ground.randomize"
    bl_label = "ランダム"
    bl_description = "シードを変えて再生成"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.alien_ground
        s["_lock"] = True
        s.seed = random.randint(0, 99999)
        s["_lock"] = False
        generate(context, s)
        return {"FINISHED"}


class ALIENGROUND_OT_atmosphere(bpy.types.Operator):
    bl_idname = "alien_ground.atmosphere"
    bl_label = "雰囲気をセット"
    bl_description = "暗い緑の霧ワールド・逆光の太陽・低いカメラを配置"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        setup_atmosphere(context, context.scene.alien_ground.size)
        return {"FINISHED"}


class ALIENGROUND_PT_panel(bpy.types.Panel):
    bl_label = "Alien Ground"
    bl_idname = "ALIENGROUND_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Alien Ground"

    def draw(self, context):
        s = context.scene.alien_ground
        lay = self.layout
        lay.prop(s, "preset")
        row = lay.row(align=True)
        row.scale_y = 1.5
        row.operator(ALIENGROUND_OT_generate.bl_idname, icon="WORLD")
        row.operator(ALIENGROUND_OT_randomize.bl_idname, icon="FILE_REFRESH", text="")
        lay.prop(s, "auto_update")
        lay.prop(s, "replace_existing")

        def box(title, icon, props):
            b = lay.box()
            b.label(text=title, icon=icon)
            col = b.column(align=True)
            for p in props:
                col.prop(s, p)

        box("全体", "MESH_GRID", ("seed", "resolution", "size", "noise_scale", "warp"))
        box("起伏", "RNDCURVE", ("base_height", "ridge_height", "roughness",
                                "terrace_amount", "terrace_steps", "terrace_sharpness"))
        box("ひび割れ", "MOD_EXPLODE", ("crack_scale", "crack_width", "crack_depth"))
        box("筋状の根", "CURVE_NCURVE", ("vein_coverage", "vein_scale", "vein_width", "vein_height"))
        box("クレーター", "MESH_CIRCLE", ("crater_count", "crater_size", "crater_depth"))
        box("見た目", "MATERIAL", ("ground_color", "accent_color", "bump_strength"))
        lay.operator(ALIENGROUND_OT_atmosphere.bl_idname, icon="LIGHT_SUN")


def _menu_add(self, context):
    self.layout.operator(ALIENGROUND_OT_generate.bl_idname, text="Alien Ground", icon="WORLD")


classes = (
    AlienGroundSettings,
    ALIENGROUND_OT_generate,
    ALIENGROUND_OT_randomize,
    ALIENGROUND_OT_atmosphere,
    ALIENGROUND_PT_panel,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.alien_ground = PointerProperty(type=AlienGroundSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(_menu_add)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(_menu_add)
    del bpy.types.Scene.alien_ground
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

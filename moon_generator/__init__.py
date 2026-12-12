bl_info = {
    "name": "Moon Generator",
    "author": "A_life",
    "version": (3, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > Moon  /  Sidebar (N) > Moon",
    "description": "Simple realistic moon: large craters and softly graded maria",
    "category": "Add Mesh",
}

import math
import os
import tempfile

import bpy
import bmesh
import numpy as np
from bpy.props import EnumProperty, FloatProperty, IntProperty


TAU = 2.0 * math.pi
NEAR_SIDE = np.array([0.0, -1.0, 0.0])   # maria face the Front view (Numpad 1)


# ----------------------------------------------------------------------------
# Noise / helpers
# ----------------------------------------------------------------------------

class Noise3D:
    """Vectorised 3D value-noise fbm (seamless on the sphere)."""

    def __init__(self, rng):
        self.perm = rng.permutation(256).astype(np.int64)
        self.vals = rng.uniform(-1.0, 1.0, 256).astype(np.float32)
        self.rots = [np.linalg.qr(rng.normal(size=(3, 3)))[0].astype(np.float32)
                     for _ in range(8)]

    def _value(self, p):
        pi = np.floor(p)
        f = p - pi
        pi = pi.astype(np.int64)
        w = f * f * (3.0 - 2.0 * f)
        perm, vals = self.perm, self.vals
        x0, y0, z0 = pi[:, 0] & 255, pi[:, 1] & 255, pi[:, 2] & 255
        x1, y1, z1 = (x0 + 1) & 255, (y0 + 1) & 255, (z0 + 1) & 255

        def h(x, y, z):
            return vals[(perm[(perm[x] + y) & 255] + z) & 255]

        wx, wy, wz = w[:, 0], w[:, 1], w[:, 2]
        c00 = h(x0, y0, z0) + wx * (h(x1, y0, z0) - h(x0, y0, z0))
        c10 = h(x0, y1, z0) + wx * (h(x1, y1, z0) - h(x0, y1, z0))
        c01 = h(x0, y0, z1) + wx * (h(x1, y0, z1) - h(x0, y0, z1))
        c11 = h(x0, y1, z1) + wx * (h(x1, y1, z1) - h(x0, y1, z1))
        c0 = c00 + wy * (c10 - c00)
        c1 = c01 + wy * (c11 - c01)
        return c0 + wz * (c1 - c0)

    def fbm(self, pts, scale, octaves=4):
        acc = np.zeros(len(pts), dtype=np.float32)
        amp, freq, norm = 1.0, scale, 0.0
        for o in range(octaves):
            acc += amp * self._value((pts @ self.rots[o]) * freq + 17.0 * o)
            norm += amp
            amp *= 0.5
            freq *= 2.0
        return acc / norm


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def sphere_grid(H, W):
    lat = (math.pi / 2) - (np.arange(H, dtype=np.float32) + 0.5) * (math.pi / H)
    lon = -math.pi + (np.arange(W, dtype=np.float32) + 0.5) * (TAU / W)
    clat = np.cos(lat)[:, None]
    P = np.empty((H, W, 3), dtype=np.float32)
    P[..., 0] = clat * np.cos(lon)[None, :]
    P[..., 1] = clat * np.sin(lon)[None, :]
    P[..., 2] = np.sin(lat)[:, None]
    return P


def sample_bilinear(grid, lat, lon):
    H, W = grid.shape[:2]
    y = np.clip((math.pi / 2 - lat) / math.pi * H - 0.5, 0, H - 1.0001)
    x = (lon + math.pi) / TAU * W - 0.5
    y0 = np.floor(y).astype(np.int64)
    fy = y - y0
    x0f = np.floor(x)
    fx = x - x0f
    x0 = x0f.astype(np.int64) % W
    x1 = (x0 + 1) % W
    a = grid[y0, x0] * (1 - fx) + grid[y0, x1] * fx
    b = grid[y0 + 1, x0] * (1 - fx) + grid[y0 + 1, x1] * fx
    return a * (1 - fy) + b * fy


def box_blur(img, r):
    """Separable box blur: wraps horizontally, clamps vertically."""
    if r < 1:
        return img
    k = 2 * r + 1
    pad = np.concatenate([img[:, -r:], img, img[:, :r]], axis=1)
    c = np.cumsum(pad, axis=1, dtype=np.float64)
    c = np.concatenate([np.zeros((c.shape[0], 1)), c], axis=1)
    out = (c[:, k:] - c[:, :-k]) / k
    pad = np.concatenate([np.repeat(out[:1], r, 0), out, np.repeat(out[-1:], r, 0)], axis=0)
    c = np.cumsum(pad, axis=0)
    c = np.concatenate([np.zeros((1, c.shape[1])), c], axis=0)
    return ((c[k:] - c[:-k]) / k).astype(np.float32)


# ----------------------------------------------------------------------------
# Surface
# ----------------------------------------------------------------------------

def generate_surface(H, W, p):
    rng = np.random.default_rng(p["seed"])
    noise = Noise3D(rng)
    P = sphere_grid(H, W)
    flat = P.reshape(-1, 3)
    near = (flat @ NEAR_SIDE.astype(np.float32)).reshape(H, W)

    # maria: large, low-frequency, softly graded
    m = noise.fbm(flat, 1.8, 4).reshape(H, W) + 0.3 * near
    thr = 0.48 - 0.4 * p["maria_amount"]
    mare = smoothstep(thr - 0.08, thr + 0.12, m)
    mare = box_blur(mare, max(1, W // 120))

    height = 0.0008 * noise.fbm(flat, 2.5, 4).reshape(H, W)
    height -= 0.0020 * mare

    # craters: a moderate number of clearly visible ones
    n = int(p["crater_count"])
    if n > 0:
        u = rng.random(n)
        smin, smax, k = 0.012, p["crater_max"], 2.0
        a, b = smin ** (1 - k), smax ** (1 - k)
        sizes = np.sort((a + u * (b - a)) ** (1.0 / (1 - k)))[::-1]  # big first
        dirs = rng.normal(size=(n, 3))
        dirs /= np.linalg.norm(dirs, axis=1)[:, None]
        for c, s in zip(dirs.astype(np.float32), sizes):
            add_crater(height, P, c, s)

    # albedo: smooth gradients only
    v = noise.fbm(flat, 3.0, 4).reshape(H, W)
    high = np.array([0.17, 0.165, 0.155], dtype=np.float32)
    dark = np.array([0.060, 0.058, 0.056], dtype=np.float32)
    mm = mare[..., None]
    col = high * (1 - mm) + dark * mm
    col = col * (1.0 + 0.12 * v)[..., None]
    col = np.clip(col * p["brightness"], 0.0, 1.0)
    return height, col


def add_crater(height, P, c, s):
    H, W = height.shape
    reach = s * 2.2
    latc = math.asin(float(np.clip(c[2], -1, 1)))
    lonc = math.atan2(float(c[1]), float(c[0]))
    i0 = max(int((math.pi / 2 - latc - reach) / math.pi * H) - 1, 0)
    i1 = min(int((math.pi / 2 - latc + reach) / math.pi * H) + 2, H)
    edge = abs(latc) + reach
    if edge >= math.pi / 2 - 1e-3 or reach / math.cos(edge) >= math.pi:
        cols = np.arange(W)
    else:
        dl = reach / math.cos(edge)
        j0 = int((lonc - dl + math.pi) / TAU * W) - 1
        j1 = int((lonc + dl + math.pi) / TAU * W) + 2
        cols = np.arange(j0, j1) % W
    rows = slice(i0, i1)

    Pw = P[rows][:, cols]
    r = np.arccos(np.clip(Pw @ c, -1.0, 1.0)) / s

    depth = 0.25 * s if s < 0.03 else 0.25 * 0.03 * (s / 0.03) ** 0.4
    rim = 0.2 * depth
    h = np.where(r < 1.0,
                 np.maximum((rim + depth) * r * r - depth, -0.8 * depth),   # bowl, flat floor
                 rim * (1.0 - smoothstep(1.0, 2.2, r)) ** 2)                # rim falloff
    if s > 0.05:                                                            # central peak
        h += np.where(r < 1.0, 0.35 * depth * np.exp(-(r / 0.15) ** 2), 0.0)
    erase = 1.0 - smoothstep(0.85, 1.05, r)
    cur = height[rows][:, cols]
    height[rows, cols] = cur * (1.0 - 0.9 * erase) + h


# ----------------------------------------------------------------------------
# Blender data
# ----------------------------------------------------------------------------

def make_albedo_image(name, col):
    H, W = col.shape[:2]
    srgb = np.where(col <= 0.0031308, col * 12.92, 1.055 * np.power(col, 1 / 2.4) - 0.055)
    img = bpy.data.images.new(name, width=W, height=H, alpha=False)
    px = np.ones((H, W, 4), dtype=np.float32)
    px[..., :3] = srgb[::-1]                       # Blender rows go bottom -> top
    img.pixels.foreach_set(px.ravel())
    img.update()
    path = os.path.join(tempfile.gettempdir(), "moongen_%s_%d.png" % (img.name, os.getpid()))
    try:
        img.filepath_raw = path
        img.file_format = 'PNG'
        img.save()
        img.pack()                                 # keep it inside the .blend
        img.filepath_raw = "//" + img.name + ".png"
    except Exception as e:
        print("Moon Generator: could not pack image", e)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return img


def build_mesh(name, height, p):
    seg = int(p["mesh_segments"])
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=seg // 2, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()

    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    unit = co.reshape(-1, 3)
    unit /= np.linalg.norm(unit, axis=1)[:, None]
    lat = np.arcsin(np.clip(unit[:, 2], -1, 1))
    lon = np.arctan2(unit[:, 1], unit[:, 0])

    hv = sample_bilinear(height, lat, lon)
    new = unit * (p["radius"] * (1.0 + hv * p["relief"]))[:, None]
    me.vertices.foreach_set("co", new.astype(np.float32).ravel())

    # equirectangular UVs (seam- and pole-safe)
    lv = np.empty(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("vertex_index", lv)
    ls = np.empty(len(me.polygons), dtype=np.int64)
    lt = np.empty(len(me.polygons), dtype=np.int64)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    o = np.argsort(ls)
    ls, lt = ls[o], lt[o]
    poly = np.repeat(np.arange(len(ls)), lt)

    u = (lon[lv] + math.pi) / TAU
    v = (lat[lv] + math.pi / 2) / math.pi
    pole = np.abs(unit[lv, 2]) > 0.999999
    umax = np.maximum.reduceat(np.where(pole, -1.0, u), ls)
    umin = np.minimum.reduceat(np.where(pole, 2.0, u), ls)
    u = np.where(((umax - umin) > 0.5)[poly] & (u < 0.5), u + 1.0, u)
    cnt = np.add.reduceat((~pole).astype(np.float64), ls)
    mean_u = np.add.reduceat(np.where(pole, 0.0, u), ls) / np.maximum(cnt, 1)
    u = np.where(pole, mean_u[poly], u)
    uvl = me.uv_layers.new(name="UVMap")
    uvl.data.foreach_set("uv", np.stack([u, v], 1).astype(np.float32).ravel())

    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()
    return me


def build_material(name, img):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    N, L = mat.node_tree.nodes, mat.node_tree.links
    N.clear()
    out = N.new("ShaderNodeOutputMaterial"); out.location = (400, 0)
    bsdf = N.new("ShaderNodeBsdfDiffuse"); bsdf.location = (150, 0)
    bsdf.inputs["Roughness"].default_value = 1.0
    tex = N.new("ShaderNodeTexImage"); tex.location = (-200, 0)
    tex.image = img
    uv = N.new("ShaderNodeUVMap"); uv.location = (-400, 0); uv.uv_map = "UVMap"
    L.new(uv.outputs["UV"], tex.inputs["Vector"])
    L.new(tex.outputs["Color"], bsdf.inputs["Color"])
    L.new(bsdf.outputs[0], out.inputs["Surface"])
    return mat


# ----------------------------------------------------------------------------
# Operator / UI
# ----------------------------------------------------------------------------

class MESH_OT_add_moon(bpy.types.Operator):
    """Add a procedural moon"""
    bl_idname = "mesh.add_moon"
    bl_label = "Moon"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=1.0, min=0.001, soft_max=1000.0, unit='LENGTH')
    seed: IntProperty(name="Seed", default=7, min=0)
    resolution: EnumProperty(name="Texture",
                             items=[('1024', "1K", ""), ('2048', "2K", "")], default='2048')
    mesh_segments: IntProperty(name="Mesh Segments", default=384, min=64, max=1024)
    relief: FloatProperty(name="Relief", default=1.5, min=0.0, soft_max=6.0)
    crater_count: IntProperty(name="Craters", default=400, min=0, soft_max=1500)
    crater_max: FloatProperty(name="Largest Crater", default=0.12, min=0.015, max=0.3)
    maria_amount: FloatProperty(name="Maria Amount", default=0.5, min=0.0, max=1.0)
    brightness: FloatProperty(name="Albedo", default=1.0, min=0.1, max=4.0)

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        p = self.as_keywords()
        W = int(self.resolution)
        height, col = generate_surface(W // 2, W, p)
        me = build_mesh("Moon", height, p)
        me.materials.append(build_material("Moon", make_albedo_image("Moon_Albedo", col)))

        obj = bpy.data.objects.new("Moon", me)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class VIEW3D_PT_moon(bpy.types.Panel):
    bl_label = "Moon Generator"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Moon"

    def draw(self, context):
        self.layout.operator(MESH_OT_add_moon.bl_idname, text="Add Moon", icon='MESH_UVSPHERE')


def menu_func(self, context):
    self.layout.operator(MESH_OT_add_moon.bl_idname, text="Moon", icon='MESH_UVSPHERE')


classes = (MESH_OT_add_moon, VIEW3D_PT_moon)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

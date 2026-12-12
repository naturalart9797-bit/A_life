bl_info = {
    "name": "Moon Generator",
    "author": "A_life",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > Moon  /  Sidebar (N) > Moon",
    "description": "Procedural moon with craters, maria (seas), ray systems, material, sun-phase lighting",
    "category": "Add Mesh",
}

import math
import random

import bpy
import bmesh
import numpy as np
from mathutils import Vector, noise
from bpy.props import (
    BoolProperty,
    FloatProperty,
    IntProperty,
)


# ----------------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------------

def _random_unit_vectors(rng, n):
    v = rng.normal(size=(n, 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    return v


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def build_moon_heights(unit_co, p):
    """unit_co: (N,3) unit vectors. Returns (height, maria, rays) arrays."""
    n = len(unit_co)
    rng = np.random.default_rng(p["seed"])
    random.seed(p["seed"])
    off = Vector((p["seed"] * 13.37, p["seed"] * 7.71, p["seed"] * 3.11))

    # --- maria mask + fine terrain (mathutils noise, per vertex) ---------
    maria = np.empty(n, dtype=np.float64)
    terrain = np.empty(n, dtype=np.float64)
    ms = p["maria_scale"]
    for i in range(n):
        x, y, z = unit_co[i]
        q = Vector((x, y, z))
        maria[i] = noise.fractal(q * ms + off, 0.5, 2.0, 4)
        terrain[i] = noise.fractal(q * 6.0 - off, 0.6, 2.1, 6)

    # normalise maria noise -> 0..1 mask with soft edges
    lo, hi = np.percentile(maria, [5, 95])
    maria = (maria - lo) / max(hi - lo, 1e-6)
    thr = 1.0 - p["maria_amount"]
    maria = _smoothstep(thr, thr + 0.12, maria)

    height = terrain * p["terrain_strength"] * 0.004
    # maria are low, flat basins
    height -= maria * p["maria_depth"] * 0.01
    height *= (1.0 - 0.7 * maria)

    rays = np.zeros(n, dtype=np.float64)

    # --- craters -------------------------------------------------------------
    count = p["crater_count"]
    if count > 0:
        centers = _random_unit_vectors(rng, count)
        # power-law size distribution: many small, few large
        u = rng.random(count)
        a = p["crater_min"]
        b = p["crater_max"]
        k = 2.2
        sizes = (a ** (1 - k) + u * (b ** (1 - k) - a ** (1 - k))) ** (1.0 / (1 - k))
        order = np.argsort(-sizes)  # big first, small ones overprint them
        centers = centers[order]
        sizes = sizes[order]
        young = rng.random(count) < p["ray_fraction"]

        depth_ratio = p["crater_depth"]
        rim_ratio = 0.35
        up = np.array([0.0, 0.0, 1.0])

        for c, s, is_young in zip(centers, sizes, young):
            ang = s  # angular radius (radians on unit sphere)
            reach = ang * (5.0 if is_young else 2.2)
            cosr = math.cos(min(reach, math.pi))
            dots = unit_co @ c
            idx = np.nonzero(dots > cosr)[0]
            if idx.size == 0:
                continue
            d = np.arccos(np.clip(dots[idx], -1.0, 1.0))
            r = d / ang

            depth = s * depth_ratio
            rim = depth * rim_ratio
            # fewer / shallower craters on maria
            depth_scale = 1.0 - 0.6 * maria[idx]

            h = np.zeros_like(r)
            inside = r < 1.0
            ri = r[inside]
            bowl = (ri * ri - 1.0) * depth + rim * ri ** 4
            # flat floor for big craters
            floor = -depth * (0.75 if s > 0.06 else 1.2)
            h[inside] = np.maximum(bowl, floor)
            # central peak for large craters
            if s > 0.08:
                h[inside] += depth * 0.45 * np.exp(-(ri / 0.18) ** 2)
            outside = ~inside
            ro = r[outside]
            h[outside] = rim * (1.0 - _smoothstep(1.0, 2.2, ro)) ** 2

            # inside the crater, erase pre-existing relief (new crater overprints)
            erase = 1.0 - _smoothstep(0.85, 1.05, r)
            height[idx] = height[idx] * (1.0 - erase * 0.85) + h * depth_scale

            if is_young:
                pc = unit_co[idx]
                t1 = np.cross(c, up)
                if np.linalg.norm(t1) < 1e-4:
                    t1 = np.cross(c, np.array([1.0, 0.0, 0.0]))
                t1 /= np.linalg.norm(t1)
                t2 = np.cross(c, t1)
                az = np.arctan2(pc @ t2, pc @ t1)
                streak = np.zeros_like(az)
                for _ in range(3):
                    f = rng.integers(5, 14)
                    ph = rng.random() * math.tau
                    streak += np.maximum(np.sin(az * f + ph), 0.0) ** 6
                streak = np.clip(streak, 0.0, 1.0)
                fall = np.exp(-np.maximum(r - 1.0, 0.0) / 1.2)
                bright = np.where(r < 1.15, 0.8, streak * fall)
                rays[idx] = np.maximum(rays[idx], bright * (1.0 - _smoothstep(4.0, 5.0, r)))

    return height, maria, rays


def create_moon_object(context, p):
    bm = bmesh.new()
    try:
        bmesh.ops.create_icosphere(bm, subdivisions=p["subdivisions"], radius=1.0)
    except TypeError:  # very old API
        bmesh.ops.create_icosphere(bm, subdivisions=p["subdivisions"], diameter=1.0)
    me = bpy.data.meshes.new("Moon")
    bm.to_mesh(me)
    bm.free()

    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    unit = co / np.linalg.norm(co, axis=1)[:, None]

    height, maria, rays = build_moon_heights(unit, p)
    radius = p["radius"]
    new_co = unit * (radius * (1.0 + height * p["relief"]))[:, None]
    me.vertices.foreach_set("co", new_co.astype(np.float32).ravel())

    # store attributes for the material
    hn = (height - height.min()) / max(height.max() - height.min(), 1e-9)
    for name, arr in (("moon_height", hn), ("moon_maria", maria), ("moon_rays", rays)):
        attr = me.attributes.new(name=name, type='FLOAT', domain='POINT')
        attr.data.foreach_set("value", arr.astype(np.float32))

    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()

    obj = bpy.data.objects.new("Moon", me)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    obj.data.materials.append(build_moon_material(p))
    return obj


# ----------------------------------------------------------------------------
# Material
# ----------------------------------------------------------------------------

def build_moon_material(p):
    mat = bpy.data.materials.new("MoonMaterial")
    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (1100, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (800, 0)
    bsdf.inputs["Roughness"].default_value = 0.95
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    def attr_node(name, y):
        n = nodes.new("ShaderNodeAttribute")
        n.attribute_name = name
        n.location = (-800, y)
        return n

    a_maria = attr_node("moon_maria", 300)
    a_rays = attr_node("moon_rays", 100)
    a_h = attr_node("moon_height", -100)

    texco = nodes.new("ShaderNodeTexCoord")
    texco.location = (-1000, -400)

    # albedo variation noise
    n_alb = nodes.new("ShaderNodeTexNoise")
    n_alb.location = (-800, -300)
    n_alb.inputs["Scale"].default_value = 8.0
    n_alb.inputs["Detail"].default_value = 8.0
    links.new(texco.outputs["Object"], n_alb.inputs["Vector"])

    def math(op, a, b, loc, clamp=False):
        m = nodes.new("ShaderNodeMath")
        m.operation = op
        m.use_clamp = clamp
        m.location = loc
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                links.new(v, m.inputs[i])
        return m

    # darkness = maria*0.7 + noise*0.25 + low-height*0.1 - rays
    m1 = math('MULTIPLY', a_maria.outputs["Fac"], 0.7, (-550, 300))
    m2 = math('MULTIPLY', n_alb.outputs["Fac"], 0.3, (-550, -300))
    m3 = math('ADD', m1.outputs[0], m2.outputs[0], (-350, 100))
    m4 = math('MULTIPLY', a_rays.outputs["Fac"], p["ray_brightness"], (-550, 100))
    m5 = math('SUBTRACT', m3.outputs[0], m4.outputs[0], (-150, 100), clamp=True)

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (50, 100)
    el = ramp.color_ramp.elements
    el[0].position = 0.0
    el[0].color = (0.62, 0.61, 0.59, 1.0)   # bright highlands
    el[1].position = 1.0
    el[1].color = (0.10, 0.10, 0.11, 1.0)   # dark maria basalt
    mid = el.new(0.45)
    mid.color = (0.36, 0.355, 0.35, 1.0)
    links.new(m5.outputs[0], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    # fine bump (regolith / micro craters)
    n_b = nodes.new("ShaderNodeTexNoise")
    n_b.location = (100, -300)
    n_b.inputs["Scale"].default_value = 60.0
    n_b.inputs["Detail"].default_value = 12.0
    n_b.inputs["Roughness"].default_value = 0.6
    links.new(texco.outputs["Object"], n_b.inputs["Vector"])

    vor = nodes.new("ShaderNodeTexVoronoi")
    vor.location = (100, -550)
    vor.feature = 'F1'
    vor.inputs["Scale"].default_value = 90.0
    links.new(texco.outputs["Object"], vor.inputs["Vector"])
    # small bowl shape: smoothstep of distance
    vmr = nodes.new("ShaderNodeMapRange")
    vmr.location = (300, -550)
    vmr.inputs["From Min"].default_value = 0.0
    vmr.inputs["From Max"].default_value = 0.35
    links.new(vor.outputs["Distance"], vmr.inputs["Value"])

    hsum = math('ADD', n_b.outputs["Fac"], vmr.outputs["Result"], (450, -400))

    bump = nodes.new("ShaderNodeBump")
    bump.location = (600, -300)
    bump.inputs["Strength"].default_value = p["bump_strength"]
    bump.inputs["Distance"].default_value = 0.02 * p["radius"]
    links.new(hsum.outputs[0], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


# ----------------------------------------------------------------------------
# Scene helpers
# ----------------------------------------------------------------------------

def setup_scene(context, moon, p):
    scene = context.scene
    loc = moon.location.copy()
    R = p["radius"]

    if p["add_sun"]:
        ldata = bpy.data.lights.new("MoonSun", type='SUN')
        ldata.energy = 4.0
        ldata.angle = math.radians(0.53)
        sun = bpy.data.objects.new("MoonSun", ldata)
        context.collection.objects.link(sun)
        ph = math.radians(p["phase"])
        # 0 deg = full moon (light from camera side), 180 = new moon
        direction = Vector((math.sin(ph), math.cos(ph), 0.0))
        sun.rotation_mode = 'QUATERNION'
        sun.rotation_quaternion = Vector((0, 0, -1)).rotation_difference(direction)
        sun.location = loc - direction * R * 4.0

    if p["add_camera"]:
        cdata = bpy.data.cameras.new("MoonCamera")
        cdata.lens = 85
        cam = bpy.data.objects.new("MoonCamera", cdata)
        context.collection.objects.link(cam)
        dist = R * 9.0
        cam.location = loc + Vector((0.0, -dist, 0.0))
        cam.rotation_euler = (math.radians(90), 0.0, 0.0)
        cdata.clip_end = max(1000.0, dist * 4)
        scene.camera = cam

    if p["dark_world"]:
        world = scene.world or bpy.data.worlds.new("World")
        scene.world = world
        world.use_nodes = True
        bg = world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
            bg.inputs["Strength"].default_value = 0.0


# ----------------------------------------------------------------------------
# Operator / UI
# ----------------------------------------------------------------------------

class MESH_OT_add_moon(bpy.types.Operator):
    """Add a procedural moon (craters, maria, rays, material)"""
    bl_idname = "mesh.add_moon"
    bl_label = "Moon"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=1.0, min=0.01, soft_max=100.0, unit='LENGTH')
    subdivisions: IntProperty(name="Subdivisions", default=6, min=3, max=8,
                              description="Icosphere level (7-8 = very detailed, slower)")
    seed: IntProperty(name="Seed", default=1, min=0)
    relief: FloatProperty(name="Relief", default=1.0, min=0.0, soft_max=5.0,
                          description="Overall height multiplier")

    crater_count: IntProperty(name="Craters", default=400, min=0, soft_max=3000)
    crater_min: FloatProperty(name="Min Size", default=0.015, min=0.002, max=0.5)
    crater_max: FloatProperty(name="Max Size", default=0.25, min=0.005, max=0.8)
    crater_depth: FloatProperty(name="Crater Depth", default=0.18, min=0.0, soft_max=0.6)

    maria_amount: FloatProperty(name="Maria Amount", default=0.35, min=0.0, max=1.0,
                                description="Coverage of dark lunar seas")
    maria_scale: FloatProperty(name="Maria Scale", default=1.3, min=0.1, soft_max=5.0)
    maria_depth: FloatProperty(name="Maria Depth", default=0.4, min=0.0, soft_max=2.0)
    terrain_strength: FloatProperty(name="Terrain Noise", default=1.0, min=0.0, soft_max=5.0)

    ray_fraction: FloatProperty(name="Young Craters (Rays)", default=0.03, min=0.0, max=1.0)
    ray_brightness: FloatProperty(name="Ray Brightness", default=0.5, min=0.0, max=2.0)
    bump_strength: FloatProperty(name="Bump Strength", default=0.25, min=0.0, max=1.0)

    add_sun: BoolProperty(name="Add Sun", default=True)
    phase: FloatProperty(name="Phase Angle", default=60.0, min=0.0, max=180.0,
                         description="0 = full moon, 90 = half, 180 = new moon")
    add_camera: BoolProperty(name="Add Camera", default=True)
    dark_world: BoolProperty(name="Black Sky", default=True)

    def draw(self, context):
        lay = self.layout
        col = lay.column(align=True)
        col.label(text="Shape")
        col.prop(self, "radius")
        col.prop(self, "subdivisions")
        col.prop(self, "seed")
        col.prop(self, "relief")
        col = lay.column(align=True)
        col.label(text="Craters")
        col.prop(self, "crater_count")
        col.prop(self, "crater_min")
        col.prop(self, "crater_max")
        col.prop(self, "crater_depth")
        col.prop(self, "ray_fraction")
        col = lay.column(align=True)
        col.label(text="Maria / Terrain")
        col.prop(self, "maria_amount")
        col.prop(self, "maria_scale")
        col.prop(self, "maria_depth")
        col.prop(self, "terrain_strength")
        col = lay.column(align=True)
        col.label(text="Material")
        col.prop(self, "ray_brightness")
        col.prop(self, "bump_strength")
        col = lay.column(align=True)
        col.label(text="Scene")
        col.prop(self, "add_sun")
        sub = col.row()
        sub.enabled = self.add_sun
        sub.prop(self, "phase")
        col.prop(self, "add_camera")
        col.prop(self, "dark_world")

    def execute(self, context):
        if self.crater_min > self.crater_max:
            self.crater_min, self.crater_max = self.crater_max, self.crater_min
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        p = self.as_keywords()
        moon = create_moon_object(context, p)
        setup_scene(context, moon, p)
        for o in context.selected_objects:
            o.select_set(False)
        moon.select_set(True)
        context.view_layer.objects.active = moon
        return {'FINISHED'}


class VIEW3D_PT_moon(bpy.types.Panel):
    bl_label = "Moon Generator"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Moon"

    def draw(self, context):
        lay = self.layout
        lay.operator(MESH_OT_add_moon.bl_idname, text="Add Moon", icon='MESH_UVSPHERE')
        lay.label(text="Tweak settings in the")
        lay.label(text="Adjust Last Operation panel (F9)")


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

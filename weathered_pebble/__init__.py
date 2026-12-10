bl_info = {
    "name": "Weathered Pebble Generator",
    "author": "A_life",
    "version": (1, 1, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > Weathered Pebble / Sidebar (N) > Pebble",
    "description": "Procedurally generate weathered pebbles and stones (風化した小石)",
    "category": "Add Mesh",
}

import math
import random

import bmesh
import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
)
from mathutils import Matrix, Vector, noise

MATERIAL_NAME = "WeatheredPebble"
ATTR_NAME = "Weathering"

PRESETS = {
    # name: dict of property overrides
    "RUGGED": dict(elongation=1.15, flatness=0.85, lumpiness=0.2, facets=12,
                   facet_strength=1.0, facet_depth=0.3, facet_jitter=0.7, chips=6,
                   weathering=4, edge_rounding=2, pit_amount=0.006, roughness=0.008,
                   lichen=0.0, dust=0.45),
    "RIVER": dict(elongation=1.35, flatness=0.55, lumpiness=0.12, facets=3,
                  facet_strength=0.6, facet_depth=0.25, facet_jitter=0.6, chips=0,
                  weathering=6, edge_rounding=14, pit_amount=0.004,
                  roughness=0.004, lichen=0.0, dust=0.0),
    "BEACH": dict(elongation=1.2, flatness=0.45, lumpiness=0.06, facets=0,
                  facet_strength=0.0, chips=0, weathering=20, edge_rounding=0,
                  pit_amount=0.002, roughness=0.002, lichen=0.0, dust=0.0),
    "FIELD": dict(elongation=1.25, flatness=0.75, lumpiness=0.18, facets=7,
                  facet_strength=0.9, facet_depth=0.25, facet_jitter=0.6, chips=3,
                  weathering=5, edge_rounding=5, pit_amount=0.012,
                  roughness=0.008, lichen=0.25, dust=0.25),
    "LIMESTONE": dict(elongation=1.15, flatness=0.8, lumpiness=0.2, facets=5,
                      facet_strength=0.7, facet_depth=0.25, facet_jitter=0.6, chips=2,
                      weathering=5, edge_rounding=6, pit_amount=0.035,
                      roughness=0.008, lichen=0.35, dust=0.1),
}


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _rand_unit(rng):
    while True:
        v = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
        if 0.01 < v.length_squared <= 1.0:
            return v.normalized()


def _smooth(bm, iterations, factor=0.5):
    """Laplacian smoothing with volume compensation (erosion rounds edges)."""
    if iterations <= 0:
        return
    verts = bm.verts
    for _ in range(iterations):
        new = []
        for v in verts:
            nb = [e.other_vert(v).co for e in v.link_edges]
            if not nb:
                new.append(v.co.copy())
                continue
            avg = sum(nb, Vector()) / len(nb)
            new.append(v.co.lerp(avg, factor))
        for v, co in zip(verts, new):
            v.co = co


def _volume_scale(bm, target_radius):
    """Re-normalise so the stone keeps a consistent size after smoothing."""
    center = sum((v.co for v in bm.verts), Vector()) / len(bm.verts)
    for v in bm.verts:
        v.co -= center
    r = sum(v.co.length for v in bm.verts) / len(bm.verts)
    if r > 1e-6:
        s = target_radius / r
        for v in bm.verts:
            v.co *= s


def build_pebble_bmesh(p, seed):
    """Return a bmesh of a weathered pebble with radius ~1 (scaled later)."""
    rng = random.Random(seed)
    off = Vector((rng.uniform(-500, 500), rng.uniform(-500, 500), rng.uniform(-500, 500)))
    off2 = Vector((rng.uniform(-500, 500), rng.uniform(-500, 500), rng.uniform(-500, 500)))

    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=p.subdivisions, radius=1.0)

    # Per-stone random variation of the proportions
    var = p.shape_variation
    ex = p.elongation * (1.0 + rng.uniform(-var, var) * 0.5)
    fz = p.flatness * (1.0 + rng.uniform(-var, var) * 0.5)
    sx, sy, sz = ex, 1.0, max(0.15, fz)
    tw = rng.uniform(-var, var) * 0.6  # slight asymmetric bulge

    # 1. base ellipsoid + egg-like asymmetry
    for v in bm.verts:
        c = v.co
        egg = 1.0 + tw * c.x
        v.co = Vector((c.x * sx * egg, c.y * sy * egg, c.z * sz))

    # 2. large lumpy deformation (low-frequency noise along the radial direction)
    if p.lumpiness > 0:
        for v in bm.verts:
            n = v.co.normalized()
            d = noise.noise(v.co * p.lump_scale + off, noise_basis='PERLIN_ORIGINAL')
            v.co += n * d * p.lumpiness

    # 3. weathering / erosion of the base body
    _smooth(bm, p.weathering, 0.5)
    _volume_scale(bm, 1.0)

    # 4. fracture facets: planar cuts (blocky, broken rock).  Directions are
    #    spread over the sphere so the facets surround the stone like a crystal.
    if p.facets > 0 and p.facet_strength > 0:
        n = p.facets
        golden = math.pi * (3.0 - math.sqrt(5.0))
        rot = (Matrix.Rotation(rng.uniform(0, math.tau), 3, 'Z') @
               Matrix.Rotation(rng.uniform(0, math.tau), 3, 'X'))
        dirs = []
        for i in range(n):
            z = 1.0 - 2.0 * (i + 0.5) / n
            r = math.sqrt(max(0.0, 1.0 - z * z))
            a = golden * i
            d = Vector((math.cos(a) * r, math.sin(a) * r, z))
            d = (rot @ (d + _rand_unit(rng) * p.facet_jitter)).normalized()
            dirs.append(d)
        rng.shuffle(dirs)
        for d in dirs:
            ext = max(v.co.dot(d) for v in bm.verts)
            h = ext * (1.0 - p.facet_depth * rng.uniform(0.25, 1.3))
            # facets are not perfectly flat: give each a gentle tilt/warp
            tilt = _rand_unit(rng) * 0.15 * p.facet_jitter
            wo = Vector((rng.uniform(-99, 99), rng.uniform(-99, 99), rng.uniform(-99, 99)))
            for v in bm.verts:
                # warp the fracture plane so it is a rough, wavy break
                t = (v.co.dot(d) + tilt.dot(v.co) +
                     noise.noise(v.co * 2.5 + wo, noise_basis='PERLIN_ORIGINAL') * 0.04 * p.facet_jitter)
                if t > h:
                    v.co -= d * (t - h) * p.facet_strength

        # small chips knocked off the new edges
        for _ in range(p.chips):
            d = _rand_unit(rng)
            ext = max(v.co.dot(d) for v in bm.verts)
            h = ext * rng.uniform(0.9, 0.97)
            for v in bm.verts:
                t = v.co.dot(d)
                if t > h:
                    v.co -= d * (t - h) * p.facet_strength

    # 5. round the fracture edges a little (weathering of the new edges)
    _smooth(bm, p.edge_rounding, 0.5)
    _volume_scale(bm, 1.0)

    bm.normal_update()

    # 6. solution pits (voronoi cells) and fine grain roughness
    if p.pit_amount > 0 or p.roughness > 0:
        disp = []
        for v in bm.verts:
            co = v.co
            d = 0.0
            if p.pit_amount > 0:
                dist, _pts = noise.voronoi(co * p.pit_scale + off2,
                                           distance_metric='DISTANCE')
                f1 = dist[0]
                r = 0.45
                if f1 < r:
                    t = 1.0 - (f1 / r) ** 2
                    # mask so pits cluster in some areas
                    m = noise.noise(co * 1.7 + off, noise_basis='PERLIN_ORIGINAL') * 0.5 + 0.5
                    m = min(1.0, max(0.0, (m - (1.0 - p.pit_coverage)) / max(p.pit_coverage, 1e-3) + 0.5))
                    d -= t * t * p.pit_amount * m
            if p.roughness > 0:
                d += noise.fractal(co * p.rough_scale + off2, 0.8, 2.0, 4,
                                   noise_basis='PERLIN_ORIGINAL') * p.roughness
            disp.append(d)
        for v, d in zip(bm.verts, disp):
            v.co += v.normal * d

    # light final smoothing so the pits have soft rims
    if p.pit_amount > 0:
        _smooth(bm, 1, 0.25)

    bm.normal_update()
    return bm


def compute_weathering(bm):
    """Per-vertex (cavity, edge, 0) used by the material for dirt/edge wear."""
    raw = []
    for v in bm.verts:
        n = v.normal
        acc = 0.0
        k = 0
        for e in v.link_edges:
            dv = e.other_vert(v).co - v.co
            l = dv.length
            if l > 1e-9:
                acc += n.dot(dv) / l
                k += 1
        raw.append(acc / k if k else 0.0)
    if not raw:
        return []
    lo, hi = min(raw), max(raw)
    spread = max(abs(lo), abs(hi), 1e-6)
    out = []
    for c in raw:
        c /= spread
        cavity = max(0.0, c)
        edge = max(0.0, -c)
        out.append((cavity ** 0.7, edge ** 0.7, 0.0, 1.0))
    return out


def bm_to_object(context, bm, name, collection):
    colors = compute_weathering(bm)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    for poly in mesh.polygons:
        poly.use_smooth = True

    if colors:
        attr = mesh.color_attributes.new(ATTR_NAME, 'FLOAT_COLOR', 'POINT')
        flat = [c for col in colors for c in col]
        attr.data.foreach_set("color", flat)

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def lowest_z(obj):
    m = obj.matrix_world
    return min((m @ v.co).z for v in obj.data.vertices)


# ---------------------------------------------------------------------------
# Material
# ---------------------------------------------------------------------------

def _mix_rgb(nodes, links, fac, a, b, blend='MIX'):
    """Create a colour Mix node that works on Blender 3.4+ (ShaderNodeMix)."""
    node = nodes.new("ShaderNodeMix")
    node.data_type = 'RGBA'
    node.blend_type = blend
    in_fac = next(s for s in node.inputs if s.name == "Factor" and s.type == 'VALUE')
    in_a = next(s for s in node.inputs if s.name == "A" and s.type == 'RGBA')
    in_b = next(s for s in node.inputs if s.name == "B" and s.type == 'RGBA')
    out = next(s for s in node.outputs if s.name == "Result" and s.type == 'RGBA')
    for sock, val in ((in_fac, fac), (in_a, a), (in_b, b)):
        if isinstance(val, bpy.types.NodeSocket):
            links.new(val, sock)
        elif isinstance(val, (int, float)):
            sock.default_value = val
        else:
            sock.default_value = val
    return node, out


def _shade(c, f):
    return (min(1.0, c[0] * f), min(1.0, c[1] * f), min(1.0, c[2] * f), 1.0)


def get_material(p):
    mat = bpy.data.materials.get(MATERIAL_NAME)
    if mat is None or not p.reuse_material:
        mat = bpy.data.materials.new(MATERIAL_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    base = tuple(p.base_color) + (1.0,)

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (1400, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (1100, 0)
    links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Roughness"].default_value = 0.85

    tex = nodes.new("ShaderNodeTexCoord")
    tex.location = (-1000, 0)
    info = nodes.new("ShaderNodeObjectInfo")
    info.location = (-1000, -300)

    # per-object offset so every stone in a scatter looks different
    offs = nodes.new("ShaderNodeVectorMath")
    offs.operation = 'ADD'
    offs.location = (-800, 0)
    links.new(tex.outputs["Object"], offs.inputs[0])
    sc = nodes.new("ShaderNodeVectorMath")
    sc.operation = 'SCALE'
    sc.location = (-800, -250)
    links.new(info.outputs["Random"], sc.inputs[0])
    sc.inputs["Scale"].default_value = 100.0
    links.new(sc.outputs[0], offs.inputs[1])
    coord = offs.outputs[0]

    # mineral mottling
    n1 = nodes.new("ShaderNodeTexNoise")
    n1.location = (-550, 200)
    n1.inputs["Scale"].default_value = 4.0
    n1.inputs["Detail"].default_value = 10.0
    n1.inputs["Roughness"].default_value = 0.6
    links.new(coord, n1.inputs["Vector"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (-350, 200)
    var = p.color_variation
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = _shade(base, 1.0 - var)
    ramp.color_ramp.elements[1].position = 0.7
    ramp.color_ramp.elements[1].color = _shade(base, 1.0 + var)
    links.new(n1.outputs["Fac"], ramp.inputs["Fac"])

    # tiny speckles (grains)
    vor = nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-550, -50)
    vor.inputs["Scale"].default_value = 60.0
    links.new(coord, vor.inputs["Vector"])
    sramp = nodes.new("ShaderNodeValToRGB")
    sramp.location = (-350, -50)
    sramp.color_ramp.elements[0].position = 0.0
    sramp.color_ramp.elements[0].color = (1, 1, 1, 1)
    sramp.color_ramp.elements[1].position = 0.12
    sramp.color_ramp.elements[1].color = (0, 0, 0, 1)
    links.new(vor.outputs["Distance"], sramp.inputs["Fac"])
    # scale speckle strength
    sp_mul = nodes.new("ShaderNodeMath")
    sp_mul.operation = 'MULTIPLY'
    sp_mul.location = (-150, -150)
    sp_bw = nodes.new("ShaderNodeRGBToBW")
    sp_bw.location = (-300, -200)
    links.new(sramp.outputs["Color"], sp_bw.inputs[0])
    links.new(sp_bw.outputs[0], sp_mul.inputs[0])
    sp_mul.inputs[1].default_value = p.speckles
    _, speck = _mix_rgb(nodes, links, sp_mul.outputs[0], ramp.outputs["Color"],
                        _shade(base, 0.35), 'MIX')

    # weathering attribute: R = cavity, G = convex edges
    attr = nodes.new("ShaderNodeVertexColor")
    attr.location = (-550, -450)
    attr.layer_name = ATTR_NAME
    sep = nodes.new("ShaderNodeSeparateColor")
    sep.location = (-350, -450)
    links.new(attr.outputs["Color"], sep.inputs[0])

    cav = nodes.new("ShaderNodeMath")
    cav.operation = 'MULTIPLY'
    cav.use_clamp = True
    cav.location = (-150, -400)
    links.new(sep.outputs[0], cav.inputs[0])
    cav.inputs[1].default_value = p.dirt * 2.0
    edg = nodes.new("ShaderNodeMath")
    edg.operation = 'MULTIPLY'
    edg.use_clamp = True
    edg.location = (-150, -550)
    links.new(sep.outputs[1], edg.inputs[0])
    edg.inputs[1].default_value = p.edge_wear * 2.0

    _, col = _mix_rgb(nodes, links, cav.outputs[0], speck, _shade(base, 0.3), 'MIX')
    _, col = _mix_rgb(nodes, links, edg.outputs[0], col, _shade(base, 1.6), 'MIX')

    # lichen patches
    if p.lichen > 0:
        n2 = nodes.new("ShaderNodeTexNoise")
        n2.location = (100, -650)
        n2.inputs["Scale"].default_value = 11.0
        n2.inputs["Detail"].default_value = 15.0
        n2.inputs["Roughness"].default_value = 0.7
        links.new(coord, n2.inputs["Vector"])
        lr = nodes.new("ShaderNodeValToRGB")
        lr.location = (300, -650)
        th = 0.64 - p.lichen * 0.22
        lr.color_ramp.elements[0].position = max(0.0, th - 0.03)
        lr.color_ramp.elements[0].color = (0, 0, 0, 1)
        lr.color_ramp.elements[1].position = min(1.0, th)
        lr.color_ramp.elements[1].color = (1, 1, 1, 1)
        links.new(n2.outputs["Fac"], lr.inputs["Fac"])
        lbw = nodes.new("ShaderNodeRGBToBW")
        lbw.location = (550, -650)
        links.new(lr.outputs["Color"], lbw.inputs[0])
        lfac = nodes.new("ShaderNodeMath")
        lfac.operation = 'MULTIPLY'
        lfac.location = (700, -650)
        links.new(lbw.outputs[0], lfac.inputs[0])
        lfac.inputs[1].default_value = 0.8
        _, col = _mix_rgb(nodes, links, lfac.outputs[0], col,
                          tuple(p.lichen_color) + (1.0,), 'MIX')
        rmix = nodes.new("ShaderNodeMath")
        rmix.operation = 'MAXIMUM'
        rmix.location = (800, -400)
        links.new(lbw.outputs[0], rmix.inputs[0])
        rmix.inputs[1].default_value = 0.85
        links.new(rmix.outputs[0], bsdf.inputs["Roughness"])

    # soil dust settled on upward facing surfaces
    if p.dust > 0:
        geo = nodes.new("ShaderNodeNewGeometry")
        geo.location = (100, -900)
        sepn = nodes.new("ShaderNodeSeparateXYZ")
        sepn.location = (300, -900)
        links.new(geo.outputs["Normal"], sepn.inputs[0])
        dn = nodes.new("ShaderNodeTexNoise")
        dn.location = (100, -1100)
        dn.inputs["Scale"].default_value = 18.0
        dn.inputs["Detail"].default_value = 8.0
        links.new(coord, dn.inputs["Vector"])
        dadd = nodes.new("ShaderNodeMath")
        dadd.operation = 'MULTIPLY_ADD'
        dadd.location = (500, -950)
        links.new(sepn.outputs["Z"], dadd.inputs[0])
        dadd.inputs[1].default_value = 1.0
        links.new(dn.outputs["Fac"], dadd.inputs[2])
        dr = nodes.new("ShaderNodeMapRange")
        dr.location = (700, -950)
        links.new(dadd.outputs[0], dr.inputs["Value"])
        dr.inputs["From Min"].default_value = 1.15
        dr.inputs["From Max"].default_value = 1.45
        dr.inputs["To Max"].default_value = p.dust
        # also gather in cavities
        dmax = nodes.new("ShaderNodeMath")
        dmax.operation = 'MAXIMUM'
        dmax.location = (900, -950)
        links.new(dr.outputs["Result"], dmax.inputs[0])
        dcav = nodes.new("ShaderNodeMath")
        dcav.operation = 'MULTIPLY'
        dcav.location = (700, -1150)
        links.new(sep.outputs[0], dcav.inputs[0])
        dcav.inputs[1].default_value = p.dust
        links.new(dcav.outputs[0], dmax.inputs[1])
        _, col = _mix_rgb(nodes, links, dmax.outputs[0], col,
                          tuple(p.dust_color) + (1.0,), 'MIX')

    links.new(col, bsdf.inputs["Base Color"])

    # surface bump
    bn = nodes.new("ShaderNodeTexNoise")
    bn.location = (500, -250)
    bn.inputs["Scale"].default_value = 25.0
    bn.inputs["Detail"].default_value = 12.0
    links.new(coord, bn.inputs["Vector"])
    bump = nodes.new("ShaderNodeBump")
    bump.location = (800, -200)
    bump.inputs["Strength"].default_value = p.bump
    bump.inputs["Distance"].default_value = 0.02
    links.new(bn.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

def _apply_preset(self, context):
    if self.preset == 'CUSTOM':
        return
    for k, v in PRESETS[self.preset].items():
        setattr(self, k, v)


class MESH_OT_weathered_pebble(bpy.types.Operator):
    """Add procedurally generated weathered pebbles"""
    bl_idname = "mesh.add_weathered_pebble"
    bl_label = "Weathered Pebble"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(
        name="Preset",
        items=[
            ('CUSTOM', "Custom", "Use the values below"),
            ('RUGGED', "Rugged rock", "Blocky, angular broken rock (ゴツゴツ石)"),
            ('RIVER', "River pebble", "Smooth, flattened river stone (川石)"),
            ('BEACH', "Beach pebble", "Very rounded, polished (浜の小石)"),
            ('FIELD', "Field stone", "Angular, lightly weathered (野石)"),
            ('LIMESTONE', "Limestone", "Pitted by dissolution (石灰岩)"),
        ],
        default='CUSTOM',
        update=_apply_preset,
    )

    seed: IntProperty(name="Seed", default=1, min=0)
    count: IntProperty(name="Count", default=1, min=1, max=200,
                       description="Number of pebbles to scatter")
    spread: FloatProperty(name="Spread", default=0.5, min=0.0, unit='LENGTH',
                          description="Scatter radius when Count > 1")
    size: FloatProperty(name="Size", default=0.05, min=0.001, unit='LENGTH',
                        description="Approximate radius of a pebble")
    size_variation: FloatProperty(name="Size Variation", default=0.35, min=0.0, max=1.0)
    subdivisions: IntProperty(name="Resolution", default=6, min=2, max=7,
                              description="Icosphere subdivisions")

    elongation: FloatProperty(name="Elongation", default=1.15, min=0.5, max=3.0)
    flatness: FloatProperty(name="Thickness", default=0.85, min=0.15, max=1.5,
                            description="Height relative to width (small = flat)")
    shape_variation: FloatProperty(name="Shape Variation", default=0.35, min=0.0, max=1.0)
    lumpiness: FloatProperty(name="Lumpiness", default=0.2, min=0.0, max=0.6)
    lump_scale: FloatProperty(name="Lump Scale", default=1.2, min=0.1, max=6.0)

    facets: IntProperty(name="Fracture Facets", default=12, min=0, max=40)
    facet_strength: FloatProperty(name="Facet Strength", default=1.0, min=0.0, max=1.0)
    facet_depth: FloatProperty(name="Facet Depth", default=0.3, min=0.02, max=0.6,
                               description="How deep each fracture plane cuts into the stone")
    facet_jitter: FloatProperty(name="Facet Irregularity", default=0.7, min=0.0, max=1.5)
    chips: IntProperty(name="Chips", default=6, min=0, max=40,
                       description="Small chips knocked off the edges")
    edge_rounding: IntProperty(name="Edge Rounding", default=2, min=0, max=30,
                               description="Weathering of the fracture edges")

    weathering: IntProperty(name="Body Erosion", default=4, min=0, max=60,
                            description="Rounding of edges by erosion")
    pit_amount: FloatProperty(name="Pit Depth", default=0.006, min=0.0, max=0.15)
    pit_scale: FloatProperty(name="Pit Density", default=6.0, min=0.5, max=30.0)
    pit_coverage: FloatProperty(name="Pit Coverage", default=0.6, min=0.0, max=1.0)
    roughness: FloatProperty(name="Surface Grain", default=0.008, min=0.0, max=0.08)
    rough_scale: FloatProperty(name="Grain Scale", default=12.0, min=1.0, max=60.0)

    use_material: BoolProperty(name="Material", default=True)
    reuse_material: BoolProperty(name="Share Material", default=True,
                                 description="Overwrite/share one material instead of making new ones")
    base_color: FloatVectorProperty(name="Base Color", subtype='COLOR', size=3,
                                    min=0.0, max=1.0, default=(0.36, 0.36, 0.35))
    color_variation: FloatProperty(name="Color Variation", default=0.3, min=0.0, max=0.9)
    speckles: FloatProperty(name="Speckles", default=0.2, min=0.0, max=1.0)
    dirt: FloatProperty(name="Cavity Dirt", default=0.5, min=0.0, max=1.0)
    edge_wear: FloatProperty(name="Edge Wear", default=0.3, min=0.0, max=1.0)
    lichen: FloatProperty(name="Lichen", default=0.0, min=0.0, max=1.0)
    lichen_color: FloatVectorProperty(name="Lichen Color", subtype='COLOR', size=3,
                                      min=0.0, max=1.0, default=(0.36, 0.38, 0.17))
    bump: FloatProperty(name="Bump", default=0.3, min=0.0, max=1.0)
    dust: FloatProperty(name="Soil Dust", default=0.45, min=0.0, max=1.0,
                        description="Dusty soil settled on the upward faces")
    dust_color: FloatVectorProperty(name="Dust Color", subtype='COLOR', size=3,
                                    min=0.0, max=1.0, default=(0.40, 0.36, 0.31))

    def draw(self, context):
        l = self.layout
        l.use_property_split = True
        l.use_property_decorate = False
        l.prop(self, "preset")
        col = l.column(align=True)
        col.prop(self, "seed")
        col.prop(self, "count")
        if self.count > 1:
            col.prop(self, "spread")
        col = l.column(align=True)
        col.prop(self, "size")
        col.prop(self, "size_variation")
        col.prop(self, "subdivisions")

        b = l.box()
        b.label(text="Shape")
        c = b.column(align=True)
        for k in ("elongation", "flatness", "shape_variation", "lumpiness", "lump_scale",
                  "facets", "facet_strength", "facet_depth", "facet_jitter", "chips"):
            c.prop(self, k)

        b = l.box()
        b.label(text="Weathering")
        c = b.column(align=True)
        for k in ("weathering", "edge_rounding", "pit_amount", "pit_scale", "pit_coverage",
                  "roughness", "rough_scale"):
            c.prop(self, k)

        b = l.box()
        b.prop(self, "use_material")
        if self.use_material:
            c = b.column(align=True)
            for k in ("reuse_material", "base_color", "color_variation", "speckles",
                      "dirt", "edge_wear", "dust", "dust_color", "lichen", "lichen_color",
                      "bump"):
                c.prop(self, k)

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        coll = context.collection or context.scene.collection
        cursor = context.scene.cursor.location.copy()
        rng = random.Random(self.seed * 7919 + 13)

        mat = get_material(self) if self.use_material else None

        for o in context.selected_objects:
            o.select_set(False)

        placed = []  # (x, y, r)
        objs = []
        for i in range(self.count):
            s = self.size * (1.0 + rng.uniform(-self.size_variation, self.size_variation))
            bm = build_pebble_bmesh(self, self.seed * 1000 + i)
            bmesh.ops.scale(bm, vec=(s, s, s), verts=bm.verts)
            obj = bm_to_object(context, bm, "Pebble", coll)
            if mat:
                obj.data.materials.append(mat)

            if self.count == 1:
                obj.location = cursor
                rot = Matrix.Identity(3)
            else:
                # resting pose: mostly flat, random heading, slight tilt
                rot = (Matrix.Rotation(rng.uniform(0, math.tau), 3, 'Z') @
                       Matrix.Rotation(rng.uniform(-0.12, 0.12), 3, 'X') @
                       Matrix.Rotation(rng.uniform(-0.12, 0.12), 3, 'Y'))
                r_obj = s * self.elongation
                pos = None
                for _try in range(60):
                    ang = rng.uniform(0, math.tau)
                    rad = self.spread * math.sqrt(rng.random())
                    x, y = math.cos(ang) * rad, math.sin(ang) * rad
                    if all((x - px) ** 2 + (y - py) ** 2 > (r_obj + pr) ** 2 * 0.8
                           for px, py, pr in placed):
                        pos = (x, y)
                        break
                if pos is None:
                    pos = (x, y)
                placed.append((pos[0], pos[1], r_obj))
                obj.rotation_euler = rot.to_euler()
                obj.location = cursor + Vector((pos[0], pos[1], 0.0))

            # sit on the cursor's ground plane
            context.view_layer.update()
            obj.location.z += cursor.z - lowest_z(obj)
            obj.select_set(True)
            objs.append(obj)

        if objs:
            context.view_layer.objects.active = objs[-1]
        return {'FINISHED'}


class VIEW3D_PT_weathered_pebble(bpy.types.Panel):
    bl_label = "Weathered Pebble"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Pebble"

    def draw(self, context):
        l = self.layout
        l.label(text="風化した小石を生成")
        col = l.column(align=True)
        op = col.operator(MESH_OT_weathered_pebble.bl_idname, text="Single Pebble", icon='MESH_ICOSPHERE')
        op.count = 1
        op = col.operator(MESH_OT_weathered_pebble.bl_idname, text="Scatter 20", icon='PARTICLES')
        op.count = 20
        op.seed = random.randint(0, 99999)
        l.label(text="Tweak in the Adjust Last Operation", icon='INFO')
        l.label(text="panel (F9) at bottom-left.")


def menu_func(self, context):
    self.layout.operator(MESH_OT_weathered_pebble.bl_idname, text="Weathered Pebble",
                         icon='MESH_ICOSPHERE')


classes = (MESH_OT_weathered_pebble, VIEW3D_PT_weathered_pebble)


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

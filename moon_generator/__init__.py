bl_info = {
    "name": "Moon Generator",
    "author": "A_life",
    "version": (4, 1, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > Moon  /  Sidebar (N) > Moon",
    "description": "Fully procedural, adjustable moon (node-based craters, maria, rays)",
    "category": "Add Mesh",
}

import bpy
from bpy.props import FloatProperty, IntProperty

GROUP_NAME = "Moon Surface"
LAYER_NAME = "Moon Crater Layer"
LAYER_INPUTS = ["Vector", "Scale", "Size", "Density", "Depth", "Seed", "Fresh Fraction"]
LAYER_OUTPUTS = ["Height", "Fresh"]
SURFACE_OUTPUTS = ["Color", "Height", "Mare", "Emission", "Emission Strength"]


# ============================================================================
# Small node-building helpers
# ============================================================================

def add_socket(ng, name, in_out, kind, default=None, lo=None, hi=None):
    """Works on Blender 3.6 (ng.inputs) and 4.x (ng.interface)."""
    stype = {"F": "NodeSocketFloat", "C": "NodeSocketColor", "V": "NodeSocketVector"}[kind]
    if hasattr(ng, "interface"):
        s = ng.interface.new_socket(name, in_out=in_out, socket_type=stype)
    else:
        s = (ng.inputs if in_out == 'INPUT' else ng.outputs).new(stype, name)
    if default is not None and hasattr(s, "default_value"):
        s.default_value = default
    if lo is not None and hasattr(s, "min_value"):
        s.min_value = lo
    if hi is not None and hasattr(s, "max_value"):
        s.max_value = hi
    return s


def socket_names(ng, in_out):
    if hasattr(ng, "interface"):
        return {it.name for it in ng.interface.items_tree
                if getattr(it, "item_type", "") == 'SOCKET' and it.in_out == in_out}
    return {sk.name for sk in (ng.inputs if in_out == 'INPUT' else ng.outputs)}


def reusable_group(name, inputs, outputs):
    """Return an existing group only if it has every socket this version needs
    (files made with an older add-on version keep their old group untouched)."""
    ng = bpy.data.node_groups.get(name)
    if ng and set(inputs) <= socket_names(ng, 'INPUT') and set(outputs) <= socket_names(ng, 'OUTPUT'):
        return ng
    return None


class Builder:
    def __init__(self, tree):
        self.t = tree
        self.N = tree.nodes
        self.L = tree.links
        self.x = 0
        self.y = 0

    def node(self, kind, **props):
        n = self.N.new(kind)
        n.location = (self.x, self.y)
        self.y -= 160
        if self.y < -1600:
            self.y = 0
            self.x += 220
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def link(self, out, inp):
        self.L.new(out, inp)

    def _set(self, sock, v):
        if isinstance(v, (int, float)):
            sock.default_value = v
        else:
            self.link(v, sock)

    def math(self, op, a, b=0.0, c=None, clamp=False):
        n = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        self._set(n.inputs[0], a)
        self._set(n.inputs[1], b)
        if c is not None:
            self._set(n.inputs[2], c)
        return n.outputs[0]

    def vmath(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self._set(n.inputs[0], a)
        if b is not None:
            if isinstance(b, (tuple, list)):
                n.inputs[1].default_value = b
            else:
                self.link(b, n.inputs[1])
        if scale is not None:
            self._set(n.inputs["Scale"], scale)
        out = "Value" if op in ('DOT_PRODUCT', 'LENGTH', 'DISTANCE') else "Vector"
        return n.outputs[out]

    def mix_col(self, fac, a, b):
        n = self.node("ShaderNodeMix", data_type='RGBA')
        self._set(n.inputs[0], fac)
        for idx, v in ((6, a), (7, b)):
            if isinstance(v, tuple):
                n.inputs[idx].default_value = v
            else:
                self.link(v, n.inputs[idx])
        return n.outputs[2]

    def smooth(self, e0, e1, x):
        n = self.node("ShaderNodeMapRange", interpolation_type='SMOOTHSTEP')
        self._set(n.inputs["Value"], x)
        self._set(n.inputs["From Min"], e0)
        self._set(n.inputs["From Max"], e1)
        return n.outputs["Result"]

    def smooth_inv(self, e0, e1, x):
        """1 at x <= e0, 0 at x >= e1."""
        return self.math('SUBTRACT', 1.0, self.smooth(e0, e1, x))

    def noise(self, vec, scale, detail=4.0, w=None, rough=0.5):
        n = self.node("ShaderNodeTexNoise", noise_dimensions='4D' if w is not None else '3D')
        self._set(n.inputs["Vector"], vec)
        self._set(n.inputs["Scale"], scale)
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        if w is not None:
            self._set(n.inputs["W"], w)
        return n.outputs["Fac"]


# ============================================================================
# Crater layer group: one Voronoi octave of craters
# ============================================================================

def build_layer_group():
    ng = reusable_group(LAYER_NAME, LAYER_INPUTS, LAYER_OUTPUTS)
    if ng:
        return ng
    ng = bpy.data.node_groups.new(LAYER_NAME, "ShaderNodeTree")
    add_socket(ng, "Vector", 'INPUT', "V")
    add_socket(ng, "Scale", 'INPUT', "F", 5.0)
    add_socket(ng, "Size", 'INPUT', "F", 0.35)
    add_socket(ng, "Density", 'INPUT', "F", 0.7)
    add_socket(ng, "Depth", 'INPUT', "F", 0.2)
    add_socket(ng, "Seed", 'INPUT', "F", 0.0)
    add_socket(ng, "Fresh Fraction", 'INPUT', "F", 0.1)
    add_socket(ng, "Height", 'OUTPUT', "F")
    add_socket(ng, "Fresh", 'OUTPUT', "F")

    b = Builder(ng)
    gi = b.node("NodeGroupInput")
    b.x = 200
    vor = b.node("ShaderNodeTexVoronoi", voronoi_dimensions='4D', feature='F1')
    b.link(gi.outputs["Vector"], vor.inputs["Vector"])
    b.link(gi.outputs["Scale"], vor.inputs["Scale"])
    b.link(gi.outputs["Seed"], vor.inputs["W"])
    vor.inputs["Randomness"].default_value = 1.0
    sep = b.node("ShaderNodeSeparateColor")
    b.link(vor.outputs["Color"], sep.inputs["Color"])
    R, G, B = sep.outputs[0], sep.outputs[1], sep.outputs[2]

    # per-cell radius (in cell units) and presence
    rr = b.math('MULTIPLY', R, R)
    rad = b.math('MULTIPLY', gi.outputs["Size"], b.math('MULTIPLY_ADD', R, 0.65, 0.35))
    present = b.math('LESS_THAN', G, gi.outputs["Density"])
    x = b.math('DIVIDE', vor.outputs["Distance"], rad)

    # bowl with flat floor + raised rim with smooth falloff
    bowl = b.math('MAXIMUM', b.math('MINIMUM', b.math('MULTIPLY_ADD', x, x, -1.0), 0.0), -0.8)
    t = b.math('MULTIPLY', b.math('SUBTRACT', x, 1.0), 3.5)
    rim = b.math('MULTIPLY', b.math('EXPONENT', b.math('MULTIPLY', b.math('MULTIPLY', t, t), -1.0)), 0.22)
    # central peak for the largest cells
    peak = b.math('MULTIPLY',
                  b.math('EXPONENT', b.math('MULTIPLY', b.math('MULTIPLY', x, x), -40.0)),
                  b.math('MULTIPLY', b.smooth(0.6, 0.9, R), 0.35))
    prof = b.math('ADD', b.math('ADD', bowl, rim), peak)

    # absolute depth proportional to crater size (rad / scale)
    size_abs = b.math('DIVIDE', rad, gi.outputs["Scale"])
    h = b.math('MULTIPLY', b.math('MULTIPLY', prof, size_abs),
               b.math('MULTIPLY', gi.outputs["Depth"], present))

    fresh = b.math('MULTIPLY', b.math('LESS_THAN', B, gi.outputs["Fresh Fraction"]), present)
    fresh = b.math('MULTIPLY', fresh, b.smooth_inv(0.6, 1.6, x))

    b.x += 300
    go = b.node("NodeGroupOutput")
    b.link(h, go.inputs["Height"])
    b.link(fresh, go.inputs["Fresh"])
    return ng


# ============================================================================
# Main surface group (all the user-facing controls live here)
# ============================================================================

PARAMS = [
    # name, kind, default, min, max
    ("Seed", "F", 0.0, -1000.0, 1000.0),
    ("Relief", "F", 1.0, 0.0, 10.0),
    ("Crater Scale", "F", 3.0, 0.5, 20.0),
    ("Crater Density", "F", 1.0, 0.0, 1.0),
    ("Crater Size", "F", 0.42, 0.05, 0.5),
    ("Crater Depth", "F", 0.22, 0.0, 1.0),
    ("Small Crater Amount", "F", 0.8, 0.0, 2.0),
    ("Mare Amount", "F", 0.5, 0.0, 1.0),
    ("Mare Softness", "F", 0.04, 0.01, 0.5),
    ("Mare Scale", "F", 1.6, 0.2, 6.0),
    ("Near Side Bias", "F", 0.35, 0.0, 1.0),
    ("Mare Crater Reduction", "F", 0.75, 0.0, 1.0),
    ("Highland Color", "C", (0.25, 0.24, 0.225, 1.0), None, None),
    ("Mare Color", "C", (0.058, 0.060, 0.066, 1.0), None, None),
    ("Mare Color 2", "C", (0.072, 0.068, 0.062, 1.0), None, None),
    ("Albedo Variation", "F", 0.25, 0.0, 1.0),
    ("Fresh Crater Brightness", "F", 0.6, 0.0, 3.0),
    ("Fresh Crater Fraction", "F", 0.03, 0.0, 1.0),
    ("Ray Strength", "F", 0.6, 0.0, 2.0),
    ("Ray Density", "F", 0.25, 0.0, 1.0),
    ("Ray Length", "F", 0.6, 0.05, 2.0),
    ("Emission Strength", "F", 0.0, 0.0, 100.0),
    ("Emission Tint", "C", (1.0, 1.0, 1.0, 1.0), None, None),
]

LAYER_MULTS = [1.0, 2.2, 4.8, 10.5, 23.0]   # crater octaves


def build_surface_group():
    ng = reusable_group(GROUP_NAME, [p[0] for p in PARAMS], SURFACE_OUTPUTS)
    if ng:
        return ng
    layer = build_layer_group()
    ng = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")
    for name, kind, d, lo, hi in PARAMS:
        add_socket(ng, name, 'INPUT', kind, d, lo, hi)
    add_socket(ng, "Color", 'OUTPUT', "C")
    add_socket(ng, "Height", 'OUTPUT', "F")
    add_socket(ng, "Mare", 'OUTPUT', "F")
    add_socket(ng, "Emission", 'OUTPUT', "C")
    add_socket(ng, "Emission Strength", 'OUTPUT', "F")

    b = Builder(ng)
    gi = b.node("NodeGroupInput")
    I = gi.outputs
    b.x = 220
    tc = b.node("ShaderNodeTexCoord")
    P = b.vmath('NORMALIZE', tc.outputs["Object"])

    # ---- maria mask: low-frequency noise + near-side bias, soft edges -------
    seedw = I["Seed"]
    mn = b.noise(P, I["Mare Scale"], 3.0, w=seedw, rough=0.55)
    near = b.vmath('DOT_PRODUCT', P, (0.0, -1.0, 0.0))
    mval = b.math('ADD', mn, b.math('MULTIPLY', near, b.math('MULTIPLY', I["Near Side Bias"], 0.35)))
    thr = b.math('SUBTRACT', 0.72, b.math('MULTIPLY', I["Mare Amount"], 0.3))
    edge_n = b.noise(P, 9.0, 4.0, w=b.math('ADD', seedw, 3.3))
    mval = b.math('MULTIPLY_ADD', b.math('SUBTRACT', edge_n, 0.5), 0.05, mval)
    mr = b.node("ShaderNodeMapRange", interpolation_type='SMOOTHSTEP')
    b.link(mval, mr.inputs["Value"])
    b.link(b.math('SUBTRACT', thr, I["Mare Softness"]), mr.inputs["From Min"])
    b.link(b.math('ADD', thr, I["Mare Softness"]), mr.inputs["From Max"])
    mare = mr.outputs["Result"]

    # round impact basins (Imbrium / Serenitatis / Crisium type), near-side biased
    bv = b.node("ShaderNodeTexVoronoi", voronoi_dimensions='4D', feature='F1')
    b.link(P, bv.inputs["Vector"])
    b.link(b.math('MULTIPLY', I["Mare Scale"], 0.9), bv.inputs["Scale"])
    b.link(b.math('ADD', seedw, 5.0), bv.inputs["W"])
    bsep = b.node("ShaderNodeSeparateColor")
    b.link(bv.outputs["Color"], bsep.inputs["Color"])
    brad = b.math('MULTIPLY_ADD', bsep.outputs[0], 0.15, 0.25)
    bnear = b.smooth(-0.3, 0.5, b.vmath('DOT_PRODUCT', b.vmath('NORMALIZE', bv.outputs["Position"]), (0.0, -1.0, 0.0)))
    bnear = b.math('MULTIPLY_ADD', b.math('SUBTRACT', bnear, 1.0), I["Near Side Bias"], 1.0)
    bpresent = b.math('LESS_THAN', bsep.outputs[1], b.math('MULTIPLY', b.math('MULTIPLY', I["Mare Amount"], 1.1), bnear))
    bdist = b.math('MULTIPLY_ADD', b.math('SUBTRACT', edge_n, 0.5), 0.12, bv.outputs["Distance"])
    bmask = b.math('MULTIPLY', b.smooth_inv(b.math('MULTIPLY', brad, 0.85), brad, bdist), bpresent)
    mare = b.math('MAXIMUM', mare, bmask)

    # ---- craters: several Voronoi octaves -------------------------------------
    keep = b.math('SUBTRACT', 1.0, b.math('MULTIPLY', mare, I["Mare Crater Reduction"]))
    height = None
    fresh = None
    for i, mult in enumerate(LAYER_MULTS):
        gn = b.node("ShaderNodeGroup")
        gn.node_tree = layer
        b.link(P, gn.inputs["Vector"])
        b.link(b.math('MULTIPLY', I["Crater Scale"], mult), gn.inputs["Scale"])
        b.link(I["Crater Size"], gn.inputs["Size"])
        b.link(I["Crater Density"], gn.inputs["Density"])
        depth = I["Crater Depth"] if i < 2 else b.math('MULTIPLY', I["Crater Depth"], I["Small Crater Amount"])
        b.link(depth, gn.inputs["Depth"])
        b.link(b.math('ADD', seedw, 11.7 * (i + 1)), gn.inputs["Seed"])
        b.link(I["Fresh Crater Fraction"], gn.inputs["Fresh Fraction"])
        # maria were flooded after most craters formed: big ones vanish there
        k = keep if i < 3 else b.math('MAXIMUM', keep, 0.5)
        h = b.math('MULTIPLY', gn.outputs["Height"], k)
        height = h if height is None else b.math('ADD', height, h)
        f = gn.outputs["Fresh"]
        fresh = f if fresh is None else b.math('MAXIMUM', fresh, f)

    # basins sit lower; rough highland undulation
    hl = b.math('MULTIPLY', b.math('SUBTRACT', b.noise(P, 2.5, 5.0, w=b.math('ADD', seedw, 7.0)), 0.5), 0.006)
    height = b.math('ADD', height, b.math('MULTIPLY', hl, b.math('SUBTRACT', 1.0, mare)))
    height = b.math('SUBTRACT', height, b.math('MULTIPLY', mare, 0.004))

    # ---- ray systems (bright streaks from a few young craters) ---------------
    rv = b.node("ShaderNodeTexVoronoi", voronoi_dimensions='4D', feature='F1')
    b.link(P, rv.inputs["Vector"])
    rv.inputs["Scale"].default_value = 1.6
    b.link(b.math('ADD', seedw, 41.0), rv.inputs["W"])
    rsep = b.node("ShaderNodeSeparateColor")
    b.link(rv.outputs["Color"], rsep.inputs["Color"])
    rpresent = b.math('LESS_THAN', rsep.outputs[0], I["Ray Density"])
    rdir = b.vmath('NORMALIZE', b.vmath('SUBTRACT', P, rv.outputs["Position"]))
    streak = b.noise(b.vmath('SCALE', rdir, scale=25.0), 1.0, 2.0,
                     w=b.math('MULTIPLY', rsep.outputs[1], 100.0))
    streak = b.smooth(0.5, 0.68, streak)
    fall = b.smooth_inv(0.0, I["Ray Length"], rv.outputs["Distance"])
    core = b.smooth_inv(0.0, 0.08, rv.outputs["Distance"])
    rays = b.math('MULTIPLY', b.math('MAXIMUM', b.math('MULTIPLY', streak, fall), core), rpresent)
    rays = b.math('MULTIPLY', rays, I["Ray Strength"], clamp=True)

    # ---- albedo ---------------------------------------------------------------
    v1 = b.noise(P, 4.0, 6.0, w=b.math('ADD', seedw, 21.0))
    v2 = b.noise(P, 2.0, 3.0, w=b.math('ADD', seedw, 31.0))
    mare_col = b.mix_col(b.smooth(0.4, 0.6, v2), I["Mare Color"], I["Mare Color 2"])
    col = b.mix_col(mare, I["Highland Color"], mare_col)
    var = b.math('MULTIPLY_ADD', b.math('SUBTRACT', v1, 0.5), b.math('MULTIPLY', I["Albedo Variation"], 2.0), 1.0)
    cm = b.node("ShaderNodeMix", data_type='RGBA', blend_type='MULTIPLY')
    cm.inputs[0].default_value = 1.0
    b.link(col, cm.inputs[6])
    b.link(b.node("ShaderNodeCombineColor").outputs[0], cm.inputs[7])
    comb = cm.inputs[7].links[0].from_node
    for j in range(3):
        b.link(var, comb.inputs[j])
    col = cm.outputs[2]
    bright = b.math('MULTIPLY', fresh, I["Fresh Crater Brightness"])
    add = b.node("ShaderNodeMix", data_type='RGBA', blend_type='SCREEN')
    b.link(b.math('MINIMUM', bright, 1.0), add.inputs[0])
    b.link(col, add.inputs[6])
    add.inputs[7].default_value = (0.35, 0.34, 0.33, 1.0)
    col = add.outputs[2]
    col = b.mix_col(rays, col, (0.32, 0.31, 0.30, 1.0))

    height = b.math('MULTIPLY', height, I["Relief"])

    b.x += 300
    b.y = 0
    go = b.node("NodeGroupOutput")
    b.link(col, go.inputs["Color"])
    b.link(height, go.inputs["Height"])
    b.link(mare, go.inputs["Mare"])
    # emission uses the surface albedo (maria stay dark), tinted
    et = b.node("ShaderNodeMix", data_type='RGBA', blend_type='MULTIPLY')
    et.inputs[0].default_value = 1.0
    b.link(col, et.inputs[6])
    b.link(I["Emission Tint"], et.inputs[7])
    b.link(et.outputs[2], go.inputs["Emission"])
    b.link(I["Emission Strength"], go.inputs["Emission Strength"])
    return ng


def build_material():
    group = build_surface_group()
    mat = bpy.data.materials.new("Moon")
    if not getattr(mat, "node_tree", None) or not mat.use_nodes:
        mat.use_nodes = True        # no-op / deprecated on Blender 5.x
    N, L = mat.node_tree.nodes, mat.node_tree.links
    N.clear()
    g = N.new("ShaderNodeGroup"); g.node_tree = group; g.location = (-300, 0)
    g.name = g.label = GROUP_NAME
    g.width = 260
    bsdf = N.new("ShaderNodeBsdfDiffuse"); bsdf.location = (100, 100)
    bsdf.inputs["Roughness"].default_value = 1.0
    disp = N.new("ShaderNodeDisplacement"); disp.location = (100, -150)
    disp.inputs["Midlevel"].default_value = 0.0
    disp.inputs["Scale"].default_value = 1.0
    out = N.new("ShaderNodeOutputMaterial"); out.location = (350, 0)
    L.new(g.outputs["Color"], bsdf.inputs["Color"])
    L.new(g.outputs["Height"], disp.inputs["Height"])
    emit = N.new("ShaderNodeEmission"); emit.location = (100, 300)
    L.new(g.outputs["Emission"], emit.inputs["Color"])
    L.new(g.outputs["Emission Strength"], emit.inputs["Strength"])
    addsh = N.new("ShaderNodeAddShader"); addsh.location = (250, 150)
    L.new(bsdf.outputs[0], addsh.inputs[0])
    L.new(emit.outputs[0], addsh.inputs[1])
    L.new(addsh.outputs[0], out.inputs["Surface"])
    L.new(disp.outputs[0], out.inputs["Displacement"])
    # true displacement in Cycles, bump everywhere else
    for owner in (mat, getattr(mat, "cycles", None)):
        if owner is not None and hasattr(owner, "displacement_method"):
            try:
                owner.displacement_method = 'BOTH'
            except Exception:
                pass
    return mat


# ============================================================================
# Operator / UI
# ============================================================================

def find_moon_group_node(obj):
    if not obj or not obj.active_material or not obj.active_material.node_tree:
        return None
    for n in obj.active_material.node_tree.nodes:
        if n.type == 'GROUP' and n.node_tree and n.node_tree.name.startswith(GROUP_NAME):
            return n
    return None


class MESH_OT_add_moon(bpy.types.Operator):
    """Add a procedural moon (adjust it in the Sidebar > Moon panel)"""
    bl_idname = "mesh.add_moon"
    bl_label = "Moon"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=1.0, min=0.001, soft_max=1000.0, unit='LENGTH')
    subdivisions: IntProperty(name="Subdivisions", default=6, min=3, max=7)
    render_subdiv: IntProperty(name="Render Subdivision", default=2, min=0, max=4,
                               description="Extra subdivision at render time (Cycles displacement)")

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=self.subdivisions, radius=1.0,
                                              location=context.scene.cursor.location)
        obj = context.active_object
        obj.name = obj.data.name = "Moon"
        obj.scale = (self.radius,) * 3
        bpy.ops.object.shade_smooth()
        sub = obj.modifiers.new("Subdivision", 'SUBSURF')
        sub.levels = 0
        sub.render_levels = self.render_subdiv
        obj.data.materials.append(build_material())
        return {'FINISHED'}


class VIEW3D_PT_moon(bpy.types.Panel):
    bl_label = "Moon"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Moon"

    def draw(self, context):
        lay = self.layout
        lay.operator(MESH_OT_add_moon.bl_idname, text="Add Moon", icon='MESH_UVSPHERE')
        gn = find_moon_group_node(context.active_object)
        if gn is None:
            lay.label(text="Select a moon to edit it")
            return
        sections = {
            "Seed": "General", "Crater Scale": "Craters", "Mare Amount": "Maria",
            "Highland Color": "Color", "Fresh Crater Brightness": "Young Craters / Rays",
            "Emission Strength": "Emission",
        }
        col = lay.column(align=True)
        for sock in gn.inputs:
            if sock.name in sections:
                lay.separator()
                lay.label(text=sections[sock.name])
                col = lay.column(align=True)
            if not sock.is_linked and hasattr(sock, "default_value"):
                col.prop(sock, "default_value", text=sock.name)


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

"""Flowers and leaves floating on water.

Separate from the vines: single flowers and single leaves (made exactly like the ones on the vines)
are scattered over a water object and drift on it. A Geometry Nodes simulation zone moves them a
little every frame along a slow, swirling flow, keeps them from piling on top of each other, and
casts a ray down onto the water's *evaluated* surface each frame, so they ride the water: if the
water moves or waves (Ocean modifier, displacement, shape keys, a fluid-simulation mesh...), the
flowers and leaves rise, fall and tilt with it.

Objects: <water>_FloatFlowers / <water>_FloatLeaves (points + the Geometry Nodes modifier); their
prototypes (a few variants each) live in a collection excluded from the view layer.
"""

import math
import random

import bpy
from mathutils import Vector

from . import flowers, leaves, pipeline
from .mesh import MeshBuilder, build_mesh, tube

FLOAT_PROP = "vine_grow_float"  # on the floating objects: name of the water object
KIND_PROP = "vine_grow_float_kind"
N_VARIANTS = {"FLOWERS": 12, "LEAVES": 8}  # each flower variant has its own irregular shape
UP = Vector((0.0, 0.0, 1.0))


def _identity_push(p):
    return p, None


class _OnWater:
    """Leaf settings as they are on water: the blade does not arch down under its own weight."""

    def __init__(self, P):
        self._P = P

    def __getattr__(self, name):
        if name == "leaf_droop":
            return 0.0
        return getattr(self._P, name)


def _scale(P):
    t = P.target
    return pipeline.target_scale(t, P) if t is not None else 1.0


# ----------------------------------------------------------------------
# One flower / one leaf, built around the origin; z = 0 is the water line
# ----------------------------------------------------------------------
def _flower_mesh(name, P, scale, rng):
    b = MeshBuilder()
    L = P.flower_size * scale * rng.uniform(0.8, 1.2)
    opening = max(0.05, min(1.0, P.flower_open * rng.uniform(0.85, 1.1)))
    # petals and the yellow centre column only (no stalk, receptacle or sepals); the floor of the dish sits
    # just above the water line
    base = Vector((0.0, 0.0, -flowers._height(0.12, opening) * L + 0.02 * L))
    pl = L * 0.25  # (not built)
    stem = base - UP * (L * (flowers.REC_LEN + 0.25))
    flowers._make(b, P, rng, _identity_push, {}, 0.0, stem, UP.copy(), UP.copy(), base, L, pl, L * 0.05, opening,
                  petals_only=True, irregular=rng)
    return build_mesh(b, name, lambda p: p, "flower_color", attrs=()), L


def _leaf_mesh(name, P, scale, rng):
    b = MeshBuilder()
    L = P.leaf_size * scale * (1.0 + P.leaf_size_var * rng.uniform(-1.0, 1.0))
    young = rng.uniform(0.0, 0.5)
    col = Vector(P.leaf_color).lerp(Vector(P.leaf_color_young), young) * rng.uniform(0.85, 1.15)
    col = (min(col.x, 1.0), min(col.y, 1.0), min(col.z, 1.0), 1.0)
    A, S, N = Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), UP.copy()
    base = Vector((0.0, 0.0, 0.0))
    pl = L * P.leaf_petiole * 0.4  # a short piece of the petiole
    if pl > 1e-6:
        n0 = len(b.verts)
        rr = L * 0.018
        tube(b, [base - A * pl, base - A * (pl * 0.5), base], [N] * 3, [rr * 0.8, rr * 0.9, rr],
             [{}] * 3, [0.0] * 3, [0.0] * 3, 4)
        for v in range(n0, len(b.verts)):
            b.col_of[v] = col
    leaves._blade(b, base, A, S, N, L, _OnWater(P), _identity_push, {}, 0.0, col, rng)
    # centre it (it turns about its middle) and let its lowest point dip just under the water
    cx = sum(v.x for v in b.verts) / len(b.verts)
    cy = sum(v.y for v in b.verts) / len(b.verts)
    zmin = min(v.z for v in b.verts)
    shift = Vector((cx, cy, zmin + 0.015 * L))
    b.verts = [v - shift for v in b.verts]
    return build_mesh(b, name, lambda p: p, "leaf_color", attrs=()), L


# ----------------------------------------------------------------------
# Scatter on the water surface
# ----------------------------------------------------------------------
def _water_triangles(context, water):
    dg = context.evaluated_depsgraph_get()
    ev = water.evaluated_get(dg)
    me = ev.to_mesh()
    mw = water.matrix_world
    tris = []
    try:
        me.calc_loop_triangles()
        co = [mw @ v.co for v in me.vertices]
        for t in me.loop_triangles:
            a, b, c = (co[i] for i in t.vertices)
            area = (b - a).cross(c - a).length * 0.5
            if area > 0.0:
                tris.append((a, b, c, area))
    finally:
        ev.to_mesh_clear()
    return tris


def _scatter(tris, count, spacing, rng):
    if not tris or count <= 0:
        return []
    total = sum(t[3] for t in tris)
    acc, cum = 0.0, []
    for t in tris:
        acc += t[3]
        cum.append(acc)
    pts = []
    tries = 0
    while len(pts) < count and tries < count * 60:
        tries += 1
        x = rng.random() * total
        lo, hi = 0, len(cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] < x:
                lo = mid + 1
            else:
                hi = mid
        a, b, c, _ = tris[lo]
        u, v = rng.random(), rng.random()
        if u + v > 1.0:
            u, v = 1.0 - u, 1.0 - v
        p = a + (b - a) * u + (c - a) * v
        sp = spacing if tries < count * 30 else spacing * 0.5  # crowded: allow them closer
        if all((p - q).length >= sp for q in pts):
            pts.append(p)
    return pts


# ----------------------------------------------------------------------
# Geometry Nodes: drift on the water (simulation zone)
# ----------------------------------------------------------------------
def _add_input(ng, name, socket_type):
    if hasattr(ng, "interface"):
        return ng.interface.new_socket(name=name, in_out="INPUT", socket_type=socket_type)
    return ng.inputs.new(socket_type, name)  # Blender 3.6


def _add_output(ng, name, socket_type):
    if hasattr(ng, "interface"):
        return ng.interface.new_socket(name=name, in_out="OUTPUT", socket_type=socket_type)
    return ng.outputs.new(socket_type, name)


def _build_group(name, water, items, values):
    """One node group per floating object. The water, the prototypes and the numbers are set inside
    the group (Value nodes named like the keys of `values`), which works the same in Blender 3.6 - 5.x."""
    ng = bpy.data.node_groups.get(name)
    if ng is not None:
        bpy.data.node_groups.remove(ng)
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    _add_input(ng, "Geometry", "NodeSocketGeometry")
    _add_output(ng, "Geometry", "NodeSocketGeometry")
    N, Lk = ng.nodes, ng.links

    gin = N.new("NodeGroupInput")
    gout = N.new("NodeGroupOutput")
    val = {}
    for key, v in values.items():
        n = N.new("ShaderNodeValue")
        n.name = n.label = key
        n.outputs[0].default_value = v
        val[key] = n.outputs[0]

    def node(kind, **props):
        n = N.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def link(a, b):
        Lk.new(a, b)

    def math(op, a=None, b=None):
        n = node("ShaderNodeMath", operation=op)
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                n.inputs[i].default_value = x
            else:
                link(x, n.inputs[i])
        return n.outputs[0]

    def vmath(op, a=None, b=None, scale=None):
        n = node("ShaderNodeVectorMath", operation=op)
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (tuple, Vector)):
                n.inputs[i].default_value = tuple(x)
            else:
                link(x, n.inputs[i])
        if scale is not None:
            s = n.inputs["Scale"]
            if isinstance(scale, (int, float)):
                s.default_value = scale
            else:
                link(scale, s)
        return n.outputs["Value"] if op in ("LENGTH", "DOT_PRODUCT", "DISTANCE") else n.outputs["Vector"]

    def named(name, data_type):
        n = node("GeometryNodeInputNamedAttribute", data_type=data_type)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def store(geo, name, data_type, value):
        n = node("GeometryNodeStoreNamedAttribute", data_type=data_type, domain="POINT")
        link(geo, n.inputs["Geometry"])
        n.inputs["Name"].default_value = name
        sock = [s for s in n.inputs if s.name == "Value" and s.enabled][0]
        link(value, sock)
        return n.outputs["Geometry"]

    def switch_vec(cond, if_false, if_true):
        n = node("GeometryNodeSwitch", input_type="VECTOR")
        ins = [s for s in n.inputs if s.enabled]
        link(cond, ins[0])
        link(if_false, ins[1])
        link(if_true, ins[2])
        return [s for s in n.outputs if s.enabled][0]

    # --- simulation zone ---
    si = node("GeometryNodeSimulationInput")
    so = node("GeometryNodeSimulationOutput")
    si.pair_with_output(so)
    link(gin.outputs["Geometry"], si.inputs["Geometry"])
    geo = si.outputs["Geometry"]
    dt = si.outputs["Delta Time"]

    pos = node("GeometryNodeInputPosition").outputs["Position"]
    seconds = node("GeometryNodeInputSceneTime").outputs["Seconds"]

    # slow swirling flow: 4D noise over the surface, horizontal only
    inv = math("DIVIDE", 1.0, val["Flow Size"])
    noise = node("ShaderNodeTexNoise", noise_dimensions="4D")
    link(vmath("SCALE", pos, scale=inv), noise.inputs["Vector"])
    link(math("MULTIPLY", seconds, 0.05), noise.inputs["W"])
    noise.inputs["Scale"].default_value = 1.0
    noise.inputs["Detail"].default_value = 1.0
    flow = vmath("SUBTRACT", noise.outputs["Color"], (0.5, 0.5, 0.5))
    flow = vmath("MULTIPLY", flow, (1.0, 1.0, 0.0))
    step = math("MULTIPLY", math("MULTIPLY", val["Speed"], dt), 4.0)
    flow = vmath("SCALE", flow, scale=step)

    # keep apart: move away from the nearest neighbour while closer than Spacing
    near = node("GeometryNodeIndexOfNearest")
    link(pos, near.inputs["Position"])
    smp = node("GeometryNodeSampleIndex", data_type="FLOAT_VECTOR", domain="POINT")
    link(geo, smp.inputs["Geometry"])
    link(pos, [s for s in smp.inputs if s.name == "Value" and s.enabled][0])
    link(near.outputs["Index"], smp.inputs["Index"])
    away = vmath("MULTIPLY", vmath("SUBTRACT", pos, [s for s in smp.outputs if s.enabled][0]), (1.0, 1.0, 0.0))
    gap = vmath("LENGTH", away)
    amount = math("MULTIPLY", math("MAXIMUM", math("SUBTRACT", val["Spacing"], gap), 0.0), 0.3)
    sep = vmath("SCALE", vmath("NORMALIZE", away), scale=amount)

    moved = vmath("ADD", vmath("ADD", pos, flow), sep)

    # ride the water: ray straight down onto its evaluated surface (follows waves / deformation)
    info = node("GeometryNodeObjectInfo", transform_space="RELATIVE")
    info.inputs["Object"].default_value = water
    up = node("ShaderNodeCombineXYZ")
    link(val["Ray Height"], up.inputs["Z"])
    ray = node("GeometryNodeRaycast")
    link(info.outputs["Geometry"], ray.inputs["Target Geometry"])
    link(vmath("ADD", moved, up.outputs["Vector"]), ray.inputs["Source Position"])
    ray.inputs["Ray Direction"].default_value = (0.0, 0.0, -1.0)
    link(math("MULTIPLY", val["Ray Height"], 2.0), ray.inputs["Ray Length"])
    hit = ray.outputs["Is Hit"]
    new_pos = switch_vec(hit, pos, ray.outputs["Hit Position"])  # off the water: stay where it was
    new_n = switch_vec(hit, named("vg_n", "FLOAT_VECTOR"), ray.outputs["Hit Normal"])

    setp = node("GeometryNodeSetPosition")
    link(geo, setp.inputs["Geometry"])
    link(new_pos, setp.inputs["Position"])
    g = store(setp.outputs["Geometry"], "vg_n", "FLOAT_VECTOR", new_n)
    yaw = math("ADD", named("vg_yaw", "FLOAT"),
               math("MULTIPLY", math("MULTIPLY", named("vg_spin", "FLOAT"), val["Turn"]), dt))
    g = store(g, "vg_yaw", "FLOAT", yaw)
    link(g, so.inputs["Geometry"])

    # --- instances: face along the water normal, tilted a little, turned by the yaw ---
    coll = node("GeometryNodeCollectionInfo", transform_space="ORIGINAL")
    coll.inputs["Collection"].default_value = items
    coll.inputs["Separate Children"].default_value = True
    coll.inputs["Reset Children"].default_value = True
    inst = node("GeometryNodeInstanceOnPoints")
    link(so.outputs["Geometry"], inst.inputs["Points"])
    link(coll.outputs[0], inst.inputs["Instance"])
    inst.inputs["Pick Instance"].default_value = True
    link(named("vg_var", "INT"), inst.inputs["Instance Index"])
    link(named("vg_scale", "FLOAT"), inst.inputs["Scale"])

    tdir = named("vg_tdir", "FLOAT")
    tilt_axis = node("ShaderNodeCombineXYZ")
    link(math("COSINE", tdir), tilt_axis.inputs["X"])
    link(math("SINE", tdir), tilt_axis.inputs["Y"])
    nrm = named("vg_n", "FLOAT_VECTOR")
    tilt = named("vg_tilt", "FLOAT")
    yaw_now = named("vg_yaw", "FLOAT")
    try:
        align = node("FunctionNodeAlignRotationToVector", axis="Z")
        link(nrm, align.inputs["Vector"])
        r_tilt = node("FunctionNodeAxisAngleToRotation")
        link(tilt_axis.outputs["Vector"], r_tilt.inputs["Axis"])
        link(tilt, r_tilt.inputs["Angle"])
        r_yaw = node("FunctionNodeAxisAngleToRotation")
        r_yaw.inputs["Axis"].default_value = (0.0, 0.0, 1.0)
        link(yaw_now, r_yaw.inputs["Angle"])
        rot1 = node("FunctionNodeRotateRotation", rotation_space="LOCAL")
        link(align.outputs["Rotation"], rot1.inputs["Rotation"])
        link(r_tilt.outputs["Rotation"], rot1.inputs["Rotate By"])
        rot2 = node("FunctionNodeRotateRotation", rotation_space="LOCAL")
        link(rot1.outputs["Rotation"], rot2.inputs["Rotation"])
        link(r_yaw.outputs["Rotation"], rot2.inputs["Rotate By"])
        link(rot2.outputs["Rotation"], inst.inputs["Rotation"])
    except RuntimeError:  # Blender before 4.2: Euler rotations
        align = node("FunctionNodeAlignEulerToVector", axis="Z")
        link(nrm, align.inputs["Vector"])

        def rotate(rot, axis_sock, axis_value, angle):
            n = N.new("FunctionNodeRotateEuler")
            for attr, val in (("rotation_type", "AXIS_ANGLE"), ("type", "AXIS_ANGLE"), ("space", "LOCAL")):
                if hasattr(n, attr):
                    setattr(n, attr, val)
            link(rot, n.inputs["Rotation"])
            ax = [s for s in n.inputs if s.name == "Axis"][0]
            if axis_sock is not None:
                link(axis_sock, ax)
            else:
                ax.default_value = axis_value
            link(angle, [s for s in n.inputs if s.name == "Angle"][0])
            return n.outputs[0]

        e = rotate(align.outputs["Rotation"], tilt_axis.outputs["Vector"], None, tilt)
        e = rotate(e, None, (0.0, 0.0, 1.0), yaw_now)
        link(e, inst.inputs["Rotation"])
    link(inst.outputs["Instances"], gout.inputs[0])

    # tidy layout (not needed to work, just readable if opened)
    for k, n in enumerate(N):
        n.location = ((k % 8) * 220.0, -(k // 8) * 260.0)
    return ng


# ----------------------------------------------------------------------
# Create / remove
# ----------------------------------------------------------------------
def float_objects(water_name):
    return [o for o in bpy.data.objects if o.get(FLOAT_PROP) == water_name]


def remove(water_name):
    for o in float_objects(water_name):
        coll = o.get("vine_grow_float_protos")
        me = o.data
        groups = [m.node_group for m in o.modifiers if m.type == "NODES" and m.node_group]
        bpy.data.objects.remove(o, do_unlink=True)
        for g in groups:
            if g.users == 0:
                bpy.data.node_groups.remove(g)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
        c = bpy.data.collections.get(coll) if coll else None
        if c is not None:
            for p in list(c.objects):
                pm = p.data
                bpy.data.objects.remove(p, do_unlink=True)
                if pm is not None and pm.users == 0:
                    bpy.data.meshes.remove(pm)
            bpy.data.collections.remove(c)


def _exclude(context, coll):
    def walk(lc):
        if lc.collection == coll:
            return lc
        for ch in lc.children:
            r = walk(ch)
            if r:
                return r
        return None

    lc = walk(context.view_layer.layer_collection)
    if lc is not None:
        lc.exclude = True


def create(context, water, report):
    P = context.scene.vine_grow
    scale = _scale(P)
    size_scale = scale * P.float_size
    rng = random.Random(P.seed + 23)
    tris = _water_triangles(context, water)
    if not tris:
        report({"ERROR"}, "水面に面がありません")
        return False
    remove(water.name)
    mat_owner = P.target if P.target is not None else water
    dims = water.dimensions
    ray_h = max(dims.x, dims.y, dims.z) + 1.0
    home = water.users_collection[0] if water.users_collection else context.scene.collection
    kinds = [k for k in ("FLOWERS", "LEAVES") if P.float_kind in (k, "BOTH")]
    made = {}
    for kind in kinds:
        count = P.float_flowers if kind == "FLOWERS" else P.float_leaves
        if count <= 0:
            continue
        label = "Flowers" if kind == "FLOWERS" else "Leaves"
        # prototypes (a few variants), kept in a collection excluded from the view layer
        cname = "%s_Float%s_素材" % (water.name, label)
        old = bpy.data.collections.get(cname)
        if old is not None:
            bpy.data.collections.remove(old)
        coll = bpy.data.collections.new(cname)
        context.scene.collection.children.link(coll)
        _exclude(context, coll)
        sizes = []
        for v in range(N_VARIANTS[kind]):
            pname = "%s_Float%s_%02d" % (water.name, label, v)
            if kind == "FLOWERS":
                me, L = _flower_mesh(pname, P, size_scale, rng)
                mat = pipeline.flower_material(mat_owner, P)
            else:
                me, L = _leaf_mesh(pname, P, size_scale, rng)
                mat = pipeline.leaf_material(mat_owner, P)
            me.materials.append(mat)
            po = bpy.data.objects.new(pname, me)
            coll.objects.link(po)
            sizes.append(L)
        size = sum(sizes) / len(sizes)
        spacing = size * (1.3 if kind == "FLOWERS" else 1.1)

        pts = _scatter(tris, count, spacing, rng)
        name = "%s_Float%s" % (water.name, label)
        me = bpy.data.meshes.new(name)
        me.from_pydata([tuple(p) for p in pts], [], [])
        me.update()
        n = len(pts)
        for attr, typ, vals in (
                ("vg_var", "INT", [rng.randrange(N_VARIANTS[kind]) for _ in range(n)]),
                ("vg_yaw", "FLOAT", [rng.uniform(0.0, math.tau) for _ in range(n)]),
                ("vg_spin", "FLOAT", [rng.uniform(-1.0, 1.0) for _ in range(n)]),
                ("vg_tilt", "FLOAT", [rng.uniform(0.0, 0.15 if kind == "FLOWERS" else 0.06) for _ in range(n)]),
                ("vg_tdir", "FLOAT", [rng.uniform(0.0, math.tau) for _ in range(n)]),
                ("vg_scale", "FLOAT", [rng.uniform(0.9, 1.1) for _ in range(n)])):
            a = me.attributes.new(name=attr, type=typ, domain="POINT")
            a.data.foreach_set("value", vals)
        obj = bpy.data.objects.new(name, me)
        obj[FLOAT_PROP] = water.name
        obj[KIND_PROP] = kind
        obj["vine_grow_float_protos"] = coll.name
        home.objects.link(obj)
        shown = P.show_flowers if kind == "FLOWERS" else P.show_leaves  # same eye buttons as on the vines
        obj.hide_viewport = obj.hide_render = not shown
        mod = obj.modifiers.new("水に浮かぶ", "NODES")
        mod.node_group = _build_group(name, water, coll, {
            "Speed": P.float_speed * scale, "Flow Size": size * 10.0, "Turn": 0.3,
            "Spacing": spacing, "Ray Height": ray_h})
        made[kind] = n
    if not made:
        report({"ERROR"}, "浮かべる数が 0 です")
        return False
    P.last_message = "水に浮かべました: " + " / ".join(
        ("花 %d 輪" if k == "FLOWERS" else "葉 %d 枚") % v for k, v in made.items())
    report({"INFO"}, P.last_message)
    return True

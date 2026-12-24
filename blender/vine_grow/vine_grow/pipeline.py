"""Generation: origins -> vines (+ leaves) -> tube mesh bound to the target."""

import random
import time
import traceback

import bpy
from mathutils import Vector

from . import binding, colonize, flowers, leaves, points, tangle
from .mesh import MeshBuilder, assign_vertex_groups, blob, build_mesh, cap, refine, smooth_chain, taper_tip, tube
from .sampler import BodySampler

SOURCE_PROP = "vine_grow_source"
GROWTH_GROUP = "VineGrow_Growth"
GROWTH_NODE = "growth"
DISPLAY_NODE = "viewport_share"


def get_target(context):
    P = context.scene.vine_grow
    if P.target is not None:
        return P.target
    obj = context.active_object
    if obj and obj.type == "MESH" and not obj.get(SOURCE_PROP):
        return obj
    return None


def target_scale(target, P):
    """Lengths are given for a 1.7 m figure; scale them to the target's real (world) size."""
    if not P.auto_scale:
        return 1.0
    from mathutils import Vector
    corners = [target.matrix_world @ Vector(c) for c in target.bound_box]  # includes parent scale
    d = max(max(c[i] for c in corners) - min(c[i] for c in corners) for i in range(3))
    return d / 1.7 if d > 1e-6 else 1.0


LEAVES_PROP = "vine_grow_leaves"
FLOWERS_PROP = "vine_grow_flowers"


def leaves_objects(target):
    return [o for o in network_objects(target) if o.get(LEAVES_PROP)]


def vine_objects(target):
    return [o for o in network_objects(target) if not o.get(LEAVES_PROP) and not o.get(FLOWERS_PROP)]


def flowers_objects(target):
    return [o for o in network_objects(target) if o.get(FLOWERS_PROP)]


def _floating_objects(kind):
    """Flowers / leaves floating on water (any water object): kind 'FLOWERS' or 'LEAVES'."""
    return [o for o in bpy.data.objects if o.get("vine_grow_float") and o.get("vine_grow_float_kind") == kind]


def sync_leaf_visibility(target, show):
    """Leaves on the vines of `target` (if any) and the leaves floating on water."""
    objs = (leaves_objects(target) if target is not None else []) + _floating_objects("LEAVES")
    for o in objs:
        o.hide_viewport = not show
        o.hide_render = not show


def sync_flower_visibility(target, show):
    """Flowers on the vines of `target` (if any) and the flowers floating on water."""
    objs = (flowers_objects(target) if target is not None else []) + _floating_objects("FLOWERS")
    for o in objs:
        o.hide_viewport = not show
        o.hide_render = not show


def network_objects(target):
    return [o for o in bpy.data.objects if o.get(SOURCE_PROP) == target.name]


def remove_network(target):
    for obj in network_objects(target):
        data = obj.data
        groups = [m.node_group for m in obj.modifiers if m.type == "NODES" and m.node_group]
        bpy.data.objects.remove(obj, do_unlink=True)
        for g in groups:
            if g.users == 0:
                bpy.data.node_groups.remove(g)
        if isinstance(data, bpy.types.Mesh) and data.users == 0:
            bpy.data.meshes.remove(data)


# ----------------------------------------------------------------------
def generate(report, context, target):
    P = context.scene.vine_grow
    pset = points.get(target)
    if pset is None or not len(pset):
        return None, "点がありません。「全体に点を散布」してから、ブラシで密度を塗ってください"
    if max(pset.val) <= 0.0:
        return None, "密度が塗られていません。ブラシで点に密度を塗ってください"
    if P.density <= 0.0:
        return None, "つるの密度が 0 です"
    remove_network(target)
    mode = P.bind_mode
    if mode == "ARMATURE" and not binding.target_armatures(target):
        mode = "SURFACE" if target.data.shape_keys else "NONE"
    t0 = time.time()
    with binding.rest_pose(context, target, P.rest_pose):
        bone_names = binding.bone_names_of(target) if mode == "ARMATURE" else None
        sampler = BodySampler(context, target, "", bone_names)
        scale = target_scale(target, P)
        rng = random.Random(P.seed)
        params = [P]  # settings per owner index (all nodes use the overall settings)

        push = colonize.Pusher(sampler, P.clearance * scale)
        tree = colonize.Tree()
        field = tangle.PointField(sampler, pset, target.matrix_world, P, scale)
        if not field.ok():
            return None, "密度の点が少なすぎます"
        radii, owner = tangle.grow(tree, sampler, field, params, scale, push, rng)
        if len(tree.pos) < 2:
            return None, "つるが伸びませんでした（密度・長さを確認）"
        plen = colonize.path_lengths(tree)
        maxlen = max(plen) or 1.0
        rmax = P.fine_r_max * scale
        r_ref = [rmax]

        # every vine (a root and everything grown from it) gets one random number, so the viewport
        # can show only a share of the vines, each with its branches, tendrils and leaves
        root = []
        for i, par in enumerate(tree.parent):
            root.append(i if par < 0 else root[par])

        def vine_rand(i):
            return (root[i] * 0.6180339887498949 + 0.137) % 1.0

        weights_cache = {}

        def node_weights(i):
            w = weights_cache.get(i)
            if w is None:
                hit = sampler.nearest(tree.pos[i])
                w = weights_cache[i] = sampler.weights_at(hit) if hit else {}
            return w

        b = MeshBuilder()
        ch = tree.children()
        for seq in colonize.chains(tree):
            pts = smooth_chain([tree.pos[i].copy() for i in seq], push)  # smooth, keep it outside the body
            normals = [tree.normal[i] for i in seq]
            rs = [radii[i] for i in seq]
            # The child branch starts inside its parent's tube; give it the child's radius there.
            rs[0] = min(rs[0], rs[1] * 1.15) if len(rs) > 1 else rs[0]
            dists = [min(1.0, plen[i] / maxlen) for i in seq]
            thick = [min(1.0, r / rmax) for r in rs]
            ws = [node_weights(i) for i in seq]
            free_tip = not ch[seq[-1]]
            root_end = tree.parent[seq[0]] < 0
            if len(pts) > 1:
                if free_tip:  # a growing tip narrows to a fine point instead of ending cut off
                    rs = taper_tip(pts, rs, max(rs[-1] * 14.0, 0.006 * scale))
                else:  # only much thinner shoots go on from here (e.g. a curl): narrow down to them
                    r_next = max(radii[c] for c in ch[seq[-1]])
                    if r_next < rs[-1] * 0.7:
                        rs = taper_tip(pts, rs, max(rs[-1] * 10.0, 0.004 * scale), floor=r_next / rs[-1])
                if root_end:  # where a vine starts it narrows too, so it does not look cut off there
                    rs = list(reversed(taper_tip(list(reversed(pts)), list(reversed(rs)),
                                                 max(rs[0] * 14.0, 0.006 * scale), floor=0.25)))
            # round off the bends of the stems (extra rings only where they turn sharply; the thin,
            # tightly coiled tendrils are left as they are)
            if tree.kind[seq[-1]] != 2:
                pts, normals, rs, ws, dists, thick = refine(pts, normals, rs, ws, dists, thick)
            pts = [push(p)[0] for p in pts]
            b.cur_owner = owner[seq[1]] if len(seq) > 1 else owner[seq[0]]
            b.cur_rand = vine_rand(seq[-1])
            rings = tube(b, pts, normals, rs, ws, dists, thick, P.ring_res)
            if rings and root_end:  # pointed start of a vine
                t = pts[1] - pts[0]
                t = t.normalized() if t.length_squared > 1e-16 else normals[0]
                cap(b, pts[0], normals[0], -t, rs[0] * 3.0, rings[0], ws[0], dists[0], thick[0], flip=True)
            if rings and free_tip:  # pointed end
                t = pts[-1] - pts[-2]
                t = t.normalized() if t.length_squared > 1e-16 else normals[-1]
                cap(b, pts[-1], normals[-1], t, rs[-1] * 3.0, rings[-1], ws[-1], dists[-1], thick[-1])
        for i, kids in enumerate(ch):
            if len(kids) >= 2:
                b.cur_owner = owner[i]
                b.cur_rand = vine_rand(i)
                blob(b, tree.pos[i], radii[i] * 1.05, node_weights(i),
                     min(1.0, plen[i] / maxlen), min(1.0, radii[i] / rmax), seg=6, rings=4)

        # colour per vertex from the settings of its point (thin -> thick)
        cols = [(Vector(p.color_thin), Vector(p.color_thick)) for p in params]
        for v, (k, th) in enumerate(zip(b.owner, b.thick)):
            c = cols[k][0].lerp(cols[k][1], th)
            b.col_of[v] = (c.x, c.y, c.z, 1.0)
        name = target.name + "_Vines"
        me = build_mesh(b, name, sampler.to_local, "vine_color")
        obj = bpy.data.objects.new(name, me)
        obj[SOURCE_PROP] = target.name
        colls = target.users_collection or (context.scene.collection,)
        colls[0].objects.link(obj)
        binding.attach(obj, target)
        obj.hide_viewport = obj.hide_render = not P.show_vines
        try:
            obj.data.materials.append(material(target, P))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            report({"WARNING"}, "マテリアルの設定に失敗しました: %s" % exc)
        assign_vertex_groups(obj, b, bone_names if mode == "ARMATURE" else set())
        obj.hide_select = True
        if mode == "ARMATURE":
            binding.add_armature(obj, target)
        elif mode == "SURFACE":
            context.view_layer.update()
            binding.add_surface_deform(context, obj, target)
        growth = None
        try:
            growth = add_growth(obj, P.growth, P.viewport_ratio / 100.0)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            report({"WARNING"}, "成長アニメーションの設定に失敗しました: %s" % exc)

        # ---- leaves (a separate object, so they can be shown / hidden) ----
        n_leaves = 0
        if any(p.leaf_density > 0.0 for p in params):
            lb = MeshBuilder()
            lb.rand_of = vine_rand
            n_leaves = leaves.build(lb, tree, radii, owner, params, scale, push, random.Random(P.seed + 7),
                                    node_weights, lambda i: min(1.0, plen[i] / maxlen), r_ref)
            if n_leaves:
                lname = target.name + "_Leaves"
                lme = build_mesh(lb, lname, sampler.to_local, "leaf_color", attrs=("vine_dist", "vine_rand"))
                lobj = bpy.data.objects.new(lname, lme)
                lobj[SOURCE_PROP] = target.name
                lobj[LEAVES_PROP] = 1
                colls[0].objects.link(lobj)
                binding.attach(lobj, target)
                try:
                    lobj.data.materials.append(leaf_material(target, P))
                except Exception as exc:  # noqa: BLE001
                    traceback.print_exc()
                    report({"WARNING"}, "葉のマテリアルの設定に失敗しました: %s" % exc)
                assign_vertex_groups(lobj, lb, bone_names if mode == "ARMATURE" else set())
                lobj.hide_select = True
                if mode == "ARMATURE":
                    binding.add_armature(lobj, target)
                elif mode == "SURFACE":
                    context.view_layer.update()
                    binding.add_surface_deform(context, lobj, target)
                if growth is not None:  # same growth group: one value drives vines and leaves
                    gm = lobj.modifiers.new("成長", "NODES")
                    gm.node_group = growth.node_group
                sync_leaf_visibility(target, P.show_leaves)

        # ---- flowers (pumpkin-like; their own object and material) ----
        n_flowers = 0
        if any(p.flower_density > 0.0 for p in params):
            fb = MeshBuilder()
            fb.rand_of = vine_rand
            n_flowers = flowers.build(fb, tree, radii, owner, params, scale, push, random.Random(P.seed + 11),
                                      node_weights, lambda i: min(1.0, plen[i] / maxlen))
            if n_flowers:
                fname = target.name + "_Flowers"
                fme = build_mesh(fb, fname, sampler.to_local, "flower_color", attrs=("vine_dist", "vine_rand"))
                fobj = bpy.data.objects.new(fname, fme)
                fobj[SOURCE_PROP] = target.name
                fobj[FLOWERS_PROP] = 1
                colls[0].objects.link(fobj)
                binding.attach(fobj, target)
                try:
                    fobj.data.materials.append(flower_material(target, P))
                except Exception as exc:  # noqa: BLE001
                    traceback.print_exc()
                    report({"WARNING"}, "花のマテリアルの設定に失敗しました: %s" % exc)
                assign_vertex_groups(fobj, fb, bone_names if mode == "ARMATURE" else set())
                fobj.hide_select = True
                fobj.hide_viewport = fobj.hide_render = not P.show_flowers
                if mode == "ARMATURE":
                    binding.add_armature(fobj, target)
                elif mode == "SURFACE":
                    context.view_layer.update()
                    binding.add_surface_deform(context, fobj, target)
                if growth is not None:  # same growth group: flowers come out with the vines
                    gm = fobj.modifiers.new("成長", "NODES")
                    gm.node_group = growth.node_group
    stats = "つる: 節 %d / 枝 %d 本 / 葉 %d 枚 / 花 %d 輪 / 頂点 %d (%.1f秒)" % (
        len(tree.pos), len(colonize.chains(tree)), n_leaves, n_flowers, len(b.verts), time.time() - t0)
    return obj, stats


# ----------------------------------------------------------------------
# Growth animation (value lives in a Value node: works in Blender 3.6 - 5.x)
# ----------------------------------------------------------------------
def _new_growth_group(name, value, display=1.0):
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    if hasattr(ng, "interface"):
        ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    else:
        ng.inputs.new("NodeSocketGeometry", "Geometry")
        ng.outputs.new("NodeSocketGeometry", "Geometry")
    nodes, links = ng.nodes, ng.links
    gi = nodes.new("NodeGroupInput")
    go = nodes.new("NodeGroupOutput")
    val = nodes.new("ShaderNodeValue")
    val.name = val.label = GROWTH_NODE
    val.outputs[0].default_value = value
    attr = nodes.new("GeometryNodeInputNamedAttribute")
    attr.data_type = "FLOAT"
    attr.inputs["Name"].default_value = "vine_dist"
    cmp = nodes.new("FunctionNodeCompare")
    cmp.data_type = "FLOAT"
    cmp.operation = "GREATER_THAN"
    delete = nodes.new("GeometryNodeDeleteGeometry")
    delete.domain = "POINT"
    links.new(attr.outputs["Attribute"], cmp.inputs[0])
    links.new(val.outputs[0], cmp.inputs[1])
    links.new(gi.outputs[0], delete.inputs["Geometry"])
    # viewport only: hide all but a share of the vines (renders always show everything)
    disp = nodes.new("ShaderNodeValue")
    disp.name = disp.label = DISPLAY_NODE
    disp.outputs[0].default_value = display
    rnd = nodes.new("GeometryNodeInputNamedAttribute")
    rnd.data_type = "FLOAT"
    rnd.inputs["Name"].default_value = "vine_rand"
    over = nodes.new("FunctionNodeCompare")
    over.data_type = "FLOAT"
    over.operation = "GREATER_EQUAL"
    links.new(rnd.outputs["Attribute"], over.inputs[0])
    links.new(disp.outputs[0], over.inputs[1])
    isvp = nodes.new("GeometryNodeIsViewport")
    thin = nodes.new("FunctionNodeBooleanMath")
    thin.operation = "AND"
    links.new(isvp.outputs[0], thin.inputs[0])
    links.new(over.outputs["Result"], thin.inputs[1])
    either = nodes.new("FunctionNodeBooleanMath")
    either.operation = "OR"
    links.new(cmp.outputs["Result"], either.inputs[0])
    links.new(thin.outputs[0], either.inputs[1])
    links.new(either.outputs[0], delete.inputs["Selection"])
    links.new(delete.outputs[0], go.inputs[0])
    return ng


def add_growth(obj, value, display=1.0):
    mod = obj.modifiers.new("成長", "NODES")
    mod.node_group = _new_growth_group("%s_%s" % (GROWTH_GROUP, obj.name), value, display)
    return mod


def sync_display(target, ratio):
    """Share of the vines (0..1) shown in the viewport."""
    for o in network_objects(target):
        mod = growth_mod(o)
        node = mod.node_group.nodes.get(DISPLAY_NODE) if mod else None
        if node is not None:
            node.outputs[0].default_value = ratio


def growth_mod(obj):
    return next((m for m in obj.modifiers if m.type == "NODES" and m.node_group
                 and m.node_group.name.startswith(GROWTH_GROUP)), None)


def growth_node(obj):
    mod = growth_mod(obj)
    return mod.node_group.nodes.get(GROWTH_NODE) if mod else None


# ----------------------------------------------------------------------
def _drop_scale(P):
    """Water drops have a real size (a few mm on a 1.7 m figure): scaled like the vines."""
    t = P.target
    return target_scale(t, P) if t is not None else 1.0


def _set_input(node, names, value):
    for key in names:
        if key in node.inputs:
            node.inputs[key].default_value = value
            return node.inputs[key]
    return None


def _wet(nt, P, bsdf, color, normal, rough, drop_size, density, drop_dark=0.12, mask=None, darken=0.28):
    """Wet look, as just taken out of water (P.wetness 0..1):
    - a thin film of water over everything: a clear glossy coat (water IOR) and a smoother surface;
    - wet colours: a little darker and deeper (less light scattered at the surface);
    - drops of water beaded on the surface (round, lens-like, very glossy), stuck to the shape as built.
    color / normal: sockets of the dry colour and normal; rough: dry roughness (number);
    density: share of places with a drop (number or socket). Links the result into bsdf."""
    N, L = nt.nodes, nt.links
    w = P.wetness

    def math(op, a, b=None):
        m = N.new("ShaderNodeMath")
        m.operation = op
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                m.inputs[i].default_value = x
            else:
                L.new(x, m.inputs[i])
        return m.outputs[0]

    # drops: one per Voronoi cell where the cell's random value is under `density`, of random size
    rest = N.new("ShaderNodeAttribute")
    rest.attribute_name = "vg_rest"
    vor = N.new("ShaderNodeTexVoronoi")
    try:
        vor.voronoi_dimensions = "3D"
        vor.feature = "F1"
    except (AttributeError, TypeError):
        pass
    L.new(rest.outputs["Vector"], vor.inputs["Vector"])
    vor.inputs["Scale"].default_value = 1.0 / max(drop_size, 1e-9)
    sep = N.new("ShaderNodeSeparateColor") if hasattr(bpy.types, "ShaderNodeSeparateColor") else N.new("ShaderNodeSeparateRGB")
    L.new(vor.outputs["Color"], sep.inputs[0])
    radius = math("ADD", math("MULTIPLY", sep.outputs[0], 0.28), 0.12)
    present = math("LESS_THAN", sep.outputs[1], density)
    if mask is not None:  # only where drops can sit
        present = math("MULTIPLY", present, mask)
    q = math("DIVIDE", vor.outputs["Distance"], radius)
    dome = math("SQRT", math("MAXIMUM", math("SUBTRACT", 1.0, math("MULTIPLY", q, q)), 0.0))
    height = math("MULTIPLY", math("MULTIPLY", dome, present), w)
    drop = math("GREATER_THAN", height, 0.001)

    # colour: wet = deeper and a little darker; a bit darker still under a drop
    hs = N.new("ShaderNodeHueSaturation")
    hs.inputs["Saturation"].default_value = 1.0 + 0.08 * w
    hs.inputs["Value"].default_value = 1.0 - darken * w
    L.new(color, hs.inputs["Color"])
    dark = N.new("ShaderNodeVectorMath")
    dark.operation = "SCALE"
    L.new(hs.outputs["Color"], dark.inputs[0])
    L.new(math("SUBTRACT", 1.0, math("MULTIPLY", drop, drop_dark * w)), dark.inputs["Scale"])
    L.new(dark.outputs["Vector"], bsdf.inputs["Base Color"])

    # glossy: the film makes the surface smoother, the drops are almost mirror-smooth
    film = rough + (0.12 - rough) * w if rough > 0.12 else rough
    L.new(math("ADD", film, math("MULTIPLY", drop, 0.02 - film)), bsdf.inputs["Roughness"])
    _set_input(bsdf, ("Coat Weight", "Clearcoat"), 0.5 * w)
    _set_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.04)
    _set_input(bsdf, ("Coat IOR",), 1.33)

    # the drops stand up from the surface like small lenses
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 1.0
    if "Distance" in bump.inputs:
        bump.inputs["Distance"].default_value = drop_size * 0.3
    L.new(height, bump.inputs["Height"])
    if normal is not None:
        L.new(normal, bump.inputs["Normal"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    for key in ("Coat Normal", "Clearcoat Normal"):
        if key in bsdf.inputs:
            L.new(bump.outputs["Normal"], bsdf.inputs[key])
            break
    return dark.outputs["Vector"], bump.outputs["Normal"]


class _Named:
    def __init__(self, name):
        self.name = name


def refresh_materials(P):
    """Rebuild every Vine Grow material in the file from the current settings (vines, leaves, flowers,
    also those of the flowers and leaves floating on water)."""
    for mat in list(bpy.data.materials):
        n = mat.name
        if n.startswith("VineGrow_Leaf_"):
            leaf_material(_Named(n[len("VineGrow_Leaf_"):]), P)
        elif n.startswith("VineGrow_Flower_"):
            flower_material(_Named(n[len("VineGrow_Flower_"):]), P)
        elif n.startswith("VineGrow_"):
            material(_Named(n[len("VineGrow_"):]), P)


def material(target, P):
    name = "VineGrow_" + target.name
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = mat.node_tree
    if nt is None:
        return mat
    nt.nodes.clear()
    # colour per vertex (each point can have its own thin / thick colours)
    ramp = nt.nodes.new("ShaderNodeAttribute")
    ramp.attribute_name = "vine_color"
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 60.0
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = P.bump
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = P.roughness
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])  # attribute colour
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    if P.wetness > 0.0:  # wet: film of water, deeper colour, small drops on the stems
        _wet(nt, P, bsdf, ramp.outputs["Color"], bump.outputs["Normal"], P.roughness,
             0.0015 * _drop_scale(P), 0.3)
    for key in ("Subsurface Weight", "Subsurface"):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = P.subsurface
            break
    if "Subsurface Color" in bsdf.inputs:
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Subsurface Color"])
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = (*P.color_thick, 1.0)
    return mat


def leaf_material(target, P):
    """Green blade with thin, faint veins (from the leaf UVs), slightly translucent."""
    name = "VineGrow_Leaf_" + target.name
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = mat.node_tree
    if nt is None:
        return mat
    nt.nodes.clear()
    N, L = nt.nodes, nt.links

    def math_node(op, a, b=None, value=None):
        m = N.new("ShaderNodeMath")
        m.operation = op
        L.new(a, m.inputs[0])
        if b is not None:
            L.new(b, m.inputs[1])
        elif value is not None:
            m.inputs[1].default_value = value
        return m.outputs[0]

    col = N.new("ShaderNodeAttribute")
    col.attribute_name = "leaf_color"
    uv = N.new("ShaderNodeUVMap")
    uv.uv_map = "leaf_uv"
    sep = N.new("ShaderNodeSeparateXYZ")
    L.new(uv.outputs["UV"], sep.inputs[0])
    # Leaf coordinates: side (0 on the midrib, + to either edge) and along (0 at the petiole notch,
    # 1 at the tip). Veins as on a vine leaf: a thin midrib and a few thin palmate veins fanning out
    # from the notch, only slightly lighter than the blade.
    side = math_node("MULTIPLY", math_node("ABSOLUTE", math_node("SUBTRACT", sep.outputs[0], value=0.5)),
                     value=2.0)
    along = sep.outputs[1]
    comb = N.new("ShaderNodeCombineXYZ")
    L.new(side, comb.inputs[0])
    L.new(along, comb.inputs[1])
    rlen = N.new("ShaderNodeVectorMath")
    rlen.operation = "LENGTH"
    L.new(comb.outputs[0], rlen.inputs[0])
    r = rlen.outputs["Value"]
    ang = math_node("ARCTAN2", side, along)  # 0 along the midrib, pi/2 straight to the side
    thin = math_node("MULTIPLY", math_node("SUBTRACT", math_node("MULTIPLY", r, value=-1.0), value=-1.0),
                     value=0.011)  # line half-width, tapering toward the margin
    veins = None
    for a_k, reach in ((0.0, 0.97), (0.6, 0.75), (1.15, 0.55), (1.8, 0.4), (2.4, 0.3)):
        dist = math_node("MULTIPLY", math_node("ABSOLUTE", math_node("SINE", math_node("SUBTRACT", ang,
                                                                                          value=a_k))), r)
        line = math_node("MULTIPLY", math_node("LESS_THAN", dist, thin), math_node("LESS_THAN", r, value=reach))
        line = math_node("MULTIPLY", line, math_node("LESS_THAN", math_node("ABSOLUTE", math_node(
            "SUBTRACT", ang, value=a_k)), value=0.8))  # this ray only, not its opposite
        veins = line if veins is None else math_node("MAXIMUM", veins, line)
    light = math_node("ADD", math_node("MULTIPLY", veins, value=0.22), value=1.0)
    # soft, living colour: faint mottling, and a little lighter toward the thin edge of the blade
    tex = N.new("ShaderNodeTexCoord")
    mott = N.new("ShaderNodeTexNoise")
    mott.inputs["Scale"].default_value = 250.0
    mott.inputs["Detail"].default_value = 3.0
    L.new(tex.outputs["Object"], mott.inputs["Vector"])
    light = math_node("MULTIPLY", light, math_node("ADD", math_node("MULTIPLY", mott.outputs["Fac"], value=0.16),
                                                   value=0.92))
    rim = math_node("MULTIPLY", math_node("MAXIMUM", math_node("SUBTRACT", r, value=0.45), value=0.0), value=0.25)
    light = math_node("ADD", light, rim)
    scale = N.new("ShaderNodeVectorMath")
    scale.operation = "SCALE"
    L.new(col.outputs["Color"], scale.inputs[0])
    L.new(light, scale.inputs["Scale"])
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.05
    bump.invert = True  # veins slightly sunken into the blade
    surf = math_node("ADD", veins, math_node("MULTIPLY", mott.outputs["Fac"], value=0.4))  # + gentle unevenness
    L.new(surf, bump.inputs["Height"])
    bsdf = N.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = P.leaf_roughness
    for key in ("Sheen Weight", "Sheen"):  # a faint soft sheen, like the fine surface of a real leaf
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 0.2
            break
    for key in ("Specular IOR Level", "Specular"):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 0.35
            break
    L.new(scale.outputs[0], bsdf.inputs["Base Color"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    leaf_col, leaf_nrm = scale.outputs[0], bump.outputs["Normal"]
    if P.wetness > 0.0:
        # wet leaf: water beads up on it (more drops toward the tip and the edges, where it runs to)
        dens = math_node("ADD", math_node("MULTIPLY", math_node("MAXIMUM", math_node("SUBTRACT", along, value=0.55),
                                                                 value=0.0), value=0.8), value=0.36)
        dens = math_node("ADD", dens, math_node("MULTIPLY", math_node("MAXIMUM", math_node("SUBTRACT", r, value=0.6),
                                                                       value=0.0), value=0.5))
        leaf_col, leaf_nrm = _wet(nt, P, bsdf, scale.outputs[0], bump.outputs["Normal"], P.leaf_roughness,
                                  0.0026 * _drop_scale(P), dens)
        for key in ("Specular IOR Level", "Specular"):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = 0.35 + 0.2 * P.wetness
                break
    trans = N.new("ShaderNodeBsdfTranslucent")
    L.new(leaf_col, trans.inputs["Color"])
    L.new(leaf_nrm, trans.inputs["Normal"])
    mix = N.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = P.leaf_translucency * 0.55
    L.new(bsdf.outputs[0], mix.inputs[1])
    L.new(trans.outputs[0], mix.inputs[2])
    out = N.new("ShaderNodeOutputMaterial")
    L.new(mix.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = (*P.leaf_color, 1.0)
    try:
        mat.use_backface_culling = False
    except AttributeError:
        pass
    return mat


def flower_material(target, P):
    """Thin, slightly translucent petals with a soft sheen; colour from the vertex colours."""
    name = "VineGrow_Flower_" + target.name
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = mat.node_tree
    if nt is None:
        return mat
    nt.nodes.clear()
    N, L = nt.nodes, nt.links
    col = N.new("ShaderNodeAttribute")
    col.attribute_name = "flower_color"
    tex = N.new("ShaderNodeTexCoord")
    noise = N.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 400.0
    L.new(tex.outputs["Object"], noise.inputs["Vector"])
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.05
    L.new(noise.outputs["Fac"], bump.inputs["Height"])
    bsdf = N.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.45
    for key in ("Sheen Weight", "Sheen"):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 0.3
            break
    L.new(col.outputs["Color"], bsdf.inputs["Base Color"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    pet_col, pet_nrm = col.outputs["Color"], bump.outputs["Normal"]
    if P.wetness > 0.0:  # wet petals: glossy, a few drops, and more see-through (water fills the tissue)
        on_petal = N.new("ShaderNodeAttribute")
        on_petal.attribute_name = "vg_drops"  # 1 on the petals: no drops on the thin stalk, sepals, centre
        pet_col, pet_nrm = _wet(nt, P, bsdf, col.outputs["Color"], bump.outputs["Normal"], 0.45,
                                0.0025 * _drop_scale(P), 0.22, drop_dark=0.0, darken=0.1,  # (not grey, see-through)
                                mask=on_petal.outputs["Fac"])
    trans = N.new("ShaderNodeBsdfTranslucent")
    L.new(pet_col, trans.inputs["Color"])
    L.new(pet_nrm, trans.inputs["Normal"])
    mix = N.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.3 + 0.2 * P.wetness  # petals are thin and let some light through
    L.new(bsdf.outputs[0], mix.inputs[1])
    L.new(trans.outputs[0], mix.inputs[2])
    out = N.new("ShaderNodeOutputMaterial")
    L.new(mix.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = (*P.flower_color, 1.0)
    try:
        mat.use_backface_culling = False
    except AttributeError:
        pass
    return mat


def run(context, target, report):
    P = context.scene.vine_grow
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        obj, info = generate(report, context, target)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        P.last_message, P.last_ok = "生成に失敗しました: %s" % exc, False
        report({"ERROR"}, P.last_message)
        return None
    P.last_message, P.last_ok = info, obj is not None
    report({"INFO"} if obj is not None else {"WARNING"}, info)
    return obj

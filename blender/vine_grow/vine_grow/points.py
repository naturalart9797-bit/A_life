"""Density points (Yeti-style): many unnamed points on the surface, each with a
painted density value, kept in one hidden point mesh parented to the target
and drawn in the viewport as small discs coloured by their value."""

import math

import bpy
from mathutils import Vector
from mathutils.kdtree import KDTree

POINTS_PROP = "vine_grow_points"
ATTR_VALUE = "vg_density"
ATTR_NORMAL = "vg_normal"
ATTR_TRI = ("vg_ta", "vg_tb", "vg_tc")  # the 3 body vertices each point sits between...
ATTR_BARY = "vg_bary"  # ...and its weights for them: the point follows the posed body

VALUE_MAX = 100.0  # painted values are 0..100 (100 = the overall density)

# 0 purple -> 25 blue -> 50 green -> 75 yellow -> 100 orange
RAMP = ((0.0, (0.55, 0.12, 0.85)), (0.25, (0.15, 0.35, 1.00)), (0.5, (0.20, 0.85, 0.25)),
        (0.75, (1.00, 0.90, 0.10)), (1.0, (1.00, 0.45, 0.05)))


def ramp(t):
    t = max(0.0, min(1.0, t))
    for (t0, c0), (t1, c1) in zip(RAMP[:-1], RAMP[1:]):
        if t <= t1:
            u = (t - t0) / (t1 - t0)
            return tuple(a + (b - a) * u for a, b in zip(c0, c1))
    return RAMP[-1][1]


# ----------------------------------------------------------------------
# storage
# ----------------------------------------------------------------------
def points_object(target, context=None, create=False):
    for o in bpy.data.objects:
        if o.get(POINTS_PROP) == target.name and o.type == "MESH":
            return o
    if not create:
        return None
    me = bpy.data.meshes.new(target.name + "_VinePoints")
    o = bpy.data.objects.new(target.name + "_VinePoints", me)
    o[POINTS_PROP] = target.name
    colls = target.users_collection or (context.scene.collection,)
    colls[0].objects.link(o)
    o.parent = target
    o.matrix_parent_inverse.identity()
    o.matrix_basis.identity()
    o.hide_select = True
    o.hide_render = True
    return o


class PointSet:
    """Points in the target's local space: positions, normals, density values."""

    def __init__(self, co=None, nrm=None, val=None, tri=None, bary=None):
        self.co = co or []
        self.nrm = nrm or []
        self.val = val or []
        self.tri = tri  # per point (a, b, c) vertex indices of the evaluated body mesh, or None
        self.bary = bary
        self.version = 0
        self.dirty = False  # changed but not written to the mesh yet
        self._kd = None
        self.mesh_version = -1

    def __len__(self):
        return len(self.co)

    def changed(self, structure=False):
        self.version += 1
        self.dirty = True
        if structure:
            self._kd = None

    def kd(self):
        if self._kd is None:
            kd = KDTree(max(1, len(self.co)))
            for i, c in enumerate(self.co):
                kd.insert(c, i)
            kd.balance()
            self._kd = kd
        return self._kd

    def spacing(self):
        """Typical distance between neighbouring points (local units)."""
        n = len(self.co)
        if n < 2:
            return 0.0
        kd = self.kd()
        step = max(1, n // 400)
        ds = sorted(kd.find_n(self.co[i], 2)[1][2] for i in range(0, n, step))
        return ds[len(ds) // 2]

    @classmethod
    def from_object(cls, obj):
        me = obj.data
        n = len(me.vertices)
        flat = [0.0] * (n * 3)
        me.vertices.foreach_get("co", flat)
        co = [Vector(flat[i * 3:i * 3 + 3]) for i in range(n)]
        val = [0.0] * n
        a = me.attributes.get(ATTR_VALUE)
        if a is not None and n:
            a.data.foreach_get("value", val)
        nrm = [Vector((0.0, 0.0, 1.0)) for _ in range(n)]
        a = me.attributes.get(ATTR_NORMAL)
        if a is not None and n:
            f = [0.0] * (n * 3)
            a.data.foreach_get("vector", f)
            nrm = [Vector(f[i * 3:i * 3 + 3]) for i in range(n)]
        tri = bary = None
        if n and all(me.attributes.get(nm) is not None for nm in ATTR_TRI + (ATTR_BARY,)):
            cols = []
            for nm in ATTR_TRI:
                t = [0] * n
                me.attributes[nm].data.foreach_get("value", t)
                cols.append(t)
            tri = list(zip(*cols))
            f = [0.0] * (n * 3)
            me.attributes[ATTR_BARY].data.foreach_get("vector", f)
            bary = [tuple(f[i * 3:i * 3 + 3]) for i in range(n)]
        ps = cls(co, nrm, val, tri, bary)
        ps.mesh_version = me.get("vg_version", 0)
        return ps

    def to_object(self, obj):
        me = obj.data
        me.clear_geometry()
        n = len(self.co)
        if n:
            me.vertices.add(n)
            me.vertices.foreach_set("co", [c for v in self.co for c in v])
        for name, kind in ((ATTR_VALUE, "FLOAT"), (ATTR_NORMAL, "FLOAT_VECTOR")):
            a = me.attributes.get(name)
            if a is not None:
                me.attributes.remove(a)
            me.attributes.new(name=name, type=kind, domain="POINT")
        if n:
            me.attributes[ATTR_VALUE].data.foreach_set("value", self.val)
            me.attributes[ATTR_NORMAL].data.foreach_set("vector", [c for v in self.nrm for c in v])
        for nm in ATTR_TRI + (ATTR_BARY,):
            a = me.attributes.get(nm)
            if a is not None:
                me.attributes.remove(a)
        if n and self.tri is not None and len(self.tri) == n:
            for k, nm in enumerate(ATTR_TRI):
                me.attributes.new(name=nm, type="INT", domain="POINT").data.foreach_set(
                    "value", [t[k] for t in self.tri])
            me.attributes.new(name=ATTR_BARY, type="FLOAT_VECTOR", domain="POINT").data.foreach_set(
                "vector", [c for b in self.bary for c in b])
        me["vg_version"] = me.get("vg_version", 0) + 1
        me.update()
        self.mesh_version = me["vg_version"]
        self.dirty = False


_cache = {}


def get(target):
    """Live point set of the target (reloaded when the mesh changed, e.g. after undo)."""
    obj = points_object(target)
    if obj is None:
        _cache.pop(target.name, None)
        return None
    ps = _cache.get(target.name)
    if ps is None or (not ps.dirty and ps.mesh_version != obj.data.get("vg_version", 0)):
        ps = PointSet.from_object(obj)
        _cache[target.name] = ps
    return ps


def commit(context, target, ps):
    obj = points_object(target, context, create=True)
    obj.hide_viewport = True  # the add-on draws the points itself (coloured discs)
    ps.to_object(obj)
    _cache[target.name] = ps


def clear(target):
    obj = points_object(target)
    _cache.pop(target.name, None)
    if obj is not None:
        me = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)


# ----------------------------------------------------------------------
# scattering
# ----------------------------------------------------------------------
def scatter(sampler, target, spacing_world, rng, old=None, default=0.0):
    """Poisson points over the whole surface. Values carry over from `old` (nearest old point)."""
    from . import surface
    nodes = surface.scatter_nodes(sampler, [sampler.co[0]], 1e9, spacing_world, rng)
    inv = target.matrix_world.inverted()
    rot = inv.to_3x3()
    co = [inv @ n.co for n in nodes]
    nrm = [(rot @ n.normal).normalized() for n in nodes]
    tri = [sampler.tris[n.hit.tri] for n in nodes]
    bary = [tuple(n.hit.bary) for n in nodes]
    if old is not None and len(old):
        kd = old.kd()
        lim = max(old.spacing() * 2.5, 1e-9)
        val = []
        for c in co:
            hits = kd.find_n(c, 3)
            sw = sv = 0.0
            for _co, i, d in hits:
                if d > lim:
                    continue
                w = 1.0 / (d + lim * 0.1)
                sw += w
                sv += w * old.val[i]
            val.append(sv / sw if sw else default)
    else:
        val = [default] * len(co)
    return PointSet(co, nrm, val, tri, bary)


# ----------------------------------------------------------------------
# viewport drawing
# ----------------------------------------------------------------------
_batch = {}
_handle = None


def _shader():
    import gpu
    for name in ("SMOOTH_COLOR", "3D_SMOOTH_COLOR"):
        try:
            return gpu.shader.from_builtin(name)
        except (ValueError, KeyError):
            continue
    return None


_tick = [0]  # bumped whenever the target may have been deformed (pose, frame change)


try:
    import numpy as np
except ImportError:  # some Linux distribution builds of Blender come without numpy
    np = None


def _posed(target, ps):
    """Point positions / normals on the body as it is now (posed), or None to use the stored rest ones."""
    if ps.tri is None or len(ps.tri) != len(ps.co):
        return None
    dg = bpy.context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        n = len(me.vertices)
        if n == 0 or max(max(t) for t in ps.tri) >= n:
            return None
        co = [0.0] * (n * 3)
        me.vertices.foreach_get("co", co)
        nv = [0.0] * (n * 3)
        me.vertices.foreach_get("normal", nv)
    finally:
        ev.to_mesh_clear()
    if np is not None:
        co = np.asarray(co, dtype=np.float32).reshape(-1, 3)
        nv = np.asarray(nv, dtype=np.float32).reshape(-1, 3)
        tri = np.asarray(ps.tri, dtype=np.int64)
        w = np.asarray(ps.bary, dtype=np.float32)[:, :, None]
        p = (co[tri] * w).sum(axis=1)
        nn = (nv[tri] * w).sum(axis=1)
        nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
        return [Vector(x) for x in p], [Vector(x) for x in nn]
    pos, nrm = [], []
    for (a, b, c), (wa, wb, wc) in zip(ps.tri, ps.bary):
        a3, b3, c3 = a * 3, b * 3, c * 3
        pos.append(Vector((co[a3] * wa + co[b3] * wb + co[c3] * wc,
                           co[a3 + 1] * wa + co[b3 + 1] * wb + co[c3 + 1] * wc,
                           co[a3 + 2] * wa + co[b3 + 2] * wb + co[c3 + 2] * wc)))
        nrm.append(Vector((nv[a3] * wa + nv[b3] * wb + nv[c3] * wc,
                           nv[a3 + 1] * wa + nv[b3 + 1] * wb + nv[c3 + 1] * wc,
                           nv[a3 + 2] * wa + nv[b3 + 2] * wb + nv[c3 + 2] * wc)).normalized())
    return pos, nrm


def _build(ps, size, vmax, posed=None):
    from gpu_extras.batch import batch_for_shader
    shader = _shader()
    if shader is None or not len(ps):
        return None, None
    cos, nrms = posed if posed is not None else (ps.co, ps.nrm)
    # a disc on the surface for every point, coloured by its value (0 = purple); all the same size
    seg = 6
    ring = [(math.cos(math.tau * k / seg), math.sin(math.tau * k / seg)) for k in range(seg)]
    pos, col = [], []
    for c, n, v in zip(cos, nrms, ps.val):
        t1 = n.orthogonal().normalized()
        t2 = n.cross(t1)
        ctr = c + n * (size * 0.15)  # just above the skin (avoids z-fighting)
        rgb = ramp(v / vmax)
        rgba = (rgb[0], rgb[1], rgb[2], 1.0)
        pts = [ctr + (t1 * x + t2 * y) * size for x, y in ring]
        for k in range(seg):
            pos += (ctr, pts[k], pts[(k + 1) % seg])
        col += [rgba] * (seg * 3)
    return shader, batch_for_shader(shader, "TRIS", {"pos": pos, "color": col})


def draw():
    try:
        context = bpy.context
        P = context.scene.vine_grow
        target = P.target
        if target is None or not P.show_points:
            return
        ps = get(target)
        if ps is None or not len(ps):
            return
        mw = target.matrix_world
        sc = max(mw.to_scale()) or 1.0
        from .pipeline import target_scale
        size = P.point_size * target_scale(target, P) / sc
        key = (id(ps), ps.version, ps.mesh_version, round(size, 9), _tick[0])
        cached = _batch.get(target.name)
        if cached is None or cached[0] != key:
            shader, batch = _build(ps, size, VALUE_MAX, _posed(target, ps))
            cached = (key, shader, batch)
            _batch[target.name] = cached
        _key, shader, batch = cached
        if batch is None:
            return
        import gpu
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.matrix.push()
        gpu.matrix.multiply_matrix(mw)
        batch.draw(shader)
        gpu.matrix.pop()
        gpu.state.depth_test_set("NONE")
    except ReferenceError:
        pass


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    P = getattr(scene, "vine_grow", None)
    target = P.target if P is not None else None
    if target is None:
        return
    for u in depsgraph.updates:
        if getattr(u.id, "original", None) == target and u.is_updated_geometry:
            _tick[0] += 1
            return


@bpy.app.handlers.persistent
def _on_frame(scene, *_args):
    _tick[0] += 1


def register():
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_VIEW")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if _on_frame not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(_on_frame)


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    for lst, fn in ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                    (bpy.app.handlers.frame_change_post, _on_frame)):
        while fn in lst:
            lst.remove(fn)
    _cache.clear()
    _batch.clear()

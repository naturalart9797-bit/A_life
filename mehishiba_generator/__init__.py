# SPDX-License-Identifier: GPL-3.0-or-later
"""メヒシバ (Digitaria ciliaris) をプロシージャルに生成する Blender アドオン。

特徴:
  - 根元から分げつして地を這い (匍匐)、先で立ち上がる稈
  - 互生する葉鞘と、波打つ縁を持つ線状披針形の葉身
  - 稈の先に掌状 (指状) に広がる総状花序と、2 列に並ぶ小穂
  - 複数株を散布して群生を作る機能
"""

bl_info = {
    "name": "Mehishiba Generator (メヒシバ生成)",
    "author": "Claude",
    "version": (1, 3, 0),
    "blender": (3, 6, 0),
    "location": "View3D > サイドバー (N) > メヒシバ / Add > Mesh > メヒシバ",
    "description": "メヒシバ (Digitaria ciliaris) をプロシージャルに生成します",
    "category": "Add Mesh",
}

import math
import random

import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty
from mathutils import Matrix, Vector

UP = Vector((0.0, 0.0, 1.0))

# マテリアル番号 (茎・葉鞘・穂は共通の「茎」マテリアル、葉身だけ別)
MAT_STEM, MAT_LEAF = range(2)
MAT_CULM = MAT_SHEATH = MAT_SPIKE = MAT_STEM


# ---------------------------------------------------------------------------
# 小さなユーティリティ
# ---------------------------------------------------------------------------

def smoothstep(e0, e1, x):
    if e1 == e0:
        return 1.0 if x >= e1 else 0.0
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def any_perpendicular(v):
    ref = UP if abs(v.dot(UP)) < 0.95 else Vector((1.0, 0.0, 0.0))
    return v.cross(ref).normalized()


def rotate(v, axis, angle):
    return Matrix.Rotation(angle, 3, axis.normalized()) @ v


def transport_frames(points):
    """平行移動フレーム (tangent, normal, binormal) を返す。"""
    n = len(points)
    tangents = []
    for i in range(n):
        if i == 0:
            t = points[1] - points[0]
        elif i == n - 1:
            t = points[-1] - points[-2]
        else:
            t = points[i + 1] - points[i - 1]
        if t.length < 1e-9:
            t = tangents[-1].copy() if tangents else UP.copy()
        tangents.append(t.normalized())
    normals = [any_perpendicular(tangents[0])]
    for i in range(1, n):
        prev_n = normals[-1]
        nn = prev_n - tangents[i] * prev_n.dot(tangents[i])
        if nn.length < 1e-9:
            nn = any_perpendicular(tangents[i])
        normals.append(nn.normalized())
    binormals = [t.cross(nn) for t, nn in zip(tangents, normals)]
    return tangents, normals, binormals


def sample_polyline(points, cum, s):
    """累積長 cum を持つ折れ線上で、正規化位置 s (0..1) の点と接線を返す。"""
    total = cum[-1]
    d = max(0.0, min(1.0, s)) * total
    for i in range(1, len(points)):
        if cum[i] >= d or i == len(points) - 1:
            seg = cum[i] - cum[i - 1]
            t = 0.0 if seg < 1e-12 else (d - cum[i - 1]) / seg
            t = max(0.0, min(1.0, t))
            p = points[i - 1].lerp(points[i], t)
            tan = points[i] - points[i - 1]
            if tan.length < 1e-12:
                tan = UP.copy()
            return p, tan.normalized()
    return points[-1].copy(), (points[-1] - points[-2]).normalized()


def cumulative(points):
    cum = [0.0]
    for i in range(1, len(points)):
        cum.append(cum[-1] + (points[i] - points[i - 1]).length)
    return cum


# ---------------------------------------------------------------------------
# メッシュ構築
# ---------------------------------------------------------------------------

class MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.mats = []
        self.grad = []  # 頂点ごとのグラデーション値 (0=根元, 1=先端)

    def _v(self, co, g):
        self.verts.append(tuple(co))
        self.grad.append(g)
        return len(self.verts) - 1

    def _f(self, idx, mat):
        self.faces.append(tuple(idx))
        self.mats.append(mat)

    def tube(self, points, radii, mat, g0=0.0, g1=1.0, sides=6, cap_end=True):
        if len(points) < 2:
            return
        _, normals, binormals = transport_frames(points)
        n = len(points)
        rings = []
        for i, p in enumerate(points):
            g = lerp(g0, g1, i / (n - 1))
            ring = []
            for k in range(sides):
                a = 2.0 * math.pi * k / sides
                off = normals[i] * math.cos(a) + binormals[i] * math.sin(a)
                ring.append(self._v(p + off * radii[i], g))
            rings.append(ring)
        for i in range(n - 1):
            r0, r1 = rings[i], rings[i + 1]
            for k in range(sides):
                k2 = (k + 1) % sides
                self._f((r0[k], r0[k2], r1[k2], r1[k]), mat)
        if cap_end:
            tip = self._v(points[-1] + (points[-1] - points[-2]).normalized() * radii[-1] * 0.5, g1)
            r = rings[-1]
            for k in range(sides):
                self._f((r[k], r[(k + 1) % sides], tip), mat)

    def ribbon(self, points, widths, wvecs, nvecs, fold, mat, wave_amp=0.0, wave_freq=0.0):
        """3 頂点断面 (左縁・中肋・右縁) の葉身。fold で V 字に折れる。"""
        n = len(points)
        if not isinstance(fold, (list, tuple)):
            fold = [fold] * n
        rows = []
        for i in range(n):
            t = i / (n - 1)
            hw = widths[i] * 0.5
            wa = wave_amp * smoothstep(0.1, 0.3, t)  # 付け根は波打たせない
            p = points[i]
            w = wvecs[i]
            nv = nvecs[i]
            wl = math.sin(t * wave_freq * math.pi * 2.0) * wa * widths[i]
            wr = math.sin(t * wave_freq * math.pi * 2.0 + 1.7) * wa * widths[i]
            left = p - w * hw + nv * (hw * fold[i] + wl)
            right = p + w * hw + nv * (hw * fold[i] + wr)
            rows.append((self._v(left, t), self._v(p, t), self._v(right, t)))
        for i in range(n - 1):
            a, b = rows[i], rows[i + 1]
            self._f((a[0], a[1], b[1], b[0]), mat)
            self._f((a[1], a[2], b[2], b[1]), mat)

    def spindle(self, base, axis, side, length, width, mat, g=1.0):
        """小穂: 紡錘形 (2 リング x 4 頂点 + 両端)。"""
        axis = axis.normalized()
        side = (side - axis * side.dot(axis)).normalized()
        up = axis.cross(side)
        tip0 = self._v(base, g)
        tip1 = self._v(base + axis * length, g)
        rings = []
        for frac, scale in ((0.3, 1.0), (0.7, 0.7)):
            c = base + axis * (length * frac)
            ring = []
            for k in range(4):
                a = math.pi * 0.5 * k
                off = side * (math.cos(a) * width * 0.5) + up * (math.sin(a) * width * 0.35)
                ring.append(self._v(c + off * scale, g))
            rings.append(ring)
        r0, r1 = rings
        for k in range(4):
            k2 = (k + 1) % 4
            self._f((tip0, r0[k2], r0[k]), mat)
            self._f((r0[k], r0[k2], r1[k2], r1[k]), mat)
            self._f((r1[k], r1[k2], tip1), mat)


# ---------------------------------------------------------------------------
# 植物の生成
# ---------------------------------------------------------------------------

class MehishibaGenerator:
    def __init__(self, props, rng):
        self.p = props
        self.rng = rng
        self.b = MeshBuilder()
        self.parts = []  # [(地面の起点, MeshBuilder)] 地面から出る稈 1 本ごと

    # ----- 稈 -----------------------------------------------------------
    def culm_path(self, origin, azimuth, length, elev0, elev1, bend_at):
        p, rng = self.p, self.rng
        steps = max(12, int(length / 0.012))
        ds = length / steps
        pts = [origin.copy()]
        az = azimuth
        az_drift = rng.uniform(-1.0, 1.0) * p.wander
        pos = origin.copy()
        for i in range(steps):
            s = (i + 0.5) / steps
            e = lerp(elev0, elev1, smoothstep(bend_at * 0.6, min(1.0, bend_at + 0.35), s))
            az += az_drift * ds * 4.0 + rng.uniform(-1.0, 1.0) * p.wander * ds * 6.0
            d = Vector((math.cos(e) * math.cos(az), math.cos(e) * math.sin(az), math.sin(e)))
            pos = pos + d * ds
            if pos.z < p.culm_radius:
                pos.z = p.culm_radius
            pts.append(pos.copy())
        return pts

    def node_params(self, count):
        """節の位置 (0..1)。下の節間は短く、上ほど長く、最上節間 (花柄) はさらに長い。"""
        weights = [1.18 ** i for i in range(count)]
        weights.append(weights[-1] * 1.7)  # 最上節間
        total = sum(weights)
        params, acc = [], 0.0
        for w in weights[:-1]:
            params.append(acc / total)
            acc += w
        return params

    def grow_culm(self, origin, azimuth, length, elev0, elev1, bend_at, depth, scale):
        p, rng, b = self.p, self.rng, self.b
        pts = self.culm_path(origin, azimuth, length, elev0, elev1, bend_at)
        cum = cumulative(pts)
        n = len(pts)
        r = p.culm_radius * scale
        radii = [r * lerp(1.15, 0.55, i / (n - 1)) for i in range(n)]
        b.tube(pts, radii, MAT_CULM, 0.0, 1.0, sides=6)

        node_count = max(2, int(round(p.node_count * lerp(0.75, 1.0, scale))))
        nodes = self.node_params(node_count)
        leaf_phase = rng.uniform(0.0, 2.0 * math.pi)

        for i, s in enumerate(nodes):
            s_next = nodes[i + 1] if i + 1 < len(nodes) else 1.0
            node_pt, node_tan = sample_polyline(pts, cum, s)
            rr = r * lerp(1.15, 0.55, s)

            # 葉鞘
            sheath_end = s + (s_next - s) * p.sheath_ratio
            sh_pts = [sample_polyline(pts, cum, lerp(s, sheath_end, k / 5))[0] for k in range(6)]
            # 上端は稈に向かってすぼめ、切り口が見えないようにする
            sh_r = [rr * lerp(1.55, 1.3, k / 5) for k in range(5)] + [rr * 1.02]
            g_sh = 0.1 + 0.75 * s
            b.tube(sh_pts, sh_r, MAT_SHEATH, g_sh, g_sh + 0.12, sides=6, cap_end=False)
            # 節のふくらみ
            ring_pts = [node_pt - node_tan * rr * 0.8, node_pt, node_pt + node_tan * rr * 0.8]
            b.tube(ring_pts, [rr * 1.5, rr * 1.75, rr * 1.5], MAT_SHEATH, 0.02, 0.02, sides=6, cap_end=False)

            # 葉身 (互生: 180° ずつ回転)
            leaf_az = leaf_phase + i * math.pi + rng.uniform(-0.35, 0.35)
            top_pt, top_tan = sample_polyline(pts, cum, sheath_end)
            rel = (i + 0.5) / len(nodes)
            leaf_len = p.leaf_length * scale * (0.45 + 0.55 * math.sin(math.pi * min(1.0, rel * 1.15)))
            leaf_len *= rng.uniform(0.85, 1.12)
            self.grow_leaf(top_pt, top_tan, leaf_az, leaf_len, p.leaf_width * scale * rng.uniform(0.85, 1.1),
                           rr * 1.3)

            # 分げつ (下部の節から枝分かれ)
            if depth < p.branch_depth and 0 < i < len(nodes) * 0.6 and rng.random() < p.branch_chance:
                side = 1.0 if rng.random() < 0.5 else -1.0
                child_az = azimuth + side * rng.uniform(0.4, 0.9)
                child_len = length * (1.0 - s) * rng.uniform(0.75, 1.0)
                if child_len > 0.06:
                    self.grow_culm(node_pt, child_az, child_len,
                                   math.radians(rng.uniform(10, 35)), elev1 * rng.uniform(0.85, 1.0),
                                   rng.uniform(0.1, 0.35), depth + 1, scale * 0.85)

        # 花序
        if p.inflorescence:
            self.grow_inflorescence(pts, cum, length, scale)

    # ----- 葉 -----------------------------------------------------------
    def grow_leaf(self, base, culm_tan, leaf_az, length, width, base_r=0.0):
        p, rng, b = self.p, self.rng, self.b
        u = any_perpendicular(culm_tan)
        v = culm_tan.cross(u)
        out = (u * math.cos(leaf_az) + v * math.sin(leaf_az)).normalized()
        ang = math.radians(p.leaf_angle + rng.uniform(-10, 10))
        d = (culm_tan * math.cos(ang) + out * math.sin(ang)).normalized()
        w = culm_tan.cross(out).normalized()

        steps = 24
        ds = length / steps
        pts, ws, ns, widths, folds = [], [], [], [], []
        # 葉鞘の表面 (葉の出る側) から始める
        pos = base + out * base_r * 0.6
        # 付け根の幅は葉鞘の太さ程度にそろえる
        wf0 = min(0.8, max(0.15, base_r * 2.2 / max(width, 1e-6)))
        twist = rng.uniform(-1.0, 1.0) * p.leaf_twist
        for i in range(steps + 1):
            t = i / steps
            w = (w - d * w.dot(d)).normalized()
            nrm = d.cross(w)
            pts.append(pos.copy())
            ws.append(w.copy())
            ns.append(nrm)
            # 葉の付け根は細く絞り、葉鞘から滑らかにつながる (角張らせない)
            # 付け根から緩やかに広がり (最大幅は 40% 付近)、先端へ細く尖る
            if t < 0.4:
                wf = lerp(wf0, 1.0, math.sin(t / 0.4 * math.pi * 0.5) ** 1.5)
            else:
                wf = ((1.0 - t) / 0.6) ** 0.8
            widths.append(max(width * wf, width * 0.01))
            # 付け根は平らにし、先へ行くほど V 字の折れを付ける
            folds.append(p.leaf_fold * smoothstep(0.0, 0.3, t))
            # 重力による垂れ (先ほど強い)
            d = (d - UP * (p.leaf_droop * ds / max(length, 1e-6) * (0.1 + 1.9 * t) * 1.6)).normalized()
            w = rotate(w, d, twist / steps * smoothstep(0.0, 0.3, t))
            pos = pos + d * ds
            if pos.z < 0.002:
                pos.z = 0.002
        b.ribbon(pts, widths, ws, ns, folds, MAT_LEAF,
                 wave_amp=p.leaf_wave * 0.12, wave_freq=rng.uniform(4.0, 7.0))

    # ----- 花序 ---------------------------------------------------------
    def grow_inflorescence(self, pts, cum, culm_len, scale):
        p, rng, b = self.p, self.rng, self.b
        count = max(1, int(round(p.raceme_count * rng.uniform(0.75, 1.15))))
        first = count if count <= 3 else max(2, int(math.ceil(count * 0.6)))
        phase = rng.uniform(0, 2 * math.pi)
        for j in range(count):
            lower = j >= first
            off = (p.whorl_gap * rng.uniform(0.7, 1.3) / culm_len) if lower else 0.0
            if lower:
                off *= (1 + (j - first) * 0.6)
            base, tan = sample_polyline(pts, cum, 1.0 - off)
            # 茎の向きが水平に近いと花序が地面に潜るため、上向きに寄せる
            axis = (tan + UP * 0.6).normalized()
            u = any_perpendicular(axis)
            v = axis.cross(u)
            idx = j if not lower else (j - first) + 0.5
            nring = first if not lower else max(1, count - first)
            az = phase + 2 * math.pi * idx / nring + rng.uniform(-0.25, 0.25)
            out = (u * math.cos(az) + v * math.sin(az)).normalized()
            spread = math.radians(p.raceme_spread + rng.uniform(-8, 8))
            d = (axis * math.cos(spread) + out * math.sin(spread)).normalized()
            length = p.raceme_length * scale * rng.uniform(0.8, 1.05)
            self.grow_raceme(base, d, out, length)

    def grow_raceme(self, base, d, out, length):
        p, rng, b = self.p, self.rng, self.b
        steps = 16
        ds = length / steps
        pts = []
        pos = base.copy()
        for i in range(steps + 1):
            pts.append(pos.copy())
            t = i / steps
            d = (d - UP * (p.raceme_droop * ds / length * (0.5 + t) * 1.5)).normalized()
            pos = pos + d * ds
            if pos.z < 0.003:
                pos.z = 0.003
        cum = cumulative(pts)
        rr = max(0.00025, p.culm_radius * 0.3)
        b.tube(pts, [rr * lerp(1.0, 0.5, i / steps) for i in range(steps + 1)], MAT_SPIKE, 0.3, 0.9, sides=4)

        # 小穂: 中軸の片側に 2 列、対になって並ぶ
        sl = p.spikelet_length
        spacing = sl * p.spikelet_spacing
        n = max(1, int(length * 0.94 / spacing))
        tans, norms, bins = transport_frames(pts)
        for k in range(n):
            s = 0.04 + (k + 0.5) / n * 0.94
            pos, tan = sample_polyline(pts, cum, s)
            fi = min(len(pts) - 1, int(s * steps))
            side_axis = norms[fi]
            face_axis = bins[fi]  # 小穂が並ぶ面 (背軸側)
            row = 1.0 if k % 2 == 0 else -1.0
            for pair in (0, 1):
                if pair == 1 and rng.random() > 0.85:
                    continue
                # 小穂は中軸に密着させる (少し食い込ませて隙間を作らない)
                sw = sl * 0.32
                if pair == 0:
                    offset = side_axis * row * (rr + sw * 0.25) + face_axis * (rr * 0.4)
                else:
                    offset = side_axis * row * (rr * 0.2) + face_axis * (rr * 0.5 + sw * 0.4)
                ax = (tan + face_axis * 0.04 + side_axis * row * 0.03).normalized()
                start = pos + offset + tan * (pair * sl * 0.35)
                b.spindle(start, ax, side_axis, sl * rng.uniform(0.92, 1.08),
                          sw, MAT_SPIKE, g=rng.uniform(0.0, 1.0))

    # ----- 1 株 ---------------------------------------------------------
    def grow_clump(self, origin, scale):
        p, rng = self.p, self.rng
        n = max(1, int(round(p.culm_count * rng.uniform(0.8, 1.2))))
        base_az = rng.uniform(0, 2 * math.pi)
        for i in range(n):
            az = base_az + 2 * math.pi * i / n + rng.uniform(-0.4, 0.4)
            # 外側の稈ほど地を這い、中心近くは立ち上がる
            erect = rng.random() ** (1.0 + 3.0 * p.decumbency)
            elev0 = math.radians(lerp(6.0, 70.0, erect))
            elev1 = math.radians(p.ascend_angle + rng.uniform(-12, 8))
            bend_at = lerp(p.decumbency * 0.65, 0.05, erect) * rng.uniform(0.7, 1.2)
            length = p.culm_length * scale * rng.uniform(0.7, 1.1)
            # 地面から出る稈 1 本 (節からの分枝を含む) を 1 パーツにする
            self.b = MeshBuilder()
            self.grow_culm(origin.copy(), az, length, elev0, elev1, bend_at, 0, scale)
            self.parts.append((origin.copy(), self.b))


# ---------------------------------------------------------------------------
# マテリアル
# ---------------------------------------------------------------------------

def _ramp_material(name, stops, roughness, translucent):
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    if hasattr(mat, "use_nodes"):
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "mh_grad"
    attr.location = (-600, 0)
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-380, 0)
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = stops[0][0], (*stops[0][1], 1.0)
    els[1].position, els[1].color = stops[-1][0], (*stops[-1][1], 1.0)
    for pos, col in stops[1:-1]:
        e = els.new(pos)
        e.color = (*col, 1.0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-80, 100)
    bsdf.inputs["Roughness"].default_value = roughness
    nt.links.new(attr.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    if translucent > 0.0:
        tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
        tr.location = (-80, -200)
        nt.links.new(ramp.outputs["Color"], tr.inputs["Color"])
        mix = nt.nodes.new("ShaderNodeMixShader")
        mix.location = (300, 0)
        mix.inputs["Fac"].default_value = translucent
        nt.links.new(bsdf.outputs[0], mix.inputs[1])
        nt.links.new(tr.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
    else:
        nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = (*stops[len(stops) // 2][1], 1.0)
    return mat


def get_materials():
    """マテリアルは 2 つ: 茎 (稈・葉鞘・節・穂) と 葉 (葉身)。
    どちらも mh_grad 属性 (根元 0 → 先端 1) でグラデーションする。"""
    return [
        _ramp_material("Mehishiba_Stem", [
            (0.0, (0.30, 0.07, 0.12)), (0.22, (0.26, 0.20, 0.08)), (0.55, (0.15, 0.30, 0.07)),
            (1.0, (0.30, 0.42, 0.12))], 0.5, 0.1),
        _ramp_material("Mehishiba_Leaf", [
            (0.0, (0.08, 0.22, 0.04)), (0.7, (0.13, 0.32, 0.05)), (1.0, (0.30, 0.33, 0.10))], 0.5, 0.3),
    ]


# ---------------------------------------------------------------------------
# オペレーター / UI
# ---------------------------------------------------------------------------

def build_parts(props):
    """[(地面の起点, MeshBuilder)] を返す。"""
    rng = random.Random(props.seed)
    gen = MehishibaGenerator(props, rng)
    for c in range(max(1, props.clump_count)):
        if props.clump_count > 1:
            r = props.scatter_radius * math.sqrt(rng.random())
            a = rng.uniform(0, 2 * math.pi)
            origin = Vector((r * math.cos(a), r * math.sin(a), 0.0))
            scale = rng.uniform(0.7, 1.1)
        else:
            origin, scale = Vector((0, 0, 0)), 1.0
        gen.grow_clump(origin, scale)
    return gen.parts


def make_mesh(name, b, origin):
    """MeshBuilder からメッシュを作る。頂点は origin を原点とするローカル座標にする。"""
    mesh = bpy.data.meshes.new(name)
    ox, oy, oz = origin
    verts = [(x - ox, y - oy, z - oz) for x, y, z in b.verts]
    mesh.from_pydata(verts, [], b.faces)
    mesh.validate(clean_customdata=False)
    if len(mesh.polygons) == len(b.mats):
        mesh.polygons.foreach_set("material_index", b.mats)
        mesh.polygons.foreach_set("use_smooth", [True] * len(b.mats))
    if len(mesh.vertices) == len(b.grad):
        attr = mesh.attributes.new("mh_grad", "FLOAT", "POINT")
        attr.data.foreach_set("value", b.grad)
    for m in get_materials():
        mesh.materials.append(m)
    mesh.update()
    return mesh


TAG_ROOT = "mehishiba_root"
TAG_PART = "mehishiba_culm"


def find_root(obj):
    """選択中が親エンプティでも稈オブジェクトでも、親エンプティを返す。"""
    if obj is None:
        return None
    if obj.get(TAG_ROOT, False):
        return obj
    if obj.get(TAG_PART, False) and obj.parent is not None and obj.parent.get(TAG_ROOT, False):
        return obj.parent
    return None


def is_mehishiba(obj):
    return find_root(obj) is not None


def build_children(root, props):
    """親エンプティの下に、地面から出る稈ごとのオブジェクトを作る。"""
    collections = list(root.users_collection) or [bpy.context.scene.collection]
    total = 0
    for i, (origin, b) in enumerate(build_parts(props)):
        name = f"{root.name}_稈{i:02d}"
        obj = bpy.data.objects.new(name, make_mesh(name, b, origin))
        obj[TAG_PART] = True
        for col in collections:
            col.objects.link(obj)
        obj.parent = root
        obj.matrix_parent_inverse.identity()
        obj.location = origin  # 原点 = この稈が地面から出る位置
        total += len(obj.data.vertices)
    return total


def clear_children(root):
    for child in [c for c in root.children if c.get(TAG_PART, False)]:
        mesh = child.data
        bpy.data.objects.remove(child, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def rebuild_object(obj, props):
    """既存のメヒシバ (親エンプティごと) を作り直す。"""
    root = find_root(obj)
    if root is None:
        return 0
    vl = bpy.context.view_layer
    was_active = vl is not None and find_root(vl.objects.active) is root
    clear_children(root)
    total = build_children(root, props)
    # 稈オブジェクトを選択していた場合は消えるので、親エンプティをアクティブにする
    if was_active and vl.objects.active is None:
        vl.objects.active = root
        root.select_set(True)
    return total


def on_setting_update(self, context):
    if not self.auto_update:
        return
    obj = context.view_layer.objects.active if context.view_layer else None
    if is_mehishiba(obj) and obj.mode == "OBJECT":
        rebuild_object(obj, self)


def safe_icon(*names):
    """Blender のバージョン差でアイコン名が無くても落ちないようにする。"""
    try:
        items = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys()
    except Exception:
        return "NONE"
    for n in names:
        if n in items:
            return n
    return "NONE"


def _F(name, default, mn, mx, **kw):
    return FloatProperty(name=name, default=default, min=mn, max=mx, update=on_setting_update, **kw)


def _I(name, default, mn, mx, **kw):
    return IntProperty(name=name, default=default, min=mn, max=mx, update=on_setting_update, **kw)


class MehishibaSettings(bpy.types.PropertyGroup):
    auto_update: BoolProperty(name="自動更新", default=True,
                              description="値を変えると、選択中のメヒシバをその場で作り直す")

    seed: _I("シード", 7, 0, 100000)
    clump_count: _I("株数", 1, 1, 60)
    scatter_radius: _F("散布半径", 0.5, 0.0, 10.0, unit="LENGTH")

    culm_count: _I("稈の数 (分げつ)", 9, 1, 40)
    culm_length: _F("稈の長さ", 0.48, 0.05, 2.0, unit="LENGTH")
    culm_radius: _F("稈の太さ (半径)", 0.0011, 0.0002, 0.01, unit="LENGTH", precision=4)
    decumbency: _F("匍匐の度合い", 0.6, 0.0, 1.0, description="0 で直立、1 で地を這う稈が多くなる")
    ascend_angle: _F("立ち上がり角度", 62.0, 5.0, 90.0)
    wander: _F("曲がりのゆらぎ", 0.35, 0.0, 2.0)
    node_count: _I("節の数", 6, 2, 14)
    sheath_ratio: _F("葉鞘の長さ (節間比)", 0.7, 0.1, 1.0)
    branch_chance: _F("節からの分枝確率", 0.3, 0.0, 1.0)
    branch_depth: _I("分枝の深さ", 1, 0, 2)

    leaf_length: _F("葉の長さ", 0.16, 0.01, 0.5, unit="LENGTH")
    leaf_width: _F("葉の幅", 0.009, 0.001, 0.04, unit="LENGTH", precision=4)
    leaf_angle: _F("葉の開き角度", 38.0, 0.0, 90.0)
    leaf_droop: _F("葉の垂れ", 1.1, 0.0, 4.0)
    leaf_fold: _F("葉の折れ (V字)", 0.25, -1.0, 1.0)
    leaf_twist: _F("葉のねじれ", 0.8, 0.0, 6.0)
    leaf_wave: _F("葉縁の波打ち", 0.35, 0.0, 1.5)

    inflorescence: BoolProperty(name="花序を付ける", default=True, update=on_setting_update)
    raceme_count: _I("穂の本数", 6, 1, 14)
    raceme_length: _F("穂の長さ", 0.1, 0.01, 0.3, unit="LENGTH")
    raceme_spread: _F("穂の開き角度", 32.0, 0.0, 90.0)
    raceme_droop: _F("穂の垂れ", 0.6, 0.0, 3.0)
    whorl_gap: _F("下段の穂の間隔", 0.012, 0.0, 0.06, unit="LENGTH", precision=4)
    spikelet_length: _F("小穂の長さ", 0.0032, 0.0005, 0.012, unit="LENGTH", precision=4)
    spikelet_spacing: _F("小穂の間隔 (長さ比)", 0.55, 0.2, 2.0)


class MESH_OT_add_mehishiba(bpy.types.Operator):
    """サイドバーの設定で新しいメヒシバを生成"""
    bl_idname = "mesh.add_mehishiba"
    bl_label = "メヒシバを生成"
    bl_options = {"UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        props = context.scene.mehishiba
        root = bpy.data.objects.new("Mehishiba", None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = 0.1
        root[TAG_ROOT] = True
        root.location = context.scene.cursor.location.copy()
        context.collection.objects.link(root)
        total = build_children(root, props)
        for o in context.selected_objects:
            o.select_set(False)
        root.select_set(True)
        context.view_layer.objects.active = root
        n = len([c for c in root.children if c.get(TAG_PART, False)])
        self.report({"INFO"}, f"メヒシバを生成しました (稈 {n} 本 / {total} 頂点)")
        return {"FINISHED"}


class MESH_OT_rebuild_mehishiba(bpy.types.Operator):
    """選択中のメヒシバを現在の設定で作り直す"""
    bl_idname = "mesh.rebuild_mehishiba"
    bl_label = "選択中を更新"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return is_mehishiba(context.active_object) and context.mode == "OBJECT"

    def execute(self, context):
        rebuild_object(context.active_object, context.scene.mehishiba)
        return {"FINISHED"}


class _MehishibaPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "メヒシバ"


class VIEW3D_PT_mehishiba(_MehishibaPanel, bpy.types.Panel):
    bl_label = "メヒシバ生成"

    def draw(self, context):
        layout = self.layout
        st = context.scene.mehishiba
        layout.operator(MESH_OT_add_mehishiba.bl_idname, text="新規生成",
                        icon=safe_icon("ADD"))
        row = layout.row(align=True)
        row.prop(st, "auto_update", toggle=True)
        row.operator(MESH_OT_rebuild_mehishiba.bl_idname, icon=safe_icon("FILE_REFRESH"))
        obj = context.active_object
        if is_mehishiba(obj):
            layout.label(text=f"編集中: {find_root(obj).name}", icon=safe_icon("CHECKMARK"))
        else:
            layout.label(text="メヒシバを選択すると編集できます", icon=safe_icon("INFO"))
        col = layout.column(align=True)
        col.prop(st, "seed")
        col.prop(st, "clump_count")
        if st.clump_count > 1:
            col.prop(st, "scatter_radius")


class VIEW3D_PT_mehishiba_culm(_MehishibaPanel, bpy.types.Panel):
    bl_label = "稈 (茎)"
    bl_parent_id = "VIEW3D_PT_mehishiba"

    def draw(self, context):
        c = self.layout.column(align=True)
        for name in ("culm_count", "culm_length", "culm_radius", "decumbency", "ascend_angle",
                     "wander", "node_count", "sheath_ratio", "branch_chance", "branch_depth"):
            c.prop(context.scene.mehishiba, name)


class VIEW3D_PT_mehishiba_leaf(_MehishibaPanel, bpy.types.Panel):
    bl_label = "葉"
    bl_parent_id = "VIEW3D_PT_mehishiba"

    def draw(self, context):
        c = self.layout.column(align=True)
        for name in ("leaf_length", "leaf_width", "leaf_angle", "leaf_droop", "leaf_fold",
                     "leaf_twist", "leaf_wave"):
            c.prop(context.scene.mehishiba, name)


class VIEW3D_PT_mehishiba_flower(_MehishibaPanel, bpy.types.Panel):
    bl_label = "花序 (穂)"
    bl_parent_id = "VIEW3D_PT_mehishiba"

    def draw_header(self, context):
        self.layout.prop(context.scene.mehishiba, "inflorescence", text="")

    def draw(self, context):
        st = context.scene.mehishiba
        c = self.layout.column(align=True)
        c.enabled = st.inflorescence
        for name in ("raceme_count", "raceme_length", "raceme_spread", "raceme_droop",
                     "whorl_gap", "spikelet_length", "spikelet_spacing"):
            c.prop(st, name)


def menu_func(self, context):
    self.layout.operator(MESH_OT_add_mehishiba.bl_idname, text="メヒシバ",
                         icon=safe_icon("OUTLINER_OB_HAIR", "STRANDS", "OUTLINER_OB_CURVES"))


classes = (
    MehishibaSettings,
    MESH_OT_add_mehishiba,
    MESH_OT_rebuild_mehishiba,
    VIEW3D_PT_mehishiba,
    VIEW3D_PT_mehishiba_culm,
    VIEW3D_PT_mehishiba_leaf,
    VIEW3D_PT_mehishiba_flower,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.mehishiba = PointerProperty(type=MehishibaSettings)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    del bpy.types.Scene.mehishiba
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()

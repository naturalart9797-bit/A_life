bl_info = {
    "name": "Moon Generator",
    "author": "A_life",
    "version": (2, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Add > Mesh > Moon  /  Sidebar (N) > Moon",
    "description": "Realistic procedural moon: impact basins, flooded maria, "
                   "degraded / complex craters, ray systems, baked height & albedo maps",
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


# ============================================================================
# Noise (vectorised, seamless on the sphere because it is 3D)
# ============================================================================

class Noise3D:
    def __init__(self, rng):
        self.perm = rng.permutation(256).astype(np.int64)
        self.vals = rng.uniform(-1.0, 1.0, 256).astype(np.float32)
        # random rotation per octave hides lattice alignment
        self.rots = []
        for _ in range(12):
            q, _r = np.linalg.qr(rng.normal(size=(3, 3)))
            self.rots.append(q.astype(np.float32))
        self.offs = rng.uniform(-100, 100, size=(12, 3)).astype(np.float32)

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

    def fbm(self, pts, scale, octaves=5, gain=0.5, lac=2.0, ridged=False):
        """pts: (N,3) unit vectors -> (N,) roughly in [-1,1]."""
        out = np.zeros(len(pts), dtype=np.float32)
        chunk = 1 << 20
        for s in range(0, len(pts), chunk):
            p0 = pts[s:s + chunk].astype(np.float32)
            acc = np.zeros(len(p0), dtype=np.float32)
            amp, freq, norm = 1.0, scale, 0.0
            for o in range(octaves):
                p = (p0 @ self.rots[o]) * freq + self.offs[o]
                v = self._value(p)
                if ridged:
                    v = 1.0 - np.abs(v)
                    v = v * v * 2.0 - 1.0
                acc += amp * v
                norm += amp
                amp *= gain
                freq *= lac
            out[s:s + chunk] = acc / norm
        return out


# ============================================================================
# Helpers
# ============================================================================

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
    return P, lat, lon


def sample_bilinear(grid, lat, lon):
    H, W = grid.shape[:2]
    y = (math.pi / 2 - lat) / math.pi * H - 0.5
    x = (lon + math.pi) / TAU * W - 0.5
    y = np.clip(y, 0, H - 1.0001)
    y0 = np.floor(y).astype(np.int64)
    fy = y - y0
    x0f = np.floor(x)
    fx = x - x0f
    x0 = x0f.astype(np.int64) % W
    x1 = (x0 + 1) % W
    y1 = y0 + 1
    a = grid[y0, x0] * (1 - fx) + grid[y0, x1] * fx
    b = grid[y1, x0] * (1 - fx) + grid[y1, x1] * fx
    return a * (1 - fy) + b * fy


def box_blur(img, rx, ry):
    """Separable box blur, wraps horizontally, clamps vertically."""
    out = img
    if rx >= 1:
        k = 2 * rx + 1
        pad = np.concatenate([out[:, -rx:], out, out[:, :rx]], axis=1)
        c = np.cumsum(pad, axis=1, dtype=np.float64)
        c = np.concatenate([np.zeros((c.shape[0], 1)), c], axis=1)
        out = ((c[:, k:] - c[:, :-k]) / k).astype(np.float32)
    if ry >= 1:
        k = 2 * ry + 1
        pad = np.concatenate([np.repeat(out[:1], ry, 0), out,
                              np.repeat(out[-1:], ry, 0)], axis=0)
        c = np.cumsum(pad, axis=0, dtype=np.float64)
        c = np.concatenate([np.zeros((1, c.shape[1])), c], axis=0)
        out = ((c[k:] - c[:-k]) / k).astype(np.float32)
    return out


def power_law_sizes(rng, n, smin, smax, k=2.6):
    u = rng.random(n)
    a, b = smin ** (1 - k), smax ** (1 - k)
    return (a + u * (b - a)) ** (1.0 / (1 - k))


def random_dirs(rng, n, bias=None, strength=0.0):
    v = rng.normal(size=(n, 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    if bias is not None and strength > 0:
        v = v + np.asarray(bias)[None, :] * strength
        v /= np.linalg.norm(v, axis=1)[:, None]
    return v


# ============================================================================
# Surface generator
# ============================================================================

NEAR_SIDE = np.array([0.0, -1.0, 0.0])   # faces the default front view (Numpad 1)


class MoonSurface:
    def __init__(self, H, W, p, progress=None):
        self.H, self.W, self.p = H, W, p
        self.rng = np.random.default_rng(p["seed"])
        self.noise = Noise3D(self.rng)
        self.P, self.lat, self.lon = sphere_grid(H, W)
        self.height = np.zeros((H, W), dtype=np.float32)   # in units of radius
        self.fresh = np.zeros((H, W), dtype=np.float32)    # albedo boost (young)
        self.rays = np.zeros((H, W), dtype=np.float32)
        self.mare = np.zeros((H, W), dtype=np.float32)
        self.progress = progress or (lambda f: None)
        self.px = math.pi / H                                # radians per pixel

    # -- windowed access ---------------------------------------------------
    def window(self, c, reach):
        H, W = self.H, self.W
        latc = math.asin(max(-1.0, min(1.0, float(c[2]))))
        lonc = math.atan2(float(c[1]), float(c[0]))
        i0 = int(math.floor((math.pi / 2 - (latc + reach)) / math.pi * H)) - 1
        i1 = int(math.ceil((math.pi / 2 - (latc - reach)) / math.pi * H)) + 1
        i0, i1 = max(i0, 0), min(i1, H)
        if i1 <= i0:
            return None
        edge = abs(latc) + reach
        if edge >= math.pi / 2 - 1e-3:
            cols = np.arange(W)
        else:
            dl = reach / math.cos(edge)
            if dl >= math.pi:
                cols = np.arange(W)
            else:
                j0 = int(math.floor((lonc - dl + math.pi) / TAU * W)) - 1
                j1 = int(math.ceil((lonc + dl + math.pi) / TAU * W)) + 1
                cols = np.arange(j0, j1) % W
        return slice(i0, i1), cols

    @staticmethod
    def tangent_frame(c):
        up = np.array([0.0, 0.0, 1.0]) if abs(c[2]) < 0.95 else np.array([1.0, 0.0, 0.0])
        t1 = np.cross(c, up)
        t1 /= np.linalg.norm(t1)
        t2 = np.cross(c, t1)
        return t1, t2

    def local_polar(self, c, rows, cols, ang):
        Pw = self.P[rows][:, cols]
        dots = Pw @ c.astype(np.float32)
        d = np.arccos(np.clip(dots, -1.0, 1.0))
        t1, t2 = self.tangent_frame(c)
        az = np.arctan2(Pw @ t2.astype(np.float32), Pw @ t1.astype(np.float32))
        return d / ang, az, Pw

    def rim_wobble(self, az, amp):
        w = np.zeros_like(az)
        for k in range(2, 8):
            w += np.sin(az * k + self.rng.random() * TAU) * (self.rng.random() / k)
        return 1.0 + amp * w

    # -- crater ---------------------------------------------------------------
    def crater(self, c, s, degrade=0.0, freshness=0.0, rays=0.0, flatten_mare=False):
        """c: unit centre, s: angular radius (rad)."""
        reach_r = 3.0 if rays <= 0 else 12.0
        win = self.window(c, s * reach_r)
        if win is None:
            return
        rows, cols = win
        r, az, Pw = self.local_polar(c, rows, cols, s)
        r = r / self.rim_wobble(az, 0.10 if s > 0.02 else 0.06)

        s_c = 0.006                                  # simple -> complex transition
        if s < s_c:
            depth = 0.42 * s
            rim = 0.22 * depth
        else:
            depth = 0.42 * s_c * (s / s_c) ** 0.22
            rim = 0.14 * depth
        depth *= (1.0 - 0.75 * degrade)
        rim *= (1.0 - 0.85 * degrade)

        h = np.zeros_like(r)
        ins = r < 1.0
        ri = r[ins]
        if s < s_c * 1.6:
            # simple bowl (parabolic, slight flat bottom when degraded)
            hi = (rim + depth) * ri * ri - depth
            hi = np.maximum(hi, -depth * (1.0 - 0.35 * degrade))
        else:
            # complex: flat floor, terraced walls, central peak
            rf = 0.55
            x = np.clip((ri - rf) / (1.0 - rf), 0.0, 1.0)
            nT = 3 + int(self.rng.integers(0, 3))
            xs = (np.floor(x * nT) + smoothstep(0.55, 1.0, (x * nT) % 1.0)) / nT
            x = 0.55 * x + 0.45 * xs
            hi = -depth + (rim + depth) * x ** 1.6
            if s > s_c * 2.0:
                npk = 1 + int(self.rng.integers(0, 3))
                Pin = Pw[ins]
                t1, t2 = self.tangent_frame(c)
                for _ in range(npk):
                    o = (self.rng.random(2) - 0.5) * 0.15 * s
                    pc = c + t1 * o[0] + t2 * o[1]
                    pc /= np.linalg.norm(pc)
                    dd = np.arccos(np.clip(Pin @ pc.astype(np.float32), -1, 1)) / s
                    amp = depth * (0.35 + 0.3 * self.rng.random()) / npk ** 0.5
                    hi += amp * np.exp(-(dd / 0.13) ** 2) * (1.0 - degrade)
        h[ins] = hi
        out = ~ins
        ro = r[out]
        ej = rim * np.power(np.maximum(ro, 1.0), -3.0)
        ej *= 1.0 - smoothstep(2.2, 3.0, ro)
        h[out] = ej

        erase = (1.0 - smoothstep(0.85, 1.05, r)) * (0.95 - 0.4 * degrade)
        cur = self.height[rows][:, cols]
        cur = cur * (1.0 - erase) + h
        self.height[rows, cols] = cur

        if flatten_mare:   # a young crater punches through the mare albedo
            m = self.mare[rows][:, cols]
            self.mare[rows, cols] = m * (0.35 + 0.65 * smoothstep(0.6, 1.0, r))

        if freshness > 0:
            f = np.where(r < 1.0, 1.0, np.power(np.maximum(r, 1.0), -2.2))
            f *= (1.0 - smoothstep(2.0, 3.0, r)) * freshness
            cur = self.fresh[rows][:, cols]
            self.fresh[rows, cols] = np.maximum(cur, f)

        if rays > 0:
            streak = np.zeros_like(az)
            for _ in range(40):
                a0 = self.rng.random() * TAU
                wdt = 0.02 + 0.06 * self.rng.random()
                ln = 4.0 + 8.0 * self.rng.random()
                da = np.angle(np.exp(1j * (az - a0)))
                band = np.exp(-(da / wdt) ** 2)
                band *= 1.0 - smoothstep(ln * 0.6, ln, r)
                streak = np.maximum(streak, band * (0.4 + 0.6 * self.rng.random()))
            # break up along the length
            brk = self.noise.fbm(Pw.reshape(-1, 3), 40.0 / max(s, 1e-3) * 0.02, 4)
            brk = np.clip(0.6 + brk.reshape(r.shape) * 1.2, 0.0, 1.0)
            v = streak * brk * smoothstep(1.0, 1.5, r) * rays
            cur = self.rays[rows][:, cols]
            self.rays[rows, cols] = np.maximum(cur, v)

    # -- impact basin (later flooded = mare) ----------------------------------
    def basin(self, c, s):
        win = self.window(c, s * 2.0)
        if win is None:
            return
        rows, cols = win
        r, az, Pw = self.local_polar(c, rows, cols, s)
        n = self.noise.fbm(Pw.reshape(-1, 3), 3.0 / s * 0.25, 4).reshape(r.shape)
        r = r / self.rim_wobble(az, 0.12) * (1.0 + 0.18 * n)
        D = 0.0065 * (s / 0.25) ** 0.4
        h = -D * (1.0 - smoothstep(0.55, 1.0, r))
        h += 0.30 * D * np.exp(-((r - 1.0) / 0.07) ** 2)      # main ring
        h += 0.15 * D * np.exp(-((r - 1.45) / 0.10) ** 2)     # outer ring
        h += 0.10 * D * np.exp(-((r - 0.65) / 0.05) ** 2)     # inner ring
        cur = self.height[rows][:, cols]
        erase = 1.0 - smoothstep(0.8, 1.05, r)
        self.height[rows, cols] = cur * (1.0 - 0.8 * erase) + h
        m = 1.0 - smoothstep(0.78, 0.98, r)
        cur = self.mare[rows][:, cols]
        self.mare[rows, cols] = np.maximum(cur, m)

    # -- full pipeline ---------------------------------------------------------
    def generate(self):
        p, rng = self.p, self.rng
        H, W = self.H, self.W
        flat = self.P.reshape(-1, 3)

        # 1. ancient rough highland crust
        self.height += 0.0012 * self.field(2.0, 6)
        self.height += 0.0004 * self.field(12.0, 5, ridged=True)
        self.progress(0.08)

        n_total = int(p["crater_count"])
        smin = max(1.6 * self.px, 0.0012)
        smax = p["crater_max"]
        n_old = int(n_total * 0.8)
        n_young = n_total - n_old

        # 2. old, degraded craters (saturated highlands)
        sizes = power_law_sizes(rng, n_old, smin, smax, k=2.3)
        dirs = random_dirs(rng, n_old)
        for i, (c, s) in enumerate(zip(dirs, sizes)):
            age = i / max(n_old - 1, 1)
            self.crater(c, s, degrade=p["degradation"] * (1.0 - age) ** 0.7)
            if i % 500 == 0:
                self.progress(0.08 + 0.42 * i / max(n_old, 1))

        # 3. giant impact basins, biased toward the near side
        nb = int(p["basins"])
        if nb > 0:
            bdirs = random_dirs(rng, nb, NEAR_SIDE, 1.0)
            bs = rng.uniform(0.10, 0.26, nb)
            for c, s in zip(bdirs, bs):
                self.basin(c, s)
        self.progress(0.55)

        # 4. irregular mare plains (Procellarum-like), near-side bias, then flood
        amt = p["maria_amount"]
        near = np.clip(flat @ NEAR_SIDE.astype(np.float32), -1, 1).reshape(H, W)
        patch = self.field(1.3, 5)
        thr = 0.42 - 0.3 * amt
        patch = smoothstep(thr, thr + 0.08, patch + 0.22 * near)
        mare = np.maximum(self.mare * min(1.0, 0.3 + 1.4 * amt), patch)
        edge = self.field(7.0, 5)
        self.mare = smoothstep(0.35, 0.75, mare + 0.18 * edge)
        self.mare *= smoothstep(-0.2, 0.3, near + 0.25 * edge)   # far side almost no maria

        level = -0.0028
        flooded = level + 0.10 * (self.height - level)       # ghost relief survives
        ridges = self.field(18.0, 4, ridged=True)
        flooded += 0.00025 * np.maximum(ridges, 0.0)           # wrinkle ridges
        self.height = self.height * (1.0 - self.mare) + flooded * self.mare
        self.progress(0.62)

        # 5. young, crisp craters (on maria too)
        sizes = power_law_sizes(rng, n_young, smin, smax * 0.6, k=2.5)
        dirs = random_dirs(rng, n_young)
        for i, (c, s) in enumerate(zip(dirs, sizes)):
            age = i / max(n_young - 1, 1)
            fr = max(0.0, age - 0.96) * 25.0 * 0.5
            self.crater(c, s, degrade=0.2 * (1.0 - age), freshness=fr,
                        flatten_mare=False)
            if i % 500 == 0:
                self.progress(0.62 + 0.25 * i / max(n_young, 1))

        # 6. a few very young ray craters (Tycho / Copernicus type)
        nr = int(p["ray_craters"])
        if nr > 0:
            rs = rng.uniform(0.005, 0.02, nr)
            rd = random_dirs(rng, nr)
            for c, s in zip(rd, rs):
                self.crater(c, s, degrade=0.0, freshness=0.8, rays=1.0,
                            flatten_mare=True)
        self.progress(0.92)

    def field(self, scale, octaves, ridged=False):
        """fbm over the whole map, computed at <=1024 px width and upsampled."""
        W = min(self.W, 1024 if scale < 10 else 2048)
        if W == self.W:
            return self.noise.fbm(self.P.reshape(-1, 3), scale, octaves,
                                  ridged=ridged).reshape(self.H, self.W)
        H = W // 2
        P, _, _ = sphere_grid(H, W)
        g = self.noise.fbm(P.reshape(-1, 3), scale, octaves, ridged=ridged).reshape(H, W)
        LA = np.repeat(self.lat[:, None], self.W, 1)
        LO = np.repeat(self.lon[None, :], self.H, 0)
        return sample_bilinear(g, LA, LO).astype(np.float32)

    # -- albedo ----------------------------------------------------------------
    def albedo(self):
        p = self.p
        v1 = self.field(4.0, 6)
        v2 = self.field(2.5, 5)
        v3 = self.field(25.0, 4)

        high = np.array([0.165, 0.158, 0.148], dtype=np.float32)
        mare_blue = np.array([0.052, 0.053, 0.057], dtype=np.float32)
        mare_brown = np.array([0.066, 0.060, 0.053], dtype=np.float32)
        ray_col = np.array([0.24, 0.235, 0.225], dtype=np.float32)

        hv = (1.0 + 0.22 * v1 + 0.10 * v3)[..., None]
        col = high[None, None, :] * hv
        t = smoothstep(-0.35, 0.35, v2)[..., None]
        mcol = (mare_blue * (1 - t) + mare_brown * t) * (1.0 + 0.18 * v1 + 0.06 * v3)[..., None]
        rb = max(1, self.W // 700)
        m = box_blur(self.mare, rb, rb)[..., None]   # soft, gradational mare borders
        col = col * (1 - m) + mcol * m

        col = col * (1.0 + 0.8 * self.fresh[..., None])
        rr = np.clip(self.rays * p["ray_strength"], 0, 1)[..., None]
        col = col * (1 - rr * 0.7) + ray_col * rr * 0.7
        col *= p["brightness"]
        return np.clip(col, 0.0, 1.0)


# ============================================================================
# Blender data
# ============================================================================

def linear_to_srgb(c):
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def make_image(name, rgb_or_gray, is_float):
    H, W = rgb_or_gray.shape[:2]
    img = bpy.data.images.new(name, width=W, height=H, alpha=False, float_buffer=is_float)
    # colour space must be set BEFORE writing pixels (changing it regenerates
    # a generated image's buffer)
    if is_float:
        img.colorspace_settings.name = 'Non-Color'
    px = np.ones((H, W, 4), dtype=np.float32)
    data = rgb_or_gray[::-1]          # Blender rows go bottom -> top
    if data.ndim == 2:
        px[..., 0] = px[..., 1] = px[..., 2] = data
    else:
        px[..., :3] = data
    img.pixels.foreach_set(px.ravel())
    img.update()

    # write to a temp file, then pack it into the .blend so it survives saving
    ext = ".exr" if is_float else ".png"
    path = os.path.join(tempfile.gettempdir(), "moongen_%s_%d%s" % (img.name, os.getpid(), ext))
    try:
        img.filepath_raw = path
        img.file_format = 'OPEN_EXR' if is_float else 'PNG'
        img.save()
        img.pack()
        img.filepath_raw = "//" + img.name + ext
        if is_float:
            img.colorspace_settings.name = 'Non-Color'
    except Exception as e:  # still usable in this session
        print("Moon Generator: could not pack image", name, e)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return img


def build_mesh(name, surf, p):
    seg = int(p["mesh_segments"])
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=seg // 2, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()

    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    unit = co / np.linalg.norm(co, axis=1)[:, None]
    lat = np.arcsin(np.clip(unit[:, 2], -1, 1))
    lon = np.arctan2(unit[:, 1], unit[:, 0])

    # geometry gets the low-pass part; texture bump carries the rest
    rx = max(int(round(surf.W / seg * 0.5)), 0)
    low = box_blur(surf.height, rx, rx) if rx else surf.height
    hv = sample_bilinear(low, lat, lon)
    R = p["radius"]
    new = unit * (R * (1.0 + hv * p["relief"]))[:, None]
    me.vertices.foreach_set("co", new.astype(np.float32).ravel())

    # equirectangular UVs, seam- and pole-safe
    nl = len(me.loops)
    lv = np.empty(nl, dtype=np.int64)
    me.loops.foreach_get("vertex_index", lv)
    ls = np.empty(len(me.polygons), dtype=np.int64)
    lt = np.empty(len(me.polygons), dtype=np.int64)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    order = np.argsort(ls)
    ls, lt = ls[order], lt[order]
    poly_of_loop = np.repeat(np.arange(len(ls)), lt)

    u = (lon[lv] + math.pi) / TAU
    v = (lat[lv] + math.pi / 2) / math.pi
    pole = np.abs(unit[lv, 2]) > 0.999999
    um = np.where(pole, np.nan, u)
    umax = np.fmax.reduceat(np.nan_to_num(um, nan=-1.0), ls)
    umin = np.fmin.reduceat(np.nan_to_num(um, nan=2.0), ls)
    wrap = (umax - umin) > 0.5
    u = np.where(wrap[poly_of_loop] & (u < 0.5), u + 1.0, u)
    nonpole_u = np.where(pole, 0.0, u)
    cnt = np.add.reduceat((~pole).astype(np.float64), ls)
    mean_u = np.add.reduceat(nonpole_u, ls) / np.maximum(cnt, 1)
    u = np.where(pole, mean_u[poly_of_loop], u)

    uvl = me.uv_layers.new(name="UVMap")
    uvl.data.foreach_set("uv", np.stack([u, v], 1).astype(np.float32).ravel())

    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()
    detail = surf.height - low
    return me, detail


def build_material(name, albedo_img, detail_img, p):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    N, L = nt.nodes, nt.links
    N.clear()

    out = N.new("ShaderNodeOutputMaterial"); out.location = (1200, 0)
    bsdf = N.new("ShaderNodeBsdfDiffuse"); bsdf.location = (950, 0)
    bsdf.inputs["Roughness"].default_value = 1.0          # Oren-Nayar: flat lunar limb
    L.new(bsdf.outputs[0], out.inputs["Surface"])

    uv = N.new("ShaderNodeUVMap"); uv.location = (-900, 200); uv.uv_map = "UVMap"
    texco = N.new("ShaderNodeTexCoord"); texco.location = (-900, -350)

    t_alb = N.new("ShaderNodeTexImage"); t_alb.location = (-600, 300)
    t_alb.image = albedo_img
    t_alb.interpolation = 'Cubic'
    L.new(uv.outputs["UV"], t_alb.inputs["Vector"])
    L.new(t_alb.outputs["Color"], bsdf.inputs["Color"])

    t_det = N.new("ShaderNodeTexImage"); t_det.location = (-600, -50)
    t_det.image = detail_img
    t_det.interpolation = 'Cubic'
    L.new(uv.outputs["UV"], t_det.inputs["Vector"])

    def math_node(op, a, b, loc):
        m = N.new("ShaderNodeMath"); m.operation = op; m.location = loc
        for i, val in enumerate((a, b)):
            if isinstance(val, (int, float)):
                m.inputs[i].default_value = val
            else:
                L.new(val, m.inputs[i])
        return m

    # micro detail below texture resolution: tiny craters + regolith
    scale = N.new("ShaderNodeVectorMath"); scale.location = (-650, -350)
    scale.operation = 'SCALE'
    scale.inputs["Scale"].default_value = 1.0 / max(p["radius"], 1e-6)
    L.new(texco.outputs["Object"], scale.inputs[0])

    def micro_craters(sc, loc):
        vor = N.new("ShaderNodeTexVoronoi"); vor.location = loc
        vor.inputs["Scale"].default_value = sc
        vor.inputs["Randomness"].default_value = 1.0
        L.new(scale.outputs["Vector"], vor.inputs["Vector"])
        mr = N.new("ShaderNodeMapRange"); mr.location = (loc[0] + 200, loc[1])
        mr.interpolation_type = 'SMOOTHSTEP'
        mr.inputs["From Min"].default_value = 0.0
        mr.inputs["From Max"].default_value = 0.32
        L.new(vor.outputs["Distance"], mr.inputs["Value"])
        return mr.outputs["Result"]

    mc1 = micro_craters(400.0, (-450, -450))
    mc2 = micro_craters(1300.0, (-450, -650))
    nz = N.new("ShaderNodeTexNoise"); nz.location = (-450, -850)
    nz.inputs["Scale"].default_value = 2500.0
    nz.inputs["Detail"].default_value = 6.0
    L.new(scale.outputs["Vector"], nz.inputs["Vector"])

    a = math_node('MULTIPLY', mc1, 1.0, (-50, -450))
    b = math_node('MULTIPLY', mc2, 0.4, (-50, -650))
    c = math_node('MULTIPLY', nz.outputs["Fac"], 0.25, (-50, -850))
    ab = math_node('ADD', a.outputs[0], b.outputs[0], (150, -550))
    micro = math_node('ADD', ab.outputs[0], c.outputs[0], (300, -650))
    micro_s = math_node('MULTIPLY', micro.outputs[0], 0.0004 * p["micro_detail"], (450, -650))

    det_s = math_node('MULTIPLY', t_det.outputs["Color"], 1.0, (-250, -50))
    total = math_node('ADD', det_s.outputs[0], micro_s.outputs[0], (600, -300))

    bump = N.new("ShaderNodeBump"); bump.location = (780, -250)
    bump.inputs["Strength"].default_value = 1.0
    bump.inputs["Distance"].default_value = p["radius"] * p["relief"]
    L.new(total.outputs[0], bump.inputs["Height"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ============================================================================
# Operator / UI
# ============================================================================

class MESH_OT_add_moon(bpy.types.Operator):
    """Add a realistic procedural moon"""
    bl_idname = "mesh.add_moon"
    bl_label = "Moon"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=1.0, min=0.001, soft_max=1000.0, unit='LENGTH')
    seed: IntProperty(name="Seed", default=7, min=0)
    resolution: EnumProperty(
        name="Texture",
        items=[('1024', "1K (fast)", ""), ('2048', "2K", ""), ('4096', "4K (slow)", "")],
        default='2048')
    mesh_segments: IntProperty(name="Mesh Segments", default=512, min=64, max=1536,
                               description="UV-sphere segments (rings = half)")
    relief: FloatProperty(name="Relief", default=1.5, min=0.0, soft_max=6.0,
                          description="Height exaggeration (1 = roughly real proportions)")

    crater_count: IntProperty(name="Craters", default=20000, min=0, soft_max=40000)
    crater_max: FloatProperty(name="Largest Crater", default=0.10, min=0.005, max=0.3,
                              description="Angular radius (rad) of the largest normal crater")
    degradation: FloatProperty(name="Erosion of Old Craters", default=0.7, min=0.0, max=1.0)

    basins: IntProperty(name="Impact Basins", default=7, min=0, max=30)
    maria_amount: FloatProperty(name="Maria Amount", default=0.5, min=0.0, max=1.0)

    ray_craters: IntProperty(name="Ray Craters", default=4, min=0, max=30)
    ray_strength: FloatProperty(name="Ray Strength", default=0.8, min=0.0, max=2.0)
    brightness: FloatProperty(name="Albedo", default=1.0, min=0.1, max=4.0)
    micro_detail: FloatProperty(name="Micro Detail", default=1.0, min=0.0, max=5.0)

    def draw(self, context):
        lay = self.layout
        for title, names in (
            ("Shape", ("radius", "seed", "resolution", "mesh_segments", "relief")),
            ("Craters", ("crater_count", "crater_max", "degradation", "ray_craters")),
            ("Maria", ("basins", "maria_amount")),
            ("Material", ("brightness", "ray_strength", "micro_detail")),
        ):
            col = lay.column(align=True)
            col.label(text=title)
            for n in names:
                col.prop(self, n)

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        p = self.as_keywords()
        W = int(self.resolution)
        H = W // 2

        wm = context.window_manager
        wm.progress_begin(0, 100)
        try:
            surf = MoonSurface(H, W, p, progress=lambda f: wm.progress_update(int(f * 100)))
            surf.generate()
            alb = surf.albedo()
            me, detail = build_mesh("Moon", surf, p)
            alb_img = make_image("Moon_Albedo", linear_to_srgb(alb).astype(np.float32), False)
            det_img = make_image("Moon_Detail", detail.astype(np.float32), True)
            mat = build_material("Moon", alb_img, det_img, p)
        finally:
            wm.progress_end()

        me.materials.append(mat)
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
        lay = self.layout
        lay.operator(MESH_OT_add_moon.bl_idname, text="Add Moon", icon='MESH_UVSPHERE')
        lay.label(text="Settings: Adjust Last Operation (F9)")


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

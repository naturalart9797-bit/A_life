"""Leaves along the vines.

Natural heart-shaped blades like a morning glory leaf (rounded lobes either
side of a shallow notch, broad shoulders, a drawn-out tip; each leaf a little
different; thin, faint palmate veins) on short petioles. They sit alternately left and
right along the stems, face away from the body, cup, fold along the midrib
and droop at the tip. Leaves on thin stems (toward the tips) are smaller and
younger in colour. Every vertex is pushed out of the body.
"""

import math

from mathutils import Matrix, Vector

from . import colonize
from .mesh import tube

N_ALONG = 18  # rows of the leaf mesh from the petiole to the tip
N_ACROSS = 5  # columns from the midrib to the margin, on each side


# Right half of a natural morning-glory-like leaf (traced from a photo): notch at (0, 0), tip at
# (1, 0), (along, side). Rounded lobes either side of a shallow notch, broad shoulders, and edges
# that run slightly concave into a drawn-out tip.
LEAF_HALF = ((0.0, 0.0), (-0.035, 0.05), (-0.085, 0.13), (-0.095, 0.22), (-0.065, 0.31), (0.0, 0.38),
             (0.09, 0.425), (0.2, 0.44), (0.33, 0.415), (0.47, 0.355), (0.6, 0.27), (0.72, 0.185),
             (0.83, 0.11), (0.92, 0.05), (1.0, 0.0))


def _catmull(pts, n_per):
    """Closed Catmull-Rom spline through pts."""
    out = []
    m = len(pts)
    for i in range(m):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % m], pts[(i + 2) % m]
        for s in range(n_per):
            t = s / n_per
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                                    + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t3) for k in range(2)))
    return out


def _leaf_outline(P, rng):
    """Closed outline (along, side) of one leaf, counter-clockwise, petiole notch at (0, 0), tip at
    (1, 0). Every leaf differs a little: its two halves, its width and a slight bend of the midrib.
    leaf_lobe: depth of the lobes below the petiole, leaf_point: how drawn-out the tip is."""
    def half(sign):
        jit = rng.uniform(0.93, 1.07)  # left and right halves are never quite the same
        pts = []
        for a, s in LEAF_HALF:
            if a < 0.0:
                a *= P.leaf_lobe * 1.1
            if a > 0.55:  # drawn-out tip: narrower, edges slightly concave
                u = (a - 0.55) / 0.45
                s *= 1.0 - P.leaf_point * 0.35 * math.sin(math.pi * u) * u
            s *= P.leaf_width * jit * (1.0 + rng.uniform(-0.012, 0.012))
            pts.append((a, sign * s))
        return pts
    right, left = half(1.0), half(-1.0)
    ring = list(reversed(right)) + left[1:-1]  # tip -> right edge -> notch -> left edge
    curve = _catmull(ring, 2)
    bend = rng.uniform(-0.06, 0.06)  # the midrib curves a little
    pts = [(a, s + bend * a * a) for a, s in curve]
    area = sum(a1 * s2 - a2 * s1 for (a1, s1), (a2, s2) in zip(pts, pts[1:] + pts[:1]))
    return pts if area > 0.0 else list(reversed(pts))


def _half_width(outline):
    """half width of the blade as a function of `along` (for the edge effects)."""
    bins = [0.0] * 24
    for al, sd in outline:
        k = min(23, max(0, int((al + 0.15) / 1.15 * 24)))
        bins[k] = max(bins[k], abs(sd))
    for k in range(1, 24):  # fill gaps
        if bins[k] == 0.0:
            bins[k] = bins[k - 1]

    def hw(x):
        return max(0.03, bins[min(23, max(0, int((x + 0.15) / 1.15 * 24)))])
    return hw


def _blade(b, base, A, S, N, L, P, push, w, dist, col, rng):
    """Blade with its petiole notch at `base`, midrib along A, face normal N.

    A leaf is soft, not a flat plate: it rises a little from the petiole and arches down toward the
    tip, its two halves cup slightly (each a bit differently), the edges roll back and undulate
    gently, the blade twists a little and the midrib lies in a shallow groove."""
    outline = _leaf_outline(P, rng)
    hw = _half_width(outline)
    droop = P.leaf_droop * rng.uniform(0.6, 1.6)
    cup_l = P.leaf_cup * rng.uniform(0.5, 1.7)
    cup_r = P.leaf_cup * rng.uniform(0.5, 1.7)
    fold = P.leaf_fold * rng.uniform(0.6, 1.4)
    roll = P.leaf_wave * rng.uniform(0.5, 1.2)
    twist = rng.uniform(-0.4, 0.4)
    waves = rng.randint(3, 5)
    phase = rng.uniform(0.0, math.tau)
    wave = P.leaf_wave * rng.uniform(0.6, 1.4)
    sbend = rng.uniform(-1.0, 1.0)  # a soft S along the length
    curl = rng.uniform(-1.0, 1.0)  # one half rolls in more than the other

    def place(x, y):
        # x: along the midrib, y: to the side (both in units of L)
        e = min(1.2, abs(y) / hw(x))  # 0 on the midrib, 1 at the edge
        edge = max(0.0, min(1.0, (e - 0.55) / 0.45))
        edge = edge * edge * (3.0 - 2.0 * edge)
        cup = cup_r if y > 0.0 else cup_l
        z = droop * 1.25 * (0.25 * x - 0.7 * x * x)               # arch down toward the tip
        z += cup * 0.5 * y * y * (1.1 - 0.6 * x)                  # halves cup up
        z += sbend * 0.04 * math.sin(math.pi * 1.6 * max(x, 0.0))  # soft S along the length
        z += curl * 0.6 * y * y * y                               # one side rolls in more
        z += fold * 0.18 * abs(y) * (1.0 - 0.5 * max(x, 0.0))     # soft V along the midrib
        z -= roll * 0.07 * edge                                   # edges roll back
        z += wave * 0.04 * math.sin(waves * math.atan2(y, x - 0.3) + phase) * e * e  # wavy margin
        z += twist * x * y                                        # slight twist
        z -= 0.006 * math.exp(-(y / 0.02) ** 2) * (1.0 - x)        # midrib groove
        p = base + (A * x + S * y + N * z) * L
        return push(p)[0]

    # Quad grid that follows the leaf like its veins: rows run from the midrib out to the margin
    # (like the side veins: fanning out from the petiole in the lobes, then slanting toward the tip),
    # columns run from the petiole to the tip. Only the petiole point and the tip are triangle fans.
    right, left = _halves(outline)
    tip_pt = right[-1]
    mid = []  # the midrib, from the petiole notch to the tip; it moves on as the margin moves forward
    run = 0.0
    for k in range(N_ALONG + 1):
        f = k / N_ALONG
        ex = max(0.0, 0.5 * (right[k][0] + left[k][0]))
        run = max(run, 0.15 * f + 0.85 * ex)
        mid.append((run, tip_pt[1] * run * run))
    mid[-1] = tip_pt

    def vert_at(x, y):
        v = b.vert(place(x, y), w, dist, 1.0)
        b.uv_of[v] = (0.5 + y * 0.5, x)
        b.col_of[v] = col
        return v

    notch = vert_at(0.0, 0.0)
    tipv = vert_at(*tip_pt)
    mids = [notch] + [vert_at(*mid[k]) for k in range(1, N_ALONG)] + [tipv]
    for half, sign in ((right, 1.0), (left, -1.0)):
        rows = [[notch] * (N_ACROSS + 1)]
        for k in range(1, N_ALONG):
            row = [mids[k]]
            for j in range(1, N_ACROSS + 1):
                t = j / N_ACROSS
                x = mid[k][0] + (half[k][0] - mid[k][0]) * t
                y = mid[k][1] + (half[k][1] - mid[k][1]) * t
                row.append(vert_at(x, y))
            rows.append(row)
        rows.append([tipv] * (N_ACROSS + 1))
        for k in range(N_ALONG):
            for j in range(N_ACROSS):
                q = [rows[k][j], rows[k + 1][j], rows[k + 1][j + 1], rows[k][j + 1]]
                if sign < 0.0:
                    q.reverse()  # keep every face turned toward N
                q = [v for i, v in enumerate(q) if v != q[i - 1]]  # the collapsed petiole / tip rows
                if len(q) >= 3:
                    b.faces.append(tuple(q))


def _halves(outline):
    """The two halves of the outline, each from the petiole notch to the tip, resampled evenly by
    length into N_ALONG + 1 points (right half: side > 0)."""
    n = len(outline)
    i_tip = max(range(n), key=lambda i: outline[i][0])
    i_notch = min(range(n), key=lambda i: outline[i][0] ** 2 + outline[i][1] ** 2)
    a = [outline[(i_notch + k) % n] for k in range((i_tip - i_notch) % n + 1)]
    c = [outline[(i_notch - k) % n] for k in range((i_notch - i_tip) % n + 1)]

    def resample(path):
        d = [0.0]
        for p0, p1 in zip(path[:-1], path[1:]):
            d.append(d[-1] + math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
        total = d[-1] or 1.0
        out, j = [], 0
        for k in range(N_ALONG + 1):
            t = total * k / N_ALONG
            while j < len(path) - 2 and d[j + 1] < t:
                j += 1
            seg = (d[j + 1] - d[j]) or 1.0
            u = min(1.0, max(0.0, (t - d[j]) / seg))
            out.append((path[j][0] + (path[j + 1][0] - path[j][0]) * u, path[j][1] + (path[j + 1][1] - path[j][1]) * u))
        out[0] = (0.0, 0.0)
        return out

    a, c = resample(a), resample(c)
    avg_a = sum(p[1] for p in a) / len(a)
    return (a, c) if avg_a > 0.0 else (c, a)


def build(b, tree, radii, owner, params, scale, push, rng, node_weights, node_dist, r_ref):
    """Add leaves to MeshBuilder `b`. owner[i] picks the settings in params for node i.
    r_ref[k]: stem radius of point k at which leaves reach full size. Returns the number of leaves."""
    count = 0
    for seq in colonize.chains(tree):
        if tree.kind[seq[-1]] == 2:
            continue  # no leaves on tendrils
        acc = 0.0
        side = 1.0 if rng.random() < 0.5 else -1.0
        nxt = None
        for a, i in zip(seq[:-1], seq[1:]):
            P = params[owner[i]]
            if P.leaf_density <= 0.0:
                continue
            spacing = 0.1 * scale / P.leaf_density  # leaf_density = leaves per 10 cm of stem
            if nxt is None:
                nxt = spacing * rng.uniform(0.2, 1.0)
            acc += (tree.pos[i] - tree.pos[a]).length
            if acc < nxt:
                continue
            nxt = acc + spacing * rng.uniform(0.7, 1.3)
            side = -side
            count += 1
            rand_of = getattr(b, "rand_of", None)
            b.cur_rand = rand_of(i) if rand_of else 0.0
            _leaf(b, tree, radii, i, side, P, scale, push, rng, node_weights(i), node_dist(i), r_ref[owner[i]])
    # the growing tip of every stem ends in a small bud of young, still folded leaves
    ch = tree.children()
    for seq in colonize.chains(tree):
        end = seq[-1]
        if ch[end] or len(seq) < 2 or tree.kind[end] == 2:
            continue  # not a free shoot tip (tendrils and curls end in their coil)
        P = params[owner[end]]
        if P.leaf_density <= 0.0:
            continue
        rand_of = getattr(b, "rand_of", None)
        b.cur_rand = rand_of(end) if rand_of else 0.0
        _bud(b, tree, seq[-2], end, P, scale, push, rng, node_weights(end), node_dist(end))
        count += 1
    return count


class _Young:
    """Leaf settings for the young leaves of a shoot tip: narrow, folded along the midrib, cupped,
    tips turned up a little instead of hanging."""

    def __init__(self, P):
        self._P = P

    def __getattr__(self, name):
        over = {"leaf_fold": 4.0, "leaf_cup": max(0.6, self._P.leaf_cup), "leaf_droop": -0.25,
                "leaf_wave": 0.15, "leaf_width": self._P.leaf_width * 0.85}
        return over[name] if name in over else getattr(self._P, name)


def _bud(b, tree, prev, end, P, scale, push, rng, w, dist):
    """Two small young leaves, folded, at the very tip of a stem, pointing on with it."""
    tip = tree.pos[end]
    t = tip - tree.pos[prev]
    t = t.normalized() if t.length_squared > 1e-16 else tree.dir[end]
    nb = tree.normal[end]
    young = Vector(P.leaf_color_young).lerp(Vector(P.leaf_color), 0.25) * rng.uniform(0.9, 1.1)
    col = (min(young.x, 1.0), min(young.y, 1.0), min(young.z, 1.0), 1.0)
    YP = _Young(P)
    L1 = P.leaf_size * scale * rng.uniform(0.28, 0.42)
    for k, (L, roll, back) in enumerate(((L1, 0.0, 0.0), (L1 * rng.uniform(0.5, 0.7), rng.uniform(2.4, 3.4), 0.25))):
        A = (t + nb * rng.uniform(0.15, 0.45)).normalized()
        N = nb - A * nb.dot(A)
        N = N.normalized() if N.length_squared > 1e-10 else A.orthogonal().normalized()
        N = Matrix.Rotation(roll + rng.uniform(-0.3, 0.3), 3, A) @ N
        S = N.cross(A).normalized()
        base = push(tip - t * (L * back))[0]
        _blade(b, base, A, S, N, L, YP, push, w, dist, col, rng)


def _leaf(b, tree, radii, i, side, P, scale, push, rng, w, dist, r_ref):
    stem = tree.pos[i]
    t = tree.dir[i]
    nb = tree.normal[i]
    s = t.cross(nb)
    s = s.normalized() if s.length_squared > 1e-12 else nb.orthogonal().normalized()
    rel = min(1.0, radii[i] / max(r_ref, 1e-9))
    size = 1.0 - P.leaf_tip_small * (1.0 - rel)
    L = P.leaf_size * scale * max(0.15, size) * (1.0 + P.leaf_size_var * rng.uniform(-1.0, 1.0))
    if L <= 0.0:
        return
    young = max(0.0, min(1.0, 1.0 - size + rng.uniform(-0.15, 0.15)))
    c0, c1 = Vector(P.leaf_color), Vector(P.leaf_color_young)
    col = c0.lerp(c1, young) * rng.uniform(0.85, 1.15)
    col = (min(col.x, 1.0), min(col.y, 1.0), min(col.z, 1.0), 1.0)

    # petiole: out to the side and away from the body
    pd = (s * side * 0.8 + nb * 0.9 + t * 0.3 + colonize._rand_unit(rng) * 0.3).normalized()
    pl = L * P.leaf_petiole
    base = stem + pd * pl
    base, _ = push(base)
    if pl > 1e-6:
        mid = stem.lerp(base, 0.5) + nb * pl * 0.15
        pts = [stem, push(mid)[0], base]
        rr = max(radii[i] * 0.55, L * 0.018)
        tube(b, pts, [nb, nb, nb], [rr, rr * 0.9, rr * 0.8], [w] * 3, [dist] * 3, [0.0] * 3, 4)
        for v in range(len(b.verts) - 12, len(b.verts)):
            b.col_of[v] = col

    # blade: midrib roughly continues the petiole, face turned toward the outside
    flat = pd - nb * pd.dot(nb)
    flat = flat.normalized() if flat.length_squared > 1e-10 else s
    rnd = colonize._rand_unit(rng)
    N = (nb * (0.4 + P.leaf_face) + rnd * (1.2 - P.leaf_face)).normalized()
    A = flat + t * rng.uniform(-0.3, 0.5)
    A = A - N * A.dot(N)
    if A.length_squared < 1e-10:
        A = N.orthogonal()
    A.normalize()
    A = Matrix.Rotation(rng.uniform(-0.3, 0.3), 3, N) @ A
    # some leaves hang a little under their own weight
    down = Vector((0.0, 0.0, -1.0))
    down -= N * down.dot(N)
    if down.length_squared > 1e-8:
        A = (A + down.normalized() * rng.uniform(0.0, 0.5) * min(1.0, abs(P.leaf_droop) + 0.3)).normalized()
    S = N.cross(A).normalized()
    _blade(b, base, A, S, N, L, P, push, w, dist, col, rng)

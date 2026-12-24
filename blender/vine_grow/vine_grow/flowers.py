"""Flowers along the vines, modelled on a pumpkin (Cucurbita) flower.

A shallow corolla of five fused petals: a short tube at the base that widens
into an open bowl and five broad pointed, slightly recurved lobes, with faint
ribs running up the middle of each petal. Inside stands the stamen / style
column. The corolla grows out of a small rounded green receptacle with five
narrow sepals, its base shading from green through pale yellow to the petal
colour; the pedicel bends to run straight into the receptacle. The flower
faces away from the body. Every vertex is pushed out of the body.
"""

import math
import random

from mathutils import Vector
from mathutils.kdtree import KDTree

from . import colonize
from .mesh import cap, smooth_chain, tube

N_AROUND = 40  # segments around the corolla (8 per petal)
N_ALONG = 8  # rings from the base of the tube to the rim
N_STALK = 12  # segments along the curved pedicel
N_REC = 8  # rings of the receptacle
REC_LEN = 0.28  # length of the receptacle below the corolla / L
UP = Vector((0.0, 0.0, 1.0))


def build(b, tree, radii, owner, params, scale, push, rng, node_weights, node_dist):
    """Add flowers to MeshBuilder `b` (vertex colours in b.col_of). Returns the number of flowers."""
    n = len(tree.pos)
    kd = KDTree(max(1, n))
    for k in range(n):
        kd.insert(tree.pos[k], k)
    kd.balance()
    r_max = max(radii) if radii else 0.0

    def free(p, rad, attach, keep):
        """True if no stem passes within `rad` of p (ignoring the stem right at the attachment point)."""
        for _co, k, d in kd.find_range(p, rad + r_max):
            if d < rad + radii[k] and (tree.pos[k] - attach).length > keep:
                return False
        return True

    count = 0
    # the stem length is counted on across all chains: most branches are shorter than the
    # spacing between two flowers, so restarting the count on every branch would leave them bare
    acc = 0.0
    nxt = None
    for seq in colonize.chains(tree):
        # the stem as it is drawn (smoothed like the vine tubes), so the stalk starts right inside it
        shown = smooth_chain([tree.pos[k].copy() for k in seq], push)
        for m, (a, i) in enumerate(zip(seq[:-1], seq[1:])):
            if tree.kind[i] == 2:
                break  # not on tendrils
            P = params[owner[i]]
            if P.flower_density <= 0.0:
                continue
            spacing = 1.0 * scale / P.flower_density  # flower_density = flowers per 1 m of stem
            if nxt is None:
                nxt = spacing * rng.uniform(0.1, 1.0)
            acc += (tree.pos[i] - tree.pos[a]).length
            if acc < nxt:
                continue
            rand_of = getattr(b, "rand_of", None)
            b.cur_rand = rand_of(i) if rand_of else 0.0
            if _flower(b, tree, radii, a, i, P, scale, push, rng, node_weights(i), node_dist(i), free,
                       shown[m], shown[m + 1]):
                count += 1
                nxt = acc + spacing * rng.uniform(0.3, 1.7)  # irregular spacing
            else:
                nxt = acc + spacing * 0.05  # no room here (a stem would pass through it): try a bit further on
    return count


def _rgba(c):
    return (min(c.x, 1.0), min(c.y, 1.0), min(c.z, 1.0), 1.0)


LIFTS = (0.0, 0.15, 0.3, 0.5)  # extra stalk length / L tried where the vines are dense
DEPTH = 0.32  # height of the corolla / L: a very short tube opening into a shallow dish


def _radius(u, opening):
    """Corolla radius / L at u (0 = base of the tube, 1 = rim), without the petal ribs."""
    return 0.09 + 0.33 * u ** 1.1 + opening * 0.55 * max(0.0, u - 0.55) ** 1.2


def _height(u, opening):
    """Corolla height / L at u; the flared lobes bend outward."""
    return DEPTH * u - opening * 0.15 * max(0.0, u - 0.7) ** 1.5


def _bezier(p0, p1, p2, p3, q):
    m = 1.0 - q
    return p0 * (m ** 3) + p1 * (3 * m * m * q) + p2 * (3 * m * q * q) + p3 * (q ** 3)


def _clear(base, axis, L, opening, stem, keep, free):
    """True if no stem passes through the corolla (sampled on its surface) or the receptacle."""
    X = axis.orthogonal().normalized()
    Y = axis.cross(X).normalized()
    if not free(base, L * 0.12, stem, keep):
        return False
    for u in (0.15, 0.35, 0.55, 0.75, 0.9, 1.0):
        r = _radius(u, opening) * L * 1.35  # room for the irregular petals (longer / more open / oval)
        h = _height(u, opening) * L
        n = max(6, int(math.tau * r / (L * 0.1)))
        for j in range(n):
            th = math.tau * j / n
            if not free(base + axis * h + (X * math.cos(th) + Y * math.sin(th)) * r, L * 0.06, stem, keep):
                return False
    return True


def _flower(b, tree, radii, a, i, P, scale, push, rng, w, dist, free, pa=None, pi=None):
    """Add one flower near node i (on the internode a -> i). Returns False (adding nothing)
    when no position was found where no stem passes through the flower."""
    t = tree.dir[i]
    nb = tree.normal[i]
    s = t.cross(nb)
    s = s.normalized() if s.length_squared > 1e-12 else nb.orthogonal().normalized()
    L = P.flower_size * scale * rng.uniform(0.8, 1.2)  # length of the corolla
    if L <= 0.0:
        return False
    opening = max(0.05, min(1.0, P.flower_open * rng.uniform(0.85, 1.1)))

    # Random position on the internode and random direction (only kept from facing into the body).
    # A stem must not pass through the petals: of a few random tries keep the one that needs the least
    # lift (a longer stalk out of the tangle) for no stem to touch it or its stalk; no flower here if none fits.
    best = None
    for _try in range(6):
        f = rng.random()
        stem = (pa if pa is not None else tree.pos[a]).lerp(pi if pi is not None else tree.pos[i], f)
        r_stem = radii[a] + (radii[i] - radii[a]) * f
        axis = (nb * rng.uniform(0.1, 0.8) + colonize._rand_unit(rng) * rng.uniform(0.5, 1.1)
                + t * rng.uniform(-0.3, 0.3))
        out = axis.dot(nb)
        if out < 0.1:
            axis += nb * (0.1 - out)
        if axis.length_squared < 1e-12:
            axis = nb.copy()
        axis.normalize()
        side = 1.0 if rng.random() < 0.5 else -1.0
        pl = L * rng.uniform(0.12, 0.3)  # a short stalk
        reach = (s * (side * rng.uniform(0.0, 0.8)) + nb + axis * rng.uniform(0.3, 1.0)).normalized()
        for lift in LIFTS:
            if best is not None and lift >= best[0]:
                break
            base = push(stem + reach * pl + nb * (lift * L) + axis * (L * REC_LEN))[0]
            keep = pl * 0.5 + r_stem
            foot = base - axis * (L * REC_LEN)
            stalk = all(free(_bezier(stem, stem + nb * (pl * 0.45), foot - axis * (pl * 0.45), foot, q),
                             L * 0.04, stem, keep) for q in (0.55, 0.7, 0.85, 1.0))
            if stalk and _clear(base, axis, L, opening, stem, keep, free):
                best = (lift, stem, r_stem, axis, pl + lift * L, base)
                break
        if best is not None and best[0] == 0.0:
            break
    if best is None:
        return False
    _lift, stem, r_stem, axis, pl, base = best
    # every flower a little irregular, like the floating ones (own random stream for the shape)
    th = min(1.0, r_stem / max(P.fine_r_max * scale, 1e-9))
    stalk_col = Vector(P.color_thin).lerp(Vector(P.color_thick), th)  # same colour as the vine there
    return _make(b, P, rng, push, w, dist, stem, nb, axis, base, L, pl, r_stem, opening,
                 irregular=random.Random(rng.random()), stalk_col=stalk_col)


def _make(b, P, rng, push, w, dist, stem, nb, axis, base, L, pl, r_stem, opening, petals_only=False, irregular=None,
          stalk_col=None):
    """Build one flower: corolla with its base at `base` facing `axis`, receptacle, sepals, centre
    column and the pedicel coming from `stem` (leaving it along `nb`). Returns True.
    petals_only: only the corolla and the yellow centre column (no pedicel, receptacle or sepals).
    irregular: a random.Random -> every petal a little different (length, spread, flare, tip), the
    corolla slightly oval and lopsided, with a wavy rim; None -> the regular shape."""
    petal = Vector(P.flower_color) * rng.uniform(0.95, 1.03)
    center = Vector(P.flower_center_color)
    green = Vector(P.leaf_color)

    # local frame of the flower
    X = axis.orthogonal().normalized()
    Y = axis.cross(X).normalized()
    twist = rng.uniform(0.0, math.tau)

    def ring_at(h, r, th):
        d = X * math.cos(th + twist) + Y * math.sin(th + twist)
        return push(base + axis * (h * L) + d * (r * L))[0]

    if irregular is not None:
        ir = irregular
        petals = [{"len": ir.uniform(0.4, 1.4), "shift": ir.uniform(-0.36, 0.36), "flare": ir.uniform(0.3, 1.8),
                   "curl": ir.uniform(0.0, 3.5), "lift": ir.uniform(-0.08, 0.11)} for _ in range(5)]
        oval, oval_ph = ir.uniform(0.06, 0.22), ir.uniform(0.0, math.tau)
        lop, lop_ph = ir.uniform(0.04, 0.16), ir.uniform(0.0, math.tau)
        wav, wav_n, wav_ph = ir.uniform(0.02, 0.05), ir.randint(4, 8), ir.uniform(0.0, math.tau)

        def pv(th, key):
            """Petal value at angle th: blends smoothly between the neighbouring petals."""
            x = th * 5.0 / math.tau
            k0 = math.floor(x)
            f = x - k0
            s_ = (1.0 - math.cos(math.pi * f)) * 0.5
            return petals[k0 % 5][key] * (1.0 - s_) + petals[(k0 + 1) % 5][key] * s_

        def warp(th):  # petals not evenly spaced
            return th + pv(th, "shift") * (math.tau / 5.0) * 0.5
    else:
        def pv(th, key):
            return 1.0 if key in ("len", "flare", "curl") else 0.0

        def warp(th):
            return th

    def place(u, th, lift=0.0, at=None):
        """u: 0 at the base of the tube -> 1 at the rim; th: angle around the axis (petal coordinates);
        at: the angle where it is actually placed (petals unevenly spaced), default th."""
        at = th if at is None else at
        # profile: short narrow tube widening into a shallow bowl; the lobes flare out (more when open)
        op = opening * pv(th, "flare") if irregular is not None else opening
        r = _radius(u, min(1.4, op))
        h = _height(u, min(1.4, op))
        rib = 0.04 * max(0.0, math.cos(5.0 * th)) ** 3 * u  # a ridge up the middle of each petal
        if irregular is not None:
            outer = max(0.0, u - 0.6) / 0.4
            ramp = min(1.0, max(0.0, (u - 0.25) / 0.35))  # none at the base (it fits the receptacle / sepals)
            r *= 1.0 + oval * ramp * math.cos(2.0 * (at - oval_ph))  # a little oval
            h += lop * u * u * math.cos(at - lop_ph)  # one side higher
            r += wav * math.sin(wav_n * at + wav_ph) * outer  # wavy rim
            h += wav * 0.8 * math.cos(wav_n * at + wav_ph) * outer + pv(th, "lift") * outer
        return ring_at(h + lift, r + rib, at)

    def lobe(th):
        """1 at the middle of a petal (pointed lobe tip), 0 in the V notch between two petals."""
        x = (th * 5.0 / math.tau) % 1.0  # 0 / 1 = middle of a petal, 0.5 = notch
        return max(0.0, 1.0 - 2.0 * min(x, 1.0 - x)) ** 0.6

    # base colour of the corolla: green where it leaves the receptacle, through pale yellow to the petal colour
    base_green = green.lerp(center, 0.6)
    pale = petal.lerp(center, 0.5)

    def corolla_col(u):
        if u < 0.1:
            return base_green.lerp(pale, u / 0.1)  # (the inside floor of the throat is pale yellow)
        return pale.lerp(petal, min(1.0, (u - 0.1) / 0.3))

    # corolla: rings from the base up to a rim cut into five pointed lobes
    # (petals only: starts above the narrow tube, so the flower is an open dish with a closed floor)
    umin = 0.12 if petals_only else 0.0
    rings = []
    for k in range(N_ALONG + 1):
        f = k / N_ALONG
        ring = []
        for j in range(N_AROUND):
            th = math.tau * j / N_AROUND
            umax = 0.74 + 0.26 * lobe(th) * pv(th, "len")  # the notches between the lobes are lower
            u = umin + f * (umax - umin)
            tipcurl = -0.06 * opening * pv(th, "curl") * max(0.0, f - 0.8) / 0.2 * lobe(th)  # tips curl back
            v = b.vert(place(u, th, lift=tipcurl, at=warp(th)), w, dist, 1.0)
            b.col_of[v] = _rgba(corolla_col(u))
            b.drops_of[v] = 1.0  # water drops sit on the petals (not on the thin stalk or the sepals)
            ring.append(v)
        rings.append(ring)
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for j in range(N_AROUND):
            j2 = (j + 1) % N_AROUND
            b.faces.append((r0[j], r0[j2], r1[j2], r1[j]))

    # floor of the throat: closes the bottom of the corolla in its warm base colour
    floor = b.vert(push(base + axis * (L * (0.01 + _height(umin, opening))))[0], w, dist, 1.0)
    b.col_of[floor] = _rgba(pale.lerp(center, 0.5))
    for j in range(N_AROUND):
        b.faces.append((floor, rings[0][j], rings[0][(j + 1) % N_AROUND]))

    if petals_only:  # petals and the yellow centre column only
        _column(b, push, base, axis, X, L, w, dist, center)
        return True

    # pedicel + receptacle as one continuous tube: the stalk leaves the stem and bends along a smooth
    # curve into the flower axis, then widens smoothly into the green receptacle under the corolla
    # (its rim slightly outside the base of the corolla, so the two join without a seam)
    rr = max(r_stem * 0.75, L * 0.02)  # never thicker than the stem it grows from
    foot = base - axis * (L * REC_LEN)  # where the stalk turns into the receptacle
    c1 = stem + nb * (pl * 0.45)
    c2 = foot - axis * (pl * 0.45)
    pts, rads = [], []
    for k in range(N_STALK + 1):
        q = k / N_STALK
        pts.append(push(_bezier(stem, c1, c2, foot, q))[0])
        rads.append(rr * (1.0 + 0.15 * q ** 2))
    r0 = rads[-1] / L
    top = 0.1  # u of the corolla where the receptacle ends
    h_top = _height(top, opening)
    r_top = _radius(top, opening) + 0.01
    for k in range(1, N_REC + 1):
        q = k / N_REC
        h = -REC_LEN + (h_top + REC_LEN) * q
        pts.append(push(base + axis * (h * L))[0])
        rads.append((r0 + (r_top - r0) * q ** 2.2) * L)  # starts as the stalk, flares into the corolla
    n0 = len(b.verts)
    # cross-section reference carried along the curve (no sudden twist where the stalk turns into the axis)
    refs = []
    ref = nb.orthogonal()
    for k in range(len(pts)):
        tg = pts[min(k + 1, len(pts) - 1)] - pts[max(k - 1, 0)]
        tg = tg.normalized() if tg.length_squared > 1e-16 else axis
        r_ = ref - tg * ref.dot(tg)
        ref = r_.normalized() if r_.length_squared > 1e-12 else tg.orthogonal().normalized()
        refs.append(ref.copy())
    tube(b, pts, refs, rads, [w] * len(pts), [dist] * len(pts), [0.0] * len(pts), 16)
    # the stalk has the colour of the vine; it turns green just before the receptacle
    sc_ = stalk_col if stalk_col is not None else green
    for k in range(len(pts)):
        q = max(0.0, min(1.0, (k - (N_STALK - 3)) / 4.0))
        c = _rgba(sc_.lerp(green, q * q * (3.0 - 2.0 * q)))
        for v in range(n0 + k * 16, n0 + (k + 1) * 16):
            b.col_of[v] = c

    # calyx: five pointed sepals. Their roots wrap the upper receptacle flush with its surface, side by side
    # so that together they form one green cup; they then run up along the corolla base, narrowing into
    # points, and only the very tips lift a little away from it. Each sepal is curved around the axis
    # (several vertices across) so it follows the round surface instead of cutting a flat chord.
    def rec_r(h):
        q = (h + REC_LEN) / (h_top + REC_LEN)
        return r0 + (r_top - r0) * max(0.0, q) ** 2.2

    h_start = -REC_LEN * 0.45
    steps, across = 12, 5
    for k in range(5):
        th0 = math.tau * k / 5 + twist
        rows = []
        for m in range(steps + 1):
            q = m / steps
            if q <= 0.4:  # on the receptacle
                h = h_start + (h_top - h_start) * (q / 0.4)
                r = rec_r(h) - 0.006 + 0.01 * min(1.0, q / 0.15)  # root edge sunk into the surface: no seam
                ang = math.pi / 5 * 0.99
            else:  # along the corolla base, narrowing to a point
                t = (q - 0.4) / 0.6
                u = top + (0.36 - top) * t
                r = _radius(u, opening) + 0.006 + 0.03 * t ** 2.5
                h = _height(u, opening) - 0.004 - 0.012 * t ** 2.5
                ang = math.pi / 5 * 0.99 * (1.0 - t) ** 1.2
            row = []
            for c in range(across):
                phi = th0 + ang * (2.0 * c / (across - 1) - 1.0)
                d = X * math.cos(phi) + Y * math.sin(phi)
                v = b.vert(push(base + axis * (h * L) + d * (r * L))[0], w, dist, 1.0)
                b.col_of[v] = _rgba(green)
                row.append(v)
            rows.append(row)
        for r0_, r1_ in zip(rows[:-1], rows[1:]):
            for c in range(across - 1):
                b.faces.append((r0_[c], r0_[c + 1], r1_[c + 1], r1_[c]))

    _column(b, push, base, axis, X, L, w, dist, center)
    return True


def _column(b, push, base, axis, X, L, w, dist, center):
    """Stamen / style column in the middle of the flower (yellow): short, with a swollen, closed head."""
    c0 = base + axis * (L * 0.03)
    c1 = base + axis * (L * 0.1)
    c2 = base + axis * (L * 0.15)
    n2 = len(b.verts)
    rings = tube(b, [push(c0)[0], push(c1)[0], push(c2)[0]], [X, X, X], [L * 0.075, L * 0.055, L * 0.085],
                 [w] * 3, [dist] * 3, [0.0] * 3, 8)
    if rings:  # round top, no hole
        cap(b, push(c2)[0], X, axis, L * 0.06, rings[-1], w, dist, 0.0)
    for v in range(n2, len(b.verts)):
        b.col_of[v] = _rgba(center)

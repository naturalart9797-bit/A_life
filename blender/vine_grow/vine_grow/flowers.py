"""Flowers along the vines, modelled on a pumpkin (Cucurbita) flower.

A funnel-to-bell shaped corolla of five fused petals: a narrow tube at the
base that widens into a bell and opens into five pointed, slightly recurved
lobes, with faint ribs running up the middle of each petal. Inside stands the
stamen / style column. The flower sits on a short pedicel with a small green
calyx and faces away from the body. Every vertex is pushed out of the body.
"""

import math

from mathutils import Matrix, Vector

from . import colonize
from .mesh import tube

N_AROUND = 40  # segments around the corolla (8 per petal)
N_ALONG = 8  # rings from the base of the tube to the rim
UP = Vector((0.0, 0.0, 1.0))


def build(b, tree, radii, owner, params, scale, push, rng, node_weights, node_dist):
    """Add flowers to MeshBuilder `b` (vertex colours in b.col_of). Returns the number of flowers."""
    count = 0
    # the stem length is counted on across all chains: most branches are shorter than the
    # spacing between two flowers, so restarting the count on every branch would leave them bare
    acc = 0.0
    nxt = None
    for seq in colonize.chains(tree):
        for a, i in zip(seq[:-1], seq[1:]):
            if tree.kind[i] == 2:
                break  # not on tendrils
            P = params[owner[i]]
            if P.flower_density <= 0.0:
                continue
            spacing = 1.0 * scale / P.flower_density  # flower_density = flowers per 1 m of stem
            if nxt is None:
                nxt = spacing * rng.uniform(0.2, 1.0)
            acc += (tree.pos[i] - tree.pos[a]).length
            if acc < nxt:
                continue
            nxt = acc + spacing * rng.uniform(0.6, 1.4)
            count += 1
            rand_of = getattr(b, "rand_of", None)
            b.cur_rand = rand_of(i) if rand_of else 0.0
            _flower(b, tree, radii, i, P, scale, push, rng, node_weights(i), node_dist(i))
    return count


def _rgba(c):
    return (min(c.x, 1.0), min(c.y, 1.0), min(c.z, 1.0), 1.0)


def _flower(b, tree, radii, i, P, scale, push, rng, w, dist):
    stem = tree.pos[i]
    t = tree.dir[i]
    nb = tree.normal[i]
    s = t.cross(nb)
    s = s.normalized() if s.length_squared > 1e-12 else nb.orthogonal().normalized()
    L = P.flower_size * scale * rng.uniform(0.8, 1.2)  # length of the corolla
    if L <= 0.0:
        return
    petal = Vector(P.flower_color) * rng.uniform(0.95, 1.03)
    center = Vector(P.flower_center_color)
    green = Vector(P.leaf_color)

    # pedicel: a short green stalk out from the stem, the flower facing away from the body
    side = 1.0 if rng.random() < 0.5 else -1.0
    axis = (nb * 0.9 + s * side * 0.35 + t * 0.2 + UP * 0.25 + colonize._rand_unit(rng) * 0.3).normalized()
    pl = L * rng.uniform(0.5, 0.9)
    base, _ = push(stem + (s * side * 0.6 + nb).normalized() * pl)
    rr = max(radii[i] * 0.6, L * 0.035)
    mid = push(stem.lerp(base, 0.5) + nb * pl * 0.15)[0]
    n0 = len(b.verts)
    tube(b, [stem, mid, base], [nb, nb, nb], [rr, rr * 0.9, rr * 0.85], [w] * 3, [dist] * 3, [0.0] * 3, 5)
    for v in range(n0, len(b.verts)):
        b.col_of[v] = _rgba(green)

    # local frame of the flower
    X = axis.orthogonal().normalized()
    Y = axis.cross(X).normalized()
    twist = rng.uniform(0.0, math.tau)
    opening = max(0.05, min(1.0, P.flower_open * rng.uniform(0.85, 1.1)))

    def place(u, th, r_scale=1.0, lift=0.0):
        """u: 0 at the base of the tube -> 1 at the rim; th: angle around the axis."""
        # profile: narrow tube widening into a bell; the lobes flare out (more when open)
        r = 0.1 + 0.28 * u ** 1.3 + opening * 0.9 * max(0.0, u - 0.7) ** 1.3
        h = u - opening * 0.35 * max(0.0, u - 0.75) ** 1.5  # the flared lobes bend outward
        rib = 0.045 * max(0.0, math.cos(5.0 * th)) ** 3 * u  # a ridge up the middle of each petal
        r = (r + rib) * r_scale
        d = X * math.cos(th + twist) + Y * math.sin(th + twist)
        p = base + (axis * (h * L + lift * L)) + d * (r * L)
        return push(p)[0]

    def lobe(th):
        """1 at the middle of a petal (pointed lobe tip), 0 in the V notch between two petals."""
        x = (th * 5.0 / math.tau) % 1.0  # 0 / 1 = middle of a petal, 0.5 = notch
        return max(0.0, 1.0 - 2.0 * min(x, 1.0 - x)) ** 0.6

    # corolla: rings from the base up to a rim cut into five pointed lobes
    rings = []
    for k in range(N_ALONG + 1):
        f = k / N_ALONG
        ring = []
        for j in range(N_AROUND):
            th = math.tau * j / N_AROUND
            umax = 0.74 + 0.26 * lobe(th)  # the notches between the lobes are lower
            u = f * umax
            tipcurl = -0.06 * opening * max(0.0, f - 0.8) / 0.2 * lobe(th)  # lobe tips curl back a little
            v = b.vert(place(u, th, lift=tipcurl), w, dist, 1.0)
            col = petal.lerp(center * 0.5 + petal * 0.5, max(0.0, 0.45 - u) / 0.45 * 0.6)  # warmer deep inside
            b.col_of[v] = _rgba(col)
            ring.append(v)
        rings.append(ring)
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for j in range(N_AROUND):
            j2 = (j + 1) % N_AROUND
            b.faces.append((r0[j], r0[j2], r1[j2], r1[j]))
    # close the bottom of the tube
    bottom = b.vert(push(base + axis * (-0.02 * L))[0], w, dist, 1.0)
    b.col_of[bottom] = _rgba(green)
    for j in range(N_AROUND):
        b.faces.append((bottom, rings[0][(j + 1) % N_AROUND], rings[0][j]))

    # calyx: five narrow green sepals hugging the base of the tube
    for k in range(5):
        th = math.tau * (k + 0.5) / 5
        d = X * math.cos(th + twist) + Y * math.sin(th + twist)
        p0 = place(0.02, th + 0.0, r_scale=1.05)
        p1 = push(base + axis * (L * 0.28) + d * (L * 0.24))[0]
        p2 = push(base + axis * (L * 0.38) + d * (L * 0.34))[0]
        n1 = len(b.verts)
        tube(b, [p0, p1, p2], [d, d, d], [L * 0.03, L * 0.022, L * 0.008], [w] * 3, [dist] * 3, [0.0] * 3, 4)
        for v in range(n1, len(b.verts)):
            b.col_of[v] = _rgba(green)

    # stamen / style column in the middle, with a swollen head
    c0 = base + axis * (L * 0.05)
    c1 = base + axis * (L * 0.38)
    c2 = base + axis * (L * 0.5)
    n2 = len(b.verts)
    tube(b, [push(c0)[0], push(c1)[0], push(c2)[0]], [X, X, X], [L * 0.06, L * 0.05, L * 0.09],
         [w] * 3, [dist] * 3, [0.0] * 3, 8)
    for v in range(n2, len(b.verts)):
        b.col_of[v] = _rgba(center)

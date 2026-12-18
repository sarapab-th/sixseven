"""Exact Euclidean distance transform and morphology on a binary mask.

Used to clean the traced artwork. Blurring the alpha also removes the glitch
fringe, but it rounds off the isometric corners that give the mark its
character; Douglas-Peucker cannot help either, because it is built to preserve
exactly the high-deviation points that spikes consist of.

Morphological opening is the right tool: erode then dilate removes anything
thinner than the structuring element while leaving long straight edges exactly
where they were. Closing afterwards fills the notches it opens up.

The distance transform is Felzenszwalb & Huttenlocher's: a 1-D parabola lower
envelope run down the columns and then across the rows, which is exact and
linear rather than an approximate chamfer.
"""

from __future__ import annotations

INF = 1e20


def _dt_1d(f: list[float]) -> list[float]:
    """Squared-distance transform of a 1-D sampled function."""
    n = len(f)
    d = [0.0] * n
    v = [0] * n
    z = [0.0] * (n + 1)
    k = 0
    v[0] = 0
    z[0] = -INF
    z[1] = INF
    for q in range(1, n):
        while True:
            s = ((f[q] + q * q) - (f[v[k]] + v[k] * v[k])) / (2.0 * q - 2.0 * v[k])
            if s <= z[k]:
                k -= 1
            else:
                break
        k += 1
        v[k] = q
        z[k] = s
        z[k + 1] = INF
    k = 0
    for q in range(n):
        while z[k + 1] < q:
            k += 1
        d[q] = (q - v[k]) ** 2 + f[v[k]]
    return d


def edt(mask: list[list[bool]], w: int, h: int) -> list[list[float]]:
    """Euclidean distance from every cell to the nearest True cell, in pixels."""
    grid = [[0.0 if mask[y][x] else INF for x in range(w)] for y in range(h)]

    for x in range(w):                                   # columns
        col = _dt_1d([grid[y][x] for y in range(h)])
        for y in range(h):
            grid[y][x] = col[y]

    for y in range(h):                                   # rows
        grid[y] = _dt_1d(grid[y])

    return [[v ** 0.5 for v in row] for row in grid]


def dilate(mask, w, h, radius: float):
    d = edt(mask, w, h)
    return [[d[y][x] <= radius for x in range(w)] for y in range(h)]


def erode(mask, w, h, radius: float):
    inverse = [[not mask[y][x] for x in range(w)] for y in range(h)]
    d = edt(inverse, w, h)
    return [[d[y][x] > radius for x in range(w)] for y in range(h)]


def opening(mask, w, h, radius: float):
    """Strip protrusions and necks thinner than 2*radius."""
    return dilate(erode(mask, w, h, radius), w, h, radius)


def closing(mask, w, h, radius: float):
    """Fill notches and pinholes narrower than 2*radius."""
    return erode(dilate(mask, w, h, radius), w, h, radius)


def signed_distance(mask, w, h):
    """Negative inside, positive outside, in pixels."""
    inverse = [[not mask[y][x] for x in range(w)] for y in range(h)]
    outside = edt(mask, w, h)        # 0 on the shape, grows away from it
    inside = edt(inverse, w, h)      # 0 off the shape, grows into it
    return [[outside[y][x] - inside[y][x] for x in range(w)] for y in range(h)]


def min_feature_width(mask, w, h, mm_per_px: float) -> float:
    """Narrowest part of the solid, in mm — twice the smallest ridge distance.

    Walks the interior looking for local maxima of the inward distance, which
    sit on the shape's medial axis; the smallest of those is the thinnest the
    part ever gets, and that is what decides whether a slicer can fill it.
    """
    inverse = [[not mask[y][x] for x in range(w)] for y in range(h)]
    inside = edt(inverse, w, h)
    thinnest = None
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if not mask[y][x]:
                continue
            v = inside[y][x]
            if v < 1.0:
                continue
            if all(v >= inside[y + dy][x + dx]
                   for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
                if thinnest is None or v < thinnest:
                    thinnest = v
    return (thinnest or 0.0) * 2.0 * mm_per_px

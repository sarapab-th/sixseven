"""Trace the brand mark's silhouette into a clean, printable field.

The artwork is an illustration, not a drawing: it carries glitch slivers, a
soft glow and ragged edges. Thresholding it directly gives a mask full of
detached specks and comb-like notches that would print as noise. Blurring the
alpha channel before thresholding removes anything thinner than the blur
radius while leaving the main ribbons untouched, and dropping small contour
loops clears whatever survives.
"""

from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from png_rgba import to_rgba  # noqa: E402

SOURCE = "public/brand/mark.png"


def load_alpha(path: str = SOURCE):
    w, h, px = to_rgba(pathlib.Path(path).read_bytes())
    # Row 0 of the image is the top; flip so +y is up in model space
    alpha = [[px[((h - 1 - y) * w + x) * 4 + 3] / 255.0 for x in range(w)]
             for y in range(h)]
    return w, h, alpha


def box_blur(grid, w, h, radius, passes=3):
    """Separable box blur; three passes approximate a Gaussian closely enough."""
    cur = grid
    for _ in range(passes):
        # horizontal
        tmp = []
        for row in cur:
            acc, out = sum(row[0:radius + 1]), []
            count = radius + 1
            for x in range(w):
                out.append(acc / count)
                add, drop = x + radius + 1, x - radius
                if add < w:
                    acc += row[add]; count += 1
                if drop >= 0:
                    acc -= row[drop]; count -= 1
            tmp.append(out)
        # vertical
        nxt = [[0.0] * w for _ in range(h)]
        for x in range(w):
            acc = sum(tmp[y][x] for y in range(0, min(radius + 1, h)))
            count = min(radius + 1, h)
            for y in range(h):
                nxt[y][x] = acc / count
                add, drop = y + radius + 1, y - radius
                if add < h:
                    acc += tmp[add][x]; count += 1
                if drop >= 0:
                    acc -= tmp[drop][x]; count -= 1
        cur = nxt
    return cur


def make_field(width_mm: float, radius_px: int, threshold: float):
    """Return (sdf, bounds, mm_per_px) for the cleaned silhouette."""
    w, h, alpha = load_alpha()
    blurred = box_blur(alpha, w, h, radius_px)
    mm_per_px = width_mm / w
    height_mm = h * mm_per_px

    def sdf(x, y):
        # Bilinear sample; outside the image counts as empty
        fx, fy = x / mm_per_px - 0.5, y / mm_per_px - 0.5
        x0, y0 = int(fx // 1), int(fy // 1)
        tx, ty = fx - x0, fy - y0

        def at(ix, iy):
            if ix < 0 or iy < 0 or ix >= w or iy >= h:
                return 0.0
            return blurred[iy][ix]

        top = at(x0, y0) * (1 - tx) + at(x0 + 1, y0) * tx
        bot = at(x0, y0 + 1) * (1 - tx) + at(x0 + 1, y0 + 1) * tx
        return threshold - (top * (1 - ty) + bot * ty)

    return sdf, (0.0, 0.0, width_mm, height_mm), mm_per_px


def cleaned_field(width_mm: float, open_px: int, threshold: float = 0.5):
    """Morphologically cleaned silhouette as a sub-pixel signed distance field.

    Returns (sdf, bounds, mm_per_px, stats). Contouring a signed distance
    rather than the raw binary mask puts the zero crossing between pixels, so
    the edges come out smooth instead of stair-stepped.
    """
    from morph import closing, min_feature_width, opening, signed_distance

    w, h, alpha = load_alpha()
    mask = [[alpha[y][x] >= threshold for x in range(w)] for y in range(h)]
    cleaned = closing(opening(mask, w, h, open_px), w, h, open_px * 0.7)

    field = signed_distance(cleaned, w, h)
    mm_per_px = width_mm / w
    stats = {
        "min_feature_mm": min_feature_width(cleaned, w, h, mm_per_px),
        "raw_min_feature_mm": min_feature_width(mask, w, h, mm_per_px),
    }

    def sdf(x, y):
        fx, fy = x / mm_per_px - 0.5, y / mm_per_px - 0.5
        x0, y0 = int(fx // 1), int(fy // 1)
        tx, ty = fx - x0, fy - y0

        def at(ix, iy):
            ix = 0 if ix < 0 else w - 1 if ix >= w else ix
            iy = 0 if iy < 0 else h - 1 if iy >= h else iy
            return field[iy][ix]

        top = at(x0, y0) * (1 - tx) + at(x0 + 1, y0) * tx
        bot = at(x0, y0 + 1) * (1 - tx) + at(x0 + 1, y0 + 1) * tx
        return (top * (1 - ty) + bot * ty) * mm_per_px

    return sdf, (0.0, 0.0, width_mm, h * mm_per_px), mm_per_px, stats

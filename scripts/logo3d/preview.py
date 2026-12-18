"""Flat-shaded preview renders of an STL, with no renderer and no browser.

Orthographic projection, z-buffer, one directional light. Enough to see
whether the shape reads correctly before anything is sent to a printer.
"""

from __future__ import annotations

import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from png_rgba_shim import write_rgba  # noqa: E402

BG = (10, 10, 16)


def read_stl(path):
    with open(path, "rb") as f:
        f.read(80)
        (count,) = struct.unpack("<I", f.read(4))
        tris = []
        for _ in range(count):
            f.read(12)
            pts = [struct.unpack("<3f", f.read(12)) for _ in range(3)]
            f.read(2)
            tris.append(tuple(pts))
    return tris


def rotate(p, yaw, pitch):
    x, y, z = p
    cy, sy = math.cos(yaw), math.sin(yaw)
    x, z = x * cy - z * sy, x * sy + z * cy
    cp, sp = math.cos(pitch), math.sin(pitch)
    y, z = y * cp - z * sp, y * sp + z * cp
    return (x, y, z)


def render(tris, size, yaw, pitch, tint):
    view = [tuple(rotate(p, yaw, pitch) for p in t) for t in tris]
    xs = [p[0] for t in view for p in t]
    ys = [p[1] for t in view for p in t]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
    scale = (size * 0.84) / span
    cx = (max(xs) + min(xs)) / 2.0
    cy = (max(ys) + min(ys)) / 2.0

    px = bytearray()
    for _ in range(size * size):
        px += bytes((*BG, 255))
    depth = [-1e9] * (size * size)

    light = (-0.35, 0.55, 0.76)
    for tri in view:
        ax, ay, az = tri[0]
        bx, by, bz = tri[1]
        cx3, cy3, cz3 = tri[2]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx3 - ax, cy3 - ay, cz3 - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        nx, ny, nz = nx / ln, ny / ln, nz / ln
        if nz <= 0:
            continue                                     # back face
        lam = max(0.0, nx * light[0] + ny * light[1] + nz * light[2])
        shade = 0.18 + 0.82 * lam
        col = tuple(min(255, int(c * shade)) for c in tint)

        sp = [((p[0] - cx) * scale + size / 2, size / 2 - (p[1] - cy) * scale, p[2])
              for p in tri]
        minx = max(0, int(min(s[0] for s in sp)))
        maxx = min(size - 1, int(max(s[0] for s in sp)) + 1)
        miny = max(0, int(min(s[1] for s in sp)))
        maxy = min(size - 1, int(max(s[1] for s in sp)) + 1)
        if minx > maxx or miny > maxy:
            continue

        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = sp
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(det) < 1e-9:
            continue
        for yy in range(miny, maxy + 1):
            for xx in range(minx, maxx + 1):
                l0 = ((y1 - y2) * (xx + 0.5 - x2) + (x2 - x1) * (yy + 0.5 - y2)) / det
                l1 = ((y2 - y0) * (xx + 0.5 - x2) + (x0 - x2) * (yy + 0.5 - y2)) / det
                l2 = 1.0 - l0 - l1
                if l0 < 0 or l1 < 0 or l2 < 0:
                    continue
                z = l0 * z0 + l1 * z1 + l2 * z2
                idx = yy * size + xx
                if z > depth[idx]:
                    depth[idx] = z
                    o = idx * 4
                    px[o], px[o + 1], px[o + 2] = col
    return px


def contact_sheet(path, out, size=360):
    tris = read_stl(path)
    views = [
        ("front", 0.0, 0.0, (214, 222, 235)),
        ("iso", math.radians(-32), math.radians(26), (150, 225, 245)),
        ("edge", math.radians(-74), math.radians(10), (245, 160, 205)),
    ]
    panels = [render(tris, size, yaw, pitch, tint) for _, yaw, pitch, tint in views]

    width = size * len(panels)
    row = bytearray()
    for y in range(size):
        for panel in panels:
            row += panel[y * size * 4:(y + 1) * size * 4]
    write_rgba(out, width, size, row)
    print(f"  {os.path.basename(path):<14} {len(tris):5d} tris -> {out}")


if __name__ == "__main__":
    for name in sys.argv[1:]:
        contact_sheet(f"models/{name}.stl", f"models/preview-{name}.png")

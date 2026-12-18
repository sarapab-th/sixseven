"""The 67 mark as a flat plaque: the logo's own outline, 10 mm thick, with the
internal detail engraved into the face.

    python3 scripts/logo3d/build_plaque.py

A plain extrusion of the silhouette reads as a blank blob, because everything
that makes the mark legible — the cube's inner edges, the gaps between the
ribbons — lives *inside* the outline rather than on it. So this is built as
two stacked prisms sharing one outer contour:

    0 .. 8.5 mm   the full silhouette, through-holes only
    8.5 .. 10 mm  the same silhouette, minus the detail shapes

Everything the top layer omits becomes a 1.5 mm groove in the face. Both
layers use the identical outer loop, so the side walls line up exactly and
there is no lip where they meet.

No boolean operations anywhere: subtracting a groove is just leaving a hole in
the top layer.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mesh import (Mesh, check_manifold, extrude, marching_squares,  # noqa: E402
                  point_in_loop, signed_area, simplify, write_stl)
from trace import cleaned_field  # noqa: E402

TARGET_WIDTH = 110.0     # mm across
THICKNESS = 10.0         # mm, as asked
GROOVE = 1.5             # mm, depth of the engraved detail
GRID = 0.22
SIMPLIFY = 0.50          # DP tolerance, mm — straightens the illustration's ragged edges
OPEN_PX = 4              # keeps the mark in one piece; 5+ severs the 6 from the 7

THROUGH_HOLE_MIN = 20.0  # mm2 and above cuts clean through
GROOVE_MIN = 1.2         # mm2 and above gets engraved; smaller is noise
OUT_DIR = "models"


def classify():
    sdf, bounds, mm_per_px, stats = cleaned_field(TARGET_WIDTH, OPEN_PX, 0.5)
    loops = [simplify(lp, SIMPLIFY) for lp in marching_squares(sdf, bounds, GRID)]
    loops = [lp for lp in loops if len(lp) >= 3]

    islands = [lp for lp in loops if signed_area(lp) > 0]
    holes = [lp for lp in loops if signed_area(lp) <= 0]
    body = max(islands, key=signed_area)

    total = sum(signed_area(lp) for lp in islands)
    if signed_area(body) / total < 0.95:
        raise SystemExit("cleanup split the mark; lower OPEN_PX")

    inside = [h for h in holes if point_in_loop(h[0], body)]
    through = [h for h in inside if abs(signed_area(h)) >= THROUGH_HOLE_MIN]
    grooves = [h for h in inside
               if GROOVE_MIN <= abs(signed_area(h)) < THROUGH_HOLE_MIN]

    print(f"  thinnest feature {stats['raw_min_feature_mm']:.2f} mm raw "
          f"-> {stats['min_feature_mm']:.2f} mm cleaned")
    print(f"  body {signed_area(body):.0f} mm2, {len(through)} through-hole(s), "
          f"{len(grooves)} engraved detail(s), "
          f"{len(inside) - len(through) - len(grooves)} speck(s) ignored")
    return body, through, grooves


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    print("Building the plaque…")
    body, through, grooves = classify()

    split = THICKNESS - GROOVE
    lower = extrude([body] + through, 0.0, split)
    upper = extrude([body] + through + grooves, split, THICKNESS)

    # The traced frame carries empty margin, so the width has to be set from
    # the mark's real extent, not the image's.
    probe = extrude([body], 0.0, 1.0)
    px0, _, _, px1, _, _ = probe.bounds
    factor = TARGET_WIDTH / (px1 - px0)

    def rescale(m: Mesh) -> Mesh:
        out = Mesh()
        out.tris = [tuple((q[0] * factor, q[1] * factor, q[2]) for q in t) for t in m.tris]
        return out

    lower, upper = rescale(lower), rescale(upper)

    whole = Mesh()
    ok = True
    for name, part in (("lower", lower), ("upper", upper)):
        info = check_manifold(part)
        if not info["closed"]:
            print(f"  warning: {name} layer not closed "
                  f"({info['boundary_edges']} boundary edges)")
            ok = False
        whole.extend(part)

    x0, y0, z0, x1, y1, z1 = whole.bounds
    whole = whole.translate(-(x0 + x1) / 2.0, -(y0 + y1) / 2.0, -z0)

    path = os.path.join(OUT_DIR, "plaque67.stl")
    size = write_stl(path, whole, "sixseven-plaque")
    bx0, by0, bz0, bx1, by1, bz1 = whole.bounds
    print(f"  plaque67.stl  {bx1-bx0:.1f} x {by1-by0:.1f} x {bz1-bz0:.1f} mm   "
          f"{len(whole.tris)} tris   {whole.volume_mm3()/1000:.1f} cm3   {size/1024:.0f} KB")
    print(f"  two stacked closed solids, {split:.1f} mm base + {GROOVE:.1f} mm engraved top")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

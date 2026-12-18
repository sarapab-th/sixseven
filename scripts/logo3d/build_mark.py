"""Build a printable STL of the actual brand mark, traced from the artwork.

    python3 scripts/logo3d/build_mark.py

Unlike build.py — which draws plain 6 and 7 letterforms — this follows the
isometric interlocking mark as it is actually drawn.

Cleanup strategy: threshold the alpha crisply (blurring rounds off the
isometric corners, which is the whole character of the mark), keep only the
largest island plus its substantial holes, then let Douglas-Peucker straighten
the ragged illustration edges. DP keeps high-deviation points, so corners stay
sharp while jitter along the straights disappears.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mesh import (Mesh, check_manifold, extrude, marching_squares,  # noqa: E402
                  point_in_loop, signed_area, simplify, write_stl)
from trace import cleaned_field  # noqa: E402

TARGET_WIDTH = 100.0    # mm across
THICKNESS = 12.0        # mm deep
GRID = 0.22             # marching-squares spacing, mm
SIMPLIFY = 0.45         # DP tolerance, mm
THRESHOLD = 0.5
OPEN_PX = 4             # morphological opening radius, in source pixels.
                        # 4 is the largest that keeps the mark in one piece:
                        # at 5 the opening severs the neck between the 6 and
                        # the 7 and the largest island is only half the logo.

MIN_HOLE_AREA = 20.0    # mm2; below this a "hole" is a comb notch, not a face
OUT_DIR = "models"


def traced_loops():
    sdf, bounds, mm_per_px, stats = cleaned_field(TARGET_WIDTH, OPEN_PX, THRESHOLD)
    print(f"  thinnest feature {stats['raw_min_feature_mm']:.2f} mm raw "
          f"-> {stats['min_feature_mm']:.2f} mm after cleanup")
    loops = [simplify(lp, SIMPLIFY) for lp in marching_squares(sdf, bounds, GRID)]
    loops = [lp for lp in loops if len(lp) >= 3]

    islands = [lp for lp in loops if signed_area(lp) > 0]
    holes = [lp for lp in loops if signed_area(lp) <= 0]
    if not islands:
        raise SystemExit("no silhouette found")

    # Only the main island prints: the rest are detached glitch slivers, which
    # could not be part of one solid object anyway.
    body = max(islands, key=lambda lp: signed_area(lp))
    dropped = len(islands) - 1

    # Guard against the cleanup quietly cutting the mark in half: the piece we
    # keep has to be essentially all of the solid area, not just the biggest
    # of several fragments.
    total = sum(signed_area(lp) for lp in islands)
    share = signed_area(body) / total if total else 0.0
    if share < 0.95:
        raise SystemExit(
            f"cleanup split the mark: largest island is only {share:.0%} of the "
            f"silhouette across {len(islands)} pieces. Lower OPEN_PX."
        )

    kept_holes = [h for h in holes
                  if abs(signed_area(h)) >= MIN_HOLE_AREA and point_in_loop(h[0], body)]
    print(f"  kept 1 island ({signed_area(body):.0f} mm2), dropped {dropped} sliver(s)")
    print(f"  kept {len(kept_holes)} hole(s), dropped {len(holes) - len(kept_holes)} notch(es)")
    return [body] + kept_holes


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    print("Tracing the mark…")
    loops = traced_loops()

    mesh = extrude(loops, 0.0, THICKNESS)
    x0, y0, z0, x1, y1, z1 = mesh.bounds
    # The traced frame includes empty margin, so rescale on the actual extent
    factor = TARGET_WIDTH / (x1 - x0)
    scaled = Mesh()
    scaled.tris = [tuple((p[0] * factor, p[1] * factor, p[2]) for p in t) for t in mesh.tris]
    sx0, sy0, sz0, sx1, sy1, _ = scaled.bounds
    mesh = scaled.translate(-(sx0 + sx1) / 2.0, -(sy0 + sy1) / 2.0, -sz0)

    info = check_manifold(mesh)
    path = os.path.join(OUT_DIR, "mark.stl")
    size = write_stl(path, mesh, "sixseven-mark")
    bx0, by0, bz0, bx1, by1, bz1 = mesh.bounds
    state = ("manifold" if info["manifold"]
             else "closed" if info["closed"]
             else f"OPEN - {info['boundary_edges']} boundary edges")
    print(f"  mark.stl  {bx1-bx0:.1f} x {by1-by0:.1f} x {bz1-bz0:.1f} mm   "
          f"{info['triangles']} tris   {mesh.volume_mm3()/1000:.1f} cm3   "
          f"{size/1024:.0f} KB   {state}")
    return 0 if info["closed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

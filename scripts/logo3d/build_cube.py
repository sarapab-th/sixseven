"""The 67 mark as a real object: a solid cube with a raised 6 and 7 on
adjacent faces.

    python3 scripts/logo3d/build_cube.py

Why this shape
--------------
The logo is an isometric *drawing* — ribbons woven through a cube in a way no
single solid can satisfy. Two earlier approaches failed for the same reason:
tracing its outline gives a flat pancake, and image-to-3D gives an incoherent
pile of slabs, because both try to recover an object that was never
geometrically consistent.

What the drawing unambiguously depicts is a cube showing a 6 and a 7 at once.
Built as a solid cube with each glyph raised on an adjacent face, it reads as
the logo from the logo's own three-quarter angle and as an obvious cube from
everywhere else.

Printing: stand it on any face. Both glyphs sit on vertical faces, so there is
no overhang anywhere and no support is needed.

Mirroring matters here, and it is easy to reason about backwards: the 6 needs
no mirror, the 7 does. Both combinations were rendered side by side to settle
it rather than argued from handedness. Get it wrong and the print comes out
with backwards digits, which no amount of slicer tuning will fix.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import contours, sdf_seven, sdf_six  # noqa: E402
from mesh import Mesh, check_manifold, extrude, write_stl  # noqa: E402

CUBE = 60.0         # mm, cube edge
GLYPH = 42.0        # mm, glyph height on the face
EMBOSS = 5.0        # mm, how far a glyph stands proud of the face
BITE = 1.0          # mm the glyph sinks into the cube, so the union is solid
OUT_DIR = "models"


def box(x0, y0, z0, x1, y1, z1) -> Mesh:
    m = Mesh()
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    for a, b, c in [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                    (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
                    (3, 0, 4), (3, 4, 7), (1, 2, 6), (1, 6, 5)]:
        m.add(v[a], v[b], v[c])
    return m


def glyph_prism(sdf, height_mm: float, depth: float, mirror: bool) -> Mesh:
    """Glyph in XY extruded along Z, scaled to `height_mm` and centred on XY."""
    flat = extrude(contours(sdf), 0.0, depth)
    x0, y0, _, x1, y1, _ = flat.bounds
    factor = height_mm / (y1 - y0)

    out = Mesh()
    sign = -1.0 if mirror else 1.0
    out.tris = [tuple((p[0] * factor * sign, p[1] * factor, p[2]) for p in t)
                for t in flat.tris]
    if mirror:                       # negating x flips winding; restore it
        out.tris = [(t[0], t[2], t[1]) for t in out.tris]

    bx0, by0, _, bx1, by1, _ = out.bounds
    return out.translate(-(bx0 + bx1) / 2.0, -(by0 + by1) / 2.0, 0.0)


def remap(mesh: Mesh, fn) -> Mesh:
    out = Mesh()
    out.tris = [tuple(fn(p) for p in t) for t in mesh.tris]
    return out


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    print("Building the cube…")

    cube = box(0.0, 0.0, 0.0, CUBE, CUBE, CUBE)
    mid = CUBE / 2.0

    # --- the 6, raised on the -Y face -------------------------------------
    six = glyph_prism(sdf_six, GLYPH, EMBOSS + BITE, mirror=False)
    # glyph XY -> cube XZ, extrusion -> -Y so it stands proud of that face
    six = remap(six, lambda p: (p[0] + mid, BITE - p[2], p[1] + mid))

    # --- the 7, raised on the -X face -------------------------------------
    seven = glyph_prism(sdf_seven, GLYPH, EMBOSS + BITE, mirror=True)
    # glyph XY -> cube YZ, extrusion -> -X
    seven = remap(seven, lambda p: (BITE - p[2], p[0] + mid, p[1] + mid))

    whole = Mesh()
    for part in (cube, six, seven):
        info = check_manifold(part)
        if not info["closed"]:
            print(f"  warning: part not closed, {info['boundary_edges']} boundary edges")
        whole.extend(part)

    x0, y0, z0, x1, y1, z1 = whole.bounds
    whole = whole.translate(-(x0 + x1) / 2.0, -(y0 + y1) / 2.0, -z0)

    path = os.path.join(OUT_DIR, "cube67.stl")
    size = write_stl(path, whole, "sixseven-cube")
    bx0, by0, bz0, bx1, by1, bz1 = whole.bounds
    print(f"  cube67.stl  {bx1-bx0:.1f} x {by1-by0:.1f} x {bz1-bz0:.1f} mm   "
          f"{len(whole.tris)} tris   {size/1024:.0f} KB")
    print("  three closed solids, cube plus two raised glyphs; slicers union them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

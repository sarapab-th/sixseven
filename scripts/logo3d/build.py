"""Build printable STLs of the SixSeven 67 monogram.

    python3 scripts/logo3d/build.py

Writes into models/. Everything is parametric — the constants below are the
whole design.

Shape notes
-----------
The glyphs are strokes, not filled letterforms: the "6" is a ring with a stem
run into it, the "7" is a bar and a diagonal. That matches the logo, and it
also prints better — a constant stroke width means no thin spots and no wildly
varying extrusion width.

The two glyphs are positioned so they just overlap, which makes the monogram a
single connected solid. For the two-colour pair the overlap is cut out of the
"7" instead, so the parts meet on a shared surface rather than interpenetrating.
"""

from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mesh import (Mesh, check_manifold, extrude, marching_squares, signed_area,  # noqa: E402
                  simplify, write_stl)

# --------------------------------------------------------------------------
# Design parameters — all millimetres
# --------------------------------------------------------------------------

STROKE = 6.4           # half-width of every stroke
THICKNESS = 12.0       # extrusion depth
TARGET_WIDTH = 100.0   # final width of the monogram; everything scales to this

SIX_X, SEVEN_X = -24.0, 22.0
BAR_Y, BAR_HALF, BAR_RADIUS = -36.5, 41.0, 3.5
SPLIT_X = 0.0          # where the two colours meet, in the gap between glyphs
SLOT_CLEARANCE = 0.45  # printed fit of the monogram into the stand slot
STAND_LENGTH = 104.0
BOWL_CENTRE = (0.0, -14.0)
BOWL_RADIUS = 17.0

GRID = 0.30            # marching-squares sample spacing
SIMPLIFY = 0.015      # max contour deviation in mm (chord error on curves)

OUT_DIR = "models"


# --------------------------------------------------------------------------
# SDF primitives
# --------------------------------------------------------------------------

def capsule(px, py, ax, ay, bx, by, r):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    denom = vx * vx + vy * vy
    t = 0.0 if denom == 0 else max(0.0, min(1.0, (wx * vx + wy * vy) / denom))
    dx, dy = wx - vx * t, wy - vy * t
    return math.hypot(dx, dy) - r


def ring(px, py, cx, cy, radius, half_width):
    return abs(math.hypot(px - cx, py - cy) - radius) - half_width


def box(px, py, cx, cy, half_w, half_h):
    dx = abs(px - cx) - half_w
    dy = abs(py - cy) - half_h
    outside = math.hypot(max(dx, 0.0), max(dy, 0.0))
    return outside + min(max(dx, dy), 0.0)


# --------------------------------------------------------------------------
# The glyphs
# --------------------------------------------------------------------------

def sdf_six(px, py):
    """Ring plus a stem that meets it tangentially, plus an angled flag.

    The stem runs down the ring's left and stops exactly on the ring's
    centreline at (-R, cy). Sharing a centreline and a width makes that a
    clean merge. An earlier version had the stem leave the ring at an angle,
    and its flank grazed the ring's outer edge ~0.4 mm away — which pinched
    off a sliver and left the contour non-manifold.
    """
    x = px - SIX_X
    cx, cy = BOWL_CENTRE
    bowl = ring(x, py, cx, cy, BOWL_RADIUS, STROKE)
    stem_x = cx - BOWL_RADIUS
    stem = capsule(x, py, stem_x, 30.0, stem_x, cy, STROKE)
    flag = capsule(x, py, stem_x, 30.0, stem_x + 15.0, 40.0, STROKE)
    return min(bowl, stem, flag)


def sdf_seven(px, py):
    x = px - SEVEN_X
    bar = capsule(x, py, -17.0, 36.0, 19.0, 36.0, STROKE)
    diagonal = capsule(x, py, 19.0, 36.0, -3.0, -31.0, STROKE)
    return min(bar, diagonal)


def sdf_bar(px, py):
    """A plinth joining the two glyphs into one printable piece.

    Without it the 6 and the 7 are separate solids — fine as two objects on a
    plate, useless as one display piece. It also gives a flat bottom edge to
    stand on, which the 6's round bowl does not.
    """
    return capsule(px, py, -BAR_HALF, BAR_Y, BAR_HALF, BAR_Y, BAR_RADIUS)


def sdf_monogram(px, py):
    return min(sdf_six(px, py), sdf_seven(px, py), sdf_bar(px, py))


def sdf_six_part(px, py):
    """The 6 plus the left half of the plinth — one colour of the pair."""
    left_bar = max(sdf_bar(px, py), px - SPLIT_X)
    return min(sdf_six(px, py), left_bar)


def sdf_seven_part(px, py):
    """The 7 plus the right half of the plinth. Meets the 6 on a flat face at
    SPLIT_X rather than interpenetrating it, so the two colours butt cleanly."""
    right_bar = max(sdf_bar(px, py), SPLIT_X - px)
    return min(sdf_seven(px, py), right_bar)


# --- display stand: a slotted plinth, profile extruded along its length -----

def sdf_stand(px, py):
    body = box(px, py, 0.0, 9.0, 13.0, 9.0)
    slot = box(px, py, 0.0, 14.0, (THICKNESS + SLOT_CLEARANCE) / 2.0, 6.0)
    return max(body, -slot)


# --------------------------------------------------------------------------
# Build helpers
# --------------------------------------------------------------------------

BOUNDS = (-60.0, -48.0, 60.0, 50.0)


def contours(sdf, bounds=BOUNDS, step=GRID):
    loops = marching_squares(sdf, bounds, step)
    tidy = [simplify(lp, SIMPLIFY) for lp in loops]
    return [lp for lp in tidy if len(lp) >= 3 and abs(signed_area(lp)) > 2.0]


def scaled(mesh: Mesh, factor: float) -> Mesh:
    """Scale in X/Y only — THICKNESS is a literal millimetre value, not a ratio."""
    out = Mesh()
    out.tris = [tuple((p[0] * factor, p[1] * factor, p[2]) for p in t) for t in mesh.tris]
    return out


def centred_on_bed(mesh: Mesh) -> Mesh:
    x0, y0, z0, x1, y1, _ = mesh.bounds
    return mesh.translate(-(x0 + x1) / 2.0, -(y0 + y1) / 2.0, -z0)


def report(label, mesh: Mesh, path: str):
    info = check_manifold(mesh)
    x0, y0, z0, x1, y1, z1 = mesh.bounds
    size = write_stl(path, mesh, label)
    if info["manifold"]:
        flag = "manifold"
    elif info["closed"]:
        flag = f"closed ({info['seam_edges']} seam edges)"
    else:
        flag = f"OPEN - {info['boundary_edges']} boundary edges"
    print(f"  {label:<16} {x1-x0:6.1f} x {y1-y0:5.1f} x {z1-z0:5.1f} mm   "
          f"{info['triangles']:6d} tris   {mesh.volume_mm3()/1000:7.1f} cm3   "
          f"{size/1024:6.0f} KB   {flag}")
    return info


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)

    print("Extracting contours…")
    loops_all = contours(sdf_monogram)
    loops_six = contours(sdf_six_part)
    loops_sev = contours(sdf_seven_part)
    print(f"  monogram {len(loops_all)} loops, six {len(loops_six)}, seven {len(loops_sev)}")

    raw = extrude(loops_all, 0.0, THICKNESS)
    x0, _, _, x1, _, _ = raw.bounds
    factor = TARGET_WIDTH / (x1 - x0)
    print(f"Scaling by {factor:.4f} to {TARGET_WIDTH:.0f} mm wide")

    print("Writing STLs…")
    ok = True

    # One shared offset for all three. Centring each part on its own bounds
    # would look fine in isolation and silently throw the two-colour pair out
    # of alignment, because the 6 and the 7 have different extents.
    whole = scaled(extrude(loops_all, 0.0, THICKNESS), factor)
    wx0, wy0, wz0, wx1, wy1, _ = whole.bounds
    offset = (-(wx0 + wx1) / 2.0, -(wy0 + wy1) / 2.0, -wz0)

    for label, loops in (("sixseven", loops_all), ("six", loops_six), ("seven", loops_sev)):
        mesh = scaled(extrude(loops, 0.0, THICKNESS), factor).translate(*offset)
        info = report(label, mesh, os.path.join(OUT_DIR, f"{label}.stl"))
        ok = ok and info["closed"]

    # Stand: the profile is extruded along the part's length, then rolled
    # upright so the slot opens towards the nozzle and needs no support.
    stand_loops = contours(sdf_stand, bounds=(-20.0, -4.0, 20.0, 24.0))
    stand = extrude(stand_loops, 0.0, STAND_LENGTH)
    rolled = Mesh()
    rolled.tris = [tuple((p[2], p[0], p[1]) for p in t) for t in stand.tris]
    rolled = centred_on_bed(rolled)
    info = report("stand", rolled, os.path.join(OUT_DIR, "stand.stl"))
    ok = ok and info["closed"]

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

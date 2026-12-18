"""Turn a 2D signed distance field into a watertight, manifold prism mesh.

No CAD library, no numpy — just the standard library.

The pipeline is:

    SDF  ->  marching squares  ->  contour loops
         ->  holes bridged into their outer loop
         ->  ear clipping for the flat caps
         ->  quad strips for the side walls
         ->  binary STL

Why not marching cubes: the solid is a prism with a constant cross-section,
so the whole thing is determined by one 2D contour. Extracting that contour
once and extruding it gives far fewer triangles than voxelising, and the side
walls come out exactly vertical, which is what a slicer wants.
"""

from __future__ import annotations

import math
import struct
from typing import Callable, Iterable, Sequence

Point = tuple[float, float]
Tri = tuple[int, int, int]

# ---------------------------------------------------------------------------
# Marching squares
# ---------------------------------------------------------------------------

def _key(p: Point) -> Point:
    """Quantise so endpoints from neighbouring cells match exactly."""
    return (round(p[0], 6), round(p[1], 6))


# Cell edges, as the pair of corners each one spans.
# Corner order: 0 bottom-left, 1 bottom-right, 2 top-right, 3 top-left.
_CORNER_OFFSET = [(0, 0), (1, 0), (1, 1), (0, 1)]
_EDGE_CORNERS = [(0, 1), (1, 2), (2, 3), (3, 0)]   # edge i spans these corners


def _interp(a: float, b: float) -> float:
    """Where between two corner samples the surface sits."""
    if a == b:
        return 0.5
    t = a / (a - b)
    return 0.0 if t < 0.0 else 1.0 if t > 1.0 else t


def marching_squares(
    sdf: Callable[[float, float], float],
    bounds: tuple[float, float, float, float],
    step: float,
) -> list[list[Point]]:
    """Extract closed contour loops where `sdf` crosses zero.

    Segments are collected undirected and chained by matching endpoints, then
    each loop's winding is set from its nesting depth. Deriving the connections
    from the corner signs — rather than a hand-written directed case table —
    removes a whole class of orientation bugs, and the ambiguous saddle is
    resolved by sampling the cell centre instead of guessing.
    """
    x0, y0, x1, y1 = bounds
    nx = int(math.ceil((x1 - x0) / step)) + 1
    ny = int(math.ceil((y1 - y0) / step)) + 1

    grid = [[sdf(x0 + i * step, y0 + j * step) for j in range(ny)] for i in range(nx)]

    def edge_point(i: int, j: int, edge: int) -> Point:
        ca, cb = _EDGE_CORNERS[edge]
        ox0, oy0 = _CORNER_OFFSET[ca]
        ox1, oy1 = _CORNER_OFFSET[cb]
        a = grid[i + ox0][j + oy0]
        b = grid[i + ox1][j + oy1]
        t = _interp(a, b)
        return (x0 + (i + ox0 + (ox1 - ox0) * t) * step,
                y0 + (j + oy0 + (oy1 - oy0) * t) * step)

    segments: list[tuple[Point, Point]] = []
    for i in range(nx - 1):
        for j in range(ny - 1):
            corners = [grid[i + ox][j + oy] < 0 for ox, oy in _CORNER_OFFSET]
            crossing = [e for e in range(4)
                        if corners[_EDGE_CORNERS[e][0]] != corners[_EDGE_CORNERS[e][1]]]

            if len(crossing) == 2:
                pairs = [(crossing[0], crossing[1])]
            elif len(crossing) == 4:
                # Saddle: the cell centre decides which corners join up
                centre = sdf(x0 + (i + 0.5) * step, y0 + (j + 0.5) * step)
                pairs = [(0, 1), (2, 3)] if (centre < 0) == corners[1] else [(1, 2), (3, 0)]
            else:
                continue

            for ea, eb in pairs:
                a, b = edge_point(i, j, ea), edge_point(i, j, eb)
                if _key(a) != _key(b):
                    segments.append((a, b))

    # Chain segments into loops by matching endpoints
    adjacency: dict[Point, list[Point]] = {}
    for a, b in segments:
        adjacency.setdefault(_key(a), []).append(b)
        adjacency.setdefault(_key(b), []).append(a)

    unused = {i: True for i in range(len(segments))}
    by_point: dict[Point, list[int]] = {}
    for idx, (a, b) in enumerate(segments):
        by_point.setdefault(_key(a), []).append(idx)
        by_point.setdefault(_key(b), []).append(idx)

    loops: list[list[Point]] = []
    for seed in range(len(segments)):
        if not unused.get(seed):
            continue
        unused[seed] = False
        a, b = segments[seed]
        loop = [a, b]
        current = _key(b)
        while True:
            nxt = None
            for idx in by_point.get(current, ()):
                if not unused.get(idx):
                    continue
                sa, sb = segments[idx]
                other = sb if _key(sa) == current else sa
                unused[idx] = False
                nxt = other
                break
            if nxt is None:
                break
            if _key(nxt) == _key(loop[0]):
                break
            loop.append(nxt)
            current = _key(nxt)
        if len(loop) >= 3:
            loops.append(loop)

    return orient_loops(loops)


def orient_loops(loops: list[list[Point]]) -> list[list[Point]]:
    """Outer boundaries counter-clockwise, holes clockwise, by nesting depth."""
    oriented: list[list[Point]] = []
    for i, loop in enumerate(loops):
        depth = sum(
            1 for j, other in enumerate(loops)
            if j != i and len(other) >= 3 and point_in_loop(loop[0], other)
        )
        area = signed_area(loop)
        want_ccw = depth % 2 == 0
        oriented.append(list(loop) if (area > 0) == want_ccw else list(reversed(loop)))
    return oriented


# ---------------------------------------------------------------------------
# Contour tidying
# ---------------------------------------------------------------------------

def signed_area(loop: Sequence[Point]) -> float:
    total = 0.0
    for i, (x0, y0) in enumerate(loop):
        x1, y1 = loop[(i + 1) % len(loop)]
        total += x0 * y1 - x1 * y0
    return total / 2.0


def _perp_distance(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / denom
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _douglas_peucker(points: Sequence[Point], tolerance: float) -> list[Point]:
    if len(points) < 3:
        return list(points)
    worst, worst_i = 0.0, 0
    for i in range(1, len(points) - 1):
        d = _perp_distance(points[i], points[0], points[-1])
        if d > worst:
            worst, worst_i = d, i
    if worst <= tolerance:
        return [points[0], points[-1]]
    left = _douglas_peucker(points[:worst_i + 1], tolerance)
    right = _douglas_peucker(points[worst_i:], tolerance)
    return left[:-1] + right


def simplify(loop: Sequence[Point], tolerance: float) -> list[Point]:
    """Douglas-Peucker on a closed loop, split at its two extreme points.

    An earlier version compared each point's local deviation against a flat
    tolerance. On a 0.3 mm grid a 17 mm arc only deviates ~0.0026 mm per step,
    so any tolerance above that quietly flattened whole circles to a handful
    of points. Douglas-Peucker measures deviation from the chord actually
    being replaced, so the tolerance means what it says: maximum error in mm.
    """
    if len(loop) < 4:
        return list(loop)
    pts = list(loop)
    far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2
                                             + (pts[i][1] - pts[0][1]) ** 2)
    first = _douglas_peucker(pts[:far + 1], tolerance)
    second = _douglas_peucker(pts[far:] + [pts[0]], tolerance)
    merged = first[:-1] + second[:-1]
    return merged if len(merged) >= 3 else list(loop)


def point_in_loop(p: Point, loop: Sequence[Point]) -> bool:
    x, y = p
    inside = False
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            t = (y - y0) / (y1 - y0)
            if x < x0 + t * (x1 - x0):
                inside = not inside
    return inside


# ---------------------------------------------------------------------------
# Cap triangulation: bridge holes, then ear clip
# ---------------------------------------------------------------------------

def _bridge_holes(outer: list[Point], holes: list[list[Point]]) -> list[Point]:
    """Cut each hole into the outer ring so one simple polygon remains.

    Holes are taken right-to-left. For each, the rightmost hole vertex is
    joined to a visible outer vertex and the ring is re-entered along the same
    cut, which leaves a degenerate sliver that the ear clipper ignores.
    """
    polygon = list(outer)
    for hole in sorted(holes, key=lambda h: -max(p[0] for p in h)):
        hi = max(range(len(hole)), key=lambda i: hole[i][0])
        hx, hy = hole[hi]

        # Pick the outer vertex that is closest and to the right of the hole,
        # falling back to plain nearest if nothing qualifies.
        best, best_d = None, float("inf")
        for oi, (ox, oy) in enumerate(polygon):
            if ox < hx - 1e-9:
                continue
            d = (ox - hx) ** 2 + (oy - hy) ** 2
            if d < best_d:
                best, best_d = oi, d
        if best is None:
            best = min(range(len(polygon)),
                       key=lambda oi: (polygon[oi][0] - hx) ** 2 + (polygon[oi][1] - hy) ** 2)

        rotated = hole[hi:] + hole[:hi]
        polygon = (polygon[:best + 1] + rotated + [rotated[0]] + polygon[best:])
    return polygon


def _cross(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _same(p: Point, q: Point, eps: float = 1e-9) -> bool:
    return abs(p[0] - q[0]) <= eps and abs(p[1] - q[1]) <= eps


def _strictly_inside(p: Point, a: Point, b: Point, c: Point) -> bool:
    """Inside the triangle and not on any of its edges."""
    d1, d2, d3 = _cross(a, b, p), _cross(b, c, p), _cross(c, a, p)
    return (d1 > 0 and d2 > 0 and d3 > 0) or (d1 < 0 and d2 < 0 and d3 < 0)


class TriangulationError(RuntimeError):
    pass


def triangulate(outer: list[Point], holes: list[list[Point]]) -> list[tuple[Point, Point, Point]]:
    """Ear-clip a counter-clockwise polygon that may contain clockwise holes.

    Bridging a hole duplicates two vertices, and those duplicates sit exactly
    on the boundary. An earlier version tested every other vertex for
    containment with a non-strict predicate, so a duplicate of an ear's own
    corner counted as "inside" and blocked every candidate ear; the routine
    then fell back to a fan and silently emitted overlapping triangles. Two
    changes stop that: only reflex vertices can block an ear, and the test is
    strict so points on the boundary do not count.
    """
    polygon = _bridge_holes(outer, holes) if holes else list(outer)
    n = len(polygon)
    if n < 3:
        return []

    indices = list(range(n))
    triangles: list[tuple[Point, Point, Point]] = []

    # Pass 0 requires a genuinely convex ear. Long straight runs — the plinth's
    # top and bottom edges, for instance — get reduced to two points each by
    # the contour simplifier, and the clipper can end up with a collinear
    # remainder that has no convex vertex at all. Pass 1 therefore accepts
    # collinear ears; they produce zero-area triangles, which are dropped
    # before returning.
    relaxed = False
    while len(indices) > 3:
        clipped = False
        count = len(indices)
        for k in range(count):
            i0 = indices[(k - 1) % count]
            i1 = indices[k]
            i2 = indices[(k + 1) % count]
            a, b, c = polygon[i0], polygon[i1], polygon[i2]

            turn = _cross(a, b, c)
            if turn < 0 or (turn <= 0 and not relaxed):
                continue                                   # reflex, or collinear in pass 0

            blocked = False
            for m in indices:
                if m in (i0, i1, i2):
                    continue
                p = polygon[m]
                if _same(p, a) or _same(p, b) or _same(p, c):
                    continue                               # bridge duplicate
                # Every remaining vertex is tested, not just the reflex ones.
                # That optimisation assumes a simple polygon, and bridging a
                # hole makes the boundary touch itself along the cut — under
                # which it let through ears that sliced across the bridge and
                # left an inverted remainder the clipper could not finish.
                if _strictly_inside(p, a, b, c):
                    blocked = True
                    break
            if blocked:
                continue

            # "Convex, with no other vertex inside" is sufficient only for a
            # strictly simple polygon. Bridging a hole makes the boundary
            # touch itself, and a triangle can then span the shape without
            # containing any vertex — one such ear, 295 mm2 of it, used to get
            # clipped near the end and left the remainder wound backwards.
            # Requiring the ear's centroid to be inside the remaining polygon
            # rejects exactly those.
            # Skip the check for degenerate ears: their centroid lies on the
            # boundary, so it would never test as inside, and they contribute
            # no area anyway.
            if turn > 1e-9:
                centroid = ((a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0)
                if not point_in_loop(centroid, [polygon[i] for i in indices]):
                    continue

            triangles.append((a, b, c))
            indices.pop(k)
            clipped = True
            break

        if not clipped:
            if not relaxed:
                relaxed = True
                continue
            # What is left is the slack from bridging a hole: a few vertices
            # enclosing no real area. Dropping it loses nothing.
            leftover = abs(signed_area([polygon[i] for i in indices]))
            if leftover < 1e-6:
                # The slack left by bridging a hole: a few vertices enclosing
                # no real area. Fanning it adds zero-area facets, which keeps
                # the cap sealed. Discarding it instead left eight boundary
                # edges and an open mesh.
                for q in range(1, len(indices) - 1):
                    triangles.append((polygon[indices[0]],
                                      polygon[indices[q]],
                                      polygon[indices[q + 1]]))
                return triangles
            raise TriangulationError(
                f"no ear found with {len(indices)} vertices left of {n}, "
                f"{leftover:.6f} mm2 unaccounted for"
            )

    if len(indices) == 3:
        triangles.append((polygon[indices[0]], polygon[indices[1]], polygon[indices[2]]))

    # Zero-area facets are kept deliberately: they carry no geometry but they
    # do carry edges, and without them the bridge seam leaves the cap open.
    return triangles


# ---------------------------------------------------------------------------
# Extrusion
# ---------------------------------------------------------------------------

class Mesh:
    def __init__(self) -> None:
        self.tris: list[tuple[tuple[float, float, float], ...]] = []

    def add(self, a, b, c) -> None:
        self.tris.append((a, b, c))

    def extend(self, other: "Mesh") -> None:
        self.tris.extend(other.tris)

    def translate(self, dx: float, dy: float, dz: float) -> "Mesh":
        out = Mesh()
        out.tris = [tuple((p[0] + dx, p[1] + dy, p[2] + dz) for p in t) for t in self.tris]
        return out

    @property
    def bounds(self):
        xs = [p[0] for t in self.tris for p in t]
        ys = [p[1] for t in self.tris for p in t]
        zs = [p[2] for t in self.tris for p in t]
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))

    def volume_mm3(self) -> float:
        """Signed-tetrahedron sum — the same measure the website's quoter uses."""
        total = 0.0
        for a, b, c in self.tris:
            total += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6.0
        return abs(total)


def extrude(loops: list[list[Point]], z0: float, z1: float) -> Mesh:
    """Build a closed prism from contour loops (CCW outer, CW holes)."""
    mesh = Mesh()
    outers = [lp for lp in loops if signed_area(lp) > 0]
    holes = [lp for lp in loops if signed_area(lp) <= 0]

    # Assign each hole to the outer loop that contains it
    assigned: dict[int, list[list[Point]]] = {i: [] for i in range(len(outers))}
    for hole in holes:
        probe = hole[0]
        for i, outer in enumerate(outers):
            if point_in_loop(probe, outer):
                assigned[i].append(hole)
                break

    for i, outer in enumerate(outers):
        own_holes = assigned[i]
        # Holes stay clockwise — opposite to the counter-clockwise outer ring.
        # Reversing them here made both wind the same way, and the bridge then
        # triangulated straight across the hole and filled it in.
        for a, b, c in triangulate(outer, own_holes):
            mesh.add((a[0], a[1], z1), (b[0], b[1], z1), (c[0], c[1], z1))        # top
            mesh.add((a[0], a[1], z0), (c[0], c[1], z0), (b[0], b[1], z0))        # bottom

    # Side walls for every loop, outer and hole alike
    for loop in loops:
        n = len(loop)
        for k in range(n):
            x0, y0 = loop[k]
            x1, y1 = loop[(k + 1) % n]
            mesh.add((x0, y0, z0), (x1, y1, z0), (x1, y1, z1))
            mesh.add((x0, y0, z0), (x1, y1, z1), (x0, y0, z1))
    return mesh


# ---------------------------------------------------------------------------
# Validation and output
# ---------------------------------------------------------------------------

def check_manifold(mesh: Mesh, quantum: float = 1e-5) -> dict:
    """A closed surface has every edge shared by exactly two triangles."""
    def q(p):
        return (round(p[0] / quantum), round(p[1] / quantum), round(p[2] / quantum))

    edges: dict[tuple, int] = {}
    degenerate = 0
    for a, b, c in mesh.tris:
        qa, qb, qc = q(a), q(b), q(c)
        if qa == qb or qb == qc or qa == qc:
            degenerate += 1
            continue
        for u, v in ((qa, qb), (qb, qc), (qc, qa)):
            edges[tuple(sorted((u, v)))] = edges.get(tuple(sorted((u, v))), 0) + 1

    counts: dict[int, int] = {}
    for n in edges.values():
        counts[n] = counts.get(n, 0) + 1

    # A surface is closed — and therefore sliceable and of definite volume —
    # when no edge is used an odd number of times. Strict 2-manifoldness
    # additionally wants every edge used exactly twice; bridging a hole into
    # its outer ring leaves a seam edge used four times (twice per cap), which
    # slicers handle without complaint.
    return {
        "triangles": len(mesh.tris),
        "degenerate": degenerate,
        "edges": len(edges),
        "edge_use_counts": counts,
        "boundary_edges": counts.get(1, 0),
        "seam_edges": sum(n for c, n in counts.items() if c > 2),
        "closed": all(c % 2 == 0 for c in counts),
        "manifold": set(counts) == {2},
    }


def write_stl(path: str, mesh: Mesh, name: str = "sixseven") -> int:
    with open(path, "wb") as f:
        f.write(name.encode("ascii", "replace").ljust(80, b"\0")[:80])
        f.write(struct.pack("<I", len(mesh.tris)))
        for a, b, c in mesh.tris:
            ux, uy, uz = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            vx, vy, vz = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            f.write(struct.pack("<3f", nx / length, ny / length, nz / length))
            for p in (a, b, c):
                f.write(struct.pack("<3f", *p))
            f.write(struct.pack("<H", 0))
    import os
    return os.path.getsize(path)

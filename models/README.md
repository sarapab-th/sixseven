# 67 — printable models

Two different models, both 12 mm thick so either fits the same stand.

**`mark.stl` is the real logo** — the isometric interlocking mark, traced from
the artwork. This is almost certainly the one you want.

```bash
python3 scripts/logo3d/build_mark.py   # the logo mark
python3 scripts/logo3d/build.py        # plain 6 and 7 letterforms
```

| File | Size (mm) | Volume | What it is |
| --- | --- | --- | --- |
| **`mark.stl`** | **100 × 89 × 12** | **60.6 cm³** | **The logo mark, traced from the artwork** |
| `sixseven.stl` | 100 × 91 × 12 | 53.4 cm³ | Plain 6+7 letterforms, one piece |
| `six.stl` | 50 × 91 × 12 | 30.1 cm³ | Just the 6, for two-colour |
| `seven.stl` | 51 × 87 × 12 | 23.2 cm³ | Just the 7, for two-colour |
| `stand.stl` | 104 × 26 × 18 | 35.7 cm³ | Slotted base, fits either model |

The letterform set is kept because it has a clean two-colour split; the traced
mark is a single solid, since the artwork's cyan and magenta blend into each
other rather than meeting on a line.

`preview-*.png` are flat-shaded renders — front, isometric and edge-on.

All five meshes are **strictly 2-manifold**: every edge is shared by exactly two
triangles, so there are no holes for a slicer to guess at.

The mark's thinnest feature is **1.6 mm** — four extrusion widths at a 0.4 mm
nozzle, so nothing is too fine to fill. Its bottom edge is not flat (the mark
is a cube standing on a corner), so it rests on four small contact points
about 36 mm apart; the stand's slot is what actually holds it upright.

---

## Printing it

**Orientation: exactly as exported.** The monogram lies face-up on the bed with
its 12 mm depth in Z. Every wall is vertical and every overhang is zero, so it
needs **no supports and no brim** — the footprint is large and flat.

A nice side effect: the side walls are the one surface a printer renders as
stacked layer lines, which is exactly the ribbed texture the logo already draws
on its strokes. The print reproduces that detail for free, and a 0.2 mm layer
height shows it off best.

### Settings for the K2

| | |
| --- | --- |
| Layer height | 0.2 mm (0.16 mm if you want the curves crisper) |
| Walls | 3 |
| Top / bottom layers | 5 |
| Infill | 15 % gyroid |
| Supports | none |
| Nozzle | 0.4 mm |

The model is 100 mm wide, so it sits comfortably inside the K2's bed with room
to print the stand alongside it.

**Filament:** 53.4 cm³ solid. At PLA's 1.24 g/cm³ — the figure in
[`config/pricing.ts`](../config/pricing.ts) — that is 66 g if it were printed
solid, so expect somewhere in the 25–35 g range at 15 % infill. Let the slicer
give you the real number; do not trust mine.

### Two colours on the CFS

Load `six.stl` and `seven.stl` instead of `sixseven.stl`, assign cyan to the 6
and magenta to the 7, and the brand colours land where they should.

Both are exported in the **same coordinate frame**, so in Orca or Creality
Print: select both, right-click, *Assemble* (or add the second as a part of the
first). Do **not** drop them on the plate separately and nudge them together —
they are already positioned, and moving one breaks the fit.

They meet on a flat face at the centre of the plinth rather than overlapping,
so there is no interpenetration for the slicer to resolve. The two volumes sum
to 53.3 cm³ against the single piece's 53.4, which is the check that the split
is exact.

### The stand

Print it flat as exported; the slot faces up, so again no supports. The slot is
12.45 mm wide against the monogram's 12 mm — 0.45 mm of clearance, which suits
a well-tuned machine. If your first layer squishes wide, or you want a friction
fit rather than a drop-in, change `SLOT_CLEARANCE` in `build.py` and re-run.

---

## Changing it

Everything is in the constants at the top of `build.py`:

| Constant | Effect |
| --- | --- |
| `TARGET_WIDTH` | Overall width. Everything scales in X/Y to match |
| `THICKNESS` | Depth in mm. Not scaled — it means what it says |
| `STROKE` | Half-width of every stroke, so the weight of the letterforms |
| `BAR_*` | The plinth joining the two glyphs |
| `SPLIT_X` | Where the two colours meet |
| `GRID` / `SIMPLIFY` | Mesh resolution and curve tolerance |

Want it as a keyring? Drop `TARGET_WIDTH` to 40 and `THICKNESS` to 4. Want a
wall piece? Push the width to 250 and print it in two halves.

---

## How the mesh is made

There is no CAD library involved — just the standard library.

The glyphs are defined as a signed distance field: the 6 is a ring with a stem
and an angled flag, the 7 is a bar and a diagonal, each built from capsules and
unioned by taking the minimum. Marching squares pulls the zero crossing out as
contour loops, Douglas–Peucker thins them to a 0.015 mm chord tolerance, holes
are bridged into their outer ring, and an ear clipper caps the top and bottom
while quad strips form the walls.

Two details worth knowing if you change the shapes:

- **Strokes must meet cleanly.** The 6's stem runs down the ring's left side
  and stops exactly on the ring's centreline, so the two merge along a shared
  width. An earlier version had it leave the ring at an angle, where its flank
  passed about 0.4 mm from the ring's outer edge — close enough to pinch off a
  sliver and break the contour. If you move a stroke, re-run and check the
  reported mesh is still manifold.
- **The build fails loudly.** If the triangulator cannot find a valid ear it
  raises rather than falling back to something that looks plausible. An early
  version did fall back, and quietly produced a cap of overlapping triangles
  that measured 3218 mm² where the real area was 2033 mm².


---

## Tracing the mark

`build_mark.py` works from `public/brand/mark.png` — the same alpha cutout the
website uses — rather than from redrawn curves, so the printed shape is the
logo rather than an interpretation of it.

The artwork is an illustration, though, and needs cleaning before it can be a
solid: it carries glitch slivers, a soft glow, and ragged edges. Two approaches
failed before the current one:

- **Blurring the alpha** removes the fringe, but it rounds off the isometric
  corners, which are the entire character of the mark. At any radius strong
  enough to clear the glitch, the shape had turned to mush.
- **Douglas–Peucker alone** cannot help, because it is built to preserve
  high-deviation points — which is exactly what a spike is.

What works is **morphological opening**: erode then dilate removes anything
thinner than the structuring element while leaving long straight edges exactly
where they were, and closing afterwards fills the notches that opens up. DP
then straightens the remaining pixel wiggle along the straights.

`OPEN_PX = 4` is not arbitrary. At 5 and above, the opening severs the thin
neck where the 6 meets the 7, and the largest remaining island is only *half
the logo* — which still exports as a perfectly valid manifold STL. The build
now refuses to continue if the piece it keeps is less than 95 % of the
silhouette area, so that failure cannot pass silently again.

Raise `OPEN_PX` and the edges get cleaner but the mark eventually falls apart;
lower it and more of the original fringe survives. The build prints the
thinnest feature it ends up with, before and after cleanup, every run.

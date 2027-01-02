"""BNC breakout box for the NI USB-6003: six panel jacks plus a cradle for the DAQ.

Run from this folder:
    /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd bnc_box.py

Writes shell.stl, base.stl and hole_test.stl (already turned to their print
orientation) and matching .step files next to this script. All sizes in mm.

Parts
    shell      the jack box. Prints with the labelled jack panel on the bed.
    base       plate under the box and the DAQ, with corner posts for the DAQ.
    hole_test  one jack hole and one label, to check the fit before a long print.
"""
import os

import FreeCAD as App  # noqa: F401  (FreeCAD must be imported before Part)
import Mesh
import MeshPart
import Part
from FreeCAD import Vector as V

try:
    OUT = os.path.dirname(os.path.abspath(__file__))
except NameError:
    OUT = os.getcwd()
PREVIEW = os.environ.get("BNC_PREVIEW")  # folder for assembled preview meshes

# ---- jacks: non-isolated bulkhead BNC, 3/8-32 thread with one flat ----------
HOLE_D = 9.9       # round part of the hole (the thread is 9.53)
HOLE_FLAT = 9.0    # flat to the opposite side of the hole (jack: about 8.8)
D_HOLE = True      # False = plain round holes, for jacks without a flat
PITCH = 25.4       # jack spacing along a row
ROW_GAP = 28.0     # input row to output row
MARGIN = 16.0      # jack centre to the outer wall (sides and back)
FRONT_MARGIN = 18.0

# ---- shell ------------------------------------------------------------------
WALL = 2.4
PANEL = 3.0
INNER_H = 28.0     # clear height under the panel
CORNER_R = 4.0
BOSS_R = 3.5
BOSS_INSET = 4.5   # boss centre from the inner wall faces
PILOT_D = 2.6      # M3 screw cuts its own thread
PILOT_DEPTH = 14.0
SLOT_W = 60.0      # wire slot facing the DAQ
SLOT_H = 18.0

# ---- labels -----------------------------------------------------------------
FONT_DIR = "/System/Library/Fonts/Supplemental/"
FONT_FILE = "Arial Bold.ttf"
LABEL_H = 4.5
LABEL_DEPTH = 0.6
LABEL_DROP = 12.0  # label centre below its jack centre

# ---- base and DAQ cradle ----------------------------------------------------
BASE_T = 3.2
DAQ_X = 86.2       # USB-6003 body, along the terminal plugs
DAQ_Y = 75.4       # body, plug side to plug side (without the plugs)
DAQ_H = 23.6
PLUG = 8.9         # how far each terminal plug sticks out
PLUG_LEN = 56.0
FIT = 0.4          # clearance around the DAQ body, per side
GAP = 12.0         # box wall to the analog plug: room for wires and a screwdriver
POST_H = 12.0
LEG_END = 12.0     # post leg along the DAQ's short ends
LEG_PLUG = 6.0     # post leg along the plug sides (kept short to clear the plugs)
TIE_W = 6.5        # cable-tie slot
TIE_T = 2.6
TIE_OFFSET = 18.0  # tie positions either side of the DAQ's middle
SCREW_D = 3.4      # M3 clearance
SINK_D = 6.6       # M3 flat-head countersink

# ---- derived ----------------------------------------------------------------
BOX_X = 3 * PITCH + 2 * MARGIN
BOX_Y = FRONT_MARGIN + ROW_GAP + MARGIN
SHELL_H = PANEL + INNER_H
AI_Y = BOX_Y - MARGIN
AO_Y = FRONT_MARGIN
JACKS = [(f"AI {i}", MARGIN + i * PITCH, AI_Y) for i in range(4)] + [
    (f"AO {i}", BOX_X / 2 + (i - 0.5) * PITCH, AO_Y) for i in range(2)
]
BOSSES = [
    (x, y)
    for x in (WALL + BOSS_INSET, BOX_X - WALL - BOSS_INSET)
    for y in (WALL + BOSS_INSET, BOX_Y - WALL - BOSS_INSET)
]
DAQ_X0 = (BOX_X - DAQ_X) / 2
DAQ_Y0 = BOX_Y + GAP + PLUG
BASE_Y = round(DAQ_Y0 + DAQ_Y + FIT + WALL + 1.0)


def box(x0, y0, z0, x1, y1, z1):
    """A box between two opposite corners, given in any order."""
    lo = V(min(x0, x1), min(y0, y1), min(z0, z1))
    return Part.makeBox(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0), lo)


def rounded_box(x, y, z, r, origin=V(0, 0, 0)):
    """A box with its four upright edges rounded."""
    b = Part.makeBox(x, y, z, origin)
    upright = [
        e for e in b.Edges
        if abs(e.Vertexes[0].X - e.Vertexes[1].X) < 1e-6
        and abs(e.Vertexes[0].Y - e.Vertexes[1].Y) < 1e-6
    ]
    return b.makeFillet(r, upright)


def chamfer_face_at(shape, z, size):
    """Chamfer the outline of the flat face at height z (helps the first layer)."""
    edges = [
        e for e in shape.Edges
        if abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6
    ]
    try:
        return shape.makeChamfer(size, edges)
    except Exception as err:  # keep the square edge rather than fail
        print("chamfer skipped:", err)
        return shape


def jack_hole(x, y, z0, z1):
    """The cut for one jack: a round hole with a flat towards the back."""
    r = HOLE_D / 2
    hole = Part.makeCylinder(r, z1 - z0, V(x, y, z0))
    if D_HOLE:
        hole = hole.common(box(x - r, y - r, z0, x + r, y - r + HOLE_FLAT, z1))
    return hole


def label(text, x, y, z0, z1):
    """Solid letters centred on (x, y), from z0 to z1."""
    faces = []
    for wires in Part.makeWireString(text, FONT_DIR, FONT_FILE, LABEL_H, 0):
        if wires:
            faces.append(Part.makeFace(wires, "Part::FaceMakerBullseye"))
    letters = Part.makeCompound(faces)
    bb = letters.BoundBox
    letters.translate(V(x - (bb.XMin + bb.XMax) / 2, y - (bb.YMin + bb.YMax) / 2, z0))
    return letters.extrude(V(0, 0, z1 - z0))


def make_shell():
    """Jack box, open rim at z = 0 and the jack panel on top."""
    outer = rounded_box(BOX_X, BOX_Y, SHELL_H, CORNER_R)
    outer = chamfer_face_at(outer, SHELL_H, 0.6)
    cavity = rounded_box(
        BOX_X - 2 * WALL, BOX_Y - 2 * WALL, INNER_H, CORNER_R - WALL, V(WALL, WALL, 0)
    )
    shell = outer.cut(cavity)

    # Screw bosses in the corners, tied into both walls.
    for bx, by in BOSSES:
        wall_x = 0.5 if bx < BOX_X / 2 else BOX_X - 0.5
        wall_y = 0.5 if by < BOX_Y / 2 else BOX_Y - 0.5
        boss = Part.makeCylinder(BOSS_R, INNER_H, V(bx, by, 0))
        boss = boss.fuse(box(wall_x, by - BOSS_R, 0, bx, by + BOSS_R, INNER_H))
        boss = boss.fuse(box(bx - BOSS_R, wall_y, 0, bx + BOSS_R, by, INNER_H))
        boss = boss.fuse(box(wall_x, wall_y, 0, bx, by, INNER_H))
        shell = shell.fuse(boss.common(outer))
    for bx, by in BOSSES:
        shell = shell.cut(Part.makeCylinder(PILOT_D / 2, PILOT_DEPTH, V(bx, by, 0)))

    # Wire slot in the wall that faces the DAQ.
    shell = shell.cut(
        box(BOX_X / 2 - SLOT_W / 2, BOX_Y - WALL - 0.5, -1,
            BOX_X / 2 + SLOT_W / 2, BOX_Y + 0.5, SLOT_H)
    )

    for text, x, y in JACKS:
        shell = shell.cut(jack_hole(x, y, INNER_H - 1, SHELL_H + 1))
        shell = shell.cut(
            label(text, x, y - LABEL_DROP, SHELL_H - LABEL_DEPTH, SHELL_H + 0.5)
        )
    return shell.removeSplitter()


def make_base():
    """Plate under the box and the DAQ, underside at z = 0."""
    base = rounded_box(BOX_X, BASE_Y, BASE_T, CORNER_R)
    base = chamfer_face_at(base, 0, 0.6)

    # Corner posts that locate the DAQ body.
    top = BASE_T + POST_H
    out = FIT + WALL
    for cx, dx in ((DAQ_X0, 1), (DAQ_X0 + DAQ_X, -1)):
        for cy, dy in ((DAQ_Y0, 1), (DAQ_Y0 + DAQ_Y, -1)):
            base = base.fuse(box(cx - dx * out, cy - dy * out, BASE_T - 0.5,
                                 cx - dx * FIT, cy + dy * LEG_END, top))
            base = base.fuse(box(cx - dx * out, cy - dy * out, BASE_T - 0.5,
                                 cx + dx * LEG_PLUG, cy - dy * FIT, top))

    # Cable ties over the DAQ: a slot at each end and a channel underneath.
    mid_y = DAQ_Y0 + DAQ_Y / 2
    left = DAQ_X0 - FIT - TIE_T
    right = DAQ_X0 + DAQ_X + FIT + TIE_T
    for ty in (mid_y - TIE_OFFSET, mid_y + TIE_OFFSET):
        base = base.cut(box(left, ty - TIE_W / 2, -1, left + TIE_T, ty + TIE_W / 2, BASE_T + 1))
        base = base.cut(box(right - TIE_T, ty - TIE_W / 2, -1, right, ty + TIE_W / 2, BASE_T + 1))
        base = base.cut(box(left, ty - 4, -1, right, ty + 4, 1.6))

    # Flat-head screws up into the shell's bosses.
    for bx, by in BOSSES:
        base = base.cut(Part.makeCylinder(SCREW_D / 2, BASE_T + 2, V(bx, by, -1)))
        sink = (SINK_D - SCREW_D) / 2
        base = base.cut(Part.makeCone(SINK_D / 2, SCREW_D / 2, sink, V(bx, by, 0)))
    return base.removeSplitter()


def make_hole_test():
    """A small piece of the panel: one jack hole and one label."""
    plate = rounded_box(30, 32, PANEL, 3)
    plate = plate.cut(jack_hole(15, 20, -1, PANEL + 1))
    plate = plate.cut(label("AI 0", 15, 20 - LABEL_DROP, PANEL - LABEL_DEPTH, PANEL + 0.5))
    return plate


def to_bed(shape, flip):
    """Move a part to its print position, turned over if the top goes on the bed."""
    shape = shape.copy()
    if flip:
        shape.rotate(V(0, 0, 0), V(1, 0, 0), 180)
    bb = shape.BoundBox
    shape.translate(V(-bb.XMin, -bb.YMin, -bb.ZMin))
    return shape


def write_stl(shape, path, deflection=0.03):
    mesh = MeshPart.meshFromShape(
        Shape=shape, LinearDeflection=deflection, AngularDeflection=0.2, Relative=False
    )
    mesh.write(path)
    return Mesh.Mesh(path)  # read back, so the checks are on the saved file


def export(shape, name, flip=False):
    part = to_bed(shape, flip)
    mesh = write_stl(part, os.path.join(OUT, name + ".stl"))
    part.exportStep(os.path.join(OUT, name + ".step"))
    bb = part.BoundBox
    print(
        f"{name}: {bb.XLength:.1f} x {bb.YLength:.1f} x {bb.ZLength:.1f} mm, "
        f"{part.Volume / 1000:.1f} cm3, valid={part.isValid()}, "
        f"solids={len(part.Solids)}, watertight={mesh.isSolid()}, "
        f"triangles={mesh.CountFacets}"
    )


shell = make_shell()
base = make_base()
export(shell, "shell", flip=True)
export(base, "base")
export(make_hole_test(), "hole_test", flip=True)

if PREVIEW:
    placed = shell.copy()
    placed.translate(V(0, 0, BASE_T))
    daq = box(DAQ_X0, DAQ_Y0, BASE_T, DAQ_X0 + DAQ_X, DAQ_Y0 + DAQ_Y, BASE_T + DAQ_H)
    px = BOX_X / 2 - PLUG_LEN / 2
    for py in (DAQ_Y0 - PLUG, DAQ_Y0 + DAQ_Y):
        daq = daq.fuse(box(px, py, BASE_T + 7, px + PLUG_LEN, py + PLUG, BASE_T + 18))
    for name, shape in (("shell", placed), ("base", base), ("daq", daq)):
        write_stl(shape, os.path.join(PREVIEW, name + ".stl"), deflection=0.15)
    under = to_bed(shell, flip=True)
    write_stl(under, os.path.join(PREVIEW, "shell_inside.stl"), deflection=0.15)
    print("preview meshes written to", PREVIEW)

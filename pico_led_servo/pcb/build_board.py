#!/usr/bin/env python3
"""Generate led_servo_board.kicad_pcb: Pico + 4 LED current drivers + 1 servo.

Run with KiCad's bundled Python (it provides the pcbnew module):
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 build_board.py

The netlist lives in this file (there is no schematic). Parts are placed on a
1.27 mm grid and routed by a small grid router; check the result with
  kicad-cli pcb drc led_servo_board.kicad_pcb
"""
import heapq
import math
import os
import sys

import pcbnew
from pcbnew import FromMM, ToMM, VECTOR2I

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "led_servo_board.kicad_pcb")
FPDIR = os.environ.get(
    "KICAD_FOOTPRINTS",
    "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints",
)

W, H = 99.06, 91.44        # board size, mm
OX, OY = 101.6, 50.8       # board origin on the KiCad sheet, mm
G = 1.27                   # routing grid, mm
CLR = 0.2                  # copper clearance, mm
VIA_D, VIA_DRILL = 0.8, 0.4
F, B = 0, 1                # router layer indices
LAYER = {F: pcbnew.F_Cu, B: pcbnew.B_Cu}
WIDTHS = {"+5V": (1.0, 0.6, 0.4), "GND": (0.6, 0.4), "VSYS": (0.6, 0.4)}
SIGNAL_WIDTHS = (0.4,)

board = pcbnew.BOARD()
nets = {}


def net(name):
    if name not in nets:
        item = pcbnew.NETINFO_ITEM(board, name)
        board.Add(item)
        nets[name] = item
    return nets[name]


def P(x, y):
    return VECTOR2I(FromMM(x + OX), FromMM(y + OY))


def add(ref, value, lib, name, x, y, rot=0, padnets=None):
    fp = pcbnew.FootprintLoad(os.path.join(FPDIR, lib + ".pretty"), name)
    if fp is None:
        sys.exit("footprint not found: %s:%s" % (lib, name))
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetPosition(P(x, y))
    fp.SetOrientationDegrees(rot)
    board.Add(fp)
    for num, netname in (padnets or {}).items():
        hits = [p for p in fp.Pads() if p.GetNumber() == str(num)]
        if not hits:
            sys.exit("%s has no pad %s" % (ref, num))
        for pad in hits:
            pad.SetNet(net(netname))
    return fp


def pad_xy(fp, num):
    pos = [p for p in fp.Pads() if p.GetNumber() == str(num)][0].GetPosition()
    return ToMM(pos.x) - OX, ToMM(pos.y) - OY


def text(s, x, y, size=1.0, rot=0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(P(x, y))
    t.SetLayer(pcbnew.F_SilkS)
    t.SetTextSize(VECTOR2I(FromMM(size), FromMM(size)))
    t.SetTextThickness(FromMM(0.15))
    if rot:
        t.SetTextAngleDegrees(rot)
    board.Add(t)


# ---- footprints ------------------------------------------------------------
RES = ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal")
CAP = ("Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P5.00mm")
HDR3 = ("Connector_PinHeader_2.54mm", "PinHeader_1x03_P2.54mm_Vertical")
SOCKET = ("Connector_PinSocket_2.54mm", "PinSocket_1x20_P2.54mm_Vertical")
TB2 = ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal")
TB6 = ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-6-5.08_1x06_P5.08mm_Horizontal")


def channel_pair(x0, y0, a, b, uref):
    """Two LED channels sharing one dual op-amp; channel b mirrors a vertically."""
    for n, mirror in ((a, False), (b, True)):
        s = str(n)

        def Y(y):
            return y0 + (38.1 - y if mirror else y)

        add("JP" + s, "PICO/EXT", *HDR3, x0 + 2.54, Y(7.62) if mirror else Y(2.54), 0,
            {1: "PWM" + s, 2: "IN" + s, 3: "EXT" + s})
        add("R%s1" % s, "22k", *RES, x0 + 7.62, Y(5.08), 0, {1: "IN" + s, 2: "DIV" + s})
        add("R%s2" % s, "10k", *RES, x0 + 7.62, Y(10.16), 0, {1: "GND", 2: "DIV" + s})
        add("C%s1" % s, "0.1u", *CAP, x0 + 22.86, min(Y(5.08), Y(10.16)), 270,
            {1: "DIV" + s, 2: "GND"})
        add("R%s3" % s, "100", *RES, x0 + 27.94, Y(5.08), 0, {1: "OUT" + s, 2: "BASE" + s})
        add("Q" + s, "PN2222A", "Package_TO_SOT_THT", "TO-92_Inline_Wide",
            x0 + 33.02, Y(10.16), 0, {1: "SENSE" + s, 2: "BASE" + s, 3: "LEDK" + s})
        add("R%s4" % s, "6.8", *RES, x0 + 27.94, Y(15.24), 0, {1: "GND", 2: "SENSE" + s})
        ty = y0 + (33.02 if mirror else 10.16)
        add("J" + s, "LED" + s, *TB2, x0 + 45.72, ty, 90, {1: "+5V", 2: "LEDK" + s})
        text("LED%s" % s, x0 + 41.5, ty - 2.54, 0.9, 90)
        text("+", W - 1.4, ty, 1.0)
    sa, sb = str(a), str(b)
    add(uref, "MCP6002", "Package_DIP", "DIP-8_W7.62mm", x0 + 12.7, y0 + 15.24, 0,
        {1: "OUT" + sa, 2: "SENSE" + sa, 3: "DIV" + sa, 4: "GND",
         5: "DIV" + sb, 6: "SENSE" + sb, 7: "OUT" + sb, 8: "+5V"})
    add("C" + uref, "0.1u", *CAP, x0 + 7.62, y0 + 15.24, 270, {1: "+5V", 2: "GND"})


# LED channels
channel_pair(45.72, 7.62, 1, 2, "U1")
channel_pair(45.72, 45.72, 3, 4, "U2")

# Raspberry Pi Pico on two 1x20 sockets, USB toward the top edge.
PX, PY = 22.86, 5.08
left = {20: "SERVO_SIG"}
right = {20: "PWM1", 19: "PWM2", 17: "PWM3", 16: "PWM4", 10: "ADC0", 2: "VSYS"}
for pin in (3, 8, 13, 18):
    left[pin] = "GND"
for pin in (18, 13, 8, 3):          # Pico pins 23, 28, 33, 38
    right[pin] = "GND"
add("A1L", "Pico 1-20", *SOCKET, PX, PY, 0, left)
add("A1R", "Pico 40-21", *SOCKET, PX + 17.78, PY, 0, right)
text("USB", PX + 8.89, 2.0, 1.0)

# Pico power from the 5 V rail (optional; the Pico also runs from USB).
add("D1", "1N5817", "Diode_THT", "D_DO-41_SOD81_P10.16mm_Horizontal",
    44.45, 7.62, 270, {1: "VSYS", 2: "+5V"})

# Inputs from the DAQ.
add("J5", "INPUTS", *TB6, 7.62, 15.24, 270,
    {1: "EXT1", 2: "EXT2", 3: "EXT3", 4: "EXT4", 5: "EXT_SERVO", 6: "GND"})
for k, label in enumerate(("IN1", "IN2", "IN3", "IN4", "SRV", "GND")):
    text(label, 16.3, 15.24 + 5.08 * k, 0.9)

# Servo: position input divider, header and bulk capacitor.
add("R51", "22k", *RES, 20.32, 60.96, 0, {1: "EXT_SERVO", 2: "ADC0"})
add("R52", "10k", *RES, 33.02, 60.96, 0, {1: "ADC0", 2: "GND"})
add("J6", "SERVO", *HDR3, 22.86, 71.12, 90, {1: "GND", 2: "+5V", 3: "SERVO_SIG"})
text("SERVO  G + S", 25.4, 74.6, 0.9)
add("C5", "470u", "Capacitor_THT", "CP_Radial_D8.0mm_P3.50mm", 35.56, 71.12, 0,
    {1: "+5V", 2: "GND"})

# 5 V barrel jack on the left edge, opening outward.
jack = add("J7", "5V IN", "Connector_BarrelJack", "BarrelJack_CUI_PJ-102AH_Horizontal",
           12.7, 63.5, 0, {1: "+5V", 2: "GND", 3: "GND"})
for rot in (0, 90, 180, 270):
    jack.SetOrientationDegrees(rot)
    x1, y1 = pad_xy(jack, 1)
    x2, y2 = pad_xy(jack, 2)
    if x2 < x1 - 1:                 # sleeve pad toward the opening
        break
jack.BuildCourtyardCaches()
jbb = jack.GetCourtyard(pcbnew.F_CrtYd).BBox()
shift = -(ToMM(jbb.GetLeft()) - OX)
shift = round(shift / G) * G
jack.SetPosition(P(12.7 + shift, 63.5))
text("5V", 3.0, 55.5, 1.0)

for hx, hy in ((3.81, 3.81), (W - 3.81, 3.81), (3.81, H - 3.81), (W - 3.81, H - 3.81)):
    hole = add("H%d%d" % (hx > 10, hy > 10), "M3", "MountingHole", "MountingHole_3.2mm_M3", hx, hy)
    hole.Reference().SetVisible(False)

edge = pcbnew.PCB_SHAPE(board)
edge.SetShape(pcbnew.SHAPE_T_RECT)
edge.SetStart(P(0, 0))
edge.SetEnd(P(W, H))
edge.SetLayer(pcbnew.Edge_Cuts)
edge.SetWidth(FromMM(0.1))
board.Add(edge)

# ---- router ----------------------------------------------------------------
NX, NY = int(round(W / G)) + 1, int(round(H / G)) + 1
pads = []            # (cx, cy, hx, hy, key)
net_pads = {}        # net name -> list of (i, j)
unnamed = 0
for fp in board.GetFootprints():
    for pad in fp.Pads():
        bb = pad.GetBoundingBox()
        cx = ToMM(bb.GetLeft() + bb.GetWidth() / 2) - OX
        cy = ToMM(bb.GetTop() + bb.GetHeight() / 2) - OY
        name = pad.GetNetname()
        if not name:
            unnamed += 1
            key = "#nc%d" % unnamed
        else:
            key = name
            pos = pad.GetPosition()
            px, py = ToMM(pos.x) - OX, ToMM(pos.y) - OY
            node = (int(round(px / G)), int(round(py / G)))
            net_pads.setdefault(name, []).append((node, (px, py)))
        pads.append((cx, cy, ToMM(bb.GetWidth()) / 2, ToMM(bb.GetHeight()) / 2, key))

_near = {}


def near(x, y):
    """Pads within 2.5 mm of a point, as (key, distance to copper)."""
    k = (int(round(x / (G / 2))), int(round(y / (G / 2))))
    if k not in _near:
        out = []
        for cx, cy, hx, hy, key in pads:
            dx = max(abs(x - cx) - hx, 0.0)
            dy = max(abs(y - cy) - hy, 0.0)
            d = math.hypot(dx, dy)
            if d < 2.5:
                out.append((key, d))
        _near[k] = out
    return _near[k]


def clear(x, y, name, need):
    return all(key == name or d >= need - 1e-6 for key, d in near(x, y))


occ = {}             # (i, j, layer) -> net name
vias = set()         # (i, j)
segments = []        # (net, layer, width, (x1, y1), (x2, y2))
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def search(name, tree, targets, own_nodes, hw):
    need = hw + CLR
    best, prev, heap, n = {}, {}, [], 0
    for (i, j, l) in tree:
        st = (i, j, l, -1)
        best[st] = 0.0
        heap.append((0.0, n, st))
        n += 1
    heapq.heapify(heap)
    while heap:
        c, _, st = heapq.heappop(heap)
        if best.get(st, 1e18) < c:
            continue
        i, j, l, d = st
        if (i, j, l) in targets and st not in [(a, b2, c2, -1) for (a, b2, c2) in tree]:
            path = [st]
            while path[-1] in prev:
                path.append(prev[path[-1]])
            return path[::-1]
        for k, (di, dj) in enumerate(DIRS):
            ni, nj = i + di, j + dj
            if not (1 <= ni < NX - 1 and 1 <= nj < NY - 1):
                continue
            o = occ.get((ni, nj, l))
            if o is not None and o != name:
                continue
            if not clear(ni * G, nj * G, name, need):
                continue
            if not clear((i + ni) * G / 2, (j + nj) * G / 2, name, need):
                continue
            nc = c + 1.0 + (0.3 if l == B else 0.0) + (0.6 if d not in (-1, k) else 0.0)
            ns = (ni, nj, l, k)
            if nc < best.get(ns, 1e18):
                best[ns] = nc
                prev[ns] = st
                n += 1
                heapq.heappush(heap, (nc, n, ns))
        o = occ.get((i, j, 1 - l))
        if o is None or o == name:
            if (i, j) in own_nodes or (i, j) in vias:
                extra = 0.0
            elif clear(i * G, j * G, name, VIA_D / 2 + CLR + 0.05):
                extra = 8.0
            else:
                continue
            ns = (i, j, 1 - l, -1)
            if c + extra < best.get(ns, 1e18):
                best[ns] = c + extra
                prev[ns] = st
                n += 1
                heapq.heappush(heap, (c + extra, n, ns))
    return None


def route_net(name):
    plist = net_pads[name]
    own_nodes = {node for node, _ in plist}
    for node, (px, py) in plist:      # stub from an off-grid pad centre to its node
        nx, ny = node[0] * G, node[1] * G
        if math.hypot(nx - px, ny - py) > 0.01:
            for l in (F, B):
                segments.append((name, l, 0.4, (px, py), (nx, ny)))
        for l in (F, B):
            occ[(node[0], node[1], l)] = name
    tree = {(plist[0][0][0], plist[0][0][1], l) for l in (F, B)}
    remaining = {node for node, _ in plist[1:]} - {plist[0][0]}
    failed = 0
    while remaining:
        targets = {(i, j, l) for (i, j) in remaining for l in (F, B)}
        path = None
        for w in WIDTHS.get(name, SIGNAL_WIDTHS):
            path = search(name, tree, targets, own_nodes, w / 2)
            if path:
                break
        if not path:
            failed = len(remaining)
            break
        run = path[0]                  # start of the current straight run
        for a, b2 in zip(path, path[1:]):
            if a[2] != b2[2]:
                if (a[0], a[1]) not in own_nodes:
                    vias.add((a[0], a[1]))
                run = b2
            elif b2 is path[-1] or path[path.index(b2) + 1][3] != b2[3]:
                segments.append((name, a[2], w, (run[0] * G, run[1] * G), (b2[0] * G, b2[1] * G)))
                run = b2
        for (i, j, l, _) in path:
            occ[(i, j, l)] = name
            tree.add((i, j, l))
            if (i, j) in vias or (i, j) in own_nodes:
                occ[(i, j, 1 - l)] = name
                tree.add((i, j, 1 - l))
        end = (path[-1][0], path[-1][1])
        remaining.discard(end)
        for l in (F, B):
            tree.add((end[0], end[1], l))
    return failed


def span(name):
    xs = [n[0] for n, _ in net_pads[name]]
    ys = [n[1] for n, _ in net_pads[name]]
    return (max(xs) - min(xs)) + (max(ys) - min(ys))


# Reserve every pad's node first so no other net routes through it.
for name, plist in net_pads.items():
    for node, _ in plist:
        for l in (F, B):
            occ[(node[0], node[1], l)] = name

order = [n for n in ("+5V", "VSYS") if n in net_pads]
order += sorted((n for n in net_pads if n not in ("+5V", "VSYS", "GND")), key=span)
order += ["GND"]
via_net = {}
unrouted = {}
for name in order:
    before = set(vias)
    bad = route_net(name)
    for v in vias - before:
        via_net[v] = name
    if bad:
        unrouted[name] = bad

for name, l, w, (x1, y1), (x2, y2) in segments:
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(P(x1, y1))
    t.SetEnd(P(x2, y2))
    t.SetWidth(FromMM(w))
    t.SetLayer(LAYER[l])
    t.SetNet(net(name))
    board.Add(t)
for (i, j), name in via_net.items():
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(P(i * G, j * G))
    v.SetDrill(FromMM(VIA_DRILL))
    try:
        v.SetWidth(FromMM(VIA_D))
    except TypeError:
        v.SetWidth(pcbnew.F_Cu, FromMM(VIA_D))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetNet(net(name))
    board.Add(v)

# ---- ground pour on the bottom layer ---------------------------------------
for layer in (pcbnew.B_Cu,):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net("GND"))
    outline = z.Outline()
    outline.NewOutline()
    for x, y in ((0.5, 0.5), (W - 0.5, 0.5), (W - 0.5, H - 0.5), (0.5, H - 0.5)):
        outline.Append(FromMM(x + OX), FromMM(y + OY))
    z.SetMinThickness(FromMM(0.25))
    board.Add(z)
board.BuildConnectivity()
pcbnew.ZONE_FILLER(board).Fill(board.Zones())

pcbnew.SaveBoard(OUT, board)
print("saved", OUT)
print("footprints %d, nets %d, segments %d, vias %d"
      % (len(board.GetFootprints()), len(net_pads), len(segments), len(via_net)))
print("unrouted by tracks:", unrouted or "none")
print("jack pads", pad_xy(jack, 1), pad_xy(jack, 2), "courtyard left edge at x = %.2f"
      % (ToMM(jack.GetCourtyard(pcbnew.F_CrtYd).BBox().GetLeft()) - OX))

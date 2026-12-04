#!/usr/bin/env python3
"""Stitch the F.Cu and B.Cu GND pours of a routed silakka54-choc board.

Two ground pours joined by a single via are one big loop antenna off the one
trace that crosses it.  This drops GND vias into the open copper both pours
already own, so the two grounds are tied in tens of places instead of one.

Candidates are tested against the *filled* copper of both layers: a point
inside both fills, shrunk by the via radius plus a margin, is already clear of
every other net's copper (the fill honours the netclass clearance) and of the
board edge (the fill honours min_copper_edge_clearance).  Holes are excluded
separately because a drill hole goes through both layers.

The fills are read as stored in the file, so refill and save first: vias placed
against stale or missing fills land where the pour is not, and KiCad then reports
them as dangling.

Run after choc_pour.py, then refill and check headlessly:

    python3 choc_stitch.py --board silakka54-choc.kicad_pcb
    kicad-cli pcb drc --refill-zones --save-board --severity-all \\
        --format json -o /tmp/stitch-drc.json silakka54-choc.kicad_pcb
"""
import argparse
import math
import sys
from pathlib import Path

import pcbnew

HERE = Path(__file__).resolve().parent

VIA_SIZE = 600000          # 0.6 mm copper, 0.3 mm drill: the board netclass via
VIA_DRILL = 300000
MARGIN = 200000            # keep this much open copper around the new via
HOLE_CLEARANCE = 250000    # board rule min_hole_clearance
PITCH = 5000000            # candidate grid, mm * 1e6; finer than MIN_SPACING is wasted work
MIN_SPACING = 10000000     # 10 mm: minimum distance between new vias


def disc(x: int, y: int, r: int) -> "pcbnew.SHAPE_POLY_SET":
    """Regular 32-gon standing in for a circle."""
    chain = pcbnew.SHAPE_LINE_CHAIN()
    for i in range(32):
        a = 2 * math.pi * i / 32
        chain.Append(int(x + r * math.cos(a)), int(y + r * math.sin(a)))
    chain.SetClosed(True)
    poly = pcbnew.SHAPE_POLY_SET()
    poly.AddOutline(chain)
    return poly


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    ap.add_argument("--net", default="GND")
    args = ap.parse_args()
    board = pcbnew.LoadBoard(str(args.board))

    fills = {}
    for zone in board.Zones():
        if zone.GetNetname() == args.net:
            fills[board.GetLayerName(zone.GetLayer())] = zone.GetFilledPolysList(zone.GetLayer())
    if "F.Cu" not in fills or "B.Cu" not in fills:
        sys.exit("net %s needs a GND pour on F.Cu and B.Cu first (choc_pour.py)" % args.net)
    empty = [layer for layer in ("F.Cu", "B.Cu") if fills[layer].Area() <= 0]
    if empty:
        sys.exit("%s pour carries no stored fill: refill and save first "
                 "(kicad-cli pcb drc --refill-zones --save-board %s)" % ("/".join(empty), args.board))

    net = board.FindNet(args.net)
    if net is None:
        sys.exit("net %s not on the board" % args.net)

    # Open copper on both layers, then only spots a whole via annulus fits in.
    allowed = pcbnew.SHAPE_POLY_SET(fills["F.Cu"])
    allowed.BooleanIntersection(pcbnew.SHAPE_POLY_SET(fills["B.Cu"]))
    allowed.Inflate(-(VIA_SIZE // 2 + MARGIN), 0, 2500)
    if allowed.Area() <= 0:
        sys.exit("no open copper left after shrinking the pour overlap")

    # Drill holes span both layers, so they are not covered by either fill.
    holes = pcbnew.SHAPE_POLY_SET()
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if not pad.HasDrilledHole():
                continue
            r = max(pad.GetPrimaryDrillSizeX(), pad.GetPrimaryDrillSizeY()) // 2
            keepout = disc(pad.GetX(), pad.GetY(), r + HOLE_CLEARANCE + VIA_SIZE // 2)
            holes.AddOutline(pcbnew.SHAPE_LINE_CHAIN(keepout.Outline(0)))
    allowed.BooleanSubtract(holes)
    if allowed.Area() <= 0:
        sys.exit("no open copper left after shrinking the pour overlap and clearing holes")

    taken = [t.GetPosition() for t in board.GetTracks()
             if t.GetClass() == "PCB_VIA" and t.GetNetname() == args.net]

    box = allowed.BBox()
    accepted = []
    gx = box.GetX() + PITCH // 2
    while gx < box.GetRight():
        gy = box.GetY() + PITCH // 2
        while gy < box.GetBottom():
            probe = disc(gx, gy, 1000)
            if allowed.Collide(probe):
                for other in taken + accepted:
                    if math.hypot(gx - other.x, gy - other.y) < MIN_SPACING:
                        break
                else:
                    accepted.append(pcbnew.VECTOR2I(gx, gy))
            gy += PITCH
        gx += PITCH

    if not accepted:
        sys.exit("no legal spot for a stitching via")

    for pos in accepted:
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pos)
        via.SetWidth(VIA_SIZE)
        via.SetDrill(VIA_DRILL)
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetNet(net)
        via.SetNetCode(net.GetNetCode())
        board.Add(via)

    board.Save(str(args.board))
    print("GND stitching vias added: %d (was %d), %.0f mm minimum spacing, %d mm2 of open copper"
          % (len(accepted), len(taken), MIN_SPACING / 1e6, allowed.Area() // 10**12))


if __name__ == "__main__":
    main()

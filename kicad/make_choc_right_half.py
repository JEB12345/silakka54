#!/usr/bin/env python3
"""Mirror the silakka54-choc left-half PCB into the right half.

The board's own silkscreen states the right half is built by flipping this PCB
(B.SilkS: "Flip the controller!  RIGHT SIDE"), so the right half is the x mirror
of the layout with every footprint on the opposite copper side - KiCad's flip
semantics (FOOTPRINT::Flip about a vertical axis).

Mirror axis: x = 97.63125 mm, the centre of the board outline, so the mirrored
board keeps the same board coordinates as the left one.

Footprints, tracks, vias, drawings and text go through the pcbnew API (it knows
how a flipped footprint is stored).  Zone outlines and their filled contours are
mirrored in the saved s-expression: ZONE::SetOutline leaves stale fills and
crashes the writer.  A mirrored layout has exactly the mirrored fill contours,
so mirroring the stored points is exact.

Run from the kicad/ directory:  python3 make_choc_right_half.py
Run it after populate_3d_models.py: the flip carries the 3D model entries over,
so the right half comes out populated too.
"""
import re
import sys

import pcbnew

SRC_PCB = "silakka54-choc.kicad_pcb"
OUT_PCB = "silakka54-choc-right.kicad_pcb"
CX = 97631250  # 97.63125 mm in nanometres


def mx(x):
    return 2 * CX - x


src_pcb = sys.argv[1] if len(sys.argv) > 1 else SRC_PCB
out_pcb = sys.argv[2] if len(sys.argv) > 2 else OUT_PCB

board = pcbnew.LoadBoard(src_pcb)

for fp in board.GetFootprints():
    fp.Flip(pcbnew.VECTOR2I(CX, fp.GetPosition().y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)

SWAP = {pcbnew.F_Cu: pcbnew.B_Cu, pcbnew.B_Cu: pcbnew.F_Cu}

for t in board.GetTracks():
    s, e = t.GetStart(), t.GetEnd()
    t.SetStart(pcbnew.VECTOR2I(mx(s.x), s.y))
    t.SetEnd(pcbnew.VECTOR2I(mx(e.x), e.y))
    if type(t).__name__ == "PCB_TRACK" and t.GetLayer() in SWAP:
        t.SetLayer(SWAP[t.GetLayer()])

SWAP.update({pcbnew.F_SilkS: pcbnew.B_SilkS, pcbnew.B_SilkS: pcbnew.F_SilkS,
             pcbnew.F_Mask: pcbnew.B_Mask, pcbnew.B_Mask: pcbnew.F_Mask,
             pcbnew.F_Paste: pcbnew.B_Paste, pcbnew.B_Paste: pcbnew.F_Paste,
             pcbnew.F_CrtYd: pcbnew.B_CrtYd, pcbnew.B_CrtYd: pcbnew.F_CrtYd,
             pcbnew.F_Fab: pcbnew.B_Fab, pcbnew.B_Fab: pcbnew.F_Fab})

for d in board.GetDrawings():
    V = pcbnew.VECTOR2I
    m = lambda p: V(mx(p.x), p.y)
    if d.GetLayer() in SWAP:
        d.SetLayer(SWAP[d.GetLayer()])
    if type(d).__name__ == "PCB_TEXT":
        d.SetMirrored(d.GetLayer() in (pcbnew.B_SilkS, pcbnew.B_Fab, pcbnew.B_CrtYd))
        d.SetTextX(mx(d.GetTextPos().x))
        d.SetTextAngleDegrees(-d.GetTextAngleDegrees())
        continue
    kind = d.GetShape()
    if kind == pcbnew.SHAPE_T_ARC:
        d.SetArcGeometry(m(d.GetStart()), m(d.GetArcMid()), m(d.GetEnd()))
    elif kind == pcbnew.SHAPE_T_CIRCLE:
        d.SetCenter(m(d.GetCenter()))
    elif kind in (pcbnew.SHAPE_T_POLY, pcbnew.SHAPE_T_RECT) and len(d.GetPolyPoints()) > 1:
        d.SetPolyPoints([m(p) for p in d.GetPolyPoints()])
    else:
        d.SetStart(m(d.GetStart()))
        d.SetEnd(m(d.GetEnd()))

board.Save(out_pcb)

src = open(out_pcb).read()


def mirror_xy(match):
    nums = match.group(0).split()
    x = 2 * CX - round(float(nums[1]) * 1e6)
    return "(xy %.6f %s" % (x / 1e6, nums[2])


def mirror_zone(zone):
    zone = re.sub(r"\(xy -?[\d.]+ -?[\d.]+", mirror_xy, zone)
    flip = {"F": "B", "B": "F"}
    return re.sub(r'\(layer "([FB])\.', lambda m: '(layer "%s.' % flip[m.group(1)], zone)


parts = re.split(r"(\n\t\(zone.*?\n\t\))", src, flags=re.S)
src = "".join(mirror_zone(p) if p.startswith("\n\t(zone") else p for p in parts)

open(out_pcb, "w").write(src)
print("wrote", out_pcb)

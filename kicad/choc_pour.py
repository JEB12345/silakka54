#!/usr/bin/env python3
"""Add a GND pour to the routed silakka54-choc board.

The pour outline is the board outline: KiCad's fill already honours
min_copper_edge_clearance and the netclass clearance, so no manual inset.
Run after choc_autoroute.py, once per layer, then choc_stitch.py to join the two
pours, then refill and check headlessly:

    python3 choc_pour.py --layer B.Cu
    python3 choc_pour.py --layer F.Cu
    kicad-cli pcb drc --refill-zones --save-board --severity-all \\
        --format json -o /tmp/pour-drc.json silakka54-choc.kicad_pcb
"""
import argparse
import sys
from pathlib import Path

import pcbnew

HERE = Path(__file__).resolve().parent

MIN_THICKNESS = 250000        # 0.25 mm
CLEARANCE = 200000            # 0.2 mm, same as the board netclass
THERMAL_GAP = 254000
THERMAL_SPOKE = 300000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    ap.add_argument("--net", default="GND")
    ap.add_argument("--layer", default="B.Cu", choices=("F.Cu", "B.Cu"))
    args = ap.parse_args()
    board = pcbnew.LoadBoard(str(args.board))

    layer_id = getattr(pcbnew, "F_Cu" if args.layer == "F.Cu" else "B_Cu")
    for z in board.Zones():
        if z.GetLayer() == layer_id:
            sys.exit("board already has a %s zone (%s); refusing to add another"
                     % (args.layer, z.GetNetname() or "unnamed"))

    edge = [it for it in board.GetDrawings()
            if it.GetClass() == "PCB_SHAPE" and it.GetLayer() == pcbnew.Edge_Cuts]
    if not edge:
        sys.exit("no Edge.Cuts outline found")
    pts = edge[0].GetPolyPoints()
    if len(pts) < 3:
        sys.exit("Edge.Cuts outline has %d points" % len(pts))

    net = board.FindNet(args.net)
    if net is None:
        sys.exit("net %s not on the board" % args.net)

    zone = pcbnew.ZONE(board)
    zone.SetLayer(layer_id)
    zone.SetZoneName(args.net)
    zone.SetMinThickness(MIN_THICKNESS)
    zone.SetLocalClearance(CLEARANCE)
    zone.SetThermalReliefGap(THERMAL_GAP)
    zone.SetThermalReliefSpokeWidth(THERMAL_SPOKE)
    zone.SetIslandRemovalMode(0)      # 0 = drop fill islands
    zone.SetFillMode(0)               # 0 = solid fill

    chain = pcbnew.SHAPE_LINE_CHAIN()
    for p in pts:
        chain.Append(int(p.x), int(p.y))
    chain.SetClosed(True)
    outline = pcbnew.SHAPE_POLY_SET()
    outline.AddOutline(chain)
    zone.SetOutline(outline)

    board.Add(zone)
    # Net and pad connection only stick once the zone belongs to the board.
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    zone.SetNet(net)
    zone.SetNetCode(net.GetNetCode())

    board.Save(str(args.board))
    print("%s pour added on %s: outline %d points, netcode %d, %s"
          % (args.net, args.layer, chain.PointCount(), zone.GetNetCode(), zone.GetPadConnection()))


if __name__ == "__main__":
    main()

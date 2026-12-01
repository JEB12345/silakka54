#!/usr/bin/env python3
"""Draw a cross on Dwgs.User at every switch centre of the choc board.

KiCad's DXF export only writes board items, so the key centres have to be on the
board for the outline-plus-key-centres drawing to hold them:

    python3 choc_keycentres.py
    kicad-cli pcb export dxf --mode-single -l Edge.Cuts,Dwgs.User \
        --output-units mm -o ../gerber/silakka54-choc/silakka54-choc-outline.dxf \
        silakka54-choc.kicad_pcb

The board is edited as s-expressions rather than through pcbnew: BOARD.Add() of a
pcbnew.PCB_SHAPE built in Python mostly disappears at save time (the wrapper is
collected before the board owns it), which is not a failure mode worth trusting a
deliverable to.  It reuses the parser and writer from make_choc_variant.py.

Idempotent: it refuses to run again rather than stacking duplicate crosses.
"""
import argparse
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import dump, kid, kids, num, parse, prop  # noqa: E402

MARK_HALF = 1.0        # each cross arm reaches 1 mm past the switch centre
MARK_WIDTH = 0.12      # same stroke as the footprint outlines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    args = ap.parse_args()

    board = parse(args.board.read_text(encoding="utf-8"))[0]
    already = [n for n in board if isinstance(n, list) and n and n[0].startswith("gr_")
               and kid(n, "layer") and kid(n, "layer")[1].strip('"') == "Dwgs.User"]
    if already:
        sys.exit("board already has %d Dwgs.User drawing(s); refusing to add more"
                 % len(already))

    marks = []
    for fp in kids(board, "footprint"):
        ref = prop(fp, "Reference").strip('"')
        if not (ref.startswith("S") and ref[1:].isdigit()):
            continue
        at = kid(fp, "at")
        x, y = float(at[1]), float(at[2])
        for dx, dy in ((MARK_HALF, 0.0), (0.0, MARK_HALF)):
            marks.append(["gr_line",
                          ["start", num(x - dx), num(y - dy)],
                          ["end", num(x + dx), num(y + dy)],
                          ["stroke", ["width", num(MARK_WIDTH)], ["type", "solid"]],
                          ["layer", '"Dwgs.User"'],
                          ["uuid", '"%s"' % uuid.uuid4()]])
    if not marks:
        sys.exit("no S<digits> switch footprints found in %s" % args.board)

    board.extend(marks)
    args.board.write_text(dump(board) + "\n", encoding="utf-8")
    print("key-centre crosses: %d arms (%d switches) on Dwgs.User"
          % (len(marks), len(marks) // 2))


if __name__ == "__main__":
    main()

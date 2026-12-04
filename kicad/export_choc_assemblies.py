#!/usr/bin/env python3
"""Export the populated 3D assembly STEP for both builds of the flip-build Choc board.

One PCB design, two ways to build it, so two assembly STEP files:

  step/pcb_choc_left.step   the board as designed: sockets, diodes and controller on the face the
                            silkscreen calls LEFT SIDE
  step/pcb_choc_right.step  the same board seen from the other side, parts mounted on the face the
                            silkscreen calls RIGHT SIDE (silkscreen: "Flip the controller!")

The right-hand file is exported from a mirrored copy of the board: every position is reflected
about the board's vertical centre line and every side-specific layer is swapped, so each footprint
lands on the opposite face and kicad-cli mirrors its 3D model for the bottom-side placement.  That
is KiCad's own mirror semantics, the same route the old silakka54-choc-right.kicad_pcb took, and it
keeps the handed models (the Choc socket, the PJ-320D jack) in the hands of the library author
rather than in a hand-edited STEP file.

What was checked.  Composing the assembly tree of each STEP file (168 placed products): the board
slab sits at z 0..1.51 in both, 161 products sit above it in the left-hand file and 161 sit below it
in the right-hand one, each mirrored through the slab mid-plane z 0.755 with its position reflected
about x 97.63125.  Comparing the mirrored board with the original: all 421 pads, 749 tracks and 124
vias land on the exact x-mirror of their originals, with sizes, drills and pad rotations mirrored.

The mirrored board is scratch, not a manufacturable board: footprint silkscreen and courtyard
artwork stay unmirrored, and KiCad re-derives pad layers once a footprint moves to the other side,
so its DRC report is not comparable to the shipped board's.  Only the 3D placement matters here, and
kicad-cli takes that from the footprint's copper side.  It is written beside the original because
its footprints reference ${KIPRJMOD}/3dmodels/... and KiCad resolves that from the board file's own
directory, then deleted; only the STEP files stay in the repository.

    python3 export_choc_assemblies.py
    python3 export_choc_assemblies.py --keep-mirrored    # leave the scratch board behind
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import dump, kid, kids, num, parse  # noqa: E402

STEP_DIR = HERE.parent / "step"

SIDE_LAYERS = {
    "F.Cu": "B.Cu", "B.Cu": "F.Cu",
    "F.Mask": "B.Mask", "B.Mask": "F.Mask",
    "F.Paste": "B.Paste", "B.Paste": "F.Paste",
    "F.SilkS": "B.SilkS", "B.SilkS": "F.SilkS",
    "F.Fab": "B.Fab", "B.Fab": "F.Fab",
    "F.CrtYd": "B.CrtYd", "B.CrtYd": "F.CrtYd",
}


def swap_layer(node):
    """(layer "F.Cu") -> (layer "B.Cu"); a pad's (layers ...) is swapped token by token."""
    if node is None:
        return
    for i in range(1, len(node)):
        name = node[i].strip('"')
        if name in SIDE_LAYERS:
            node[i] = '"%s"' % SIDE_LAYERS[name]


def flip_at(node, cx):
    """(at x y rot) -> reflected in x, rotation negated.  Also (at dx dy) in a pad's local frame."""
    if node is None:
        return
    node[1] = num(2 * cx - float(node[1]))
    if len(node) > 3:
        node[3] = num(-float(node[3]))


def flip_point(node, cx):
    """(start x y) / (end x y) / (center x y)."""
    if node is None:
        return
    node[1] = num(2 * cx - float(node[1]))


def flip_pts(node, cx):
    """(pts (xy x y) ...) -> reflected, point order reversed so the winding stays the same."""
    if node is None:
        return
    idx = [i for i, c in enumerate(node) if isinstance(c, list) and c[0] == "xy"]
    for i in idx:
        node[i][1] = num(2 * cx - float(node[i][1]))
    for k in range(len(idx) // 2):
        i, j = idx[k], idx[len(idx) - 1 - k]
        node[i], node[j] = node[j], node[i]


def board_centre(tree) -> float:
    """x of the board's vertical centre line, from the Edge.Cuts outline."""
    xs = []
    for g in kids(tree, "gr_poly") + kids(tree, "gr_line"):
        layer = kid(g, "layer")
        if not layer or "Edge.Cuts" not in layer[1]:
            continue
        pts = kid(g, "pts")
        if pts:
            xs += [float(xy[1]) for xy in kids(pts, "xy")]
        for tag in ("start", "end"):
            node = kid(g, tag)
            if node:
                xs.append(float(node[1]))
    if not xs:
        raise SystemExit("no Edge.Cuts geometry to mirror about")
    return (min(xs) + max(xs)) / 2.0


def mirror_board(tree, cx) -> dict:
    """Reflect the whole board about x = cx and swap the copper sides."""
    counts = dict.fromkeys(("footprint", "pad", "track", "via", "zone", "graphic"), 0)
    for node in tree:
        if not (isinstance(node, list) and node and isinstance(node[0], str)):
            continue
        kind = node[0]
        if kind == "footprint":
            swap_layer(kid(node, "layer"))
            flip_at(kid(node, "at"), cx)
            for pad in kids(node, "pad"):
                flip_at(kid(pad, "at"), 0.0)   # pad offsets are footprint-local
                for layers in [c for c in pad if isinstance(c, list) and c[0] == "layers"]:
                    swap_layer(layers)
                counts["pad"] += 1
            counts["footprint"] += 1
        elif kind == "segment":
            flip_point(kid(node, "start"), cx)
            flip_point(kid(node, "end"), cx)
            swap_layer(kid(node, "layer"))
            counts["track"] += 1
        elif kind == "via":
            flip_at(kid(node, "at"), cx)
            counts["via"] += 1
        elif kind == "zone":
            swap_layer(kid(node, "layer"))
            for poly in kids(node, "polygon") + kids(node, "filled_polygon"):
                flip_pts(kid(poly, "pts"), cx)
                swap_layer(kid(poly, "layer"))   # a filled_polygon carries its own layer
            counts["zone"] += 1
        elif kind in ("gr_line", "gr_poly", "gr_text", "gr_circle", "gr_rect", "gr_arc"):
            flip_pts(kid(node, "pts"), cx)
            for tag in ("start", "end", "center"):
                flip_point(kid(node, tag), cx)
            flip_at(kid(node, "at"), cx)
            swap_layer(kid(node, "layer"))
            counts["graphic"] += 1
    return counts


def export_step(board_path: Path, step_path: Path) -> None:
    res = subprocess.run(
        ["kicad-cli", "pcb", "export", "step", "--output", str(step_path), "--force", str(board_path)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if not step_path.exists():
        print(res.stdout)
        sys.exit("STEP export failed for %s" % board_path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    ap.add_argument("--out-dir", type=Path, default=STEP_DIR)
    ap.add_argument("--left", default="pcb_choc_left.step")
    ap.add_argument("--right", default="pcb_choc_right.step")
    ap.add_argument("--keep-mirrored", action="store_true", help="leave the scratch board behind")
    args = ap.parse_args()

    board = args.board.resolve()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)

    export_step(board, out / args.left)
    print("wrote %s (the board as designed)" % (out / args.left))

    tree = parse(board.read_text())[0]
    cx = board_centre(tree)
    counts = mirror_board(tree, cx)
    mirrored = board.with_name(board.stem + "-mirrored.kicad_pcb")
    try:
        mirrored.write_text(dump(tree) + "\n")
        export_step(mirrored, out / args.right)
    finally:
        if not args.keep_mirrored:
            for stray in (mirrored, mirrored.with_suffix(".kicad_pro"), mirrored.with_suffix(".kicad_prl")):
                stray.unlink(missing_ok=True)
    print("wrote %s (the same board mirrored about x=%.4f mm: %d footprints and %d pads moved to the "
          "other copper side, %d tracks, %d vias, %d pours, %d drawings reflected)"
          % (out / args.right, cx, counts["footprint"], counts["pad"], counts["track"],
             counts["via"], counts["zone"], counts["graphic"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Build the silakka54-choc right half by mirroring the left half's placements.

Mirroring the placements, not the footprints. KiCad's FOOTPRINT::Flip is a 180
degree rotation about a vertical axis: a rigid motion, so a flipped board is
congruent to the original. Viewed from its key side it looks exactly like the
left half's top view, which is two left-handed halves, and it also moves the
hotswap sockets onto the key side (the Choc footprint keeps its pads on the
opposite face of whichever side it is placed on).

Mirroring the footprint artwork instead is not buildable here. The Choc socket
and switch pair is handed: the two Ø3 clip holes sit at footprint-local
(0, 5.9) and (-5, 3.8) with the solder tabs at (3.7, 5.9) and (-8.7, 3.8), and
no in-plane rotation reproduces the mirror image of that feature set, so a
mirrored footprint would have holes where the part has none. Every footprint is
therefore placed rigidly: mirrored x, angle replaced by 180 - angle, which sends
each pad axis the way the mirrored pad axis would go. That is exact for the parts
symmetric about their own long axis (diode, jack body) and the closest a rigid
part can get to the handed switch. The mounting holes that the mirrored
footprints land under get slid clear by relax_cutouts(), the same routine
make_choc_variant.py uses for that.

The MCU is the one footprint kept at its original angle, for two reasons. Its
pad-free end (footprint-local -y, the RP2040 Zero's USB-C) has to keep pointing
out of the board edge that mirroring in x leaves where it is, and 180 - angle
would swing it round to face into the board. And ScottoKeebs_MCU:RP2040_Zero
staggered its pads with per-pad rotations and Ø1 drill offsets - (at 7.62 10.16
180) beside (at 5.08 10.16 90) - so a rotated copy puts the 2.5 mm wide pads on
top of their neighbours: 0.04 mm clearance instead of 1.04 mm.

Mirror axis: x = 97.63125 mm, the centre of the board outline, so the right half
keeps the same board coordinates as the left one.

Per item:
  * switches: mirrored placement, angle 180 - angle, copper side unchanged, so
    the sockets keep their pads on B.Cu and the keys stay on the F.Cu side.
  * MCU: mirrored placement, angle negated, which for this board leaves it at 0.
  * jacks: same angle rule, which keeps the PJ320D plug opening (local -x)
    pointing out of the mirrored board edge, plus a copper-side swap. The board
    carries Jack_3.5mm_PJ320D_Horizontal twice at one spot - J1 with R1=TX/T=RX
    and J2 with R1=RX/T=TX - and a builder populates one. A straight TRRS cable
    needs the net-swapped copy on the populated side, so J2 moves to F.Cu with
    its pads, matching which jack the flipped MX half populates. Pad layer names
    are relative to the footprint's side, so they move with it.
  * tracks and vias are dropped: a rigid placement does not mirror pad positions,
    so the left routing cannot follow it. Route the result with choc_autoroute.py.
  * zone: outline mirrored, stored fill dropped; kicad-cli pcb drc --refill-zones
    recomputes it.
  * silkscreen and drawings: mirrored geometry, angle 180 - angle for text so each
    label still reads the same way and still sits on the same side of its anchor.
    The two board labels are rewritten: this half is not a flipped copy, so
    "Flip the controller! RIGHT SIDE" on B.SilkS would send a builder to the
    wrong face.

Everything goes through the s-expression, the way choc_keycentres.py does it.

Run from the kicad/ directory:  python3 make_choc_right_half.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import dump, kid, kids, num, parse, prop  # noqa: E402
from make_choc_variant import relax_cutouts  # noqa: E402

SRC_PCB = "silakka54-choc.kicad_pcb"
OUT_PCB = "silakka54-choc-right.kicad_pcb"
CX = 97.63125

JACK_FP = "Connector_Audio:Jack_3.5mm_PJ320D_Horizontal"
JACK_MODEL = "3dmodels/ShouHan_PJ-320D.step"
MCU_FP = "ScottoKeebs_MCU:RP2040_Zero"
LABELS = {
    "silakka54 rev 1\\n\\nLEFT SIDE": "silakka54 rev 1\\n\\nRIGHT SIDE",
    "Flip the controller!\\n\\nRIGHT SIDE": "Choc right half\\n\\nDo not flip",
}


def mx(x):
    return 2 * CX - x


def angle(a):
    """Rigid stand-in for mirroring a footprint: 180 - angle."""
    return 180.0 - a


def mirror_at(node, rigid=False):
    at = kid(node, "at")
    if not at:
        return
    a = float(at[3]) if len(at) > 3 else 0.0
    at[1] = num(mx(float(at[1])))
    at[2] = num(float(at[2]))
    at[3:] = [num(-a if rigid else angle(a))]


def mirror_xy(node):
    """Mirror the direct geometry of a drawing or a zone-outline polygon."""
    for tag in ("start", "end", "mid"):
        n = kid(node, tag)
        if n:
            n[1] = num(mx(float(n[1])))
    for p in kids(kid(node, "pts") or [], "xy"):
        p[1] = num(mx(float(p[1])))


def swap_jack_side(footprint):
    side = "B" if kid(footprint, "layer")[1].strip('"') == "F.Cu" else "F"
    kid(footprint, "layer")[1] = '"%s.Cu"' % side
    for pad in kids(footprint, "pad"):
        layers = kid(pad, "layers")
        if layers and layers[1].strip('"') in ("F.Cu", "B.Cu"):
            layers[1:] = ['"%s.Cu"' % side, '"%s.Mask"' % side, '"%s.Paste"' % side]


def move_jack_model(footprints):
    """Keep the jack's 3D model on the copy that ends up on F.Cu.

    populate_3d_models.py renders only the F.Cu jack, because that is the one a
    builder of this half fits.  The side swap moves the footprint copies between
    the faces, so the model entry has to follow the copy that lands on F.Cu.
    """
    jacks = [fp for fp in footprints if fp[1].strip('"') == JACK_FP]
    top = [fp for fp in jacks if kid(fp, "layer")[1].strip('"') == "F.Cu"]
    bottom = [fp for fp in jacks if kid(fp, "layer")[1].strip('"') != "F.Cu"]
    if not top or not bottom:
        return 0
    moved = 0
    for src, dst in zip(bottom, top):
        if kid(dst, "model") or not kid(src, "model"):
            continue
        model = next(m for m in kids(src, "model") if JACK_MODEL in m[1])
        src[:] = [n for n in src if n is not model]
        dst.append(model)
        moved += 1
    return moved


def outline_of(nodes):
    for node in nodes:
        if isinstance(node, list) and node and node[0] == "gr_poly" \
                and kid(node, "layer") and kid(node, "layer")[1].strip('"') == "Edge.Cuts":
            return [(float(p[1]), float(p[2])) for p in kids(kid(node, "pts"), "xy")]
    raise ValueError("no Edge.Cuts polygon")


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / SRC_PCB
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / OUT_PCB
    board = parse(open(src, encoding="utf-8").read())[0]

    nodes, dropped, stats = [], 0, {"fp": 0, "jack": 0, "label": 0, "rigid": 0}
    for node in board[1:]:                      # board[0] is the "kicad_pcb" head
        if not isinstance(node, list) or not node:
            continue
        tag = node[0]
        if tag in ("segment", "via"):
            dropped += 1                        # choc_autoroute.py routes again
            continue
        if tag == "footprint":
            rigid = node[1].strip('"') == MCU_FP
            mirror_at(node, rigid)
            stats["fp"] += 1
            stats["rigid"] += rigid
            if node[1].strip('"') == JACK_FP:
                swap_jack_side(node)
                stats["jack"] += 1
        elif tag.startswith("gr_"):
            mirror_xy(node)
            at = kid(node, "at")
            if at:
                at[1] = num(mx(float(at[1])))
                if len(at) > 3:
                    at[3] = num(angle(float(at[3])))
            if tag == "gr_text" and node[1].strip('"') in LABELS:
                node[1] = '"%s"' % LABELS[node[1].strip('"')]
                stats["label"] += 1
        elif tag == "zone":
            for poly in kids(node, "polygon"):
                mirror_xy(poly)
            node[:] = [n for n in node if not (isinstance(n, list) and n and n[0] == "filled_polygon")]
        nodes.append(node)

    board[:] = board[:1] + nodes
    jacks_moved = move_jack_model([n for n in nodes if n[0] == "footprint"])
    moved = relax_cutouts(nodes, outline_of(nodes))

    open(out, "w", encoding="utf-8").write(dump(board) + "\n")
    print("wrote %s: footprints %d (angle kept %d, jack sides swapped %d, jack models "
          "moved %d), labels rewritten %d, routes dropped %d, mounting holes nudged %s"
          % (out, stats["fp"], stats["rigid"], stats["jack"], jacks_moved,
             stats["label"], dropped, moved))


if __name__ == "__main__":
    main()

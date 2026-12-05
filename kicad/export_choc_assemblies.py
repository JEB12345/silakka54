#!/usr/bin/env python3
"""Export the populated 3D assembly STEP for both builds of the flip-build Choc board.

One PCB design, two ways to build it, so two assembly STEP files:

  step/pcb_choc_left.step   the board as designed: sockets, diodes and controller on the face the
                            silkscreen calls LEFT SIDE
  step/pcb_choc_right.step  the same board turned over, parts mounted on the face the silkscreen
                            calls RIGHT SIDE (silkscreen: "Flip the controller!")

The right-hand file is the left-hand assembly with every top-level placement composed with a 180
degree rotation about an axis parallel to the board's long edge: x reflected about the outline
centre x = 97.63125, z reflected about the dielectric mid-plane, y unchanged.  That is a rigid
motion, so the handed models - the Choc socket, the PJ-320D jack - keep exactly the geometry their
library author gave them, and each one stays on the copper it was placed on.

Exporting a mirrored copy of the board instead, which is what KiCad's own mirror does, puts every
model half a turn away from its own pads.  KiCad places a bottom-side footprint's 3D model through
Rx(180): measured against the same footprint on the top side, the model comes out mirrored in y and
in z, not in x and z.  That suits a footprint mirrored vertically, and it is the wrong axis for this
design: the two copper copies of SW_Kailh_Choc_V1V2_HotSwap_DualSide are mirror images about the
footprint's own y axis - pad 1 sits at +3.4, 6.4 on B.Cu and at -3.4, 6.4 on F.Cu, pad 2 at -8.2
and +8.2 - so the part that mounts on the far face belongs under the board mirrored in x.  The
measured symptom: with the mirrored board, a part's bounding box came out 180 deg rotated in plane
relative to its own mirrored pads (the PJ-320D body, left x 151.60..162.42, came out at
x 41.84..52.66 instead of x 32.84..43.66).

So the board is exported once and the second file is a rotation of that assembly.  Only the
placement entries in the STEP are touched - no part geometry is negated, reflected or rebuilt - and
the board slab itself rotates with them, which leaves it where it was because the outline is
symmetric about x = 97.63125.

Mirror axis: the centre of the Edge.Cuts outline, so the right-hand file keeps the same board
coordinates as the left-hand one.  Flip plane: the mid-height of the two faces that carry the
outline corners, which in KiCad's board solid is the dielectric (z 0..1.51 for a 1.6 mm board).

    python3 export_choc_assemblies.py
    python3 export_choc_assemblies.py --board silakka54.kicad_pcb --out-dir ../step
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import kid, kids, parse  # noqa: E402

STEP_DIR = HERE.parent / "step"

ENT = re.compile(r"^#(\d+)\s*=\s*([^;]*);", re.M)
REFS = re.compile(r"#(\d+)")
POINT = re.compile(r"(CARTESIAN_POINT|DIRECTION)\s*\(\s*(?:'[^']*')?\s*,\s*\(([^)]*)\)", re.M)
GEOM = re.compile(r"CARTESIAN_POINT\s*\(\s*(?:'[^']*')?\s*,\s*\(([^)]*)\)", re.M)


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


def load_step(path: Path):
    """STEP entities as id -> (span, body), so an entity can be rewritten in place."""
    text = path.read_text(errors="ignore")
    ents = {int(m.group(1)): (m.start(2), m.end(2), m.group(2).strip()) for m in ENT.finditer(text)}
    return text, ents


def assembly(ents):
    """child product -> (parent product, its shape representation, the placement that puts it in
    its parent).

    Same walk as the STEP assembly tree in KiCad's export: CONTEXT_DEPENDENT_SHAPE_REPRESENTATION
    pairs a product shape with a REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION, and the product
    shape carries the NEXT_ASSEMBLY_USAGE_OCCURRENCE that names parent and child.
    """
    placed = {}
    for body in (b for _s, _e, b in ents.values()):
        if not body.startswith("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
            continue
        rel, prod_shape = (int(x) for x in REFS.findall(body)[:2])
        rel_body = ents[rel][2]
        rr = re.search(r"REPRESENTATION_RELATIONSHIP\('','',#(\d+),#(\d+)\)", rel_body)
        tr = re.search(r"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION\(#(\d+)\)", rel_body)
        own = re.search(r"PRODUCT_DEFINITION_SHAPE\([^)]*#(\d+)", ents[prod_shape][2], re.S)
        if not (rr and tr and own):
            continue
        products = REFS.findall(ents[int(own.group(1))][2])
        if len(products) < 2:
            continue
        frm, to = (int(x) for x in REFS.findall(ents[int(tr.group(1))][2])[-2:])
        placed[int(products[1])] = (int(products[0]), int(rr.group(1)), to)
    return placed


def placement_frame(ents, pid):
    """(location, axis, reference_direction) of an AXIS2_PLACEMENT_3D, as three 3-tuples."""
    body = ents[pid][2]
    if not body.startswith("AXIS2_PLACEMENT_3D"):
        raise SystemExit("#%d is not an AXIS2_PLACEMENT_3D: %s" % (pid, body[:60]))
    out = []
    for ref in REFS.findall(body)[:3]:
        triple = POINT.search(ents[int(ref)][2])
        if not triple:
            raise SystemExit("#%d does not carry a CARTESIAN_POINT or DIRECTION" % int(ref))
        out.append([float(v) for v in triple.group(2).split(",")])
    return out


def reachable_points(ents, rep, cap=400000):
    """CARTESIAN_POINTs and DIRECTIONs reachable from a shape representation, in its own frame."""
    seen, stack, out = set(), [rep], []
    while stack and len(out) < cap:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        for triple in GEOM.finditer(ents[i][2]):
            p = [float(v) for v in triple.group(1).split(",")]
            if max(abs(v) for v in p) > 1e-6:      # KiCad also drops the assembly origin in here
                out.append(p)
        stack.extend(int(x) for x in REFS.findall(ents[i][2]))
    return out


def slab_mid_plane(text, ents):
    """z of the dielectric mid-plane: the two z values the board outline corners sit on.

    The board solid is the top-level product with by far the most geometry.  KiCad's solid also
    carries the copper and mask below the dielectric, so the extremes of the whole bbox are not the
    faces to mirror between; the outline corners are.
    """
    placed = assembly(ents)
    pts = max((reachable_points(ents, placed[c][1]) for c in top_level(ents, placed)), key=len)
    if not pts:
        raise SystemExit("no geometry in the board solid to measure the slab")
    # KiCad places the board solid at the assembly origin, so its own frame is the assembly frame.
    edge = max(p[0] for p in pts)
    faces = sorted({round(p[2], 6) for p in pts if abs(p[0] - edge) < 1e-3})
    if len(faces) < 2:
        raise SystemExit("the board outline corners all sit on one z plane: %s" % faces)
    return (faces[0] + faces[-1]) / 2.0


def fmt(v: float) -> str:
    v = 0.0 if abs(v) < 1e-9 else v
    return "%.6f" % v


def top_level(ents, placed):
    parents = {parent for parent, _rep, _to in placed.values()}
    roots = parents - set(placed)
    return sorted(child for child, (parent, _rep, _to) in placed.items() if parent in roots)


def flip_assembly(path: Path, out_path: Path, cx: float, zmid: float) -> int:
    """Write out_path: the STEP read from path, every top-level placement rotated 180 deg about
    the axis parallel to the board's long edge through (cx, any y, zmid)."""
    text, ents = load_step(path)
    placed = assembly(ents)
    top = top_level(ents, placed)
    if not top:
        raise SystemExit("no top-level placements found in %s" % path)

    mirror = [-1.0, 1.0, -1.0]          # x reflected, y kept, z reflected: a 180 deg rotation
    shift = [2.0 * cx, 0.0, 2.0 * zmid]
    nxt = max(ents) + 1
    new_entities, edits = [], []
    for child in top:
        pid = placed[child][2]
        loc, axis, ref_dir = placement_frame(ents, pid)
        moved = [mirror[i] * loc[i] + shift[i] for i in range(3)]
        ids = []
        for kind, vec in (("CARTESIAN_POINT", moved),
                          ("DIRECTION", [mirror[i] * axis[i] for i in range(3)]),
                          ("DIRECTION", [mirror[i] * ref_dir[i] for i in range(3)])):
            new_entities.append("#%d=%s('',(%s));" % (nxt, kind, ",".join(fmt(v) for v in vec)))
            ids.append(nxt)
            nxt += 1
        start, end = ents[pid][0], ents[pid][1]
        if not ents[pid][2].startswith("AXIS2_PLACEMENT_3D"):
            raise SystemExit("placement #%d is not a placement" % pid)
        edits.append((start, end, "AXIS2_PLACEMENT_3D('',#%d,#%d,#%d)" % tuple(ids)))

    for start, end, body in sorted(edits, reverse=True):
        text = text[:start] + body + text[end:]
    anchor = text.rindex("ENDSEC;")          # the DATA section's end, not the header's
    text = text[:anchor] + "\n".join(new_entities) + "\n" + text[anchor:]
    text = re.sub(r"FILE_NAME\('[^']*'", "FILE_NAME('%s'" % out_path.name, text, count=1)
    out_path.write_text(text)
    return len(top)


def verify(path: Path, source: Path, cx: float, zmid: float) -> None:
    """Every top-level placement in path must be the rotated copy of one in source, and the
    rotation must be its own inverse: rotating twice returns the source."""
    def locations(p):
        text, ents = load_step(p)
        placed = assembly(ents)
        return sorted(tuple(placement_frame(ents, placed[c][2])[0]) for c in top_level(ents, placed))
    src, got = locations(source), locations(path)
    if len(src) != len(got):
        raise SystemExit("%s has %d top-level placements, %s has %d" % (path, len(got), source, len(src)))
    back = sorted((2 * cx - v[0], v[1], 2 * zmid - v[2]) for v in got)
    for a, b in zip(src, back):
        if max(abs(a[i] - b[i]) for i in range(3)) > 1e-5:
            raise SystemExit("rotating %s twice does not return %s (%s vs %s)" % (path, source, a, b))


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
    args = ap.parse_args()

    board = args.board.resolve()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)

    left = out / args.left
    right = out / args.right
    export_step(board, left)
    print("wrote %s (the board as designed)" % left)

    cx = board_centre(parse(board.read_text())[0])
    zmid = slab_mid_plane(*load_step(left))
    n = flip_assembly(left, right, cx, zmid)
    print("wrote %s (%d top-level placements rotated 180 deg: x reflected about x=%.4f, "
          "z reflected about z=%.4f, y unchanged)" % (right, n, cx, zmid))
    verify(right, left, cx, zmid)
    return 0


if __name__ == "__main__":
    sys.exit(main())

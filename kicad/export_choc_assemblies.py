#!/usr/bin/env python3
"""Export the populated 3D assembly STEP for both builds of the flip-build Choc board.

One PCB design, two ways to build it, so two assembly STEP files:

  step/pcb_choc_left.step   the board as designed: hotswap sockets soldered on the underside onto
                            their B.Cu copies, switches, diodes, the TRRS jack and the RP2040 Zero
                            on the other face
  step/pcb_choc_right.step  the same board built the other way round: every component turned over
                            onto its own opposite-face mounting, board outline and both copper
                            copies exactly where the left-hand file has them

KiCad exports one assembly per board and its models sit on the copper of one build, so the second
file turns each component over in place: a 180 degree rotation about a line that lies in the board
plane at the height of the board's mid-plane, taken per component type so the rotation carries it
from one mounting to the other.  Board, copper and outline are not touched.

  socket and switch   about the footprint's own y axis.  SW_Kailh_Choc_V1V2_HotSwap_DualSide holds
                      its two socket mountings as mirror images about that axis - pad 1 at -3.4, 6.4
                      on F.Cu and +3.4, 6.4 on B.Cu, pad 2 at +8.2 and -8.2 - so the rotation lands
                      the socket on its other copy.  The socket body hangs below the board in the
                      left-hand file and above it in the right-hand one, with the switch the other
                      way round, which is what building from the other face means.
  RP2040 Zero         about the same axis: the two header rows at local x = +/-7.62 trade places,
                      which is the flip the build guide asks for on the right-hand half.
  diode               about its own lead line (local x axis through the footprint origin): both DO-35
                      holes are plated through, so a diode turned to the other face keeps its holes.
  TRRS jack           about the local x axis of its footprint, at the height the two footprint
                      copies' matching pads are mirrored across: the board carries
                      Jack_3.5mm_PJ320D_Horizontal twice, J1 on F.Cu and J2 on B.Cu with its pads
                      mirrored, so this turns the jack onto the copper of the other face.

Every line is checked against the board's own copper before anything is written: the mountings a
component is turned away from have to land on the mountings of the other build (mountings() and
flip_line()), which for the DualSide sockets and the RP2040 Zero means its own pads, for the diode
its own plated-through holes, and for the jack the matching pads of its twin footprint.

A footprint's pads sit in the footprint's own frame and KiCad turns them by its `at` angle the other
way round from the plain rotation matrix, because the board's y axis points down: local (1, 0) lands at
(cos rot, -sin rot).  to_board() is the only place that turns them.  Getting that backwards passes every
pad-to-pad check - pads compared with pads in the same wrong frame - while mirroring the flip line of
every footprint that is not at 0 or 180 degrees, so check_pad_sense() settles it against the board
itself, where a diode's legs stick through its holes, and verify() requires every instance of a
component to sit the same way on its own footprint in both files.

Exporting a mirrored copy of the board instead, which is what KiCad's own mirror does, moves every
copper copy half a keyboard across the outline and puts each model half a turn away from its own
pads: a mirrored board places a bottom-side model through Rx(180) - mirrored in y and z - while the
two copies of the DualSide socket are mirror images in x.

Both files keep every model's own geometry untouched, so the handed socket and the handed jack stay
the models their library author drew: every placement in both files is a rotation, determinant +1.

    python3 export_choc_assemblies.py
    python3 export_choc_assemblies.py --board silakka54.kicad_pcb --out-dir ../step
"""
import argparse
import math
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import parse, kids, kid  # noqa: E402

STEP_DIR = HERE.parent / "step"

ENT = re.compile(r"^#(\d+)\s*=\s*([^;]*);", re.M)
REFS = re.compile(r"#(\d+)")
VEC = re.compile(r"(?:CARTESIAN_POINT|DIRECTION)\s*\(\s*(?:'[^']*')?\s*,\s*\(([^)]*)\)")
GEOM = re.compile(r"CARTESIAN_POINT\s*\(\s*(?:'[^']*')?\s*,\s*\(([^)]*)\)")
NAUO = re.compile(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('([^']*)','([^']*)'")

# The footprint axis a component type is turned about, in its own local frame.
MIRROR_X = ("SW_Kailh_Choc_V1V2_HotSwap_DualSide", "RP2040_Zero")   # local y axis
LEAD_LINE = ("Diode_DO-35",)                                       # local x axis, the DO-35 lead line
TWIN_FACE = ("Jack_3.5mm_PJ320D_Horizontal",)                      # local x axis, position solved
#                                                                   from the twin footprint's pads


def unquote(s):
    return s.strip('"')


def to_board(rot, dx, dy):
    """Footprint-local coordinates in board coordinates.  KiCad turns a footprint by its `at` angle
    counterclockwise on screen, and the board's y axis points down, so in board coordinates a local
    (1, 0) lands at (cos rot, -sin rot): the plain rotation matrix, with the sine terms swapped."""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return (dx * c + dy * s, -dx * s + dy * c)


def to_local(rot, dx, dy):
    """Board coordinates relative to a footprint's origin, in that footprint's own frame."""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return (dx * c - dy * s, dx * s + dy * c)


def unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return [c / n for c in v] if n else v


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def apply(frame, p):
    loc, cols = frame
    return [loc[i] + cols[0][i] * p[0] + cols[1][i] * p[1] + cols[2][i] * p[2] for i in range(3)]


def compose(a, b):
    """a applied after b, both as (location, images of the x, y, z unit vectors)."""
    loc_a, cols_a = a
    loc_b, cols_b = b
    rows = [[cols_a[k][i] for k in range(3)] for i in range(3)]         # rows[i][k] is entry i, k
    loc = [loc_a[i] + sum(rows[i][k] * loc_b[k] for k in range(3)) for i in range(3)]
    cols = [[sum(rows[i][k] * col[k] for k in range(3)) for i in range(3)] for col in cols_b]
    return loc, cols


def inverse(frame):
    """The undo of a placement: the transpose of its rotation, which is its inverse."""
    loc, cols = frame
    return ([-sum(cols[i][k] * loc[k] for k in range(3)) for i in range(3)],
            [[cols[k][i] for k in range(3)] for i in range(3)])


def bbox(points):
    if not points:
        return None
    return ([min(p[i] for p in points) for i in range(3)] + [max(p[i] for p in points) for i in range(3)])


def fmt(v):
    v = 0.0 if abs(v) < 1e-9 else v
    return "%.6f" % v


# ---------------------------------------------------------------- board side


def board_parts(board_path):
    """reference -> footprint: library, layer, position, rotation and pads with board positions, in
    KiCad's board coordinates."""
    root = parse(Path(board_path).read_text())[0]
    out = {}
    for fp in kids(root, "footprint"):
        lib = unquote(fp[1]).split(":")[-1]
        at = kid(fp, "at")
        x, y, rot = float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0
        ref = next((unquote(p[2]) for p in kids(fp, "property") if unquote(p[1]) == "Reference"), "")
        pads = []
        for p in kids(fp, "pad"):
            pa = kid(p, "at")
            dx, dy = float(pa[1]), float(pa[2])
            bx, by = to_board(rot, dx, dy)
            pads.append(dict(name=unquote(p[1]), kind=p[2], dx=dx, dy=dy, x=x + bx, y=y + by,
                             layers=[unquote(v) for v in kid(p, "layers")[1:]]))
        out[ref or str(fp[1])] = dict(lib=lib, layer=unquote(kid(fp, "layer")[1]), x=x, y=y,
                                      rot=rot, pads=pads)
    return out


def twin_of(part, parts):
    """The same footprint on the other face of the board: the board carries the jack twice, once per
    copper side, so a builder can fit it on either face."""
    return next((q for q in parts.values() if q is not part and q["lib"] == part["lib"]
                 and (q["layer"] == "B.Cu") != (part["layer"] == "B.Cu")
                 and abs(q["x"] - part["x"]) < 1.0 and abs(q["y"] - part["y"]) < 1.0), None)


def local_axis(part):
    """Direction of the footprint axis the two mountings mirror across, in board coordinates.  A
    footprint's local frame turns with its rotation, so a local axis lands as to_board() of the local
    vector: the socket's and the RP2040 Zero's about their local y, the diode's leads and the jack's
    barrel about their local x."""
    local = (0.0, 1.0) if part["lib"] in MIRROR_X else (1.0, 0.0)
    return unit(to_board(part["rot"], *local))


def on_face(pad, face):
    return any(face in layer or layer == "*.Cu" for layer in pad["layers"])


def mountings(part, parts):
    """Where the component's other-face mounting is: (mirror pad pairs, plated-through holes).  The
    DualSide sockets carry the same pad name on both copper faces, the jack has a twin footprint on
    the other face, and a diode or an RP2040 Zero uses the same plated-through holes from either
    face.  Unnamed plating and fixing holes are not mountings."""
    named = [p for p in part["pads"] if p["name"]]
    if part["lib"] in TWIN_FACE:
        twin = twin_of(part, parts)
        if twin is None:
            raise SystemExit("%s at (%.2f, %.2f) has no twin footprint on the other face"
                             % (part["lib"], part["x"], part["y"]))
        pairs = []
        for pad in named:
            other = next((q for q in twin["pads"]
                          if (q["name"], q["kind"]) == (pad["name"], pad["kind"])), None)
            if other is None:
                raise SystemExit("twin %s has no pad %s" % (twin["lib"], pad["name"]))
            pairs.append((pad, other))
        return pairs, []

    pairs, holes = [], []
    grouped = {}
    for pad in named:
        grouped.setdefault((pad["name"], pad["kind"]), []).append(pad)
    for (name, kind), group in grouped.items():
        faces = [q for q in group if "F.Cu" in q["layers"]]
        back = [q for q in group if "B.Cu" in q["layers"]]
        if faces and back:
            pairs.append((faces[0], back[0]))
        elif kind == "thru_hole" and all(on_face(q, "F.Cu") for q in group):
            holes.extend(group)
        else:
            raise SystemExit("pad %s of %s has no mounting on the other face of the board"
                             % (name, part["lib"]))
    return pairs, holes


def reflect(pad, point, direction):
    """Mirror a board pad across the flip line: the planar half of the 180 degree rotation."""
    u = unit(direction)
    px, py = pad["x"] - point[0], pad["y"] - point[1]
    along = px * u[0] + py * u[1]
    return [point[0] + 2 * along * u[0] - px, point[1] + 2 * along * u[1] - py]


def flip_line(part, parts):
    """The line to turn the component about, as (a point on it, its direction) in board coordinates:
    the mirror axis of the two mountings, so turning the component 180 degrees about it, at the
    height of the board's mid-plane, takes it from one face to the other pad for pad.

    A footprint's own axis through its footprint origin carries the DualSide mountings, the diode's
    lead line, and the RP2040 Zero's header rows.  The jack is not symmetric about its own origin -
    its two footprint copies sit a hundredth of a millimetre apart and their pads are mirrored in the
    footprint's local y - so its line is solved from the pad pairs instead and checked against them.
    """
    u = local_axis(part)
    pairs, holes = mountings(part, parts)
    if not pairs and not holes:
        raise SystemExit("%s has nothing to turn onto" % part["lib"])

    if part["lib"] in TWIN_FACE:
        n = [-u[1], u[0]]
        moved = [(p, q) for p, q in pairs if math.hypot(q["x"] - p["x"], q["y"] - p["y"]) > 1e-9]
        moved = moved or pairs
        off = sum(n[0] * (p["x"] + q["x"]) / 2 + n[1] * (p["y"] + q["y"]) / 2 for p, q in moved) / len(moved)
        point = [n[0] * off, n[1] * off]
    else:
        point = [part["x"], part["y"]]

    err = 0.0
    for pad, other in pairs:
        got = reflect(pad, point, u)
        err = max(err, math.hypot(other["x"] - got[0], other["y"] - got[1]))
    for pad in holes:
        if part["lib"] in LEAD_LINE:            # the holes carry the part over: they sit on the line
            err = max(err, math.hypot(pad["x"] - reflect(pad, point, u)[0],
                                      pad["y"] - reflect(pad, point, u)[1]))
        else:                                   # holes on either face: they only have to land on holes
            got = reflect(pad, point, u)
            err = max(err, min(math.hypot(q["x"] - got[0], q["y"] - got[1]) for q in part["pads"] if q["name"]))
    name = next((r for r, p in parts.items() if p is part), "?")
    if err > 0.05:
        raise SystemExit("%s (%s): turning it about its %s axis leaves mountings %.3f mm from the "
                         "other face's mountings"
                         % (name, part["lib"], "local y" if part["lib"] in MIRROR_X else "local x", err))
    return point, u, err


def check_lines(parts):
    """How far each component type's mountings are from the other face's mountings after the turn."""
    worst = {}
    for part in parts.values():
        if part["lib"] not in MIRROR_X + LEAD_LINE + TWIN_FACE:
            continue
        worst[part["lib"]] = max(worst.get(part["lib"], 0.0), flip_line(part, parts)[2])
    return worst


def clusters(points, tol=0.4):
    """Points grouped by where they sit in the board plane, as a centre per group."""
    out = []
    for p in points:
        for c in out:
            if abs(c[0][0] - p[0]) < tol and abs(c[0][1] - p[1]) < tol:
                c.append(p)
                break
        else:
            out.append([p])
    return [[sum(q[i] for q in c) / len(c) for i in range(2)] for c in out]


def check_pad_sense(parts, ents, bottom):
    """Whether to_board() has the rotation sense KiCad uses.  The vendored diodes decide it: their
    legs stick through the board at their pad centres.  Both senses agree for footprints at 0 or 180
    degrees and disagree for the rest, so the wrong one leaves a diode's legs far from its holes, and
    every flip line built from those pads mirrored in the board's y - which turns a component about
    the wrong line without ever disturbing the pad-to-pad checks, because those compare pads with
    pads in the same wrong frame."""
    occ = {lk["name"]: pts for lk, _m, pts in occurrences(ents) if lk["name"] in parts}
    far = {}
    for sense in (1, -1):
        far[sense] = []
        for ref, part in parts.items():
            if part["lib"] not in LEAD_LINE or ref not in occ:
                continue
            legs = clusters([p for p in occ[ref] if p[2] < bottom])
            if len(legs) != 2:
                continue
            pads = [[part["x"] + bx, -(part["y"] + by)]
                    for bx, by in (to_board(sense * part["rot"], p["dx"], p["dy"])
                                   for p in part["pads"] if p["name"])]
            if any(min(math.hypot(c[0] - q[0], c[1] - q[1]) for q in pads) > 0.5 for c in legs):
                far[sense].append(ref)
    if far[1]:
        n = sum(1 for p in parts.values() if p["lib"] in LEAD_LINE)
        raise SystemExit("%d of the %d diodes have legs that miss their footprint holes with the "
                         "rotation sense in to_board(): %s.  The opposite sense leaves %d out.  Fix "
                         "to_board() rather than the board."
                         % (len(far[1]), n, ", ".join(sorted(far[1])), len(far[-1])))


def step_line(line, zmid):
    """A board flip line (point, direction, pad error) in the frame of the STEP export: KiCad negates
    the board's y and keeps z, and conjugating a 180 degree rotation by that mirroring leaves a 180
    degree rotation about the mirrored line."""
    point, direction = line[0], line[1]
    return [point[0], -point[1], zmid], [direction[0], -direction[1], 0.0]


# ---------------------------------------------------------------- STEP side


def load_step(path):
    """STEP entities as id -> (span of the body, body), so one entity can be rewritten in place."""
    text = Path(path).read_text(errors="ignore")
    return text, {int(m.group(1)): (m.start(2), m.end(2), m.group(2).strip()) for m in ENT.finditer(text)}


def placement(ents, pid):
    """AXIS2_PLACEMENT_3D as (location, images of the x, y and z unit vectors)."""
    body = ents.get(pid, (0, 0, ""))[2]
    if not body.startswith("AXIS2_PLACEMENT_3D"):
        return None
    out = []
    for r in (int(x) for x in REFS.findall(body)[:3]):
        m = VEC.match(ents[r][2])
        if not m:
            return None
        out.append([float(v) for v in m.group(1).split(",")])
    loc, axis, ref_dir = out
    z = unit(axis)
    x = unit([ref_dir[i] - sum(ref_dir[j] * z[j] for j in range(3)) * z[i] for i in range(3)])
    return loc, x, cross(z, x), z


def as_frame(place):
    return place[0], [place[1], place[2], place[3]]


def links(ents):
    """Every assembly link.  KiCad reuses one child product per component type and gives each board
    instance its own CONTEXT_DEPENDENT_SHAPE_REPRESENTATION with its own AXIS2_PLACEMENT_3D, so the
    links are the instances: a mapping keyed by child product collapses 27 sockets into one."""
    out = []
    for pid, body in ((i, b) for i, (_s, _e, b) in ents.items()):
        if not body.startswith("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
            continue
        rel, prod_shape = (int(x) for x in REFS.findall(body)[:2])
        rel_body = ents[rel][2]
        rr = re.search(r"REPRESENTATION_RELATIONSHIP\('[^']*','[^']*',#(\d+),#(\d+)\)", rel_body)
        tr = re.search(r"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION\(#(\d+)\)", rel_body)
        own = re.search(r"PRODUCT_DEFINITION_SHAPE\([^)]*#(\d+)", ents[prod_shape][2], re.S)
        if not (rr and tr and own):
            continue
        nauo = int(own.group(1))
        products = REFS.findall(ents[nauo][2])
        if len(products) < 2:
            continue
        tr_refs = REFS.findall(ents[int(tr.group(1))][2])
        name = NAUO.match(ents[nauo][2])
        out.append(dict(parent=int(products[0]), child=int(products[1]), rep=int(rr.group(1)),
                        frm=int(tr_refs[-2]), to=int(tr_refs[-1]),
                        name=(name.group(2) or name.group(1)) if name else ""))
    return out


def geometry(ents, kids_of, lk, mat, out):
    """The points a link carries: its own representation plus everything nested under it, mapped into
    the assembly frame.  KiCad also drops the assembly origin in there, so zero points are skipped."""
    seen, stack = set(), [lk["rep"]]
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        for triple in GEOM.finditer(ents[i][2]):
            p = [float(v) for v in triple.group(1).split(",")]
            if max(abs(v) for v in p) > 1e-6:
                out.append(apply(mat, p))
        stack.extend(int(x) for x in REFS.findall(ents[i][2]))
    for child in kids_of.get(lk["child"], []):
        frm, to = placement(ents, child["frm"]), placement(ents, child["to"])
        step = compose(as_frame(to), inverse(as_frame(frm))) if (frm and to) else mat
        geometry(ents, kids_of, child, compose(mat, step), out)
    return out


def occurrences(ents):
    """Board-level instances: the links whose parent is not itself a placed child.  For each one the
    placement is the component's whole pose, because KiCad nests models under identity placements."""
    lks = links(ents)
    children = {lk["child"] for lk in lks}
    kids_of = {}
    for lk in lks:
        kids_of.setdefault(lk["parent"], []).append(lk)
    out = []
    for lk in lks:
        if lk["parent"] in children:
            continue
        frm, to = placement(ents, lk["frm"]), placement(ents, lk["to"])
        if not (frm and to):
            continue
        mat = compose(as_frame(to), inverse(as_frame(frm)))
        out.append((lk, mat, geometry(ents, kids_of, lk, mat, [])))
    return out


def slab_mid_plane(ents, parts):
    """z of the board's mid-plane and the z of its two faces: the heights the outline corners sit
    on.  The board solid also carries copper and mask outside the dielectric, so the extremes of its
    bounding box are not the two faces a component mounts on.  U1's subtree is the whole vendored
    RP2040 Zero assembly, bigger than the board, so the board solid is picked by not being a
    component."""
    candidates = [o for o in occurrences(ents) if o[0]["name"] not in parts]
    if not candidates:
        raise SystemExit("no board solid occurrence in the STEP")
    _lk, _mat, pts = max(candidates, key=lambda o: len(o[2]))
    if not pts:
        raise SystemExit("no geometry in the board solid to measure the slab")
    edge = max(p[0] for p in pts)
    faces = sorted({round(p[2], 6) for p in pts if abs(p[0] - edge) < 1e-3})
    if len(faces) < 2:
        raise SystemExit("the board outline corners all sit on one z plane: %s" % faces)
    return (faces[0] + faces[-1]) / 2.0, (faces[0], faces[-1])


def rot_about_line(point, direction):
    """A 180 degree rotation about the line through `point` with direction `direction`: the rigid
    motion that turns a component from one face of the board to the other."""
    u = unit(direction)
    m = [[2 * u[i] * u[j] - (1.0 if i == j else 0.0) for j in range(3)] for i in range(3)]
    loc = [point[i] - sum(m[i][j] * point[j] for j in range(3)) for i in range(3)]
    return loc, [[m[i][k] for i in range(3)] for k in range(3)]


# ---------------------------------------------------------------- writing and checks


def flip_right(left_path, right_path, parts, zmid):
    """Write right_path: the left-hand assembly with every component pose composed with its own flip
    rotation.  Only placements change - no part geometry is negated, reflected or rebuilt."""
    text, ents = load_step(left_path)
    nxt, new_entities, edits, flipped, used = max(ents) + 1, [], [], 0, {}
    for lk, mat, _pts in occurrences(ents):
        ref = lk["name"]
        if ref not in parts or parts[ref]["lib"] not in MIRROR_X + LEAD_LINE + TWIN_FACE:
            continue                                      # the board solid, the M2 holes: untouched
        pid = lk["to"]
        if not ents[pid][2].startswith("AXIS2_PLACEMENT_3D"):
            raise SystemExit("placement #%d of %s is not an AXIS2_PLACEMENT_3D" % (pid, ref))
        if pid in used:
            raise SystemExit("placement #%d serves both %s and %s, so turning one would turn the "
                             "other too" % (pid, used[pid], ref))
        used[pid] = ref
        rot = rot_about_line(*step_line(flip_line(parts[ref], parts), zmid))
        loc, cols = compose(rot, mat)
        ids = []
        for kind, vec in (("CARTESIAN_POINT", loc), ("DIRECTION", cols[2]), ("DIRECTION", cols[0])):
            new_entities.append("#%d=%s('',(%s));" % (nxt, kind, ",".join(fmt(v) for v in vec)))
            ids.append(nxt)
            nxt += 1
        start, end = ents[pid][0], ents[pid][1]
        edits.append((start, end, "AXIS2_PLACEMENT_3D('',#%d,#%d,#%d)" % tuple(ids)))
        flipped += 1
    if not flipped:
        raise SystemExit("no component placements found in %s" % left_path)

    for start, end, body in sorted(edits, reverse=True):
        text = text[:start] + body + text[end:]
    anchor = text.rindex("ENDSEC;")                       # the DATA section's end, not the header's
    text = text[:anchor] + "\n".join(new_entities) + "\n" + text[anchor:]
    text = re.sub(r"FILE_NAME\('[^']*'", "FILE_NAME('%s'" % right_path.name, text, count=1)
    right_path.write_text(text)
    return flipped


def same(a, b, tol=1e-4):
    """Placements are written to six decimal places, so a round trip is only that accurate."""
    return max(abs(x - y) for x, y in zip(a, b)) <= tol


def pose_matches(want, got, tol=1e-4):
    return same(want[0], got[0], tol) and all(same(want[1][i], got[1][i], tol) for i in range(3))


def footprint_pose(part, frame):
    """A component's pose in the frame of the footprint it is mounted on: the STEP frame negates the
    board's y, then the footprint's own rotation is undone.  Identical components on identical
    footprints have the same pose here whatever rotation those footprints carry on the board."""
    loc, cols = frame

    def turn(v, at_origin):
        x, y = v[0], -v[1]
        if at_origin:
            x, y = x - part["x"], y - part["y"]
        lx, ly = to_local(part["rot"], x, y)
        return [lx, ly, v[2]]

    return turn(loc, True), [turn(c, False) for c in cols]


def verify(right_path, left_path, parts, zmid):
    """Every component in the right-hand file must be the rotated copy of the same component in the
    left-hand one, the board must not have moved, turning a component twice must undo the flip, and
    every instance of a component type must sit the same way on its own footprint in both files."""
    boards, comps = {}, {}
    for tag, path in (("left", left_path), ("right", right_path)):
        _text, ents = load_step(path)
        for lk, mat, pts in occurrences(ents):
            if lk["name"] in parts and parts[lk["name"]]["lib"] in MIRROR_X + LEAD_LINE + TWIN_FACE:
                comps.setdefault(tag, []).append((lk["name"], lk["child"], lk["to"], mat, pts))
            else:
                boards.setdefault(tag, []).append((lk["name"], lk["child"], lk["to"], mat, pts))
    if len(comps.get("left", [])) != len(comps.get("right", [])):
        raise SystemExit("%s has %d component occurrences, %s has %d"
                         % (right_path, len(comps["right"]), left_path, len(comps["left"])))
    if sorted(n for n, _c, _t, _m, _p in comps["left"]) != sorted(n for n, _c, _t, _m, _p in comps["right"]):
        raise SystemExit("%s and %s hold different components" % (left_path, right_path))
    if len(boards["left"]) != len(boards["right"]):
        raise SystemExit("the board solid count changed between %s and %s" % (left_path, right_path))

    left_by_id = {to: mat for _n, _c, to, mat, _p in comps["left"]}
    for name, _c, _to, mat, _pts in boards["left"]:
        got = next((m for n, _c, _t, m, _p in boards["right"] if n == name), None)
        if got is None:
            raise SystemExit("%s lost the occurrence %s that %s has" % (right_path, name, left_path))
        if not pose_matches(mat, got):
            raise SystemExit("%s moved %s: %s at %s, %s at %s"
                             % (right_path, name, left_path, mat[0], right_path, got[0]))

    for name, _c, to, mat, _pts in comps["right"]:
        rot = rot_about_line(*step_line(flip_line(parts[name], parts), zmid))
        want = compose(rot, left_by_id[to])
        if not pose_matches(want, mat):
            raise SystemExit("%s in %s is not the rotated copy of it in %s" % (name, right_path, left_path))
        if not pose_matches(compose(rot, mat), left_by_id[to]):
            raise SystemExit("turning %s twice does not return its pose in %s" % (name, left_path))

    for tag in ("left", "right"):
        seen = {}
        for name, child, _to, mat, _pts in comps[tag]:
            part = parts[name]
            pose = footprint_pose(part, mat)
            first = seen.setdefault((part["lib"], child), (name, pose))
            if not pose_matches(first[1], pose, 1e-3):
                raise SystemExit("%s: %s sits %s in its own footprint's frame, %s sits %s.  Every "
                                 "instance of one component sits the same way on its footprint, so a "
                                 "pose that depends on the footprint's rotation on the board means the "
                                 "flip line was mirrored in the board's y."
                                 % (tag, name, pose, first[0], first[1]))
    return comps


def sides(placed, zmid):
    """How many components have most of their points above the board's mid-plane, how many below."""
    out = {"above": 0, "below": 0}
    for _n, _c, _to, _mat, pts in placed:
        above = sum(1 for p in pts if p[2] > zmid)
        out["above" if above * 2 >= len(pts) else "below"] += 1
    return out


def dangling_references(path):
    """Every entity a hand-written STEP must still reference: a placement rewrite that dropped an id
    shows up here as a reference with no definition."""
    text, ents = load_step(path)
    return sorted({int(r) for r in REFS.findall(text.split("ENDSEC;")[0])} - set(ents))


def export_step(board_path, step_path):
    res = subprocess.run(["kicad-cli", "pcb", "export", "step", "--output", str(step_path),
                          "--force", str(board_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True)
    if not step_path.exists():
        print(res.stdout)
        sys.exit("STEP export failed for %s" % board_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    ap.add_argument("--out-dir", type=Path, default=STEP_DIR)
    ap.add_argument("--left", default="pcb_choc_left.step")
    ap.add_argument("--right", default="pcb_choc_right.step")
    args = ap.parse_args()

    board = args.board.resolve()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    left, right = out / args.left, out / args.right

    export_step(board, left)
    print("wrote %s (the board as designed)" % left)

    parts = board_parts(board)
    _text, ents = load_step(left)
    zmid, faces = slab_mid_plane(ents, parts)
    check_pad_sense(parts, ents, faces[0])
    worst = check_lines(parts)
    print("flip lines checked against the board copper: %s"
          % ", ".join("%s worst mounting error %.4f mm" % kv for kv in sorted(worst.items())))

    n = flip_right(left, right, parts, zmid)
    print("wrote %s (%d component poses turned over about a line in the board plane at z=%.4f; "
          "board, copper and outline untouched)" % (right, n, zmid))

    comps = verify(right, left, parts, zmid)
    for tag, path in (("left", left), ("right", right)):
        dead = dangling_references(path)
        if dead:
            raise SystemExit("%s references %d entities that the file does not define: %s"
                             % (path, len(dead), dead[:10]))
    print("board slab z %.3f..%.3f, mid-plane %.3f" % (faces[0], faces[1], zmid))
    print("components with most of their points above / below the mid-plane   left %s   right %s"
          % (sides(comps["left"], zmid), sides(comps["right"], zmid)))
    report(comps, parts, zmid)
    return 0


def report(comps, parts, zmid):
    """Show a few components in both files: the box their geometry fills, which face of the board it
    hangs on, and where it sits in the frame of its own footprint - the same numbers for every instance
    of a component, whatever rotation that footprint carries on the board."""
    def side(pts):
        return "above" if sum(1 for p in pts if p[2] > zmid) * 2 >= len(pts) else "below"

    for name in ("S16", "S26", "D11", "D26", "U1", "J1"):
        for i, (n, _c, _to, mat, pts) in enumerate(comps["left"]):
            if n != name:
                continue
            rmat, rpts = comps["right"][i][3], comps["right"][i][4]
            lb, rb = bbox(pts), bbox(rpts)
            print("  %-4s   left  x %7.2f..%7.2f z %6.2f..%6.2f %-6s, on its footprint at (%6.2f, %6.2f, %6.2f)"
                  % (name, lb[0], lb[3], lb[2], lb[5], side(pts), *footprint_pose(parts[name], mat)[0]))
            print("       right  x %7.2f..%7.2f z %6.2f..%6.2f %-6s, on its footprint at (%6.2f, %6.2f, %6.2f)"
                  % (rb[0], rb[3], rb[2], rb[5], side(rpts), *footprint_pose(parts[name], rmat)[0]))


if __name__ == "__main__":
    sys.exit(main())

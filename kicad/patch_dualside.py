#!/usr/bin/env python3
"""Turn the Choc board into a single board that can be built on either side.

The board is edited as s-expressions with the helpers from make_choc_variant.py:
pcbnew is not involved, so no board has to be open in KiCad.

  1. Every Choc switch footprint becomes silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_DualSide:
     socket clip holes on both sides of the board (the old footprint had them on one
     side only, which is what forced a second mirrored PCB) and a copy of each socket
     contact pad on the opposite copper face.  The new pads inherit the net of the pad
     they mirror, so the schematic connection is unchanged.
  2. The M2 mounting holes become drilled NPTH pads rather than Edge.Cuts outline
     circles, and slide off any copper the mirrored pads now reach.
  3. --wipe-routes drops the existing tracks and vias: mirrored pads and mirrored socket
     holes change what a legal route looks like, so choc_autoroute.py re-routes after it.

Order in the pipeline: make_choc_variant.py (board from the MX design) ->
patch_dualside.py -> choc_autoroute.py -> choc_pour.py -> choc_stitch.py -> DRC.

    python3 patch_dualside.py --wipe-routes   # patch the board in place
    python3 patch_dualside.py --check         # report clearances, write nothing

Clearance report: copper pads and tracks against drilled holes and the board edge, over
the netlist patch_dualside.py produced.  Zone fills are not measured; the zone filler
honors the netclass clearance on its own.
"""
import argparse
import copy
import math
import re
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_choc_variant import dump, kid, kids, num, parse  # noqa: E402

OLD_FP = "silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_Hybrid"
NEW_FP = "silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_DualSide"
NEW_FP_FILE = HERE / "silakka54_choc.pretty" / "SW_Kailh_Choc_V1V2_HotSwap_DualSide.kicad_mod"
BOARD = HERE / "silakka54-choc.kicad_pcb"

M2_HOLE_LIB = "own:M2_hole"
M2_PAD_NAME = "1"
M2_DRILL = 2.2           # M2 clearance hole
M2_PAD = 2.2             # equals the drill: a bare hole, as the outline circle was

# Mirrored contact pads: name of the B.Cu pad in the old footprint -> the footprint
# library's mirrored counterpart geometry (from SW_Kailh_Choc_V1V2_HotSwap_DualSide).
# The board footprint is placed with no rotation, so footprint coordinates add straight
# onto the board coordinates.
CLEAR_TARGET = 0.2       # KiCad netclass clearance: copper to hole wall

BOARDS = (BOARD,)


# ---------------------------------------------------------------- patching

def load_footprint_library(path):
    """Footprint library file as a list of (name, node).  Handles multi-line files."""
    text = path.read_text()
    out, depth, start = [], 0, None
    for i, ch in enumerate(text):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and start is not None:
                node = parse(text[start:i + 1])[0]
                if node[0] == "footprint":
                    out.append((node[1].strip('"'), node))
                start = None
    return out


def net_of(pad):
    """Net name of a pad, or None when the pad is unnetted.

    This board names nets without a code: (net "COL3").
    """
    n = kid(pad, "net")
    if not n:
        return None
    return (n[1] if len(n) == 2 else n[2]).strip('"')


def swap_to_dual_side(fp, template):
    """Swap one Choc switch footprint for the dual-sided one, keeping nets.

    Returns the list of pad names whose mirrored copy gained a net.
    """

    new = ["footprint", '"%s"' % NEW_FP]
    new.append(["layer", kid(fp, "layer")[1]])
    new.append(list(kid(fp, "uuid")))
    new.append(list(kid(fp, "at")))
    for node in fp[1:]:                      # reference, value, hide flags, positions
        if isinstance(node, list) and node[0] == "property":
            new.append(copy.deepcopy(node))
    for node in template[1:]:                # pads, holes, artwork, 3D models of the library part
        if isinstance(node, list) and node[0] not in ("layer", "property", "uuid", "at"):
            new.append(copy.deepcopy(node))

    # Nets of the pads that already exist in the board footprint.
    nets = {}
    for pad in kids(fp, "pad"):
        name = net_of(pad)
        if name is not None:
            nets[pad[1]] = name
    mirrored = []
    # Every library pad whose name carries a net on this footprint gets that net, on
    # both copper faces.  Unnamed pads stay unnetted: they are the clip holes.
    for node in new:
        if isinstance(node, list) and node[0] == "pad" and node[1] in nets:
            if kid(node, "net") is None:
                node.append(["net", '"%s"' % nets[node[1]]])
                if "F.Cu" in " ".join(kid(node, "layers")[1:]):
                    mirrored.append(node[1])
    new.append(["uuid", '"%s"' % uuid.uuid4()])
    return new, mirrored


def m2_holes_to_pads(tree, drill=M2_DRILL, pad=M2_PAD):
    """Drilled NPTH pads in place of the Edge.Cuts circles of each M2_hole footprint.

    The footprint circle on Edge.Cuts made the mounting hole a milled hole in the board
    outline; a drilled NPTH is the same physical hole with a drill-file entry, and it
    does not care which side the board is assembled on.  The copper size equals the
    drill: the hole stays bare, exactly as before.
    """
    changed = 0
    for i, node in enumerate(tree):
        if not (isinstance(node, list) and node[0] == "footprint"):
            continue
        if node[1].strip('"') != M2_HOLE_LIB:
            continue
        new = ["footprint", node[1]]
        for tag in node[2:]:
            if not isinstance(tag, list):
                new.append(tag)
                continue
            if tag[0] == "attr":
                continue
            if tag[0] in ("fp_circle", "fp_poly", "fp_arc", "fp_line"):
                lay = kid(tag, "layer")
                if lay and "Edge.Cuts" in lay[1]:
                    continue
            new.append(copy.deepcopy(tag))
        new.append(["attr", "exclude_from_bom", "exclude_from_pos_files"])
        new.append([
            "pad", '"%s"' % M2_PAD_NAME, "np_thru_hole", "circle",
            ["at", "0", "0"],
            ["size", num(pad), num(pad)],
            ["drill", num(drill)],
            ["layers", '"*.Cu"', '"*.Mask"'],
            ["uuid", '"%s"' % uuid.uuid4()],
        ])
        tree[i] = new
        changed += 1
    return changed


def relax_m2_holes(tree, need=0.3, steps=8):
    """Slide the drilled mounting holes clear of copper they landed on.

    The mirrored socket pads reach further than the old footprint's did, and one M2 hole
    sits where a mirrored pad now is.  The board generator does the same thing for the
    holes that were Edge.Cuts circles (make_choc_variant.relax_cutouts).
    """
    moved = 0
    for _ in range(steps):
        holes = []
        for fp in [n for n in tree if isinstance(n, list) and n and n[0] == "footprint"
                   and n[1].strip('"') == M2_HOLE_LIB]:
            holes += [(fp, pad) for pad in kids(fp, "pad")]
        if not holes:
            return moved
        copper = copper_shapes(tree)
        hit = None
        for fp, pad in holes:
            at = kid(fp, "at")
            hx, hy = float(at[1]), float(at[2])
            hr = float(kid(pad, "drill")[1]) / 2.0
            hole = circle_poly(hx, hy, hr)
            key = (kid(fp, "uuid")[1], pad[1])
            for poly, what, ckey, net in copper:
                if what == "track":
                    continue        # a track can be re-routed; a mounting hole moves only a little
                if ckey is not None and ckey[0] == key[0]:
                    continue
                d = poly_dist(poly, hole)
                if d < need and (hit is None or d < hit[0]):
                    cx = sum(p[0] for p in poly) / len(poly)
                    cy = sum(p[1] for p in poly) / len(poly)
                    hit = (d, fp, hx, hy, cx, cy)
        if hit is None:
            return moved
        d, fp, hx, hy, cx, cy = hit
        dx, dy = hx - cx, hy - cy
        n = math.hypot(dx, dy) or 1.0
        push = (need - d) + 0.05
        at = kid(fp, "at")
        at[1] = num(hx + dx / n * push)
        at[2] = num(hy + dy / n * push)
        moved += 1
    return moved


def wipe_routes(tree):
    """Drop every track and via: the mirrored pads and holes change what a legal route looks like."""
    keep = [n for n in tree if not (isinstance(n, list) and n and n[0] in ("segment", "via"))]
    removed = len(tree) - len(keep)
    tree[:] = keep
    return removed


# ---------------------------------------------------------------- clearance check

def _tokenize(text):
    return re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^ \t\n\r()]+', text)


def circle_poly(cx, cy, r, n=64):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def rect_poly(cx, cy, w, h, rot=0.0):
    hw, hh = w / 2.0, h / 2.0
    pts = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    out = []
    for x, y in pts:
        if rot:
            x, y = x * math.cos(math.radians(rot)) - y * math.sin(math.radians(rot)), \
                   x * math.sin(math.radians(rot)) + y * math.cos(math.radians(rot))
        out.append((cx + x, cy + y))
    return out


def chamfered_rect(cx, cy, w, h, ratio, rot=0.0):
    """Round-rectangular pad outline: straight edges with chamfered corners, like KiCad."""
    if not ratio or ratio <= 0:
        return rect_poly(cx, cy, w, h, rot)
    c = min(w, h) * ratio / 2.0
    hw, hh = w / 2.0 - c, h / 2.0 - c
    poly = []
    corners = ((hw, hh, 0.0), (-hw, hh, math.pi / 2), (-hw, -hh, math.pi), (hw, -hh, 3 * math.pi / 2))
    for cx_, cy_, a0 in corners:
        for k in range(9):
            a = a0 + k * (math.pi / 2) / 8.0
            poly.append((cx + cx_ + c * math.cos(a), cy + cy_ + c * math.sin(a)))
    if rot:
        out = []
        for x, y in poly:
            dx, dy = x - cx, y - cy
            out.append((cx + dx * math.cos(math.radians(rot)) - dy * math.sin(math.radians(rot)),
                        cy + dx * math.sin(math.radians(rot)) + dy * math.cos(math.radians(rot))))
        poly = out
    return poly


def shape_poly(fp, pad):
    """Absolute board outline of a pad, as a polygon."""
    at = kid(fp, "at")
    X, Y = float(at[1]), float(at[2])
    R = float(at[3]) if len(at) > 3 else 0.0
    pad_at = kid(pad, "at") or ["at", "0", "0"]
    px, py = float(pad_at[1]), float(pad_at[2])
    pr = float(pad_at[3]) if len(pad_at) > 3 else 0.0
    size = kid(pad, "size")
    w, h = float(size[1]), float(size[2])
    shape = pad[3]
    rr = kid(pad, "roundrect_rratio")
    rr = float(rr[1]) if rr else 0.0
    if shape == "circle" or (shape == "rect" and abs(w - h) < 1e-6 and pad[2] in ("np_thru_hole", "thru_hole")):
        return circle_poly(px, py, max(w, h) / 2.0)
    if shape == "roundrect" or (shape == "trapezoid" and rr):
        return chamfered_rect(px, py, w, h, rr or 0.25)
    return rect_poly(px, py, w, h)


def to_board(fp, pts):
    at = kid(fp, "at")
    X, Y = float(at[1]), float(at[2])
    R = math.radians(float(at[3]) if len(at) > 3 else 0.0)
    out = []
    for x, y in pts:
        out.append((X + x * math.cos(R) - y * math.sin(R), Y + x * math.sin(R) + y * math.cos(R)))
    return out


def seg_dist(p, q, r):
    """Distance from point p to segment qr."""
    vx, vy = q[0] - r[0], q[1] - r[1]
    wx, wy = p[0] - r[0], p[1] - r[1]
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, (wx * vx + wy * vy) / L2))
    dx, dy = wx - t * vx, wy - t * vy
    return math.hypot(dx, dy)


def poly_dist(a, b):
    """Minimum distance between two polygons (0 when one is inside the other)."""
    ax0 = min(p[0] for p in a)
    ax1 = max(p[0] for p in a)
    ay0 = min(p[1] for p in a)
    ay1 = max(p[1] for p in a)
    bx0 = min(p[0] for p in b)
    bx1 = max(p[0] for p in b)
    by0 = min(p[1] for p in b)
    by1 = max(p[1] for p in b)
    gap = max(ax0 - bx1, bx0 - ax1, 0.0), max(ay0 - by1, by0 - ay1, 0.0)
    if max(gap) > 2.0:                      # nothing interesting closer than that
        return max(gap)
    inside_a, inside_b = _inside(a, b[0]), _inside(b, a[0])
    if inside_a or inside_b:
        return 0.0
    best = float("inf")
    na, nb = len(a), len(b)
    for i in range(na):
        p, q = a[i], a[(i + 1) % na]
        for j in range(nb):
            r, s = b[j], b[(j + 1) % nb]
            best = min(best, seg_dist(p, r, s), seg_dist(q, r, s), seg_dist(r, p, q), seg_dist(s, p, q))
    return best


def _inside(poly, pt):
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > pt[1]) != (y2 > pt[1]):
            xint = x1 + (pt[1] - y1) * (x2 - x1) / (y2 - y1)
            if xint > pt[0]:
                c = not c
    return c


def drilled_holes(tree):
    """(x, y, drill radius, label, footprint uuid) for every drilled hole on the board."""
    holes = []
    for fp in [n for n in tree if isinstance(n, list) and n and n[0] == "footprint"]:
        for pad in kids(fp, "pad"):
            if pad[2] not in ("thru_hole", "np_thru_hole"):
                continue
            d = kid(pad, "drill")
            if not d:
                continue
            dr = min(float(t) for t in d[1:] if not isinstance(t, list))
            pts = to_board(fp, shape_poly(fp, pad))
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            holes.append((cx, cy, dr / 2.0, "%s %s" % (fp[1].strip('"'), pad[1]),
                          (kid(fp, "uuid")[1], pad[1]), net_of(pad)))
    return holes


def copper_shapes(tree):
    out = []
    for fp in [n for n in tree if isinstance(n, list) and n and n[0] == "footprint"]:
        uid = kid(fp, "uuid")[1]
        for pad in kids(fp, "pad"):
            layers = " ".join(kid(pad, "layers")[1:]).strip('"')
            if "Cu" not in layers:
                continue
            out.append((to_board(fp, shape_poly(fp, pad)),
                        "%s %s %s" % (fp[1].strip('"').split(":")[-1], pad[1], layers.split()[0]),
                        (uid, pad[1]), net_of(pad)))
    for seg in kids(tree, "segment"):
        a = kid(seg, "start")
        b = kid(seg, "end")
        w = kid(seg, "width")
        half = float(w[1]) / 2.0 if w else 0.1
        x1, y1 = float(a[1]), float(a[2])
        x2, y2 = float(b[1]), float(b[2])
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / n * half, dx / n * half
        poly = [(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)]
        out.append((poly, "track", None, net_of(seg)))
    return out


def edge_polygon(tree):
    for g in kids(tree, "gr_poly"):
        if kid(g, "layer") and "Edge.Cuts" in kid(g, "layer")[1]:
            return [(float(x[1]), float(x[2])) for x in kids(kid(g, "pts"), "xy")]
    return None


def boundary_dist(a, b):
    """Distance between the outlines of two polygons, with no inside test."""
    ax0, ax1 = min(p[0] for p in a), max(p[0] for p in a)
    ay0, ay1 = min(p[1] for p in a), max(p[1] for p in a)
    bx0, bx1 = min(p[0] for p in b), max(p[0] for p in b)
    by0, by1 = min(p[1] for p in b), max(p[1] for p in b)
    lo = max(ax0 - bx1, bx0 - ax1, ay0 - by1, by0 - ay1)
    if lo > 2.0:
        return lo
    best = float("inf")
    na, nb = len(a), len(b)
    for i in range(na):
        p, q = a[i], a[(i + 1) % na]
        for j in range(nb):
            r, s = b[j], b[(j + 1) % nb]
            best = min(best, seg_dist(p, r, s), seg_dist(q, r, s), seg_dist(r, p, q), seg_dist(s, p, q))
    return best


def check(tree, clear=CLEAR_TARGET):
    """Clearance problems in the patched netlist.

    Copper on its own hole (a track feeding a pad) and anything sharing a net are
    skipped: only copper that belongs to another net, or to an unnetted hole, is
    measured.  That is the interesting case for the mirrored socket holes, which sit
    where the old board had nothing.
    """
    holes = drilled_holes(tree)
    copper = copper_shapes(tree)
    edge = edge_polygon(tree)
    problems = []
    for poly, what, key, net in copper:
        for cx, cy, hr, src, hkey, hnet in holes:
            if key == hkey or (net and hnet and net == hnet):
                continue
            d = poly_dist(poly, circle_poly(cx, cy, hr))
            if d < clear:
                problems.append(("copper-hole", what, src, d))
        if edge:
            d = boundary_dist(poly, edge)
            if d < 0.2:
                problems.append(("copper-edge", what, "Edge.Cuts", d))
    for cx, cy, hr, src, _, _ in holes:
        if edge:
            d = boundary_dist(circle_poly(cx, cy, hr), edge)
            if d < 0.25:
                problems.append(("hole-edge", src, "Edge.Cuts", d))
    return holes, copper, problems


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=str(BOARD))
    ap.add_argument("--footprint", default=str(NEW_FP_FILE))
    ap.add_argument("--check", action="store_true", help="only report clearances")
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--wipe-routes", action="store_true",
                    help="remove existing tracks and vias so choc_autoroute.py starts clean")
    ap.add_argument("--drill", type=float, default=M2_DRILL)
    ap.add_argument("--pad", type=float, default=M2_PAD)
    args = ap.parse_args()

    board = Path(args.board)
    tree = parse(board.read_text())[0]
    lib = dict(load_footprint_library(Path(args.footprint)))
    want = NEW_FP.split(":")[-1]
    if want not in lib:
        raise SystemExit("%s has no %s" % (args.footprint, want))
    template = lib[want]

    swapped = 0
    mirrored = 0
    for i, node in enumerate(tree):
        if not (isinstance(node, list) and node[0] == "footprint"):
            continue
        if node[1].strip('"') not in (OLD_FP, NEW_FP):
            continue
        netted = {pad[1] for pad in kids(node, "pad") if net_of(pad) is not None}
        new, mir = swap_to_dual_side(node, template)
        missing = sorted(p for p in netted if p not in {q[1] for q in kids(new, "pad") if kid(q, "net")})
        if missing:
            raise SystemExit("new footprint does not carry nets for pads %s" % ", ".join(missing))
        tree[i] = new
        swapped += 1
        mirrored += len(mir)
    holes_m2 = m2_holes_to_pads(tree, args.drill, args.pad)
    nudged = relax_m2_holes(tree) if holes_m2 else 0
    wiped = wipe_routes(tree) if args.wipe_routes else 0

    holes, copper, problems = check(tree)
    print("switch footprints swapped: %d   mirrored contact pads: %d" % (swapped, mirrored))
    print("M2 holes converted to drilled NPTH pads: %d   nudged clear of copper: %d" % (holes_m2, nudged))
    if args.wipe_routes:
        print("existing tracks and vias removed for a fresh route: %d" % wiped)
    print("drilled holes: %d   copper shapes checked: %d" % (len(holes), len(copper)))
    near = sorted(problems, key=lambda p: p[3])
    for kind, a, b, d in near[:20]:
        print("  %-12s %-46s %-22s %.3f mm" % (kind, a, b, d))
    if len(near) > 20:
        print("  ... %d more (clearance report of the patched netlist)" % (len(near) - 20))

    if args.check:
        return 0
    if problems and not args.no_check:
        print("clearance violations present; nothing written (use --no-check to write anyway)")
        return 1
    board.write_text(dump(tree) + "\n")
    print("wrote %s" % board)
    return 0


if __name__ == "__main__":
    sys.exit(main())

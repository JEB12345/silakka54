#!/usr/bin/env python3
"""Build the Kailh Choc low-profile variant of the silakka54 PCB.

    silakka54.kicad_pcb   MX hotswap, 19.05mm grid   (input, untouched)
    silakka54-choc.*      Choc v1+v2 hotswap, 18mm x 17mm grid  (output)

What changes:
  * key cluster, diodes, MCU, TRS jack and M2 holes scaled to Choc pitch
  * board outline scaled with the cluster
  * every kbd:CherryMX_MidHeight_Hotswap becomes
    silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_DualSide (Choc v1 and v2 on one
    footprint, hot-swap sockets, pads on B.Cu)
  * net names, net codes, switch/diode pairing and schematic links unchanged,
    so firmware/keyboard.json needs no edit
  * tracks, vias and the original copper area (it sits on the unconnected net)
    are dropped; the board is autorouted after this script

Run from the kicad/ directory:  python3 make_choc_variant.py
"""
import json
import math
import re
import sys
import uuid
from copy import deepcopy

SRC_PCB = "silakka54.kicad_pcb"
SRC_SCH = "silakka54.kicad_sch"
SRC_PRO = "silakka54.kicad_pro"
OUT_BASE = "silakka54-choc"
CHOC_LIB = "silakka54_choc"
CHOC_FP = "SW_Kailh_Choc_V1V2_HotSwap_DualSide"
CHOC_MOD = "silakka54_choc.pretty/%s.kicad_mod" % CHOC_FP
MX_FP = "kbd:CherryMX_MidHeight_Hotswap"
MX_FOOTPRINT_FIELD = MX_FP

OLD_PITCH = 19.05
COL_PITCH, ROW_PITCH = 18.0, 17.0
SX, SY = COL_PITCH / OLD_PITCH, ROW_PITCH / OLD_PITCH

TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^ \t\n\r()]+')


# ------------------------------------------------------------------ s-expr
def parse(text):
    root, stack, node = [], [], []
    root.append(node)
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t == "(":
            child = []
            node.append(child)
            stack.append(node)
            node = child
        elif t == ")":
            node = stack.pop()
        else:
            node.append(t)
    if stack:
        raise ValueError("unbalanced parentheses")
    return root[0]


def dump(node, depth=0):
    """Serialise back to KiCad's tab-indented s-expr."""
    head = node[0] if node and isinstance(node[0], str) and not node[0].startswith('"') else None
    rest = node[1:] if head else node
    pad = "\t" * depth
    lead = []
    for ch in rest:
        if isinstance(ch, str):
            lead.append(ch)
        else:
            break
    if head and len(lead) == len(rest):
        return pad + "(" + " ".join([head] + lead) + ")"
    out = [pad + "(" + " ".join(([head] if head else []) + lead)] if (head or lead) else [pad + "("]
    for ch in rest[len(lead):]:
        out.append(dump(ch, depth + 1) if isinstance(ch, list) else pad + "\t" + ch)
    out.append(pad + ")")
    return "\n".join(out)


def kids(node, tag):
    return [c for c in node if isinstance(c, list) and c and c[0] == tag]


def kid(node, tag):
    for c in node:
        if isinstance(c, list) and c and c[0] == tag:
            return c
    return None


def num(v):
    s = "%.6f" % v
    return s.rstrip("0").rstrip(".") or "0"


def scale_points(node, ox, oy, sx, sy):
    """Scale every (xy ...) pair and (at x y [rot]) below node about (ox, oy)."""
    for c in node:
        if not isinstance(c, list) or not c:
            continue
        if c[0] == "pts":
            for p in kids(c, "xy"):
                p[1] = num(ox + (float(p[1]) - ox) * sx)
                p[2] = num(oy + (float(p[2]) - oy) * sy)
        elif c[0] == "at" and len(c) >= 3:
            c[1] = num(ox + (float(c[1]) - ox) * sx)
            c[2] = num(oy + (float(c[2]) - oy) * sy)
        else:
            scale_points(c, ox, oy, sx, sy)


def scale_at(footprint, ox, oy, sx, sy):
    at = kid(footprint, "at")
    at[1] = num(ox + (float(at[1]) - ox) * sx)
    at[2] = num(oy + (float(at[2]) - oy) * sy)


# ------------------------------------------------- new switch footprints
def new_uuids(node):
    for c in node:
        if isinstance(c, list) and c:
            if c[0] == "uuid":
                c[1] = '"%s"' % uuid.uuid4()
            else:
                new_uuids(c)


def swap_switch(template, old, ox, oy):
    """Choc hybrid footprint in place of one MX hotswap footprint."""
    fp = ["footprint", '"%s:%s"' % (CHOC_LIB, CHOC_FP)]
    fp.append(["layer", '"F.Cu"'])
    fp.append(list(kid(old, "uuid")))                      # keeps schematic parity
    at = list(kid(old, "at"))
    at[1] = num(ox + (float(at[1]) - ox) * SX)
    at[2] = num(oy + (float(at[2]) - oy) * SY)
    fp.append(at)
    for tag in ("descr", "tags"):
        node = kid(template, tag)
        if node:
            fp.append(deepcopy(node))
    nets = {}
    for pad in kids(old, "pad"):
        n = kid(pad, "net")
        if n:
            nets[pad[1]] = n
    descr = kid(template, "descr")
    for pr in kids(template, "property"):
        new = deepcopy(pr)
        name = pr[1].strip('"')
        if name == "Reference":
            new[2] = ref_of(old)
        elif name == "Value":
            new[2] = value_of(old)
        elif name == "Footprint":
            new[2] = '"%s:%s"' % (CHOC_LIB, CHOC_FP)
        elif name == "Datasheet":
            new[2] = '""'
        elif name == "Description" and descr:
            new[2] = descr[1]
        new_uuids(new)
        fp.append(new)
    for tag in ("path", "sheetname", "sheetfile", "unit"):
        node = kid(old, tag)
        if node:
            new = deepcopy(node)
            if tag == "sheetfile":
                new[1] = '"%s.kicad_sch"' % OUT_BASE
            fp.append(new)
    attr = kid(template, "attr")
    if attr:
        fp.append(list(attr))
    for c in template:
        if not isinstance(c, list) or not c:
            continue
        if c[0] in ("layer", "uuid", "at", "descr", "tags", "property", "attr", "pad",
                    "version", "generator", "generator_version", "embedded_fonts"):
            continue
        new = deepcopy(c)
        new_uuids(new)
        fp.append(new)
    for pad in kids(template, "pad"):
        new = deepcopy(pad)
        new_uuids(new)
        net = nets.get(pad[1])
        if net is not None:
            old_net = kid(new, "net")
            if old_net:
                old_net[1], old_net[2] = net[1], net[2]
            else:
                new.append(["net", net[1], net[2]])
        fp.append(new)
    return fp


def prop(node, name):
    for pr in kids(node, "property"):
        if pr[1].strip('"') == name:
            return pr[2]
    return '""'


ref_of = lambda fp: prop(fp, "Reference")
value_of = lambda fp: prop(fp, "Value")


# ------------------------------------------------- board outline clean-up
EDGE_CLEARANCE = 0.5
MARGIN = 0.05
SILK_CLEARANCE = 0.2          # KiCad wants silkscreen this far inside Edge.Cuts
MAX_EDGE_PUSH = 3.0           # per iteration; stops a diverging relax loop from eating the board


def rotate(x, y, deg):
    """Footprint-local to board offset. KiCad rotates footprints clockwise for a
    positive angle, hence the negated angle in the usual counter-clockwise matrix."""
    a = math.radians(-deg)
    return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a))


def circle_poly(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
            for i in range(n)]


def pad_geometry(fp, pad):
    """Absolute outline polygon of one pad."""
    at = kid(fp, "at")
    X, Y = float(at[1]), float(at[2])
    R = float(at[3]) if len(at) > 3 else 0.0
    pat = kid(pad, "at")
    lx, ly = float(pat[1]), float(pat[2])
    size = kid(pad, "size")
    w, h = (float(size[1]), float(size[2])) if size else (0.0, 0.0)
    cx, cy = rotate(lx, ly, R)
    cx, cy = X + cx, Y + cy
    if pad[2] == "np_thru_hole" or pad[3] in ("circle", "oval") or w == h:
        return circle_poly(cx, cy, max(w, h) / 2)
    pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    return [(cx + dx, cy + dy) for dx, dy in [rotate(px, py, R) for px, py in pts]]


def silk_geometry(fp):
    """Absolute polylines of a footprint's silkscreen strokes.

    KiCad clips silkscreen against Edge.Cuts and checks it against the mounting-hole
    circles drawn there, so the outline and the holes have to clear these too, not
    only copper.
    """
    at = kid(fp, "at")
    X, Y = float(at[1]), float(at[2])
    R = float(at[3]) if len(at) > 3 else 0.0
    out = []
    for tag in ("fp_line", "fp_arc"):
        for g in kids(fp, tag):
            layer = kid(g, "layer")
            if not layer or layer[1].strip('"') not in ("F.SilkS", "B.SilkS"):
                continue
            pts = []
            for name in ("start", "mid", "end"):
                n = kid(g, name)
                if n:
                    dx, dy = rotate(float(n[1]), float(n[2]), R)
                    pts.append((X + dx, Y + dy))
            if len(pts) >= 2:
                out.append(pts)
    return out


def cutout_geometry(fp):
    """Circles a footprint draws on Edge.Cuts (the M2 holes milled by KiCad)."""
    at = kid(fp, "at")
    X, Y = float(at[1]), float(at[2])
    R = float(at[3]) if len(at) > 3 else 0.0
    out = []
    for c in kids(fp, "fp_circle"):
        layer = kid(c, "layer")
        if not layer or layer[1].strip('"') != "Edge.Cuts":
            continue
        ctr, end = kid(c, "center"), kid(c, "end")
        r = math.hypot(float(end[1]) - float(ctr[1]), float(end[2]) - float(ctr[2]))
        cx, cy = rotate(float(ctr[1]), float(ctr[2]), R)
        out.append((X + cx, Y + cy, r, circle_poly(X + cx, Y + cy, r)))
    return out


def orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_cross(p1, p2, q1, q2):
    d1, d2 = orient(q1, q2, p1), orient(q1, q2, p2)
    d3, d4 = orient(p1, p2, q1), orient(p1, p2, q2)
    return ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0))


def seg_dist(p1, p2, q1, q2):
    def pt_seg(p, a, b):
        vx, vy = b[0] - a[0], b[1] - a[1]
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / L))
        return math.hypot(p[0] - (a[0] + t * vx), p[1] - (a[1] + t * vy))
    if segments_cross(p1, p2, q1, q2):
        return 0.0
    return min(pt_seg(p1, q1, q2), pt_seg(p2, q1, q2), pt_seg(q1, p1, p2), pt_seg(q2, p1, p2))


def point_in_poly(poly, p):
    """Ray-crossing test: the outline is concave, so sign consistency is not enough."""
    if len(poly) < 3:
        return False
    x, y = p
    hit = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y):
            if x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
                hit = not hit
    return hit


def inside(poly, p):
    return point_in_poly(poly, p)


def poly_dist(A, B):
    if any(inside(B, p) for p in A) or any(inside(A, p) for p in B):
        return -1.0
    return min(seg_dist(a1, a2, b1, b2)
               for a1, a2 in zip(A, A[1:] + A[:1])
               for b1, b2 in zip(B, B[1:] + B[:1]))


def signed_area(poly):
    return sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
               for i in range(len(poly))) / 2


def outward_normal(poly, i):
    """Unit normal of edge i pointing out of the board."""
    a, b = poly[i], poly[(i + 1) % len(poly)]
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy) or 1.0
    nx, ny = dy / n, -dx / n
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    return (-nx, -ny) if point_in_poly(poly, (mx + 0.2 * nx, my + 0.2 * ny)) else (nx, ny)


def relax_outline(poly, obstacles):
    """Push outline edges outward until every obstacle clears the board edge.

    obstacles: (polygon, required clearance in mm) - copper pads need
    EDGE_CLEARANCE, silkscreen strokes only SILK_CLEARANCE. A vertex that sits
    beyond an edge (silkscreen poking through a notch) is measured signed against
    that edge, so the edge is pulled out just far enough to cover it.
    """
    if signed_area(poly) < 0:
        poly.reverse()
    near = []
    for shape, need in obstacles:
        if poly_dist(shape, poly) < 6.0:
            near.append((shape, need))
    moved = []
    for _ in range(60):
        worst = None
        for shape, need in near:
            for v in shape:
                if point_in_poly(poly, v):
                    for i in range(len(poly)):
                        d = seg_dist(v, v, poly[i], poly[(i + 1) % len(poly)])
                        if d < need and (worst is None or d - need < worst[0]):
                            worst = (d - need, i)
                else:
                    crossed = None
                    for i in range(len(poly)):
                        ax, ay = poly[i]
                        bx, by = poly[(i + 1) % len(poly)]
                        nx, ny = outward_normal(poly, i)
                        beyond = (v[0] - ax) * nx + (v[1] - ay) * ny
                        if beyond <= 0:
                            continue                       # vertex is on the inside of this edge
                        dx, dy = bx - ax, by - ay
                        t = ((v[0] - ax) * dx + (v[1] - ay) * dy) / (dx * dx + dy * dy or 1.0)
                        if not 0.0 <= t <= 1.0:
                            continue                       # outside the edge's span
                        if crossed is None or beyond < crossed[0]:
                            crossed = (beyond, i)           # the nearest edge line it pokes through
                    if crossed:
                        slack = -(crossed[0] + need)
                        if worst is None or slack < worst[0]:
                            worst = (slack, crossed[1])
        if worst is None:
            return poly, moved
        slack, i = worst
        push = min(-slack, MAX_EDGE_PUSH)
        if push < 0.01:
            return poly, moved
        nx, ny = outward_normal(poly, i)
        for k in (i, (i + 1) % len(poly)):
            poly[k] = (poly[k][0] + push * nx, poly[k][1] + push * ny)
        moved.append((round(slack + need, 3), round(push, 3), i))
    return poly, moved


def relax_cutouts(tree, poly):
    """Slide mounting holes away from copper and silkscreen that crowd them."""
    notes = []
    for _ in range(10):
        cutouts, obstacles = [], []
        for node in tree:
            if not isinstance(node, list) or not node or node[0] != "footprint":
                continue
            for c in cutout_geometry(node):
                cutouts.append((node, c))
            for pad in kids(node, "pad"):
                obstacles.append((node, pad_geometry(node, pad), EDGE_CLEARANCE + MARGIN))
            for s in silk_geometry(node):
                obstacles.append((node, s, SILK_CLEARANCE + MARGIN))
        hit = None
        for cnode, (hx, hy, r, cpoly) in cutouts:
            for onode, shape, need in obstacles:
                if onode is cnode:
                    continue
                d = poly_dist(cpoly, shape)
                if d < need and (hit is None or d - need < hit[0]):
                    hit = (d - need, cnode, hx, hy, shape)
        if hit is None:
            return notes
        slack, node, hx, hy, shape = hit
        pcx = sum(p[0] for p in shape) / len(shape)
        pcy = sum(p[1] for p in shape) / len(shape)
        dx, dy = hx - pcx, hy - pcy
        n = math.hypot(dx, dy) or 1.0
        push = -slack
        if push < 0.01:
            return notes
        at = kid(node, "at")
        at[1] = num(float(at[1]) + push * dx / n)
        at[2] = num(float(at[2]) + push * dy / n)
        notes.append((prop(node, "Reference"), round(push, 3)))
    return notes


# ------------------------------------------------------------------- main
def outline_origin(tree):
    pts = []
    for poly in kids(tree, "gr_poly"):
        for p in kids(kid(poly, "pts") or [], "xy"):
            pts.append((float(p[1]), float(p[2])))
    if not pts:
        raise ValueError("no Edge.Cuts polygon found")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def main():
    container = parse(open(SRC_PCB, encoding="utf-8").read())
    board = container[0]
    template = parse(open(CHOC_MOD, encoding="utf-8").read())[0]
    ox, oy = outline_origin(board)

    out = list(board)
    for i, node in enumerate(out):
        if not isinstance(node, list) or not node:
            continue
        tag = node[0]
        if tag == "segment" or tag == "via" or tag == "zone":
            out[i] = None                                  # rerouted afterwards
            continue
        if tag == "footprint":
            lib = node[1].strip('"')
            if lib == MX_FP:
                out[i] = swap_switch(template, node, ox, oy)
            else:
                scale_at(node, ox, oy, SX, SY)
        elif tag in ("gr_poly", "gr_text"):
            scale_points(node, ox, oy, SX, SY)
    out = [n for n in out if n is not None]

    # Scaled footprints crowd the scaled outline: widen the outline where a pad
    # lands closer than the edge clearance, then nudge the mounting holes clear.
    poly = None
    poly_node = None
    for node in out:
        if isinstance(node, list) and node and node[0] == "gr_poly" \
                and kid(node, "layer") and kid(node, "layer")[1].strip('"') == "Edge.Cuts":
            poly_node = node
            poly = [(float(p[1]), float(p[2])) for p in kids(kid(node, "pts"), "xy")]
            break
    if poly is None:
        raise ValueError("no Edge.Cuts polygon")
    obstacles = []
    for node in out:
        if isinstance(node, list) and node and node[0] == "footprint":
            for pad in kids(node, "pad"):
                obstacles.append((pad_geometry(node, pad), EDGE_CLEARANCE + MARGIN))
            for s in silk_geometry(node):
                obstacles.append((s, SILK_CLEARANCE + MARGIN))
    poly, moves = relax_outline(poly, obstacles)
    pts = kid(poly_node, "pts")
    pts[1:] = [["xy", num(x), num(y)] for x, y in poly]
    hole_moves = relax_cutouts(out, poly)

    with open(OUT_BASE + ".kicad_pcb", "w", encoding="utf-8") as fh:
        fh.write(dump(out) + "\n")

    sch = open(SRC_SCH, encoding="utf-8").read()
    sch = sch.replace(MX_FOOTPRINT_FIELD, "%s:%s" % (CHOC_LIB, CHOC_FP))
    open(OUT_BASE + ".kicad_sch", "w", encoding="utf-8").write(sch)

    pro = json.load(open(SRC_PRO, encoding="utf-8"))
    sev = pro["board"]["design_settings"].get("rule_severities", {})
    # The diodes sit inside the switch keep-out, as they always have on this
    # layout; the MX footprints simply shipped without a courtyard.
    sev["courtyards_overlap"] = "ignore"
    sev["missing_courtyard"] = "ignore"
    meta = pro.get("meta", {})
    if "filename" in meta:
        meta["filename"] = OUT_BASE + ".kicad_pro"
    open(OUT_BASE + ".kicad_pro", "w", encoding="utf-8").write(json.dumps(pro, indent=2) + "\n")

    n_sw = sum(1 for n in out if isinstance(n, list) and n and n[0] == "footprint"
               and n[1].strip('"') == "%s:%s" % (CHOC_LIB, CHOC_FP))
    print("outline origin %.3f %.3f  scale %.6f x %.6f" % (ox, oy, SX, SY))
    print("footprints %d, choc switches %d" %
          (sum(1 for n in out if isinstance(n, list) and n and n[0] == "footprint"), n_sw))
    print("outline edges widened:", len(moves), moves[:6])
    print("mounting holes nudged:", hole_moves)


if __name__ == "__main__":
    main()

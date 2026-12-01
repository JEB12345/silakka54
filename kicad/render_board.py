#!/usr/bin/env python3
"""Render a KiCad board to SVG and PNG with fixed layers and scale.

The MX and Choc boards are rendered with identical flags so their images are
comparable pixel for pixel: same scale, same page (the board keeps its real
board coordinates), no drawing-sheet frame. That is also what makes the overlay
work without any alignment step - the two outlines share the centre (97.63, 82.15).

    python3 render_board.py --board silakka54-choc.kicad_pcb --side top --out ../docs/compare/choc-k10-top
    python3 render_board.py --board <mx-worktree>/kicad/silakka54.kicad_pcb --side top --out ../docs/compare/mx-k10-top
    python3 render_board.py --overlay ../docs/compare/mx-k10-top.svg,../docs/compare/choc-k10-top.svg \
        --out ../docs/compare/overlay-top

PNG conversion needs cairosvg and Pillow; point --python at an interpreter that has both.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

# No mask layers: KiCad plots solder mask as a solid board-sized fill, which
# would hide the copper detail the comparison is about.
LAYERS = {
    "top": "F.Cu,F.SilkS,Edge.Cuts",
    "bottom": "B.Cu,B.SilkS,Edge.Cuts",
}


def export_svg(board: Path, side: str, svg: Path) -> None:
    cmd = ["kicad-cli", "pcb", "export", "svg", "--mode-single",
           "--exclude-drawing-sheet", "--scale", "1",
           "-l", LAYERS[side], "-o", str(svg), str(board)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not svg.exists():
        sys.exit("svg export failed: %s" % (res.stdout + res.stderr))


def to_png(svg: Path, png: Path, python: str, width: int) -> None:
    """Convert with cairosvg, then crop the transparent page margin with PIL."""
    code = """
import sys, cairosvg
from PIL import Image
svg, png, width = sys.argv[1], sys.argv[2], int(sys.argv[3])
cairosvg.svg2png(url=svg, write_to=png, output_width=width)
im = Image.open(png).convert("RGBA")
box = im.getbbox()                     # empty page margins are fully transparent
if box:
    pad = max(4, width // 50)
    box = (max(0, box[0] - pad), max(0, box[1] - pad),
           min(im.width, box[2] + pad), min(im.height, box[3] + pad))
    im.crop(box).save(png)
"""
    res = subprocess.run([python, "-c", code, str(svg), str(png), str(width)],
                         capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit("cairosvg/PIL failed (pass --python to an interpreter that has both): %s"
                 % (res.stdout + res.stderr))


def overlay(svgs, out: Path, tint) -> Path:
    """Merge same-page SVGs: the first keeps its colours, the rest are tinted.

    Both boards export on an identical page with identical translate, so the
    geometry lands on top of each other with no alignment step (they share the
    board centre 97.63, 82.15).
    """
    merged = open(svgs[0]).read()
    if not merged.rstrip().endswith("</svg>"):
        sys.exit("%s is not a complete svg" % svgs[0])
    for j, path in enumerate(svgs[1:]):
        body = re.search(r'<svg\b[^>]*>(.*)</svg>', open(path).read(), re.S)
        if not body:
            sys.exit("no svg body in %s" % path)
        colour = tint[j % len(tint)][0]
        inner = re.sub(r'\b(?:fill|stroke):#[0-9A-Fa-f]{6}', ':%s' % colour, body.group(1))
        merged = merged.replace("</svg>", '<g opacity="0.5">%s</g>\n</svg>' % inner, 1)
    out.write_text(merged)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path)
    ap.add_argument("--side", choices=sorted(LAYERS), default="top")
    ap.add_argument("--out", type=Path, required=True, help="output path prefix (.svg/.png added)")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--python", default=sys.executable, help="interpreter that has cairosvg")
    ap.add_argument("--overlay", help="comma-separated SVGs to merge instead of plotting --board")
    ap.add_argument("--tint", default="#d62728",
                    help="colour for the 2nd, 3rd, ... overlay inputs")
    args = ap.parse_args()

    out = args.out.with_suffix("")
    if args.overlay:
        paths = [Path(p) for p in args.overlay.split(",")]
        svg = overlay(paths, Path(str(out) + ".svg"), [c.strip() for c in args.tint.split(",")])
    else:
        if args.board is None:
            sys.exit("--board is required unless --overlay is given")
        svg = Path(str(out) + ".svg")
        export_svg(args.board, args.side, svg)
    to_png(svg, Path(str(out) + ".png"), args.python, args.width)
    print("wrote %s and %s" % (svg, str(out) + ".png"))


if __name__ == "__main__":
    main()

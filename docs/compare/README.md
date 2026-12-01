# MX vs Kailh Choc, both in KiCad 10

Four renders of the same 54-key board at the same scale (1:1 export, then a
1600 px PNG), plus two overlays that put the Choc board on top of the MX board.
Shared board centre (97.6312, 82.1531) means the overlay needs no alignment step.

| File | Board | Side |
| --- | --- | --- |
| `mx-k10-top.png` / `.svg` | `silakka54.kicad_pcb` (branch `compare/mx-kicad10`) | F.Cu, F.Silkscreen, Edge.Cuts |
| `mx-k10-bottom.png` / `.svg` | same | B.Cu, B.Silkscreen, Edge.Cuts |
| `choc-k10-top.png` / `.svg` | `silakka54-choc.kicad_pcb` | F.Cu, F.Silkscreen, Edge.Cuts |
| `choc-k10-bottom.png` / `.svg` | same | B.Cu, B.Silkscreen, Edge.Cuts |
| `overlay-top.png` / `.svg` | MX in its own colours, Choc tinted `#d62728` at 50 % opacity | top |
| `overlay-bottom.png` / `.svg` | same | bottom |

Solder-mask layers are left out on purpose: KiCad plots mask as a solid
board-sized fill, which would bury the copper detail being compared.

```sh
python3 kicad/render_board.py --board kicad/silakka54-choc.kicad_pcb --side top \
    --out docs/compare/choc-k10-top
python3 kicad/render_board.py --overlay docs/compare/mx-k10-top.svg,docs/compare/choc-k10-top.svg \
    --out docs/compare/overlay-top
```

`--python` selects an interpreter with cairosvg and Pillow; the PNG is cropped to
the drawn area after conversion.

## Numbers

Both boards: 67 footprints, 50 nets, 1 zone, 0 DRC errors.

| Measure | MX (KiCad 10) | Choc |
| --- | --- | --- |
| Board size | 138.11 x 114.30 mm | 130.50 x 102.00 mm |
| Board area | 11 989 mm² | 10 145 mm² (-15.4 %) |
| Key pitch | 19.05 x 19.05 mm | 18.00 x 17.00 mm |
| Track segments | 540 | 406 |
| Total trace length | 3 585 mm | 2 159 mm |
| Vias | 38 | 39 |
| Min measured clearance | 0.200 mm | 0.202 mm |
| Min track width | 0.200 mm | 0.200 mm |
| Pads (THT / SMD / NPTH) | 77 / 116 / 245 | 104 / 62 / 137 |
| Drill holes total | 360 | 280 |
| Largest drill | 4.10 mm (MX switch housing) | 5.00 mm (Choc socket) |
| Zone | net 0 (unnetted copper), F&B.Cu, 14 426 mm² fill | GND, B.Cu, 6 856 mm² fill |
| DRC warnings | 69 | 67 |
| KiCad format on disk | 20260206 (this branch only) | 20260206 |

DRC warning detail, identical on both boards: 67 `lib_footprint_issues`
warnings come from the ScottoKeebs footprint/symbol libraries not being
installed on this machine, not from the layout. The MX board additionally reports
2 `isolated_copper` warnings for its unnetted pour; the Choc GND pour reports none.

## What the overlay shows

The Choc grid is 18 x 17 mm against the MX 19.05 x 19.05 mm grid, so the two
staggered columns drift: the red (Choc) sockets sit inside the MX positions, and
the alpha-shaped outline is 7.6 mm narrower and 12.3 mm shorter while keeping the
same centre. The MCU strip and the two jack cutouts land in the same places.

## Caveats

- `compare/mx-kicad10` is a comparison branch, not a development branch: it only
  ran `kicad-cli pcb upgrade` and `sch upgrade`. Tracks, vias and outline are the
  ones from `main`; gerbers, drill and STEP were not re-exported from it and it is
  not meant to be merged.
- `case/STL/top_frame.stl` spans 6.85-20.85 mm with 14 mm MX switch cutouts and
  will not fit the Choc board. `../gerber/silakka54-choc/silakka54-choc-outline.dxf`
  (board outline, drilled holes, and 27 key-centre crosses on `Dwgs.User`) is the
  input for a new low-profile frame.

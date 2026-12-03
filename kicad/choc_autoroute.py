#!/usr/bin/env python3
"""Autoroute silakka54-choc.kicad_pcb with KiCad 10 + Freerouting.

KiCad 10's ExportSpecctraDSN works (KiCad 9's returned False). KiCad writes no
copper-edge or hole clearance into a DSN, so pass the .kicad_pro and .kicad_pcb
alongside the DSN to Freerouting and inflate the mounting-hole keepouts: without
both, imported tracks land 0.2-0.3 mm from the M2 Edge.Cuts circles and KiCad
reports copper_edge_clearance errors.

Run from the kicad/ directory:
    python3 choc_autoroute.py            # one pass, ~15 s
    python3 choc_autoroute.py --passes 60

Scratch .dsn/.ses stay in the work directory, never in the repo.
"""
import argparse
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pcbnew

HERE = Path(__file__).resolve().parent
JAR = Path.home() / ".kicad-mcp" / "freerouting.jar"
WORK = Path("/tmp/opencode/choc-autoroute")
KEEPOUT_INFLATE_UM = 400  # +0.4 mm over the mounting-hole keepouts


def export_dsn(board_path: Path, dsn_path: Path) -> None:
    board = pcbnew.LoadBoard(str(board_path))
    board.BuildConnectivity()
    if not pcbnew.ExportSpecctraDSN(board, str(dsn_path)):
        sys.exit("ExportSpecctraDSN failed (needs KiCad 10+)")


def inflate_keepouts(dsn_path: Path) -> int:
    """Scale each circular keepout ring outward about its centroid. DSN units are um."""
    src = dsn_path.read_text()
    pat = re.compile(r'\(keepout "" \(polygon signal 0((?:\s+-?[\d.]+){4,})\)\)', re.S)

    def grow(m: re.Match) -> str:
        nums = [float(v) for v in re.findall(r"-?[\d.]+", m.group(1))]
        pts = list(zip(nums[0::2], nums[1::2]))
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        r = sum(math.hypot(p[0] - cx, p[1] - cy) for p in pts) / len(pts)
        k = (r + KEEPOUT_INFLATE_UM) / r
        out = []
        for x, y in pts:
            out += ["%.1f" % (cx + (x - cx) * k), "%.1f" % (cy + (y - cy) * k)]
        return '(keepout "" (polygon signal 0 ' + " ".join(out) + "))"

    new, n = pat.subn(grow, src)
    dsn_path.write_text(new)
    return n


def run_freerouting(dsn_path: Path, board_path: Path, ses_path: Path, passes: int) -> None:
    # DSN + project + board: project supplies min_copper_edge_clearance / min_hole_clearance.
    design = "+".join(str(p) for p in (dsn_path, board_path.with_suffix(".kicad_pro"), board_path))
    cmd = [
        "java", "-jar", str(JAR),
        "--gui.enabled=false",
        "-de", design,
        "-do", str(ses_path),
        f"--router.autorouter.max_passes={passes}",
    ]
    log = WORK / "freerouting.log"
    with log.open("w") as fh:
        res = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT)
    if res.returncode != 0 or not ses_path.exists():
        print(log.read_text()[-2000:])
        sys.exit("Freerouting failed (exit %d)" % res.returncode)
    done = "COMPLETED" in log.read_text()
    print("freerouting:", "COMPLETED" if done else "see log", log)


def import_ses(board_path: Path, ses_path: Path) -> None:
    board = pcbnew.LoadBoard(str(board_path))
    if not pcbnew.ImportSpecctraSES(board, str(ses_path)):
        sys.exit("ImportSpecctraSES failed")
    # KiCad writes no (setup ...) block into the DSN, so Freerouting applies its own
    # 0.15 mm minimum width to the short fanout stubs it leaves at vias. Bring every
    # track up to the width the board itself is set to.
    default_width = board.GetDesignSettings().GetCurrentTrackWidth()
    removed = widened = 0
    for track in list(board.GetTracks()):
        if track.GetClass() != "PCB_TRACK":
            continue
        a, b = track.GetStart(), track.GetEnd()
        if abs(a.x - b.x) < 1000 and abs(a.y - b.y) < 1000:   # < 1 um stub from the SES import
            board.Remove(track)
            removed += 1
        elif track.GetWidth() < default_width:
            track.SetWidth(default_width)
            widened += 1
    board.Save(str(board_path))
    text = board_path.read_text()
    # KiCad writes (segment and (via on their own line, so match the token, not "(segment ".
    print("imported SES: segments %d, vias %d, stub tracks removed %d, tracks widened %d"
          % (len(re.findall(r"\(segment\b", text)), len(re.findall(r"\(via\b", text)),
             removed, widened))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", type=Path, default=HERE / "silakka54-choc.kicad_pcb")
    ap.add_argument("--passes", type=int, default=25)
    ap.add_argument("--work", type=Path, default=WORK)
    ap.add_argument("--backup", action="store_true", help="keep a pre-route copy in the work dir")
    args = ap.parse_args()

    board_path = args.board.resolve()
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    dsn, ses = work / "choc.dsn", work / "choc.ses"
    if dsn.exists():
        dsn.unlink()
    if ses.exists():
        ses.unlink()
    if args.backup:
        shutil.copy2(board_path, work / "preroute.kicad_pcb")

    export_dsn(board_path, dsn)
    print("keepouts inflated:", inflate_keepouts(dsn))
    run_freerouting(dsn, board_path, ses, args.passes)
    import_ses(board_path, ses)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Attach 3D models to the silakka54-choc boards.

The footprint libraries this board uses (ScottoKeebs, Connector_Audio) carry no
usable 3D models in a plain install: KiCad's own
Connector_Audio.3dshapes/Jack_3.5mm_PJ320D_Horizontal is missing from
kicad-packages3D, and the Choc hotswap sockets and switches ship without any
model at all.  So every model is vendored in 3dmodels/ and placed with offsets
measured from the model geometry against the footprint holes and the 1.6 mm board:

  socket  Kailh-Choc-Socket-CPG135001S30.step  rotate(-90, 0, 180) offset(-0.2, -0.1, -0.1)
          its Ø2.9 posts drop into the Ø3 holes at (0, 5.9) and (-5, 3.8), the
          seating plane lands on the PCB top, clip ends stop 0.25 mm above the
          PCB underside, top face 1.7 mm above the PCB
  switch  Kailh_PG1353.step                    rotate(-90, 0, 180) offset(0, 0, 4.3)
          housing rests on the socket top, leg tips flush with the PCB bottom;
          the 3.3 mm leg length equals the 1.6 mm board plus the 1.7 mm socket
          raise, so both conditions hold at once
  jack    ShouHan_PJ-320D.step                 offset(-6.98, 0, 2.55)
          from ardavast/audio_connectors (CC-BY-SA 4.0), whose footprint pad
          layout is identical to Connector_Audio:Jack_3.5mm_PJ320D_Horizontal,
          so its published offset transfers; body sits flat on the board
  diode   Diode_DO-35.step, MCU RP2040_Zero.step  unchanged offsets, vendored copy

Run from the kicad/ directory:  python3 populate_3d_models.py
Run it before make_choc_right_half.py, which carries the models to the mirrored
board.  Pass board files to override the default list.
"""
import os
import re
import sys

SOCKET = '${KIPRJMOD}/3dmodels/Kailh-Choc-Socket-CPG135001S30.step'
SWITCH = '${KIPRJMOD}/3dmodels/Kailh_PG1353.step'
DIODE = '${KIPRJMOD}/3dmodels/Diode_DO-35.step'
MCU = '${KIPRJMOD}/3dmodels/RP2040_Zero.step'
JACK = '${KIPRJMOD}/3dmodels/ShouHan_PJ-320D.step'

OLD_DIODE = '${SCOTTOKEEBS}/3dmodels/ScottoKeebs_Components.3dshapes/Diode_DO-35.step'
OLD_MCU = '${SCOTTOKEEBS_KICAD}/3dmodels/ScottoKeebs_MCU.3dshapes/RP2040_Zero.step'
OLD_JACK = '${KICAD8_3DMODEL_DIR}/Connector_Audio.3dshapes/Jack_3.5mm_PJ320D_Horizontal.wrl'

SWITCH_FP = '(footprint "silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_Hybrid"'
DEFAULT_BOARDS = ('silakka54-choc.kicad_pcb', 'silakka54-choc-right.kicad_pcb')


def model_block(path, off, rot, ind='\t\t'):
    return ('%s(model "%s"\n%s\t(offset\n%s\t\t(xyz %s %s %s)\n%s\t)\n'
            % (ind, path, ind, ind, *off, ind)
            + '%s\t(scale\n%s\t\t(xyz 1 1 1)\n%s\t)\n' % (ind, ind, ind)
            + '%s\t(rotate\n%s\t\t(xyz %s %s %s)\n%s\t)\n' % (ind, ind, *rot, ind)
            + '%s)\n' % ind)


def blocks(text, token):
    """(start, end) spans of every top-level footprint block containing token."""
    out = []
    for m in re.finditer(re.escape(token), text):
        i = text.index('(', m.start())
        depth = 0
        for j in range(i, len(text)):
            if text[j] == '(':
                depth += 1
            elif text[j] == ')':
                depth -= 1
                if depth == 0:
                    out.append((i, j))
                    break
    return out


def populate(path):
    text = open(path, encoding='utf-8').read()
    orig = text
    add = (model_block(SOCKET, (-0.2, -0.1, -0.1), (-90, 0, 180))
           + model_block(SWITCH, (0, 0, 4.3), (-90, 0, 180)))

    n_switch = 0
    for i, j in reversed(blocks(text, SWITCH_FP)):
        blk = text[i:j + 1]
        if SOCKET in blk:
            continue
        anchor = blk.rfind('\n\t\t(embedded_fonts no)')
        at = i + anchor if anchor >= 0 else j
        text = text[:at] + '\n' + add.rstrip('\n') + text[at:]
        n_switch += 1

    # the stock PJ320D model does not exist, so swap in one that does
    jack_pat = re.compile(re.escape(OLD_JACK) + r'"\s*\(offset\s*\(xyz 0 0 0\)', re.S)
    text, n_jack = jack_pat.subn(JACK + '"\n\t\t\t(offset\n\t\t\t\t(xyz -6.98 0 2.55)', text)

    # vendored copies replace the unset ${SCOTTOKEEBS*} project variables
    text = text.replace(OLD_DIODE, DIODE).replace(OLD_MCU, MCU)

    if text != orig:
        open(path, 'w', encoding='utf-8').write(text)
    print('%s: switch models %d, jacks %d' % (path, n_switch, n_jack))


if __name__ == '__main__':
    for board in sys.argv[1:] or DEFAULT_BOARDS:
        if os.path.exists(board):
            populate(board)
        else:
            print('%s: not found, skipped' % board)

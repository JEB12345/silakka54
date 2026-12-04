#!/usr/bin/env python3
"""Attach 3D models to the silakka54-choc boards.

The footprint libraries this board uses (ScottoKeebs, Connector_Audio) carry no
usable 3D models in a plain install: KiCad's own
Connector_Audio.3dshapes/Jack_3.5mm_PJ320D_Horizontal is missing from
kicad-packages3D, and the Choc hotswap sockets and switches ship without any
model at all.  So every model is vendored in 3dmodels/ and placed with offsets
measured from the model geometry against the footprint holes and the exported
1.51 mm board slab (KiCad export puts the slab between z 0 and 1.51).

Model axes are read from the placement matrices KiCad writes into the STEP
export.  Both Choc models have their height along the model y axis and their
planar outline in (model x, model z); the footprint holes sit at (0, 5.9) and
(-5, 3.8), which in the 3D view frame are (0, -5.9) and (-5, -3.8):

  socket  Kailh-Choc-Socket-CPG135001S30.step  rotate(90, 0, 180) offset(0, 0, -2.84)
          maps board = (-mx, -mz, -my): its two 4.6 x 1.7 mm clips land on the two
          Ø3 holes, the whole 3.05 mm body hangs below the PCB underside with the
          solder tabs flush on the bottom face, and nothing overlaps the board
  switch  Kailh_PG1353.step                    rotate(-90, 0, 90) offset(0, 0, 2.52)
          maps board = (-mz, -mx, +my): the leg tips sit on the Ø3 holes exactly,
          the housing underside (model y -2.6) rests on the PCB top and the 3.3 mm
          legs reach z -3.3, inside the clip band (-2.56 .. -4.46) of the socket
  jack    ShouHan_PJ-320D.step                 offset(-6.98, 0, 2.55)
          from ardavast/audio_connectors (CC-BY-SA 4.0), whose footprint pad layout
          is identical to Connector_Audio:Jack_3.5mm_PJ320D_Horizontal, so its
          published offset transfers; body sits flat on the board.  Only the top
          (F.Cu) jack is rendered: the board carries a mirrored B.Cu copy of the
          same jack for the flipped build, and that one gets no model.
  diode   Diode_DO-35.step, unchanged offsets, vendored copy
  mcu     RP2040_Zero.step                     offset(0, 0.6, 2), lifted 2 mm off
          the board so the module clears the case

Run from the kicad/ directory:  python3 populate_3d_models.py
Run it after make_choc_variant.py and patch_dualside.py: those rebuild footprints
from the libraries, which puts the unusable library model paths back.  It has to
run before kicad-cli exports anything in 3D.  Pass board files to override the
default list.  Re-running only rewrites the model paths and offsets, so it is safe
on an already populated board.
"""
import os
import re
import sys

SOCKET = '${KIPRJMOD}/3dmodels/Kailh-Choc-Socket-CPG135001S30.step'
SWITCH = '${KIPRJMOD}/3dmodels/Kailh_PG1353.step'
DIODE = '${KIPRJMOD}/3dmodels/Diode_DO-35.step'
MCU = '${KIPRJMOD}/3dmodels/RP2040_Zero.step'
JACK = '${KIPRJMOD}/3dmodels/ShouHan_PJ-320D.step'

SOCKET_ROT, SOCKET_OFF = (90, 0, 180), (0, 0, -2.84)
SWITCH_ROT, SWITCH_OFF = (-90, 0, 90), (0, 0, 2.52)
MCU_ROT, MCU_OFF = (0, 0, -90), (0, 0.6, 2)
JACK_ROT, JACK_OFF = (0, 0, 0), (-6.98, 0, 2.55)

OLD_DIODE = '${SCOTTOKEEBS}/3dmodels/ScottoKeebs_Components.3dshapes/Diode_DO-35.step'
OLD_MCU = '${SCOTTOKEEBS_KICAD}/3dmodels/ScottoKeebs_MCU.3dshapes/RP2040_Zero.step'
OLD_JACK = '${KICAD8_3DMODEL_DIR}/Connector_Audio.3dshapes/Jack_3.5mm_PJ320D_Horizontal.wrl'

SWITCH_FP = '(footprint "silakka54_choc:SW_Kailh_Choc_V1V2_HotSwap_DualSide"'
JACK_FP = '(footprint "Connector_Audio:Jack_3.5mm_PJ320D_Horizontal"'
DEFAULT_BOARDS = ('silakka54-choc.kicad_pcb',)


def model_block(path, off, rot, ind='\t\t'):
    return ('%s(model "%s"\n%s\t(offset\n%s\t\t(xyz %s %s %s)\n%s\t)\n'
            % (ind, path, ind, ind, *off, ind)
            + '%s\t(scale\n%s\t\t(xyz 1 1 1)\n%s\t)\n' % (ind, ind, ind)
            + '%s\t(rotate\n%s\t\t(xyz %s %s %s)\n%s\t)\n' % (ind, ind, *rot, ind)
            + '%s)\n' % ind)


def retarget(path):
    """Regex matching one model entry with its offset and rotate, at any indentation."""
    return re.compile(r'(?P<ind>[ \t]*)\(model "' + re.escape(path) + r'"\n'
                      r'(?P=ind)\t\(offset\n(?P=ind)\t\t\(xyz(?P<off>[^)]*)\)\n(?P=ind)\t\)\n'
                      r'(?P=ind)\t\(scale\n(?P=ind)\t\t\(xyz 1 1 1\)\n(?P=ind)\t\)\n'
                      r'(?P=ind)\t\(rotate\n(?P=ind)\t\t\(xyz(?P<rot>[^)]*)\)\n(?P=ind)\t\)\n'
                      r'(?P=ind)\)')


def reposition(text, path, off, rot):
    """Rewrite the offset and rotate of every model entry for path."""
    def sub(m):
        ind = m.group('ind')
        return model_block(path, off, rot, ind).rstrip('\n')
    return retarget(path).subn(sub, text)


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


def drop_bottom_jack(text):
    """Keep a 3D model on the top-side jack only.

    The board has the jack footprint twice, once per copper side, so a builder can
    fit the jack on either face; both copies share the same holes.  Only the F.Cu
    one is rendered, provided such a jack exists (on the mirrored right board the
    surviving jack is the F.Cu copy after the flip).
    """
    jacks = [(i, j, text[i:j + 1]) for i, j in blocks(text, JACK_FP)]
    if not any('(layer "F.Cu")' in blk and JACK in blk for _, _, blk in jacks):
        return text, 0
    dropped = 0
    for i, j, blk in reversed(jacks):
        if '(layer "F.Cu")' in blk:
            continue
        k = blk.find('"%s"' % JACK)
        if k < 0:
            continue
        start = blk.rfind('\n' + '\t\t' + '(model', 0, k)
        end = blk.index('\n\t\t)', k) + len('\n\t\t)')
        text = text[:i + start] + text[i + end:]
        dropped += 1
    return text, dropped


def populate(path):
    text = open(path, encoding='utf-8').read()
    orig = text
    add = (model_block(SOCKET, SOCKET_OFF, SOCKET_ROT)
           + model_block(SWITCH, SWITCH_OFF, SWITCH_ROT))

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
    text, n_jack = jack_pat.subn(JACK + '"\n\t\t\t(offset\n\t\t\t\t(xyz %s %s %s)' % JACK_OFF, text)

    # vendored copies replace the unset ${SCOTTOKEEBS*} project variables
    text = text.replace(OLD_DIODE, DIODE).replace(OLD_MCU, MCU)

    text, n_s = reposition(text, SOCKET, SOCKET_OFF, SOCKET_ROT)
    text, n_w = reposition(text, SWITCH, SWITCH_OFF, SWITCH_ROT)
    text, n_m = reposition(text, MCU, MCU_OFF, MCU_ROT)
    text, n_drop = drop_bottom_jack(text)

    if text != orig:
        open(path, 'w', encoding='utf-8').write(text)
    print('%s: switch footprints added %d, sockets %d, switches %d, jacks swapped %d, '
          'jack models dropped %d, mcu %d'
          % (path, n_switch, n_s, n_w, n_jack, n_drop, n_m))


if __name__ == '__main__':
    for board in sys.argv[1:] or DEFAULT_BOARDS:
        if os.path.exists(board):
            populate(board)
        else:
            print('%s: not found, skipped' % board)

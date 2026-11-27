# SPDX-License-Identifier: GPL-2.0-or-later
"""EOB1 1.7 (CD), MCGA: the prepared save of the ending replay (N5 of docs/98-phase4.md); not a test replay itself.

The save eob1-camp's party wrote (EOB_SAVE_SEED overrides it), moved to level 12 (the level not yet visited, so that
loading it reads LEVEL12.INF); LOAD GAME IN PROGRESS, then, in the oracle's memory: Xanathar (monster type 21, whose
death plays the finale: EOB.EXE killMonster) where the level's script creates him, with 1 hit point; the party on a
block next to him and facing him, with 120 hit points each. Saved through the camp's Game Options as the game saves; the new EOBDATA.SAV (in
build/autoplay/eob1-ending-prep/overlay/) is the seed of tools/oracle/scenarios/eob1-ending.py. The memory writes
make this run's replay meaningless: generate it with --out under build/, e.g.
python -I tools/oracle/autoplay.py eob1-ending-prep --out build/autoplay/eob1-ending-prep/prep.txt"""
import os
import eoblib as L

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SAVE = os.environ.get('EOB_SAVE_SEED', os.path.join(ROOT, 'build', 'port', 'check', 'eob1-camp', 'native', 'overlay',
                                                    'EOBDATA.SAV'))
PARTY, STATE = 0x5B2, 0x5B2                     # the party's records, then the state from currentLevel (40h bytes)
LEVEL = 12
XANATHAR = 21
XANATHAR_BLOCK = 252
with open(SAVE, 'rb') as _fh:
    _save = bytearray(_fh.read())
_save[STATE:STATE + 2] = LEVEL.to_bytes(2, 'little')
_save[STATE + 8:STATE + 10] = (int.from_bytes(_save[STATE + 8:STATE + 10], 'little') & ~(1 << (LEVEL - 1))).to_bytes(
    2, 'little')                                # hasTempDataFlags: level 12 not in LEVELS.TMP
HEADER = L.header()[:2] + ['seed  EOBDATA.SAV ' + bytes(_save).hex().upper()] + L.header()[2:]
YES = (32, 63)


def menu(p, xy, label):
    p.click(*xy)
    p.settle(quiet=200, limit=1500)
    p.shot(label)


def play(p):
    L.boot(p)
    L.to_menu(p)
    p.click(130, 170)                                     # LOAD GAME IN PROGRESS
    p.settle(quiet=100, limit=2000)
    t = p.tick
    p.until(lambda: p.changed_since(t), limit=30000, what='the saved game')
    p.settle(quiet=600, limit=8000)
    p.shot('loaded')
    lvl, _b, _d = L.position(p)
    assert lvl == LEVEL, lvl
    ds = L.ds(p)
    # Xanathar as LEVEL12.INF's script creates him (replaceMonster: unit 0, block 252, position 4, facing west, type
    # 21, shape set 0, mode 4), in the first free slot, with 1 hit point
    raw = p.read(ds, L.GAME['monsters'], L.GAME['monster'] * 30)
    idx = next(i for i in range(30) if int.from_bytes(raw[i * 28 + 0x0E:i * 28 + 0x10], 'little', signed=True) <= 0)
    xb = XANATHAR_BLOCK
    rec = bytearray(28)
    rec[0], rec[1], rec[2:4], rec[4], rec[5], rec[7], rec[8] = XANATHAR, 0, xb.to_bytes(2, 'little'), 4, 3, 0, 4
    rec[0x0C:0x10] = (1).to_bytes(2, 'little') * 2
    p.m.write(ds, L.GAME['monsters'] + idx * 28, bytes(rec))
    cell = L.GAME['levelmap'] + xb * L.GAME['cell'] + 4                 # flags: bits 0-2 count the monsters
    p.m.write(ds, cell, bytes(((p.read(ds, cell, 1)[0] & ~7) | 1,)))
    w = L.walls(p)
    spot = None
    for d, s in L.STEP.items():
        n = xb - s                                        # the party at n, facing d, looks at xb
        if 0 <= n < 1024 and w[xb][d ^ 2] in L.GAME['open'] and w[n][d] in L.GAME['open'] and \
                not any(m[2] == n for m in L.monsters(p)):
            spot = (n, d)
            break
    assert spot, 'no free block next to Xanathar at %d' % xb
    p.m.write(ds, L.GAME['position'] + L.GAME['pos'], spot[0].to_bytes(2, 'little'))
    p.m.write(ds, L.GAME['position'] + L.GAME['dir'], spot[1].to_bytes(2, 'little'))
    for i in range(6):
        c = L.GAME['party'] + i * L.GAME['char']
        if p.read(ds, c + 1, 1)[0] & 1:
            p.m.write(ds, c + 27, bytes((120, 120)))      # hit points: current, maximum
    p.comment('prepared: Xanathar (monster %d) at block %d, the party at %d facing %d' % (idx, xb, spot[0], spot[1]))
    print('Xanathar at %d; party at %d facing %d' % (xb, spot[0], spot[1]))
    L.key(p, 'turn_left')                                 # the view drawn from the new place
    L.key(p, 'turn_right')
    p.shot('placed')
    menu(p, L.CAMP, 'camp')
    menu(p, L.CAMP_ITEMS[5], 'options')
    menu(p, L.CAMP_ITEMS[1], 'save')
    menu(p, YES, 'save_yes')
    p.settle(quiet=400, limit=6000)
    p.shot('saved')

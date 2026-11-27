# SPDX-License-Identifier: GPL-2.0-or-later
"""EOB2 1.1 (GOG, English), MCGA: the prepared save of the ending replay (N5 of docs/98-phase4.md); not a test replay.

The save eob2-camp's party wrote into its second slot in the replay suite's run (EOB_SAVE_SEED overrides it), moved to level 16, part 1 (not yet
visited, so that loading it reads the level's INF with Dran); LOAD GAME IN PROGRESS from slot 0, then, in the oracle's
memory: Dran in his dragon form (monster type 1: START.EXE killMonster turns type 0 into it, and its death plays the
finale) with 1 hit point and flag 20h (every attack hits it), the party on a block next to him and facing him, 200 hit points each. Saved through the
camp's Game Options into the first slot; the new EOBDATA0.SAV (in build/autoplay/eob2-ending-prep/overlay/) is the
seed of tools/oracle/scenarios/eob2-ending.py. The memory writes make this run's replay meaningless: generate it
with --out under build/, e.g.
python -I tools/oracle/autoplay.py eob2-ending-prep --out build/autoplay/eob2-ending-prep/prep.txt"""
import os
import eoblib as L

L.use('eob2')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SAVE = os.environ.get('EOB_SAVE_SEED', os.path.join(ROOT, 'build', 'tests', 'oracle', 'eob2-camp', 'overlay',
                                                    'EOBDATA1.SAV'))
NAME, PARTY, STATE = 0, 0x14, 0x14 + 0x816       # the slot's name, the party's records, the state from currentLevel
LEVEL, SUB = 16, 1
DRAGON, DRAGON_BLOCK = 1, 0x5C
with open(SAVE, 'rb') as _fh:
    _save = bytearray(_fh.read())
_save[STATE:STATE + 2] = LEVEL.to_bytes(2, 'little')
_save[STATE + 2:STATE + 4] = SUB.to_bytes(2, 'little')
_flags = int.from_bytes(_save[STATE + 10:STATE + 14], 'little') & ~(1 << (LEVEL - 1))
_save[STATE + 10:STATE + 14] = _flags.to_bytes(4, 'little')    # hasTempDataFlags: level 16 not in LEVELS.TMP
HEADER = [l for l in L.header() if 'EOBDATA0.SAV' not in l]
HEADER[2:2] = ['seed  EOBDATA0.SAV ' + bytes(_save).hex().upper()]
MENU_X = 150
LOAD = (MENU_X, 113)
SLOT0 = (160, 40)
SAVE_SLOT = [(120, 26 + 17 * i) for i in range(6)]


def play(p):
    L.to_menu(p)
    L.menu(p, LOAD, 'load')
    p.click(*SLOT0)
    p.settle(quiet=100, limit=2000)
    t = p.tick
    p.until(lambda: p.changed_since(t), limit=30000, what='the saved game')
    p.until(lambda: L.position(p)[0] == LEVEL, limit=30000, what='level %d' % LEVEL)
    p.settle(quiet=600, limit=8000)
    p.wait(1500)                                          # input is ignored for a while after loading
    p.shot('loaded')
    L.key(p, 'turn_left')                                 # the level's first moves (its scripts settle)
    L.key(p, 'turn_right')
    p.wait(300)
    print('before placing', L.monsters(p))
    ds = L.ds(p)
    lvl, _b, _d = L.position(p)
    assert lvl == LEVEL, lvl
    # Dran's dragon as killMonster makes it from the Dran that LEVEL16.INF's script creates (replaceMonster: unit 1,
    # block 5Ch, position 4, type 0, shape set 0; the dragon: type 1, the next shape set), in the first free slot,
    # with 1 hit point
    n = L.GAME['monster']
    raw = p.read(ds, L.GAME['monsters'], n * 30)
    idx = next(i for i in range(30) if int.from_bytes(raw[i * n + 0x0E:i * n + 0x10], 'little', signed=True) <= 0)
    xb = DRAGON_BLOCK
    rec = bytearray(n)
    rec[0], rec[1], rec[2:4], rec[4], rec[5], rec[7], rec[8] = DRAGON, 1, xb.to_bytes(2, 'little'), 4, 0, 1, 0
    rec[0x0C:0x10] = (1).to_bytes(2, 'little') * 2
    rec[0x19] = 255                                       # numRemoteAttacks, as the transformation sets it
    rec[0x16] = 0x20                                      # flags: every attack hits (characterAttackHitTest)
    p.m.write(ds, L.GAME['monsters'] + idx * n, bytes(rec))
    cell = L.GAME['levelmap'] + xb * L.GAME['cell'] + 4                 # flags: bits 0-2 count the monsters
    p.m.write(ds, cell, bytes(((p.read(ds, cell, 1)[0] & ~7) | 1,)))
    w = L.walls(p)
    spot = None
    for d, st in L.STEP.items():
        b = xb - st                                       # the party at b, facing d, looks at xb
        if 0 <= b < 1024 and w[xb][d ^ 2] in L.GAME['open'] and w[b][d] in L.GAME['open']:
            spot = (b, d)
            break
    assert spot, 'no free block next to the dragon at %d' % xb
    p.m.write(ds, L.GAME['position'] + L.GAME['pos'], spot[0].to_bytes(2, 'little'))
    p.m.write(ds, L.GAME['position'] + L.GAME['dir'], spot[1].to_bytes(2, 'little'))
    for i in range(6):
        c = L.GAME['party'] + i * L.GAME['char']
        if p.read(ds, c + 1, 1)[0] & 1:
            p.m.write(ds, c + 27, (200).to_bytes(2, 'little') * 2)       # hit points: current, maximum
    print('dragon (monster %d) at %d; party at %d facing %d' % (idx, xb, spot[0], spot[1]))
    p.wait(300)
    p.shot('placed')
    print('after placing', L.monsters(p))
    L.open_camp(p, 'camp')
    L.menu(p, L.CAMP_ITEMS[5], 'options')
    L.menu(p, L.CAMP_ITEMS[1], 'save')
    L.menu(p, SAVE_SLOT[0], 'slot')
    L.menu(p, L.YES, 'replace')                           # 'Are you sure you wish to replace your saved game?'
    p.type('Ending')
    p.press('enter')
    p.settle(quiet=300, limit=6000)
    p.shot('saved')

# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared steps for the EOB1 and EOB2 scenarios (tools/oracle/autoplay.py). Everything is set up for EOB1 1.7 (CD);
use('eob2') switches the game state (GAME) and the screens that differ to EOB2 1.1 (GOG, English).

Screen positions are mode-13h pixels. The play-field buttons follow ScummVM's EoB button table
(engines/kyra/resource/staticres_eob.cpp, initButtonData): portraits 63x50 at x 184/256, y 2/54/106; weapon hands
31x33 at x 216/288, y 10/62/114 (upper half primary, lower half secondary; right button attacks); camp 31x21 at
289,177; movement arrows 21x16 at x 3/24/45, y 128/144. The rest was found on the screens themselves.
"""

VIDEO = {'CGA': '1', 'TGA': '2', 'EGA': '3', 'MCGA': '4'}
SOUND = {'adlib': '1', 'speaker': '2', 'tandy': '3', 'none': '4'}


# EOB2's START.EXE asks nothing: it reads EOSPREFS.DAT, which SETUP.EXE writes as three words (video, sound, mouse)
# with these codes; the replay supplies it with a seed line (docs/92-replay-format.md).
PREFS = {'MCGA': 3, 'EGA': 5, 'adlib': 1, 'speaker': 2, 'none': 0, 'yes': 1, 'no': 0}
# The GOG release keeps LEVELS.TMP (which saving copies; without it the game asks for the disk holding it) and its
# sample save EOBDATA0.SAV in the DOSBox save folder __support/save, which GOG's DOSBox lays over the game folder.
# The replays take them from the user's installation by SHA-1 (seed <file> sha1=...).
GOG_SAVE = [('LEVELS.TMP', 'b15341ab365c01e6f11f8f5dbca4eac60a248635'),
            ('EOBDATA0.SAV', 'f5280573f9a301d9917b63b3e7e2699efafa8d2d')]


def header(driver='MCGA', sound='adlib', mouse='yes'):
    seed = []
    if GAME['name'] == 'eob2':
        seed = ['seed  EOSPREFS.DAT ' + ''.join('%02X00' % PREFS[v] for v in (driver, sound, mouse))]
        seed += ['seed  %s sha1=%s' % f for f in GOG_SAVE]
    return ['game  ' + GAME['game'], 'run   START.EXE'] + seed + [
        'config driver=%s sound=%s mouse=%s' % (driver, sound, mouse),
        'clock 1992-01-01T12:00:00', 'cpu   ips=4000000', 'pit0  divisor-at-start=65536', 'start tick=0']


# play field
FORWARD, BACK = (34, 136), (34, 152)
TURN_LEFT, TURN_RIGHT = (13, 136), (55, 136)
LEFT, RIGHT = (13, 152), (55, 152)
CAMP = (304, 187)
PORTRAIT = [(215, 27), (287, 27), (215, 79), (287, 79), (215, 131), (287, 131)]
FACE = [(200, 26), (272, 26), (200, 78), (272, 78)]          # opens the inventory
HAND = [(232, 18), (304, 18), (232, 70), (304, 70), (232, 122), (304, 122)]
OFFHAND = [(232, 34), (304, 34), (232, 86), (304, 86), (232, 138), (304, 138)]


def boot(p, driver='MCGA', sound='adlib', mouse='yes'):
    """Answer START.EXE's three questions in text mode."""
    p.settle(quiet=10, limit=400)
    p.type(VIDEO[driver])
    p.settle(quiet=10, limit=400)
    if 'are you sure' in p.text().lower():                # Tandy: the harness's BIOS is not a Tandy 1000
        p.type('y')
        p.settle(quiet=10, limit=400)
    p.type(SOUND[sound])
    p.settle(quiet=10, limit=400)
    if 'mouse' in p.text().lower():
        p.type('y' if mouse == 'yes' else 'n')


def go(p, xy, quiet=120, limit=4000, button='L'):
    p.click(xy[0], xy[1], button)
    return p.settle(quiet=quiet, limit=limit)


# character generation (INTRO.EXE). The selected slot sparkles and the lists are drawn line by line, so each step
# waits for its own part of the right-hand panel to change and then for the panel to be still.
SLOTS = [(35, 70), (100, 70), (35, 140), (100, 140)]
RACES = ['human m', 'human f', 'elf m', 'elf f', 'half-elf m', 'half-elf f', 'dwarf m', 'dwarf f', 'gnome m',
         'gnome f', 'halfling m', 'halfling f']
PANEL, TOP = (144, 64, 314, 194), (144, 64, 314, 98)            # right-hand panel; its title line or face strip
STATS, BUTTONS, NAMEBOX = (144, 125, 220, 180), (222, 155, 314, 190), (144, 98, 240, 110)
SCREEN = (0, 0, 319, 199)


def row(i):
    """Mode-13h point of row i in the race/class/alignment lists."""
    return (180, GAME['row0'] + 8 * i)


FACES = [(186, 82), (221, 82), (254, 82), (285, 82)]
# stats-screen steps for the 'extra' list of new_party: point and the region that shows the click took effect
STEPS = {'reroll': ((243, 163), STATS), 'modify': ((283, 163), BUTTONS), 'faces': ((243, 179), TOP),
         'prev': ((153, 74), TOP), 'next': ((153, 90), TOP), 'plus': ((226, 179), STATS),
         'minus': ((250, 179), STATS), 'ok': ((283, 179), BUTTONS)}      # MODIFY's OK sits where KEEP is
STEPS.update({'face%d' % i: (xy, TOP) for i, xy in enumerate(FACES)})
KEEP = (283, 179)
PLAY = (65, 187)


def cg(p, xy, change, label=None, settle=PANEL, quiet=200):
    p.click_wait(xy, change, settle, quiet=quiet)
    if label:
        p.shot(label)


def to_menu(p):
    """From START's questions (EOB1) or power-on (EOB2) to the main menu, skipping the intro."""
    if GAME['name'] == 'eob1':
        p.wait(150)
        p.press('esc')
        p.settle(quiet=300, limit=6000)
        p.wait(300)
        return
    # EOB2 swallows keys during the logos and while it loads, and the intro has long still pictures: ESC until a
    # picture (not a blank screen) stays the same through an ESC; that is the menu.
    def look():                                           # the picture with its palette (ESC may only fade it)
        return p.box(SCREEN, cur), p.pixels()[1]

    for _ in range(40):
        p.settle(quiet=300, limit=6000)
        cur = (p.pointer(),)
        before = look()
        pixels, dac = p.pixels()
        blank = len(set(pixels)) <= (1 if p.screen()[0] in 'EH' else 2) or not any(dac)  # EGA: a bit view
        p.press('esc')
        p.settle(quiet=600, limit=8000)
        if not blank and look() == before:
            return
    p.shot('timeout')
    raise SystemExit('%s: the main menu did not come up' % p.name)


def new_party(p, chars, shots=False):
    """chars: (slot, race, class row, alignment row, face, name, extra steps). The class and alignment lists depend on
    the race and class, so they are given as rows; extra names STEPS taken on the stats screen before KEEP."""
    cg(p, GAME['new'], GAME['new_change'], settle=SCREEN, quiet=GAME['new_quiet'])   # START A NEW PARTY
    for slot, race, cls, align, face, name, extra in chars:
        cg(p, SLOTS[slot], PANEL)
        cg(p, row(RACES.index(race)), TOP)
        cg(p, row(cls), TOP, shots and 'class%d' % slot)
        cg(p, row(align), TOP)
        cg(p, FACES[face], TOP)
        for step in extra:
            xy, change = STEPS[step]
            cg(p, xy, change, shots and '%s%d' % (step, slot))
        cg(p, KEEP, NAMEBOX, shots and 'name%d' % slot, settle=TOP, quiet=60)

        def enter():
            p.type(name)
            p.press('enter')
        p.act(enter, TOP, PANEL, quiet=200)
    p.shot('party')
    p.click(*PLAY)                                        # "Entering game. Please wait." while EOB.EXE loads
    p.settle(quiet=100, limit=2000)
    t = p.tick                                            # the PIT runs at 18.2 Hz until EOB.EXE starts its own
    p.until(lambda: p.changed_since(t), limit=20000, what='the dungeon')
    p.settle(quiet=400, limit=6000)


# game state in the game program's DGROUP: the party array and the areas ASE reads (derived/re/<game>/<program>/
# names.tsv, docs/40-ase.md). dgroup is the paragraph of DGROUP in the image (tools/re/image.py). The position block
# holds the level at +0, the block (y*32 + x) at +pos and the direction (0-3 = N/E/S/W) at +dir.
EOB1 = dict(name='eob1', game='eob1-1.7-cd', program='EOB.EXE', dgroup=0x212E, party=0xF580, char=243,
            position=0xFBC8, pos=2, dir=4, levelmap=0xB894, cell=9, monsters=0x8A82, monster=28,
            new=(130, 178), new_change=SCREEN, new_quiet=200, row0=82, slots=list(SLOTS), faces=list(FACES),
            prev=(153, 74), next=(153, 90), encounters=False, hp=1)
# EOB2: START.EXE is the whole game (derived/re/eob2/start/names.tsv). The menu highlights the chosen line before
# character generation loads, so the click waits for the top of the screen (logo, then 'Character Generation').
EOB2 = dict(name='eob2', game='eob2-1.1-gog-en', program='START.EXE', dgroup=0x2B16, party=0xE608, char=345,
            position=0x6DCE, pos=4, dir=6, levelmap=0xA360, cell=10, monsters=0x6E2A, monster=30,
            new=(150, 121), new_change=(0, 0, 319, 60), new_quiet=300, row0=81,
            slots=[(35, 75), (100, 75), (35, 140), (100, 140)],
            faces=[(192, 82), (224, 82), (256, 82), (288, 82)], prev=(160, 73), next=(160, 90), encounters=True,
            hp=2)
GAME = dict(EOB1)


def use(name):
    """Switch the helpers to another game ('eob1' or 'eob2'); call before header()."""
    GAME.clear()
    GAME.update({'eob1': EOB1, 'eob2': EOB2}[name])
    SLOTS[:] = GAME['slots']
    FACES[:] = GAME['faces']
    STEPS.update({'prev': (GAME['prev'], TOP), 'next': (GAME['next'], TOP)})
    STEPS.update({'face%d' % i: (xy, TOP) for i, xy in enumerate(FACES)})


def ds(p):
    return p.load_seg(GAME['program']) + GAME['dgroup']


def position(p):
    """(level, block = y*32 + x, direction 0-3 = N/E/S/W)."""
    b = p.read(ds(p), GAME['position'], 8)
    return b[0], b[GAME['pos']] | b[GAME['pos'] + 1] << 8, b[GAME['dir']]


def walls(p):
    """Per block the wall numbers of its N/E/S/W faces."""
    n = GAME['cell']
    data = p.read(ds(p), GAME['levelmap'], n * 1024)
    return [tuple(data[i * n:i * n + 4]) for i in range(1024)]


def monsters(p):
    """[(index, type, block, hp)] of the monsters with hit points left."""
    n = GAME['monster']
    data = p.read(ds(p), GAME['monsters'], n * 30)
    out = []
    for i in range(30):
        m = data[i * n:(i + 1) * n]
        hp = m[0x0E] | m[0x0F] << 8
        if hp and hp < 0x8000:
            out.append((i, m[0], m[2] | m[3] << 8, hp))
    return out


def living(p):
    """How many characters the game still counts: present (flags bit 0), more than 0 hit points, neither paralyzed nor
    petrified (flags 4, 8). This is ScummVM's testCharacter(i, 13), the test of EOB1's party check (EOB.EXE 0de8:093b),
    which ends the game when it finds none. Current hit points sit at +27: a signed byte in EOB1, a signed word in EOB2
    (ScummVM gui/saveload_eob.cpp)."""
    n = GAME['char']
    data = p.read(ds(p), GAME['party'], n * 6)
    count = 0
    for i in range(6):
        c = data[i * n:(i + 1) * n]
        hp = int.from_bytes(bytes(c[27:27 + GAME['hp']]), 'little', signed=True)
        if c[1] & 1 and not c[1] & 12 and hp > 0:
            count += 1
    return count


def names(p):
    n = GAME['char']
    data = p.read(ds(p), GAME['party'], n * 6)
    return [bytes(data[i * n + 2:i * n + 13]).split(b'\0')[0].decode('latin-1') for i in range(6)]


# walking. A step from block a in direction d to b = a + STEP[d] is possible when the face of b towards a has a wall
# number whose flag bit 0 is set (ScummVM, calcNewBlockPositionAndTestPassability): of the preset numbers 0-24
# (EOB1 DGROUP:194b, EoB1WllFlagPreset) these are the open ones; higher numbers are taken as closed.
STEP = {0: -32, 1: 1, 2: 32, 3: -1}
EOB1['open'] = {0, 7, 12, 17, 22, 23, 24}
GAME['open'] = EOB1['open']
EOB2['open'] = EOB1['open']                               # TODO check against EoB2WllFlagPreset (DGROUP:2268)
KEYS = {'forward': 'up', 'back': 'down', 'left': 'left', 'right': 'right', 'turn_left': 'home', 'turn_right': 'pgup'}


def route(w, start, goals, avoid=()):
    """Shortest list of blocks from start to one of goals over open faces (BFS), or None."""
    prev, todo = {start: None}, [start]
    for b in todo:
        if b in goals:
            out = []
            while b is not None:
                out.append(b)
                b = prev[b]
            return out[::-1]
        for d, s in STEP.items():
            n = b + s
            if 0 <= n < 1024 and n not in prev and n not in avoid and w[n][d ^ 2] in GAME['open']:
                prev[n] = b
                todo.append(n)
    return None


def key(p, what, wait=True):
    """Press a movement key; wait for the position or direction to change (False when it did not)."""
    before = position(p)
    p.press(KEYS[what])
    if not wait:
        return True
    t0 = p.tick
    p.until(lambda: position(p) != before or p.tick - t0 > 500, limit=600)
    moved = position(p) != before
    p.settle(quiet=40, limit=400)
    return moved


def face(p, d):
    cur = position(p)[2]
    turn = (d - cur) % 4
    if turn == 3:
        key(p, 'turn_left')
    elif turn:
        for _ in range(turn):
            key(p, 'turn_right')


def walk(p, path):
    """Follow a route; stops early (returns False) when a step is refused."""
    for nxt in path[1:]:
        cur = position(p)[1]
        d = next(k for k, s in STEP.items() if cur + s == nxt)
        face(p, d)
        if not key(p, 'forward'):
            return False
    return True


def front(p):
    _l, b, d = position(p)
    return b + STEP[d]


def approach(p):
    """Walk up to the nearest reachable monster and face it. Returns False when none is reachable."""
    _l, cur, _d = position(p)
    targets = {m[2] for m in monsters(p)}
    path = route(walls(p), cur, targets)
    if not path:
        return False
    if len(path) > 2:
        walk(p, path[:-1])
    _l, cur, _d = position(p)
    d = next((k for k, s in STEP.items() if cur + s == path[-1]), None)
    if d is not None:
        face(p, d)
    return True


# scripted encounters (EOB2's forest: an old woman) put their text and INQUIRE / ATTACK / LEAVE over the movement
# arrows and the compass; the answers come with an OK button below
ARROWS, TALK = (3, 128, 66, 159), (0, 121, 319, 199)
INQUIRE, ATTACK, LEAVE, TALK_OK = (52, 157), (160, 157), (268, 157), (268, 193)


def leave_encounter(p, arrows):
    """When the movement arrows differ from `arrows` (their digest on the play field), an encounter is open: LEAVE,
    then OK through the answers until the play field is back."""
    if p.box(ARROWS, (p.pointer(),)) == arrows:
        return False
    p.shot('encounter')
    p.mark('encounter')
    for _ in range(12):
        for xy in (LEAVE, TALK_OK):
            if p.box(ARROWS, (p.pointer(),)) == arrows:
                return True
            p.click_wait(xy, TALK, quiet=200, limit=600, required=False)
    p.shot('timeout')
    raise SystemExit('%s: the encounter did not end (tick %d)' % (p.name, p.tick))


def fight(p, hands=(0, 1), kills=1, limit=60000, cast=None):
    """Attack the monsters in front with the given characters' primary hands (right button), walking up to the next
    one in between, until `kills` monsters died, `limit` ticks passed or the party is down (living(); no click then,
    since a click would answer the game's defeat message). cast(p) is called once, at the first monster in front (for
    a spell). An encounter on the way is left (leave_encounter; EOB2 only, EOB1 has no such dialogues here)."""
    t0, start = p.tick, len(monsters(p))
    arrows = p.box(ARROWS, (p.pointer(),))
    while p.tick - t0 < limit and start - len(monsters(p)) < kills and living(p):
        if GAME['encounters'] and leave_encounter(p, arrows):
            continue
        if any(m[2] == front(p) for m in monsters(p)):
            if cast:
                cast(p)
                cast = None
            for i in hands:
                if not living(p):
                    break
                p.click(*HAND[i], button='R')
            p.wait(150)
        elif not approach(p):
            break
    return start - len(monsters(p))


def pick_up(p):
    """Take the first item found on the floor in front onto the pointer ('... TAKEN.' in the message lines)."""
    for xy in FLOOR_HERE + FLOOR_AHEAD:
        if p.click_wait(xy, MESSAGES, quiet=60, limit=300, required=False) is not None:
            return True
    return False


# spell menu (opens below the view when a spellbook or holy symbol is used), inventory (ScummVM's button table)
SPELL_ROW = [(110, 132 + 6 * i) for i in range(6)]
SPELL_ABORT = (110, 170)
FLOOR_AHEAD = [(44, 86), (133, 86)]                       # items on the floor: near half of the block in front
FLOOR_HERE = [(44, 110), (133, 110)]                      # front half of the party's own block
MESSAGES = (0, 177, 286, 199)
INV_BACKPACK = [(189 + 18 * (i % 2), 48 + 18 * (i // 2)) for i in range(14)]
INV_PREV, INV_NEXT, INV_CLOSE = (284, 42), (307, 42), (197, 19)


# camp menu (EOB.EXE): Rest Party, Memorize Spells, Pray for Spells, Scribe Scrolls, Preferences, Game Options
CAMP_ITEMS = [(88, 26 + 17 * i) for i in range(6)]
CAMP_EXIT = (148, 128)
CAMP_TITLE = (0, 0, 170, 9)                               # 'Camp:', 'Resting party.', 'Game Options:' ...
YES, NO = (32, 63), (144, 63)                            # 'Are you sure ...?'


# ---- tours shared by the scenarios ----------------------------------------------------------------------------

PLAIN_PARTY = [
    (0, 'human m', 0, 0, 0, 'Ann', []),
    (1, 'elf f', 2, 2, 1, 'Bob', []),
    (2, 'dwarf m', 1, 0, 2, 'Cid', []),
    (3, 'halfling m', 2, 3, 3, 'Dee', []),
]
MIXED_PARTY = [                                           # the same, with reroll, faces and modify on the way
    (0, 'human m', 0, 0, 0, 'Ann', ['reroll', 'faces', 'next', 'face1']),
    (1, 'elf f', 2, 2, 1, 'Bob', []),
    (2, 'dwarf m', 1, 0, 2, 'Cid', ['modify', 'plus', 'plus', 'minus', 'ok']),
    (3, 'halfling m', 2, 3, 3, 'Dee', []),
]
LEVER_AT, DOOR = 14 * 32 + 13, 13 * 32 + 14              # (13,14) facing north; the portcullis at (14,13)


def menu(p, xy, label=None, button='L'):
    p.click(xy[0], xy[1], button)
    p.settle(quiet=200, limit=1500)
    if label:
        p.shot(label)


VIEW = (0, 0, 175, 120)


def open_camp(p, label=None, tries=8):
    """Click CAMP until the camp menu covers the view (after loading a game the click is ignored for a while)."""
    for _ in range(tries):
        if p.click_wait(CAMP, VIEW, quiet=200, limit=1500, required=False) is not None:
            if label:
                p.shot(label)
            return
        p.wait(500)
    p.shot('timeout')
    raise SystemExit('%s: the camp did not open (tick %d)' % (p.name, p.tick))


# EOB2's camp lists (scrolls to scribe, spells to memorize or pray for): the click rows, found by clicking through
# the prayer list (their hit boxes do not sit evenly on the text rows)
LIST = [(60, y) for y in (51, 63, 72, 80, 88)]
LIST_CLEAR, LIST_EXIT = (36, 131), (148, 131)


def rest(p, label='rested', ask=False, refused=False):
    """Rest Party in the open camp menu. ask: the game first asks 'Will your healers heal the party?' (EOB2, with
    a healer and someone hurt), answered Yes. refused: 'You can't rest here, monsters are near.' closes the camp.
    Otherwise the camp menu is open again at the end ('All characters are fully rested.' dismissed)."""
    camp = p.box(CAMP_TITLE)
    menu(p, CAMP_ITEMS[0])
    p.settle(quiet=600, limit=30000)
    if ask:
        p.shot('ask')
        menu(p, YES)
        p.settle(quiet=600, limit=60000)
    if label:
        p.shot(label)
    if not refused and p.box(CAMP_TITLE) != camp:
        menu(p, (88, 60))


def prepare(p):
    """Camp: Bob memorizes Magic Missile twice, Cid prays for Cure Light Wounds twice, Bless and Protect-Evil, rest."""
    menu(p, CAMP)
    camp = p.box(CAMP_TITLE)
    menu(p, CAMP_ITEMS[1])
    menu(p, (60, 59))
    menu(p, (60, 59))
    menu(p, (148, 131))
    menu(p, CAMP_ITEMS[2])
    for y in (59, 59, 51, 83):
        menu(p, (60, y))
    menu(p, (148, 131))
    menu(p, CAMP_ITEMS[0])
    p.settle(quiet=600, limit=20000)
    if p.box(CAMP_TITLE) != camp:                         # 'All characters are fully rested.' (not always shown)
        menu(p, (88, 60))
    menu(p, CAMP_EXIT, 'rested')


def perished(p):
    """The whole party is down: EOB1 shows its defeat message, waits for a click and returns to DOS (EOB.EXE
    0de8:093b, then the shutdown at 07c8:058a)."""
    p.settle(quiet=200, limit=3000)
    p.shot('perished')
    p.mark('perished')
    p.click(*VIEW_MID, ends=True)                         # the game ends on the press, before the release
    p.until(lambda: p.m.halted, limit=6000, what='the return to DOS')


VIEW_MID = (88, 60)


def combat_tour(p):
    """From the start: camp (spells, rest), the lever and the portcullis, a fight with Magic Missile, Cure Light
    Wounds, the dropped item into Dee's backpack, the inventory pages, then any other reachable monsters. Returns
    False when the party died on the way (perished(): the game ended in DOS)."""
    p.mark('dungeon')
    prepare(p)
    menu(p, OFFHAND[1], 'spellbook', button='R')        # Bob's spell menu, closed again
    menu(p, SPELL_ABORT)
    walk(p, route(walls(p), position(p)[1], {LEVER_AT}))
    face(p, 0)
    menu(p, (88, 50), 'lever')
    p.until(lambda: walls(p)[DOOR][2] == 12, limit=5000, what='the portcullis open')
    p.mark('door')

    def missile(p):
        p.click(*OFFHAND[1], button='R')
        p.settle(quiet=60, limit=300)
        p.click(*SPELL_ROW[0])
        p.shot('missile')

    n = fight(p, kills=1, limit=20000, cast=missile)
    if not living(p):
        perished(p)
        return False
    p.shot('kill')
    p.mark('kill%d' % n)
    menu(p, OFFHAND[2], 'holy', button='R')            # Cid's spell menu
    menu(p, SPELL_ROW[1], 'cure')                      # Cure Light Wounds, then whom
    menu(p, PORTRAIT[0], 'cured')
    key(p, 'forward')                                   # where the kobold stood: its dagger lies there
    pick_up(p)
    p.shot('picked')
    menu(p, FACE[3], 'inventory')                       # Dee's inventory: into the last backpack slot
    menu(p, INV_BACKPACK[13], 'stowed')
    menu(p, INV_NEXT, 'next')
    menu(p, INV_PREV)
    menu(p, INV_PREV, 'prev')
    menu(p, INV_CLOSE, 'closed')
    p.mark('inventory')
    n = fight(p, kills=3, limit=40000)
    if not living(p):
        perished(p)
        return False
    p.shot('fought')
    p.mark('fought%d' % n)
    return True


def save_and_load(p):
    """Camp, Game Options: save (Yes), then load it back (Yes); ends in the dungeon."""
    menu(p, CAMP)
    menu(p, CAMP_ITEMS[5])
    menu(p, CAMP_ITEMS[1])
    menu(p, YES, 'saved')
    menu(p, (88, 100))                                    # 'Game saved.'
    menu(p, CAMP_ITEMS[0])
    menu(p, YES)
    p.settle(quiet=600, limit=12000)
    p.shot('loaded')
    p.mark('loaded')

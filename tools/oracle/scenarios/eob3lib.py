# SPDX-License-Identifier: GPL-2.0-or-later
"""Screen positions and steps shared by the EOB3 scenarios (the 32-bit oracle, oracle32.py).

Positions are mode-13h pixels. The main menu hit-tests 8 pixels below the drawn rows (the item under the pointer is
the one drawn 8 pixels higher), so its click points are the rows' lower neighbours."""

HEADER = ['game  eob3-gog', 'run   AESOP.EXE eye start', 'config driver=MCGA sound=sb mouse=yes helpers=skip',
          'clock 1993-11-01T12:00:00', 'cpu   ips=20000000', 'pit0  divisor-at-start=65536', 'start tick=0']
MENU = {'intro': (160, 112), 'continue': (160, 120), 'gather': (160, 128), 'summon': (160, 136),
        'abandon': (160, 144)}
MENU_BOX = (70, 100, 248, 147)
RESTORE_SLOTS = [(60, 22 + 8 * i) for i in range(12)]   # Restore Game list: slot 1 is GOG's "Quick Start Party"
VIEW = (0, 0, 175, 119)                                   # the 3D view
MESSAGE = (0, 178, 287, 199)                              # the message line
ARROWS = {'turn_left': (127, 134), 'forward': (146, 134), 'turn_right': (166, 134),
          'left': (127, 150), 'back': (146, 150), 'right': (166, 150)}
CAMP = (304, 188)
TICK_HZ = 70                                              # AIL sets the PIT to 70 Hz once the game runs


def to_menu(p):
    """Power-on to the main menu: the bootstrap launches the intro (CINE.EXE, skipped), then the menu."""
    p.until(lambda: p.s.bios.mode == 0x13 and p.s.launches, limit=2000, what='mode 13h after the intro launch')
    p.settle(quiet=60, limit=1000)
    p.shot('menu')
    p.mark('menu')


def quick_start(p):
    """Main menu → Continue the Quest → slot 1, "Quick Start Party"; waits until the party is in the forest."""
    p.act(lambda: p.click(*MENU['continue']), VIEW, (0, 0, 319, 199), quiet=60, limit=1500, at=MENU['continue'])
    p.shot('restore')
    p.act(lambda: p.click(*RESTORE_SLOTS[0]), VIEW, (0, 0, 319, 199), quiet=100, limit=3000, at=RESTORE_SLOTS[0])
    p.shot('forest')
    p.mark('forest')


def step(p, where, label=None, quiet=20):
    xy = ARROWS[where]
    p.act(lambda: p.click(*xy), VIEW, quiet=quiet, limit=600, at=xy)
    if label:
        p.shot(label)
FULL = (0, 0, 319, 199)
CAMP_ITEMS = {'rest': 9, 'pray': 18, 'memorize': 27, 'scribe': 36, 'drop': 45, 'break': 54,
              'save': 73, 'restore': 81, 'sounds': 90, 'numbers': 99, 'exit': 108}   # y of the camp menu's rows, x 80
SPELL_ROWS = [21 + 7 * i for i in range(8)]               # Memorize/Pray: the spell rows; [+] at x 9, [-] at x 24
SPELL_PLUS, SPELL_MINUS = 9, 24
SPELL_NEXT, SPELL_PREV, SPELL_DONE = (84, 98), (84, 105), (84, 112)
PORTRAITS = [(215, 35), (275, 35), (215, 70), (275, 70)]  # the party's portraits (front row, back row)
SAVE_SLOTS = RESTORE_SLOTS                                # Save Game: the same twelve rows


def click(p, xy, label=None, quiet=60, limit=3000):
    """click and wait until the screen has settled; a shot under label"""
    p.act(lambda: p.click(*xy), FULL, quiet=quiet, limit=limit, at=xy, required=False)
    if label:
        p.shot(label)


def camp_item(p, item, label=None, quiet=60):
    click(p, (80, CAMP_ITEMS[item]), label, quiet=quiet)
HANDS = [(232, 20), (304, 20), (232, 72), (304, 72)]      # each portrait's first hand (right button: use or attack)
SECOND_HANDS = [(232, 41), (304, 41), (232, 82), (304, 82)]
ABORT_SPELL = (45, 171)                                   # the spell panel's ABORT SPELL
GHOST_WALK = ['forward'] * 6 + ['turn_left'] + ['forward'] * 4 + ['turn_right', 'turn_right'] + ['forward'] * 8
YES, NO = (160, 175), (160, 182)                          # a scene's Yes/No question (the mausoleum's)
TOMB_ROUTE = ['turn_left'] + ['forward'] * 9 + ['turn_right'] + ['forward'] * 8   # start (7,24) east -> (15,15)


def party_square(p):
    """The party's square from the VM's own movement events (post_event 32: arrived, 46: turned), as (x, y), or None
    when it has not moved since the last call; needs p.s.trace_vm.record."""
    pos = None
    for ev in p.s.trace_vm.sink:
        if ev[0] == 'N' and ev[2] == 'post_event' and ev[3][0] == 0 and ev[3][1] in (32, 46):
            pos = (ev[3][2] & 0xFFFF, ev[3][2] >> 16)
    p.s.trace_vm.sink.clear()
    return pos


def fight(p, rounds=4):
    for _ in range(rounds):
        p.click(*HANDS[0], button='R')
        p.wait(10)
        p.click(*HANDS[1], button='R')
        p.wait(80)


def walk(p, route, start):
    """Walk route (ARROWS names) from square start; a step that does not move the party (a grave mist in the way)
    is fought for and tried again. Returns the square reached."""
    p.s.trace_vm.record = True
    p.s.trace_vm.sink.clear()
    pos = start
    for w in route:
        for _ in range(12):
            xy = ARROWS[w]
            p.act(lambda: p.click(*xy), VIEW, quiet=15, limit=300, at=xy, required=False)
            got = party_square(p)
            if w != 'forward' or (got and got != pos):
                pos = got or pos
                break
            fight(p)
        else:
            raise SystemExit('walk: stuck at %s' % (pos,))
    p.s.trace_vm.record = False
    p.s.trace_vm.sink.clear()
    return pos

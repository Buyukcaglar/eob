# SPDX-License-Identifier: GPL-3.0-or-later
"""Graphics driver link tables (docs/20-eob1-eob2-westwood-engine.md §4).

A driver (*.OVL) starts with 'JMP init' and a table of far pointers at offset 3. Its link routine walks the game's
table of the same length slot by slot: where the game's slot is null it stores the driver's own entry (an export),
where it holds a far pointer the driver takes it (an import, a game callback) into its own slot. So after linking,
'call far [table + 4k]' in the game reaches export k of whichever driver is loaded, and 'call far cs:[3 + 4k]' in a
driver reaches the game's callback k.

The game's table is found by that signature: the run of DGROUP dwords that is null exactly where the drivers export
and a relocated far pointer exactly where they import. All drivers of a game export the same slots.
"""
import glob, os, struct

from image import Program

_cache = {}


def load(path):
    path = os.path.abspath(path)
    if path not in _cache:
        try:
            _cache[path] = Program(path)
        except (OSError, ValueError):
            _cache[path] = None
    return _cache[path]


def slots(drv):
    """Per slot of a driver: the export's offset in the driver, or None for an import."""
    out = []
    k = 3
    img = drv.image
    while k + 4 <= len(img) and ((k + 2) in drv.relocs or img[k:k + 4] == bytes(4)):
        out.append(struct.unpack_from('<H', img, k)[0] if (k + 2) in drv.relocs else None)
        k += 4
    return out


def drivers_near(prog):
    """The graphics drivers next to a program: [(file name, Program, slots)], sorted by name."""
    out = []
    for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(prog.path)), '*'))):
        if not path.upper().endswith('.OVL'):
            continue
        d = load(path)
        if d is not None and d.kind == 'driver':
            s = slots(d)
            if len(s) >= 8:
                out.append((os.path.basename(path).upper(), d, s))
    return out


def table(prog, drivers):
    """DGROUP offset of the game's link table, or None. Needs all drivers to agree and exactly one full match."""
    if prog.dgroup is None or not drivers:
        return None
    masks = {tuple(x is not None for x in s) for _n, _d, s in drivers}
    if len(masks) != 1:
        return None
    mask = masks.pop()
    img, ds = prog.image, prog.dgroup * 16
    hits = []
    for off in range(0, min(0x10000, len(img) - ds) - 4 * len(mask) + 1, 2):
        a = ds + off
        if all((img[a + 4 * i:a + 4 * i + 4] == bytes(4)) if ex else ((a + 4 * i + 2) in prog.relocs)
               for i, ex in enumerate(mask)):
            hits.append(off)
    return hits[0] if len(hits) == 1 else None


def link(prog):
    """For a game program: (table offset in DGROUP, drivers) or None."""
    if prog.kind == 'driver':
        return None
    drivers = drivers_near(prog)
    base = table(prog, drivers)
    return (base, drivers) if base is not None else None


def games_near(drv):
    """For a driver: the game programs next to it that link it: [(file name, Program, table offset)]."""
    out = []
    for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(drv.path)), '*'))):
        if not path.upper().endswith('.EXE'):
            continue
        g = load(path)
        if g is None or g.kind == 'driver':
            continue
        lk = link(g)
        if lk is not None:
            out.append((os.path.basename(path).upper(), g, lk[0]))
    return out


def game_slot(game, base, k):
    """(segment, offset) of the far pointer in the game's slot k, or None when the slot is null (an export)."""
    a = game.dgroup * 16 + base + 4 * k
    if (a + 2) not in game.relocs:
        return None
    off, seg = struct.unpack_from('<HH', game.image, a)
    return seg, off

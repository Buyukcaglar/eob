# SPDX-License-Identifier: GPL-3.0-or-later
"""The inspector's views of EOB1 and EOB2 (docs/9a-phase6.md section 4.1), read from the game-state bytes as the
oracle's schedule recorder takes them (tools/oracle/schedule.py: the digest's variables of derived/port/<game>/
sched.tsv in the original's layout, a far pointer as 01 00 00 00 or 0). The text is src/inspect/inspect.c's
insp_write, line for line: tools/inspect/check.py compares the two (exit criterion A1)."""
import struct

# per game: EoBCharacter (size, 16-bit hit points, offsets of hp, hpmax, ac, raceSex, cClass, food, level), the
# offsets of currentSub (None), currentBlock and currentDirection after currentLevel, LevelBlockProperty (size, the
# items' and the extra word's offsets), EoBMonsterInPlay's size
LAYOUT = {
    'eob1': dict(party=0xF3, hp16=False, o=(0x1B, 0x1C, 0x1D, 0x1F, 0x20, 0x23, 0x24), sub=None, block=2, dir=4,
                 cell=9, items=5, extra=7, monster=0x1C),
    'eob2': dict(party=0x159, hp16=True, o=(0x1B, 0x1D, 0x1F, 0x21, 0x22, 0x25, 0x26), sub=2, block=4, dir=6,
                 cell=10, items=6, extra=8, monster=0x1E),
}
ITEM = 0x0E


def s8(b, o):
    return struct.unpack_from('<b', b, o)[0]


def s16(b, o):
    return struct.unpack_from('<h', b, o)[0]


def u16(b, o):
    return struct.unpack_from('<H', b, o)[0]


def views(game, mark, program, data, variables):
    """the lines of one mark: data the state's bytes, variables [(name, size)] in their order"""
    out = ['mark %s program %s' % (mark, program or '-')]
    lay = LAYOUT.get(game)
    v, off = {}, 0
    for name, size in variables or ():
        if off + size > len(data):
            break
        v[name] = data[off:off + size]
        off += size
    if not lay or 'currentLevel' not in v or 'levelMap' not in v or len(v['levelMap']) < 1024 * lay['cell']:
        return out + ['nogame']
    lv = v['currentLevel']
    level = s16(lv, 0)
    sub = s16(lv, lay['sub']) if lay['sub'] is not None else 0
    block = u16(lv, lay['block'])
    out.append('pos level %d sub %d x %d y %d dir %d' % (level, sub, block & 31, (block >> 5) & 31,
                                                         s16(lv, lay['dir']) & 3))
    m, cs = v['levelMap'], lay['cell']
    for y in range(32):
        row = []
        for x in range(32):
            p = (y * 32 + x) * cs
            flags = m[p + 4] if cs == 9 else u16(m, p + 4)
            row.append('%s.%x.%x.%x' % (m[p:p + 4].hex(), flags, u16(m, p + lay['items']), u16(m, p + lay['extra'])))
        out.append('row %02d %s' % (y, ' '.join(row)))
    mons = v.get('monsters', b'')
    for i in range(len(mons) // lay['monster']):
        p = i * lay['monster']
        b = u16(mons, p + 2)
        if not b:
            continue
        out.append('monster %d type %d unit %d at %d,%d pos %d dir %d mode %d flags %x hp %d/%d' % (
            i, s8(mons, p), s8(mons, p + 1), b & 31, (b >> 5) & 31, s8(mons, p + 4), s8(mons, p + 5),
            s8(mons, p + 8), mons[p + 0x16], s16(mons, p + 0x0E), s16(mons, p + 0x0C)))
    items = v.get('items', b'')
    for i in range(1, len(items) // ITEM):
        p = i * ITEM
        b = s16(items, p + 6)
        if s8(items, p + 0x0C) != level or b <= 0:
            continue
        out.append('item %d type %d icon %d flags %x at %d,%d pos %d' % (
            i, s8(items, p + 4), s8(items, p + 3), items[p + 2], b & 31, (b >> 5) & 31, s8(items, p + 5)))
    party = v.get('party', b'')
    o_hp, o_hpmax, o_ac, o_race, o_class, o_food, o_level = lay['o']
    for i in range(len(party) // lay['party']):
        p = party[i * lay['party']:(i + 1) * lay['party']]
        if not p[1] & 1:
            continue
        raw = p[2:13].split(b'\0')[0]
        name = ''.join(chr(c) if 32 < c < 127 else '_' for c in raw) or '-'
        hp = s16(p, o_hp) if lay['hp16'] else s8(p, o_hp)
        hpmax = s16(p, o_hpmax) if lay['hp16'] else s8(p, o_hpmax)
        out.append('member %d flags %x name %s hp %d/%d ac %d race %d class %d level %d/%d/%d food %d' % (
            i, p[1], name, hp, hpmax, s8(p, o_ac), s8(p, o_race), s8(p, o_class), s8(p, o_level),
            s8(p, o_level + 1), s8(p, o_level + 2), p[o_food]))
    return out


# ---- EOB3: the AESOP VM's objects, by the variables their classes export (src/inspect/inspect3.c) ----------------
def _get(res, objs, i, var, k=0):
    """the variable's k-th element in object i's statics (signed), None when the class has none"""
    o = objs.get(i)
    v = o and res.var(o[0], var)
    if not v or k >= v[2]:
        return None
    t, off, _n = v
    w = {'B': 1, 'W': 2, 'L': 4}[t]
    st = o[1]
    if off + (k + 1) * w > len(st):
        return None
    return struct.unpack_from({'B': '<b', 'W': '<h', 'L': '<i'}[t], st, off + k * w)[0]


def _find(res, objs, var):
    for i in sorted(objs):
        if res.var(objs[i][0], var):
            return i
    return None


def views3(res, mark, objs):
    """the lines of one mark: objs {index: (class ordinal, statics bytes after the thunk)}"""
    out = ['mark %s program eob3' % mark]
    k, d = _find(res, objs, 'party_lvl'), _find(res, objs, 'lvlmap')
    if k is None or d is None:
        return out + ['nogame']
    g = lambda var, n=0: _get(res, objs, k, var, n) or 0     # noqa: E731
    gi = lambda i, var, n=0: _get(res, objs, i, var, n) or 0     # noqa: E731
    lvl, x, y, fdir = g('party_lvl') & 255, g('party_x') & 255, g('party_y') & 255, g('party_fdir') & 255
    out.append('pos level %d sub 0 x %d y %d dir %d' % (lvl, x, y, fdir))
    for yy in range(32):
        row = []
        for xx in range(32):
            c = yy * 32 + xx
            row.append('%02x.%x.%x.%x' % (gi(d, 'lvlmap', c) & 255,
                                          *(gi(d, 'lvlobj', 3 * c + j) & 0xFFFF for j in range(3))))
        out.append('row %02d %s' % (yy, ' '.join(row)))
    for i in sorted(objs):
        if i in (k, d) or res.var(objs[i][0], 'lvl') is None:
            continue
        if gi(i, 'lvl') & 255 != lvl:
            continue
        hp, df = _get(res, objs, i, 'hitpts'), _get(res, objs, i, 'decflags')
        out.append('object %d at %d,%d place %d region %d hp %s%s class %s' % (
            i, gi(i, 'x') & 255, gi(i, 'y') & 255, gi(i, 'place'), gi(i, 'region') & 255,
            '-' if hp is None else hp, '' if df is None else ' flags %x' % (df & 0xFFFF),
            res.name.get(objs[i][0], '?')))
    for s in range(6):
        p = g('player', s)
        if p is None or p <= 0 or p not in objs or res.var(objs[p][0], 'hpts') is None:
            continue
        gp = lambda var, n=0: gi(p, var, n)      # noqa: E731
        raw = bytes(gp('name', j) & 255 for j in range(20)).split(b'\0')[0]
        name = ''.join(chr(c) if 32 < c < 127 else '_' for c in raw) or '-'
        out.append('member %d object %d name %s hp %d/%d race %d class %d level %d/%d/%d food %d' % (
            s, p, name, gp('hpts'), gp('hmax'), gp('race') & 255, gp('classes') & 255, gp('levels', 0) & 255,
            gp('levels', 1) & 255, gp('levels', 2) & 255, gp('food')))
    return out

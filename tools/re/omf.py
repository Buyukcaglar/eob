# SPDX-License-Identifier: GPL-3.0-or-later
"""Intel/Microsoft OMF reader for Borland object files and libraries (docs/94-phase1.md WP4).

Usage: python -I tools/re/omf.py <file.LIB|file.OBJ> [--publics]

Reads what library matching needs: per module its name, segments (name, class, length), the bytes of each segment
(LEDATA/LIDATA), the fixup locations inside them with their targets, and the public symbols. Libraries: header
record F0h (page size), modules aligned to the page size, dictionary after F1h.

For the linker (tools/build/link.py, docs/96-phase2.md WP3) it also keeps each segment's alignment and combine type,
which bytes the data records set, every fixup in full (Link: location, frame and target methods and data,
displacement), the groups' member segments, the publics' groups, communal variables (COMDEF) and the start address
(MODEND).
"""
import os, struct, sys

LOC_SIZE = {0: 1, 1: 2, 2: 2, 3: 4, 4: 1, 5: 2}       # lobyte, offset, base, pointer, hibyte, loader offset
ALIGN = {0: 0, 1: 1, 2: 2, 3: 16, 4: 256, 5: 4}        # SEGDEF A field -> alignment in bytes (0 = absolute)


class Link:
    """One fixup in full. at: offset in its segment; loc: location type (LOC_SIZE); segrel: M bit (segment-relative,
    else self-relative); frame: (method, index) F0 segment, F1 group, F2 external, F4 location, F5 target; target:
    (method, index) T0 segment, T1 group, T2 external (indexes into the module's lists, 1-based); disp: target
    displacement."""
    __slots__ = ('at', 'loc', 'segrel', 'frame', 'target', 'disp')

    def __init__(self, at, loc, segrel, frame, target, disp):
        self.at, self.loc, self.segrel, self.frame, self.target, self.disp = at, loc, segrel, frame, target, disp

    def __repr__(self):
        return 'Link(%04x loc%d %s F%d:%s T%d:%s +%x)' % (self.at, self.loc, 'seg' if self.segrel else 'self',
                                                          self.frame[0], self.frame[1], self.target[0],
                                                          self.target[1], self.disp)


class Segment:
    def __init__(self, index, name, cls, length):
        self.index, self.name, self.cls, self.length = index, name, cls, length
        self.data = bytearray(length)
        self.mask = bytearray(length)                   # 1 = byte set by a fixup (unknown before linking)
        self.fixups = []                                # (offset, loc type, segment-relative, target)
        self.publics = []                               # (offset, name)
        self.align, self.combine, self.big = 1, 2, False  # bytes; combine 0 private, 2/4/7 public, 5 stack, 6 common
        self.init = bytearray(length)                   # 1 = byte set by LEDATA/LIDATA
        self.links = []                                 # [Link]

    @property
    def is_code(self):
        return self.cls.upper().endswith('CODE')

    def __repr__(self):
        return 'Segment(%s %s %d)' % (self.name, self.cls, self.length)


class Module:
    def __init__(self, offset):
        self.offset = offset                            # file offset of its THEADR
        self.name = ''
        self.lnames = ['']
        self.segments = [None]                          # 1-based
        self.groups = ['']
        self.externs = ['']
        self.publics = []                               # (segment index, offset, name)
        self.pubgroup = {}                              # public name -> group index (0: none)
        self.members = [[]]                             # group index -> [segment index]
        self.comdefs = []                               # (name, near: bool, bytes); also listed in externs
        self.start = None                               # MODEND start address: ((fm, fi), (tm, ti), disp) or None
        self.linnums = []                               # LINNUM: (segment index, source line, offset)

    def code_segments(self):
        return [s for s in self.segments[1:] if s.is_code and s.length]

    def __repr__(self):
        return 'Module(%s)' % self.name


def _index(d, k):
    b = d[k]
    if b & 0x80:
        return ((b & 0x7F) << 8) | d[k + 1], k + 2
    return b, k + 1


def _name(d, k):
    n = d[k]
    return d[k + 1:k + 1 + n].decode('latin-1'), k + 1 + n


def parse(data, start=0, page=None):
    """[Module] from an object file (page None) or the module area of a library."""
    mods = []
    k = start
    mod = None
    last = None                                         # (segment, offset) of the last LEDATA/LIDATA
    while k + 3 <= len(data):
        typ = data[k]
        ln = struct.unpack_from('<H', data, k + 1)[0]
        body = data[k + 3:k + 3 + ln - 1]
        nxt = k + 3 + ln
        if typ == 0xF1:                                 # library dictionary follows
            break
        if typ == 0x80:
            mod = Module(k)
            mod.name = _name(body, 0)[0]
        elif mod is None:
            k = nxt
            continue
        elif typ == 0x96:                               # LNAMES
            j = 0
            while j < len(body):
                s, j = _name(body, j)
                mod.lnames.append(s)
        elif typ in (0x98, 0x99):                       # SEGDEF
            acbp = body[0]
            j = 1
            if acbp >> 5 == 0:
                j += 3
            if typ == 0x98:
                length = struct.unpack_from('<H', body, j)[0]
                j += 2
            else:
                length = struct.unpack_from('<I', body, j)[0]
                j += 4
            if acbp & 2 and typ == 0x98:
                length = 0x10000
            si, j = _index(body, j)
            ci, j = _index(body, j)
            seg = Segment(len(mod.segments), mod.lnames[si], mod.lnames[ci], length)
            seg.align, seg.combine, seg.big = ALIGN.get(acbp >> 5, 1), (acbp >> 2) & 7, bool(acbp & 2)
            mod.segments.append(seg)
        elif typ == 0x9A:                               # GRPDEF
            gi, j = _index(body, 0)
            mod.groups.append(mod.lnames[gi])
            members = []
            while j < len(body) and body[j] == 0xFF:
                si, j = _index(body, j + 1)
                members.append(si)
            mod.members.append(members)
        elif typ == 0xB0:                               # COMDEF
            j = 0
            while j < len(body):
                s, j = _name(body, j)
                _t, j = _index(body, j)
                dt = body[j]
                j += 1
                if dt == 0x61:                          # far: number of elements, element size
                    n, j = _comlen(body, j)
                    e, j = _comlen(body, j)
                    size, near = n * e, False
                else:                                   # 0x62 near (or a segment index): size
                    size, j = _comlen(body, j)
                    near = True
                mod.externs.append(s)
                mod.comdefs.append((s, near, size))
        elif typ in (0x8C, 0xB4):                       # EXTDEF / LEXTDEF
            j = 0
            while j < len(body):
                s, j = _name(body, j)
                _t, j = _index(body, j)
                mod.externs.append(s)
        elif typ in (0x90, 0x91, 0xB6, 0xB7):           # PUBDEF / LPUBDEF
            j = 0
            g, j = _index(body, j)
            si, j = _index(body, j)
            if si == 0:
                j += 2
            w = 4 if typ & 1 else 2
            while j < len(body):
                s, j = _name(body, j)
                off = struct.unpack_from('<I' if w == 4 else '<H', body, j)[0]
                j += w
                _t, j = _index(body, j)
                mod.publics.append((si, off, s))
                mod.pubgroup[s] = g
                if si:
                    mod.segments[si].publics.append((off, s))
        elif typ in (0xA0, 0xA1):                       # LEDATA
            si, j = _index(body, 0)
            w = 4 if typ & 1 else 2
            off = struct.unpack_from('<I' if w == 4 else '<H', body, j)[0]
            j += w
            if si >= len(mod.segments):                 # Borland virtual segment (C++ COMDEF extension)
                last = None
                k = nxt
                continue
            seg = mod.segments[si]
            chunk = body[j:]
            _put(seg, off, chunk)
            last = (seg, off)
        elif typ in (0xA2, 0xA3):                       # LIDATA
            si, j = _index(body, 0)
            w = 4 if typ & 1 else 2
            off = struct.unpack_from('<I' if w == 4 else '<H', body, j)[0]
            j += w
            if si >= len(mod.segments):
                last = None
                k = nxt
                continue
            seg = mod.segments[si]
            out = bytearray()
            while j < len(body):
                j = _iterated(body, j, out, w)
            _put(seg, off, bytes(out))
            last = (seg, off)
        elif typ in (0x9C, 0x9D):                       # FIXUPP
            _fixupp(mod, body, last)
        elif typ in (0x94, 0x95):                       # LINNUM (Borland -y): source line -> segment offset
            _g, j = _index(body, 0)
            si, j = _index(body, j)
            w = 4 if typ & 1 else 2
            while j + 2 + w <= len(body):
                line = struct.unpack_from('<H', body, j)[0]
                off = struct.unpack_from('<I' if w == 4 else '<H', body, j + 2)[0]
                mod.linnums.append((si, line, off))
                j += 2 + w
        elif typ in (0x8A, 0x8B):                       # MODEND
            if body and body[0] & 0x40:                 # start address present (logical)
                fd = body[1]
                j = 2
                fm, tm = (fd >> 4) & 7, fd & 3
                fi = 0
                if fm < 3:
                    fi, j = _index(body, j)
                ti, j = _index(body, j)
                disp = struct.unpack_from('<H', body, j)[0] if not fd & 4 and j + 2 <= len(body) else 0
                mod.start = ((fm, fi), (tm, ti), disp)
            mods.append(mod)
            mod = None
            if page:
                nxt = (nxt + page - 1) // page * page
        k = nxt
    return mods


def _put(seg, off, chunk):
    if off + len(chunk) > len(seg.data):                # tolerate a SEGDEF length shorter than its data
        seg.data.extend(bytes(off + len(chunk) - len(seg.data)))
        seg.mask.extend(bytes(off + len(chunk) - len(seg.mask)))
    if off + len(chunk) > len(seg.init):
        seg.init.extend(bytes(off + len(chunk) - len(seg.init)))
    seg.data[off:off + len(chunk)] = chunk
    seg.init[off:off + len(chunk)] = bytes([1]) * len(chunk)


def _comlen(b, j):
    """COMDEF length field: one byte, or 81h + u16, 84h + u24, 88h + u32."""
    v = b[j]
    if v < 0x80:
        return v, j + 1
    n = {0x81: 2, 0x84: 3, 0x88: 4}[v]
    return int.from_bytes(b[j + 1:j + 1 + n], 'little'), j + 1 + n


def _iterated(b, j, out, w):
    rep = struct.unpack_from('<H' if w == 2 else '<I', b, j)[0]
    j += w
    blocks = struct.unpack_from('<H', b, j)[0]
    j += 2
    if blocks == 0:
        n = b[j]
        piece = b[j + 1:j + 1 + n]
        j += 1 + n
    else:
        sub = bytearray()
        for _ in range(blocks):
            j = _iterated(b, j, sub, w)
        piece = bytes(sub)
    out.extend(piece * rep)
    return j


def _fixupp(mod, b, last):
    """Mask the fixed-up bytes of the last data record and remember each fixup's target."""
    threads = {}
    j = 0
    while j < len(b):
        h = b[j]
        if not h & 0x80:                                # THREAD
            frame = bool(h & 0x40)
            method = (h >> 2) & 7
            j += 1
            idx = None
            if (frame and method < 3) or (not frame and method < 4):
                idx, j = _index(b, j)
            threads[(frame, h & 3)] = (method, idx)
            continue
        locat = (h << 8) | b[j + 1]
        segrel = bool(locat & 0x4000)
        loc = (locat >> 10) & 0xF
        drec = locat & 0x3FF
        j += 2
        fd = b[j]
        j += 1
        fidx = 0
        if fd & 0x80:
            fmethod, fidx = threads[(True, (fd >> 4) & 3)]
        else:
            fmethod = (fd >> 4) & 7
            if fmethod < 3:
                fidx, j = _index(b, j)
        if fd & 0x08:
            tmethod, tidx = threads[(False, fd & 3)]
            tmethod &= 3
        else:
            tmethod = fd & 3
            tidx, j = _index(b, j)
        if not fd & 0x04:
            disp = struct.unpack_from('<H', b, j)[0]
            j += 2
        else:
            disp = 0
        if last is None:
            continue
        seg, base = last
        at = base + drec
        seg.links.append(Link(at, loc, segrel, (fmethod, fidx or 0), (tmethod, tidx), disp))
        n = LOC_SIZE.get(loc, 2)
        for k in range(n):
            if at + k < len(seg.mask):
                seg.mask[at + k] = 1
        kind = {0: 'seg', 1: 'grp', 2: 'ext', 3: 'frame'}[tmethod]
        name = None
        if kind == 'seg':
            name = mod.segments[tidx].name if tidx < len(mod.segments) else '?'
        elif kind == 'grp':
            name = mod.groups[tidx] if tidx < len(mod.groups) else '?'
        elif kind == 'ext':
            name = mod.externs[tidx] if tidx < len(mod.externs) else '?'
        seg.fixups.append((at, loc, segrel, (kind, name, disp)))


def read(path):
    with open(path, 'rb') as fh:
        d = fh.read()
    if d[0] == 0xF0:                                    # library
        page = struct.unpack_from('<H', d, 1)[0] + 3
        return parse(d, page, page)
    return parse(d)


def main(argv):
    mods = read(argv[0])
    for m in mods:
        segs = ', '.join('%s/%s %d' % (s.name, s.cls, s.length) for s in m.segments[1:])
        print('%s: %s' % (m.name, segs))
        if '--publics' in argv:
            for si, off, name in m.publics:
                print('    %s %s:%04x' % (name, m.segments[si].name if si else 'abs', off))
    print('%d modules' % len(mods))


if __name__ == '__main__':
    main(sys.argv[1:])

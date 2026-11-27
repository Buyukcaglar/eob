# SPDX-License-Identifier: GPL-2.0-or-later
"""Intel OMF object files (MASM 6 and Watcom C 9.5 output) and their placement in a linked image.

`python tools/oracle/omf.py <objdir> <exe> [--out tsv]` finds every segment of every `.OBJ` in the LE executable
(bytes compared with the fixup locations masked) and writes each public and local public symbol with its object
number and offset: the oracle's hook addresses for INTERP.EXE (docs/99-phase5.md WP2).
"""
import collections, glob, os, struct, sys

LOC_SIZE = {0: 1, 1: 2, 2: 2, 3: 4, 4: 1, 5: 2, 9: 4, 11: 6, 13: 4}


def _idx(d, p):
    b = d[p]
    if b & 0x80:
        return ((b & 0x7F) << 8) | d[p + 1], p + 2
    return b, p + 1


def _name(d, p):
    n = d[p]
    return d[p + 1:p + 1 + n].decode('latin1'), p + 1 + n


class Obj:
    """Segments (name, class, bytes, mask) and symbols (name, segment index, offset, local) of one object file."""

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        d = open(path, 'rb').read()
        self.lnames = ['']
        self.segs = [None]           # 1-based: dict(name, cls, length, data, mask)
        self.syms = []
        self.refs = []               # (segment, offset, target segment, displacement) of 32-bit segment fixups
        self.externs = ['']          # 1-based EXTDEF/LEXTDEF names
        self.xrefs = []              # (segment, offset, extern index, displacement, self-relative) of 32-bit fixups
        last = None                  # (segment index, offset) of the last LEDATA/LIDATA
        p = 0
        while p < len(d):
            t, n = d[p], struct.unpack_from('<H', d, p + 1)[0]
            body = d[p + 3:p + 3 + n - 1]
            p += 3 + n
            big = t & 1
            w = 4 if big else 2
            if t == 0x96:                                   # LNAMES
                q = 0
                while q < len(body):
                    s, q = _name(body, q)
                    self.lnames.append(s)
            elif t in (0x98, 0x99):                         # SEGDEF
                acbp = body[0]
                q = 1
                if acbp >> 5 == 0:
                    q += 3
                length = struct.unpack_from('<I' if big else '<H', body, q)[0]
                q += w
                if acbp & 2:
                    length = 1 << (32 if big else 16)
                si, q = _idx(body, q)
                ci, q = _idx(body, q)
                self.segs.append(dict(name=self.lnames[si], cls=self.lnames[ci], length=length,
                                      data=bytearray(length), mask=bytearray(length), known=bytearray(length)))
            elif t in (0x90, 0x91, 0xB6, 0xB7):              # PUBDEF, LPUBDEF
                q = 0
                _g, q = _idx(body, q)
                si, q = _idx(body, q)
                if si == 0:
                    q += 2
                while q < len(body):
                    s, q = _name(body, q)
                    off = struct.unpack_from('<I' if big else '<H', body, q)[0]
                    q += w
                    _ti, q = _idx(body, q)
                    self.syms.append((s, si, off, t >= 0xB6))
            elif t in (0x8C, 0xB4):                         # EXTDEF, LEXTDEF
                q = 0
                while q < len(body):
                    s_, q = _name(body, q)
                    _ti, q = _idx(body, q)
                    self.externs.append(s_)
            elif t in (0xA0, 0xA1):                         # LEDATA
                si, q = _idx(body, 0)
                off = struct.unpack_from('<I' if big else '<H', body, q)[0]
                q += w
                chunk = body[q:]
                self._put(si, off, chunk)
                last = (si, off, None)
            elif t in (0xA2, 0xA3):                         # LIDATA
                si, q = _idx(body, 0)
                off = struct.unpack_from('<I' if big else '<H', body, q)[0]
                q += w
                out = bytearray()
                while q < len(body):
                    q = self._iter(body, q, big, out)
                self._put(si, off, out)
                last = (si, off, len(out))                  # fixups on iterated data repeat: mask it all
            elif t in (0x9C, 0x9D):                         # FIXUPP
                q = 0
                while q < len(body):
                    b = body[q]
                    if not b & 0x80:                        # THREAD
                        meth = (b >> 2) & 7
                        q += 1
                        if (b & 0x40 and meth < 3) or not b & 0x40:
                            _i, q = _idx(body, q)
                        continue
                    loc = ((b << 8) | body[q + 1])
                    q += 2
                    kind = (loc >> 10) & 0x0F
                    at = loc & 0x3FF
                    fix = body[q]
                    q += 1
                    if not fix & 0x80 and ((fix >> 4) & 7) < 3:
                        _i, q = _idx(body, q)
                    tmeth, tidx, disp = None, None, 0
                    if not fix & 0x08:
                        tmeth = fix & 3
                        tidx, q = _idx(body, q)
                    if not fix & 0x04:
                        disp = struct.unpack_from('<I' if big else '<H', body, q)[0]
                        q += w
                    if last is not None and last[2] is None and tmeth == 0 and loc & 0x4000 and kind in (9, 13):
                        self.refs.append((last[0], last[1] + at, tidx, disp))
                    if last is not None and last[2] is None and tmeth == 2 and kind in (9, 13):
                        self.xrefs.append((last[0], last[1] + at, tidx, disp, not loc & 0x4000))
                    if last is not None:
                        si, base, iterated = last
                        seg = self.segs[si]
                        if iterated is not None:
                            seg['mask'][base:base + iterated] = b'' * iterated
                            continue
                        for k in range(LOC_SIZE.get(kind, 4)):
                            if base + at + k < len(seg['mask']):
                                seg['mask'][base + at + k] = 1
            # other records (THEADR, COMENT, EXTDEF, GRPDEF, MODEND ...) carry nothing needed here

    def _put(self, si, off, chunk):
        seg = self.segs[si]
        end = off + len(chunk)
        if end > len(seg['data']):
            seg['data'].extend(bytes(end - len(seg['data'])))
            seg['mask'].extend(bytes(end - len(seg['mask'])))
            seg['known'].extend(bytes(end - len(seg['known'])))
        seg['data'][off:end] = chunk
        seg['known'][off:end] = b'\x01' * len(chunk)

    def _iter(self, d, q, big, out):
        rep = struct.unpack_from('<I' if big else '<H', d, q)[0]
        q += 4 if big else 2
        blocks = struct.unpack_from('<H', d, q)[0]
        q += 2
        if blocks == 0:
            n = d[q]
            content = d[q + 1:q + 1 + n]
            q += 1 + n
            out += content * rep
            return q
        start = len(out)
        for _ in range(blocks):
            q = self._iter(d, q, big, out)
        block = bytes(out[start:])
        out += block * (rep - 1)
        return q


def find_segment(seg, image, align=1):
    """Offsets in image where seg's known, unmasked bytes all match."""
    data, mask, known = seg['data'], seg['mask'], seg['known']
    n = len(data)
    if n == 0 or not any(known):
        return []
    # the longest run of known unmasked bytes is the search key
    best, cur, start = (0, 0), 0, 0
    for i in range(n):
        if known[i] and not mask[i]:
            if cur == 0:
                start = i
            cur += 1
            if cur > best[0] and len(set(data[start:i + 1])) > 2:      # runs of one or two byte values are no key
                best = (cur, start)
        else:
            cur = 0
    klen, kpos = best
    if klen < 8:
        return []
    key = bytes(data[kpos:kpos + klen])
    hits = []
    p = image.find(key)
    while p >= 0:
        base = p - kpos
        if base >= 0 and base + n <= len(image) and base % align == 0:
            if all(image[base + i] == data[i] for i in range(n) if known[i] and not mask[i]):
                hits.append(base)
        p = image.find(key, p + 1)
    return hits


def main(argv):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import le32
    objdir, exe = argv[0], argv[1]
    out = argv[argv.index('--out') + 1] if '--out' in argv else None
    le = le32.LE(open(exe, 'rb').read(), os.path.basename(exe))
    bases = []
    b = 0
    for o in le.objects:
        bases.append(b)
        b += (max(o['vsize'], o['count'] * le.page_size) + 0xFFFF) & ~0xFFFF
    image = bytearray(b)

    def put(addr, data):
        image[addr:addr + len(data)] = data
    le.load(put, bases, 0, 0)
    image = bytes(image)
    rows = []
    externs = {}
    for path in sorted(glob.glob(os.path.join(objdir, '*.OBJ'))):
        o = Obj(path)
        placed = {}
        for si, seg in enumerate(o.segs[1:], 1):
            if not seg['length'] or not any(seg['known']):
                continue
            hits = find_segment(seg, image)
            if len(hits) == 1:
                placed[si] = hits[0]
            print('%-13s %-6s %6d bytes: %s' % (o.name, seg['name'], len(seg['data']), '%#x' % hits[0] if len(hits) == 1
                                                     else '%d places' % len(hits)), file=sys.stderr)
        votes = {}                                         # the other segments through the placed ones' fixups
        for si, at, ti, disp in o.refs:
            if si in placed and ti not in placed:
                val = struct.unpack_from('<I', image, placed[si] + at)[0]
                inline = struct.unpack_from('<I', bytes(o.segs[si]['data'][at:at + 4]).ljust(4, b'\0'))[0]
                cand = (val - disp - inline) & 0xFFFFFFFF
                votes.setdefault(ti, collections.Counter())[cand] += 1
        for ti, c in votes.items():
            (base, n), = c.most_common(1)
            placed[ti] = base
            print('%-13s %-6s %6d bytes: %#x (by %d of %d references)' % (
                o.name, o.segs[ti]['name'], o.segs[ti]['length'], base, n, sum(c.values())), file=sys.stderr)
        for si, at, xi, disp, rel in o.xrefs:             # external functions and data through the fixups
            if si not in placed:
                continue
            val = struct.unpack_from('<I', image, placed[si] + at)[0]
            lin = (placed[si] + at + 4 + val - disp if rel else val - disp) & 0xFFFFFFFF
            if not 0 <= lin - bases[0] < len(image):
                continue
            obj = max(i for i, base in enumerate(bases) if base <= lin)
            externs.setdefault((o.externs[xi], obj + 1, lin - bases[obj]), o.name)
        for name, si, off, local in o.syms:
            if si not in placed:
                continue
            lin = placed[si] + off
            obj = max(i for i, base in enumerate(bases) if base <= lin)
            rows.append((name, o.name, o.segs[si]['name'], 'local' if local else 'public', obj + 1, lin - bases[obj]))
        if o.segs[1:] and not placed:
            print('%s: not found' % o.name, file=sys.stderr)
    known = {(r[4], r[5]) for r in rows}
    byname = {}
    for (name, obj, off), src in sorted(externs.items()):
        byname.setdefault(name, set()).add((obj, off))
    for name, places in sorted(byname.items()):
        if len(places) != 1:
            print('extern %s: %d places, skipped' % (name, len(places)), file=sys.stderr)
            continue
        (obj, off), = places
        if (obj, off) not in known:
            rows.append((name, '(extern)', '', 'extern', obj, off))
    rows.sort(key=lambda r: (r[4], r[5]))
    text = '# name\tsource object\tsegment\tscope\tLE object\toffset\n' + ''.join(
        '%s\t%s\t%s\t%s\t%d\t%#07x\n' % r for r in rows)
    if out:
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    print('%d symbols' % len(rows), file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1:])

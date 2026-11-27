# SPDX-License-Identifier: GPL-3.0-or-later
"""Westwood PAK archive lister/extractor (EOB1 flavour: [u32 offset][name\\0]... index, data follows).

Usage: python -I pak.py list <file.pak>...
       python -I pak.py extract <file.pak> <outdir>
       python -I pak.py diff <a.pak> <b.pak>
"""
import sys, os, struct, hashlib


def entries(buf):
    out = []
    pos = 0
    first = None
    while True:
        off = struct.unpack_from('<I', buf, pos)[0]
        pos += 4
        if first is None:
            first = off
        # the index ends with an offset equal to the archive size (no name) or a zero offset
        if off == 0 or off >= len(buf) or pos >= first:
            break
        end = buf.index(b'\0', pos)
        name = buf[pos:end].decode('latin1')
        pos = end + 1
        if not name:
            break
        out.append([name, off])
    res = []
    for i, (name, off) in enumerate(out):
        nxt = out[i + 1][1] if i + 1 < len(out) else len(buf)
        res.append((name, off, nxt - off))
    return res


def main():
    cmd = sys.argv[1]
    if cmd == 'list':
        for p in sys.argv[2:]:
            buf = open(p, 'rb').read()
            es = entries(buf)
            print('== %s: %d entries' % (p, len(es)))
            for name, off, size in es:
                print('   %-14s %7d @%7d %s' % (name, size, off, buf[off:off + 8].hex()))
    elif cmd == 'extract':
        buf = open(sys.argv[2], 'rb').read()
        os.makedirs(sys.argv[3], exist_ok=True)
        for name, off, size in entries(buf):
            with open(os.path.join(sys.argv[3], name), 'wb') as f:
                f.write(buf[off:off + size])
    elif cmd == 'diff':
        a, b = (open(p, 'rb').read() for p in sys.argv[2:4])
        ea = {n: a[o:o + s] for n, o, s in entries(a)}
        eb = {n: b[o:o + s] for n, o, s in entries(b)}
        for n in sorted(set(ea) | set(eb)):
            if n not in ea or n not in eb:
                print('   only in %s: %s' % ('A' if n in ea else 'B', n))
            elif ea[n] != eb[n]:
                print('   differs: %-14s %6d -> %6d' % (n, len(ea[n]), len(eb[n])))


if __name__ == '__main__':
    main()

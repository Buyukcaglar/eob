# SPDX-License-Identifier: GPL-3.0-or-later
"""Fingerprint DOS executables: MZ header, overlays, extended headers, packers, compiler/runtime strings."""
import sys, os, re, struct

SIGS = [
    (rb'LZ91|LZ09', 'LZEXE'),
    (rb'PKLITE Copr', 'PKLITE'),
    (rb'Packed file is corrupt', 'MS EXEPACK'),
    (rb'diet', 'DIET?'),
    (rb'Borland C\+\+[^\0]{0,60}', 'Borland C++ RTL'),
    (rb'Turbo C\+\+[^\0]{0,60}', 'Turbo C++ RTL'),
    (rb'Turbo-C[^\0]{0,60}|Turbo C - [^\0]{0,60}', 'Turbo C RTL'),
    (rb'MS Run-Time Library[^\0]{0,60}', 'Microsoft C RTL'),
    (rb'Microsoft C[^\0]{0,40}', 'Microsoft C?'),
    (rb'WATCOM[^\0]{0,60}', 'Watcom'),
    (rb'DOS/4G[^\0]{0,40}', 'DOS/4G'),
    (rb'Rational Systems[^\0]{0,40}', 'Rational DOS/16M?'),
    (rb'FBOV', 'Borland VROOMM overlays (FBOV)'),
    (rb'Abnormal program termination', 'Borland/TC abort msg'),
    (rb'R6000|R6009', 'MSC runtime errors'),
    (rb'Null pointer assignment', 'C small/medium-model null check'),
    (rb'Divide error', 'C RTL divide error'),
    (rb'Westwood[^\0]{0,60}', 'Westwood string'),
    (rb'SSI[^\0]{0,30}', 'SSI string'),
    (rb'Miles[^\0]{0,40}', 'Miles string'),
]


def info(path):
    d = open(path, 'rb').read()
    out = ['== %s (%d bytes)' % (path, len(d))]
    if d[:2] not in (b'MZ', b'ZM'):
        out.append('   not MZ: ' + d[:16].hex())
        return out
    (cblp, cp, crlc, cparhdr, minalloc, maxalloc, ss, sp, csum, ip, cs, lfarlc, ovno) = struct.unpack_from('<13H', d, 2)
    image_end = cp * 512 - ((512 - cblp) if cblp else 0)
    hdr = cparhdr * 16
    out.append('   hdr=%d relocs=%d @0x%x  load=%d  min/max alloc=%#x/%#x  CS:IP=%04x:%04x SS:SP=%04x:%04x ovno=%d'
               % (hdr, crlc, lfarlc, image_end - hdr, minalloc, maxalloc, cs, ip, ss, sp, ovno))
    if len(d) > image_end:
        tail = d[image_end:image_end + 16]
        out.append('   OVERLAY/appended data: %d bytes at 0x%x, starts %s %r' % (len(d) - image_end, image_end, tail.hex(), tail[:8]))
    if lfarlc >= 0x40 and len(d) > 0x40:
        ne = struct.unpack_from('<I', d, 0x3C)[0]
        if 0 < ne < len(d) - 2 and d[ne:ne + 2] in (b'NE', b'LE', b'LX', b'PE'):
            out.append('   extended header %s at 0x%x' % (d[ne:ne + 2].decode(), ne))
    # find embedded BW / LE headers (DOS/4GW bound executables)
    for m in re.finditer(rb'(?:LE|LX)\x00\x00\x00\x00', d):
        out.append('   possible LE/LX header at 0x%x' % m.start())
        break
    seen = set()
    for rx, label in SIGS:
        m = re.search(rx, d)
        if m and label not in seen:
            seen.add(label)
            txt = m.group(0)[:70].decode('latin1').replace('\n', ' ')
            out.append('   [%s] @0x%x %r' % (label, m.start(), txt))
    entry = hdr + cs * 16 + ip
    if entry < len(d):
        out.append('   entry bytes: ' + d[entry:entry + 24].hex(' '))
    return out


if __name__ == '__main__':
    for p in sys.argv[1:]:
        if os.path.isfile(p):
            print('\n'.join(info(p)))

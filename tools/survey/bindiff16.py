# SPDX-License-Identifier: GPL-3.0-or-later
"""Byte-range diff of two same-layout real-mode MZ executables, with 16-bit disassembly of each changed region.

Usage: python -I bindiff16.py <a.exe> <b.exe> [--ctx N] [--max N]
File offsets inside the load image are shown as seg:off (relative to load segment 0).
"""
import sys, struct
from capstone import Cs, CS_ARCH_X86, CS_MODE_16


def ranges(a, b, gap=8):
    out = []
    i, n = 0, min(len(a), len(b))
    while i < n:
        if a[i] != b[i]:
            j = i
            last = i
            while j < n and (j - last) <= gap:
                if a[j] != b[j]:
                    last = j
                j += 1
            out.append((i, last + 1))
            i = last + 1
        else:
            i += 1
    return out


def main():
    a, b = (open(p, 'rb').read() for p in sys.argv[1:3])
    ctx = int(sys.argv[sys.argv.index('--ctx') + 1]) if '--ctx' in sys.argv else 6
    mx = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 60
    hdr = struct.unpack_from('<H', a, 8)[0] * 16
    cblp, cp = struct.unpack_from('<2H', a, 2)
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    md = Cs(CS_ARCH_X86, CS_MODE_16)
    rs = ranges(a, b)
    print('sizes %d / %d, %d differing ranges, %d bytes differ' % (len(a), len(b), len(rs), sum(x != y for x, y in zip(a, b))))
    for s, e in rs[:mx]:
        if s < hdr:
            where = 'MZ header'
        elif s < end:
            lin = s - hdr
            where = 'img %05x (%04x:%04x)' % (lin, lin >> 4, lin & 15)
        else:
            where = 'overlay/appended +%x' % (s - end)
        print('--- 0x%06x..0x%06x (%d bytes) %s' % (s, e, e - s, where))
        print('    A: ' + a[s:e].hex(' '))
        print('    B: ' + b[s:e].hex(' '))
        if hdr <= s < end:
            st = max(hdr, s - ctx)
            for tag, buf in (('A', a), ('B', b)):
                ins = list(md.disasm(buf[st:e + 12], st - hdr))
                print('    %s> ' % tag + ' ; '.join('%s %s' % (i.mnemonic, i.op_str) for i in ins[:10]))


if __name__ == '__main__':
    main()

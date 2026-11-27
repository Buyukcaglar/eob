# SPDX-License-Identifier: GPL-3.0-or-later
"""Rough function-level similarity between Borland real-mode EXEs (resident + VROOMM overlay code).

Functions are split at 'push bp; mov bp,sp' prologues; each is fingerprinted by its capstone
mnemonic sequence (operands ignored, so relocations/addresses don't matter).
Usage: python -I funcmatch.py <a.exe> <b.exe> [<c.exe> ...]
Reports: per file function counts and pairwise exact-fingerprint overlap (functions >= 8 insns).
"""
import sys, re, struct, hashlib
from capstone import Cs, CS_ARCH_X86, CS_MODE_16

MD = Cs(CS_ARCH_X86, CS_MODE_16)


def code_blobs(path):
    d = open(path, 'rb').read()
    cblp, cp = struct.unpack_from('<2H', d, 2)
    hdr = struct.unpack_from('<H', d, 8)[0] * 16
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    blobs = []
    if d[end:end + 4] == b'FBOV':
        _s, _ovr, tab, n = struct.unpack_from('<4sIII', d, end)
        for i in range(n):
            seg, maxoff, flags, _m = struct.unpack_from('<4H', d, tab + 8 * i)
            base = hdr + seg * 16
            if flags & 2 and d[base:base + 2] == b'\xcd\x3f':
                foff, csize = struct.unpack_from('<IH', d, base + 4)
                blobs.append(d[end + foff:end + foff + csize])
            elif flags == 1 and maxoff not in (0, 0xFFFF):
                blobs.append(d[base:base + maxoff])
    else:
        blobs.append(d[hdr:end])
    return blobs


def functions(path):
    fps = {}
    for blob in code_blobs(path):
        starts = [m.start() for m in re.finditer(rb'\x55\x8b\xec', blob)]
        for a, b in zip(starts, starts[1:] + [len(blob)]):
            mn = [i.mnemonic for i in MD.disasm(blob[a:b], 0)]
            if len(mn) >= 8:
                h = hashlib.md5(' '.join(mn).encode()).hexdigest()
                fps.setdefault(h, len(mn))
    return fps


if __name__ == '__main__':
    sets = {p: functions(p) for p in sys.argv[1:]}
    for p, s in sets.items():
        print('%-50s functions(>=8 insns, unique fingerprints)=%d, instructions=%d' % (p, len(s), sum(s.values())))
    ps = list(sets)
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            a, b = sets[ps[i]], sets[ps[j]]
            common = set(a) & set(b)
            print('%s <-> %s: %d identical fingerprints (%.0f%% of A by insns, %.0f%% of B by insns)' % (
                ps[i].split('/')[-1], ps[j].split('/')[-1], len(common),
                100.0 * sum(a[h] for h in common) / max(1, sum(a.values())),
                100.0 * sum(b[h] for h in common) / max(1, sum(b.values()))))

# SPDX-License-Identifier: GPL-3.0-or-later
"""Segment map for Borland C/C++ real-mode EXEs with VROOMM overlays (FBOV).

Usage: python -I bovl_map.py <EXE> [--tsv out.tsv]
Prints: MZ facts, FBOV header, segment table (resident code / overlay / data / bss),
overlay stub headers and entry points, per-segment function-prologue counts,
DGROUP location (from the C0 startup 'mov dx,DGROUP') and referenced data-file names.

Layout facts (verified on EOB1 EOB.EXE, INTRO.EXE and EOB2 START.EXE):
  FBOV header at end of load image: 'FBOV', u32 ovrsize, u32 segtab_fileoff, u32 segcount
  segment table entry: u16 seg, u16 maxoff, u16 flags (1=code, 2=overlay, 4=data), u16 minoff
  overlay stub at seg:0 : CD 3F, u16 memswap, u32 fileoff (rel. to FBOV data), u16 codesize,
                          u16 relocsize, u16 nentries, u16 prevstub, 16 bytes workarea,
                          then nentries * 5-byte entries 'CD 3F <u16 offset> 00'
"""
import sys, re, struct, collections


def load(path):
    d = open(path, 'rb').read()
    cblp, cp, crlc, cparhdr, minalloc, maxalloc, ss, sp, csum, ip, cs, lfarlc = struct.unpack_from('<12H', d, 2)
    hdr = cparhdr * 16
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    relocs = [struct.unpack_from('<HH', d, lfarlc + 4 * i) for i in range(crlc)]
    return dict(d=d, hdr=hdr, end=end, relocs=relocs, cs=cs, ip=ip, ss=ss, sp=sp)


def analyse(path):
    m = load(path)
    d, hdr, end = m['d'], m['hdr'], m['end']
    out = []
    p = out.append
    p('# %s' % path)
    p('load image %d bytes, header %d, relocations %d, entry %04x:%04x, stack %04x:%04x'
      % (end - hdr, hdr, len(m['relocs']), m['cs'], m['ip'], m['ss'], m['sp']))
    entry = hdr + m['cs'] * 16 + m['ip']
    dgroup = None
    if d[entry] == 0xBA:  # Borland C0: mov dx, DGROUP
        dgroup = struct.unpack_from('<H', d, entry + 1)[0]
        p('DGROUP = %04x (file 0x%x): %r' % (dgroup, hdr + dgroup * 16, d[hdr + dgroup * 16 + 4: hdr + dgroup * 16 + 48]))
    segs = []
    ovl = []
    if d[end:end + 4] == b'FBOV':
        _sig, ovrsize, tab, n = struct.unpack_from('<4sIII', d, end)
        p('FBOV: overlay data %d bytes at 0x%x, segment table at 0x%x, %d entries' % (ovrsize, end, tab, n))
        for i in range(n):
            seg, maxoff, flags, minoff = struct.unpack_from('<4H', d, tab + 8 * i)
            segs.append((seg, maxoff, flags, minoff))
    rows = []
    totals = collections.Counter()
    prolog = re.compile(rb'\x55\x8b\xec|\xc8..\x00')
    for i, (seg, maxoff, flags, minoff) in enumerate(segs):
        kind = {1: 'code', 3: 'OVERLAY', 0: 'seg', 4: 'data'}.get(flags, 'f%x' % flags)
        size = maxoff if maxoff != 0xFFFF else 0
        base = hdr + seg * 16
        extra = ''
        if flags & 2 and d[base:base + 2] == b'\xcd\x3f':
            _i, memswap, foff, csize, rsize, nent, prev = struct.unpack_from('<HHIHHHH', d, base)
            code = d[end + 16 + foff: end + 16 + foff + csize] if False else d[end + foff: end + foff + csize]
            ents = [struct.unpack_from('<H', d, base + 32 + 5 * k + 2)[0] for k in range(nent)]
            nf = len(prolog.findall(code))
            ovl.append(dict(idx=i, seg=seg, foff=foff, csize=csize, rsize=rsize, entries=ents, prologues=nf))
            extra = 'ovl fileoff=+0x%x code=%d relocs=%d entries=%d prologues=%d' % (foff, csize, rsize // 2, nent, nf)
            totals['overlay_code'] += csize
            totals['overlay_prologues'] += nf
        elif flags & 1:
            code = d[base:base + size]
            nf = len(prolog.findall(code))
            extra = 'prologues=%d' % nf
            totals['resident_code'] += size
            totals['resident_prologues'] += nf
        rows.append('%3d %04x %-7s size=%5d %s' % (i, seg, kind, size, extra))
    p('segments: %d (code %d, overlay %d, data %d, other %d)' % (
        len(segs), sum(1 for s in segs if s[2] == 1), sum(1 for s in segs if s[2] & 2),
        sum(1 for s in segs if s[2] == 4), sum(1 for s in segs if s[2] == 0)))
    p('totals: ' + ', '.join('%s=%d' % kv for kv in sorted(totals.items())))
    out.extend(rows)
    if dgroup is not None:
        ds = d[hdr + dgroup * 16: end]
        names = sorted(set(x.decode() for x in re.findall(rb'[A-Z0-9_]{1,8}\.(?:CPS|PAK|DAT|MAZ|INF|VCN|VMP|DEC|DCR|PAL|COL|EGA|ADL|SND|FNT|OVL|SAV|TMP|SHP|WSA|CMP|EXE|TXT|ME|BIN)', ds)))
        p('data-file names in DGROUP (%d): %s' % (len(names), ' '.join(names)))
    return out, ovl


if __name__ == '__main__':
    lines, _ = analyse(sys.argv[1])
    print('\n'.join(lines))

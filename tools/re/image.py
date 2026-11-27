# SPDX-License-Identifier: GPL-3.0-or-later
"""Program model for the Westwood real-mode programs (docs/94-phase1.md WP1).

Loads a DOS MZ program as it lies on disk, without running it:
  * the load image and its MZ relocations (segment words, value = link segment relative to the image);
  * the Borland FBOV segment table and the VROOMM overlays: stub segment, code, entries, fixups;
  * DGROUP (from the C0 'mov dx,DGROUP'); the code segments and their extent;
  * graphics driver modules (*.OVL): one segment, far-pointer slot table at offset 3.

Addresses ("spaces"):
  * resident code and data: space 'r', offset = linear offset in the load image (seg * 16 + off);
    written 'ssss:oooo' with the code segment the instruction belongs to;
  * overlay code: space 'oSSSS' (SSSS = the overlay's stub segment), offset relative to the overlay code;
    written 'oSSSS:oooo'.

Overlay fixups: each u16 in an overlay's fixup list is the offset of a segment word in its code. That word holds the
byte offset of an entry in the FBOV segment table (index * 8), not a segment; the overlay manager replaces it with
the segment when it loads the overlay. resolve_fixup() returns the link segment for both kinds.

FBOV (as in tools/survey/bovl_map.py): at the end of the load image 'FBOV', u32 overlay data size, u32 file offset
of the segment table, u32 entry count; overlay data starts 16 bytes after 'FBOV'. Segment table entries
{u16 seg, u16 maxoff, u16 flags (1 code, 2 overlay, 4 data), u16 minoff}. Overlay stub at seg:0: 'CD 3F', u16 memswap,
u32 code offset (relative to the overlay data), u16 code size, u16 fixup bytes, u16 entry count, u16 prev,
16-byte work area, then 5-byte entries 'CD 3F <u16 offset> 00'.
"""
import os, struct

STUB_HDR = 32
STUB_ENTRY = 5


class Segment:
    __slots__ = ('index', 'seg', 'size', 'flags', 'minoff')

    def __init__(self, index, seg, size, flags, minoff):
        self.index, self.seg, self.size, self.flags, self.minoff = index, seg, size, flags, minoff

    @property
    def kind(self):
        if self.flags & 2:
            return 'overlay'
        return {1: 'code', 4: 'data', 0: 'seg'}.get(self.flags, 'f%x' % self.flags)

    def __repr__(self):
        return 'Segment(#%d %04x %s size=%d)' % (self.index, self.seg, self.kind, self.size)


class Overlay:
    def __init__(self, segment, memswap, code_off, code, fixups, entries, prev):
        self.segment = segment                  # its Segment (the stub) in the FBOV table
        self.stub = segment.seg
        self.space = 'o%04x' % self.stub
        self.memswap, self.code_off, self.prev = memswap, code_off, prev
        self.code = code                        # bytes
        self.fixups = fixups                    # {offset of segment word: segment-table byte offset}
        self.entries = entries                  # [target offset in the overlay code], stub entry k at 32 + 5k

    def entry_offset(self, k):
        return STUB_HDR + STUB_ENTRY * k


class Program:
    """A real-mode program or driver module. kind: 'fbov' (large model with overlays), 'exe', 'driver'."""

    def __init__(self, path, name=None):
        self.path = path
        self.name = name or os.path.basename(path).upper()
        with open(path, 'rb') as fh:
            d = self.data = fh.read()
        if d[:2] != b'MZ':
            raise ValueError('%s: not an MZ executable' % path)
        (cblp, cp, crlc, cparhdr, self.minalloc, self.maxalloc, self.ss, self.sp, _csum, self.ip, self.cs,
         lfarlc) = struct.unpack_from('<12H', d, 2)
        self.hdr = cparhdr * 16
        self.end = cp * 512 - ((512 - cblp) if cblp else 0)
        self.image = d[self.hdr:self.end]
        self.relocs = {}                        # linear image offset of a segment word -> its link segment value
        for i in range(crlc):
            off, seg = struct.unpack_from('<HH', d, lfarlc + 4 * i)
            lin = seg * 16 + off
            self.relocs[lin] = struct.unpack_from('<H', self.image, lin)[0]
        self.reloc_order = [struct.unpack_from('<HH', d, lfarlc + 4 * i) for i in range(crlc)]
        self.segments, self.overlays = [], {}
        self.dgroup = None
        entry = self.cs * 16 + self.ip
        if self.image[entry:entry + 1] == b'\xba':          # Borland C0: mov dx, DGROUP
            self.dgroup = struct.unpack_from('<H', self.image, entry + 1)[0]
        if d[self.end:self.end + 4] == b'FBOV':
            self.kind = 'fbov'
            self._load_fbov()
        elif self.path.upper().endswith('.OVL'):
            self.kind = 'driver'
        else:
            self.kind = 'exe'
        self.code_segments = self._code_segments()

    # -- FBOV --------------------------------------------------------------------------------------------------
    def _load_fbov(self):
        d = self.data
        _sig, self.ovr_size, tab, n = struct.unpack_from('<4sIII', d, self.end)
        self.segtab_fileoff = tab
        self.ovr_base = self.end + 16
        for i in range(n):
            seg, maxoff, flags, minoff = struct.unpack_from('<4H', d, tab + 8 * i)
            self.segments.append(Segment(i, seg, maxoff if maxoff != 0xFFFF else 0, flags, minoff))
        for s in self.segments:
            lin = s.seg * 16
            if not (s.flags & 2) or self.image[lin:lin + 2] != b'\xcd\x3f':
                continue
            memswap, foff, csize, fbytes, nent, prev = struct.unpack_from('<HIHHHH', self.image, lin + 2)
            base = self.ovr_base + foff
            code = d[base:base + csize]
            fixups = {}
            for k in range(fbytes // 2):
                at = struct.unpack_from('<H', d, base + csize + 2 * k)[0]
                fixups[at] = struct.unpack_from('<H', code, at)[0]
            entries = []
            for k in range(nent):
                e = lin + STUB_HDR + STUB_ENTRY * k
                if self.image[e:e + 2] != b'\xcd\x3f':
                    raise ValueError('%s: overlay %04x entry %d is not CD 3F' % (self.path, s.seg, k))
                entries.append(struct.unpack_from('<H', self.image, e + 2)[0])
            self.overlays[s.seg] = Overlay(s, memswap, foff, code, fixups, entries, prev)

    def segtab_seg(self, byteoff):
        """Link segment for a segment-table byte offset (overlay fixup word)."""
        if byteoff % 8 or byteoff // 8 >= len(self.segments):
            return None
        return self.segments[byteoff // 8].seg

    # -- code segments -----------------------------------------------------------------------------------------
    def _code_segments(self):
        """{segment: (start linear, end linear)} for resident code; overlay stubs excluded.

        Modules are packed byte by byte: a segment's code runs from seg:minoff to seg:maxoff, so a segment value is
        the paragraph at or below its first byte. Several table entries can share one segment (empty modules)."""
        out = {}
        if self.kind == 'fbov':
            for s in self.segments:
                if s.flags == 1 and s.size > s.minoff:
                    a, b = out.get(s.seg, (s.seg * 16 + s.minoff, s.seg * 16 + s.minoff))
                    out[s.seg] = (min(a, s.seg * 16 + s.minoff), max(b, s.seg * 16 + s.size))
        elif self.kind == 'driver':
            out[0] = (0, len(self.image))
        else:                                   # small model: _TEXT up to DGROUP
            top = self.dgroup * 16 if self.dgroup else len(self.image)
            out[self.cs] = (self.cs * 16, top)
        return out

    def stub_segments(self):
        return set(self.overlays)

    def code_seg_of(self, lin):
        """The resident code segment whose extent contains linear offset lin (the last one starting at or below)."""
        best = None
        for seg, (a, b) in self.code_segments.items():
            if a <= lin < b and (best is None or seg > best):
                best = seg
        return best

    # -- spaces ------------------------------------------------------------------------------------------------
    def space_bytes(self, space):
        return self.image if space == 'r' else self.overlays[int(space[1:], 16)].code

    def resolve_fixup(self, space, off):
        """Link segment of the segment word at space:off, or None when that word is not a fixup."""
        if space == 'r':
            return self.relocs.get(off)
        ovl = self.overlays[int(space[1:], 16)]
        if off in ovl.fixups:
            return self.segtab_seg(ovl.fixups[off])
        return None

    def fixup_sites(self, space):
        if space == 'r':
            return sorted(self.relocs)
        return sorted(self.overlays[int(space[1:], 16)].fixups)

    def spaces(self):
        return ['r'] + ['o%04x' % s for s in sorted(self.overlays)]

    def fmt(self, space, off, seg=None):
        if space != 'r':
            return '%s:%04x' % (space, off)
        if seg is None:
            seg = self.code_seg_of(off)
            if seg is None:
                seg = off >> 4
        return '%04x:%04x' % (seg, off - seg * 16)

    def stub_target(self, seg, off):
        """(space, offset) of the overlay code behind stub entry seg:off, or None."""
        ovl = self.overlays.get(seg)
        if ovl is None or off < STUB_HDR or (off - STUB_HDR) % STUB_ENTRY:
            return None
        k = (off - STUB_HDR) // STUB_ENTRY
        if k >= len(ovl.entries):
            return None
        return ovl.space, ovl.entries[k]

    def summary(self):
        lines = ['%s: %s, image %d bytes, %d relocations, entry %04x:%04x' % (
            self.name, self.kind, len(self.image), len(self.relocs), self.cs, self.ip)]
        if self.dgroup is not None:
            lines.append('DGROUP %04x' % self.dgroup)
        code = sum(b - a for a, b in self.code_segments.values())
        lines.append('resident code: %d segments, %d bytes' % (len(self.code_segments), code))
        if self.overlays:
            lines.append('overlays: %d, %d bytes, %d entries, %d fixups' % (
                len(self.overlays), sum(len(o.code) for o in self.overlays.values()),
                sum(len(o.entries) for o in self.overlays.values()),
                sum(len(o.fixups) for o in self.overlays.values())))
        return '\n'.join(lines)


if __name__ == '__main__':
    import sys
    for p in sys.argv[1:]:
        print(Program(p).summary())
